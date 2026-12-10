"""Lưu tài khoản, hội thoại và liên kết robot trong SQLite."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, time as day_time, timedelta, timezone
from threading import Lock


_VN = timezone(timedelta(hours=7))
_DUMMY_HASH = None
_DUMMY_HASH_LOCK = Lock()
_INVALID_CODE = "Mã không đúng hoặc đã hết hạn."


class PairedDevice(str):
    """Mã robot vừa liên kết; moved cho biết robot được chuyển từ tài khoản khác sang."""

    moved = False
_OWNERSHIP = """
    ((c.source = 'web' AND c.account_id = ?)
     OR (c.source = 'robot' AND c.owner_id = ?))
"""
_CONVERSATION_COLUMNS = "c.id, c.title, c.source, c.device_id, c.created_at, c.updated_at"
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS devices (
        device_id TEXT PRIMARY KEY,
        name TEXT NOT NULL DEFAULT 'Emily',
        account_id INTEGER REFERENCES accounts(id),
        linked_at REAL,
        last_seen REAL
    )""",
    """CREATE TABLE IF NOT EXISTS conversations (
        id INTEGER PRIMARY KEY,
        device_id TEXT REFERENCES devices(device_id),
        account_id INTEGER REFERENCES accounts(id),
        source TEXT NOT NULL CHECK (source IN ('web', 'robot')),
        title TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        CHECK ((source = 'web' AND account_id IS NOT NULL)
            OR (source = 'robot' AND account_id IS NULL AND device_id IS NOT NULL))
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY,
        conversation_id INTEGER NOT NULL REFERENCES conversations(id),
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        sources_json TEXT NOT NULL DEFAULT '[]',
        created_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pair_codes (
        code TEXT PRIMARY KEY,
        device_id TEXT NOT NULL REFERENCES devices(device_id),
        expires_at REAL NOT NULL,
        used_at REAL
    )""",
    """CREATE TABLE IF NOT EXISTS login_failures (
        username TEXT NOT NULL,
        at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS login_locks (
        username TEXT PRIMARY KEY,
        locked_until REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pair_failures (
        account_id INTEGER NOT NULL REFERENCES accounts(id),
        at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS question_reservations (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES accounts(id),
        at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS registrations (
        client TEXT NOT NULL,
        at REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_messages_conversation_time ON messages(conversation_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_reservations_account ON question_reservations(account_id, at)",
    "CREATE INDEX IF NOT EXISTS idx_registrations_client ON registrations(client, at)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_account ON conversations(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_device ON conversations(device_id)",
    "CREATE INDEX IF NOT EXISTS idx_devices_account ON devices(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_pair_codes_device ON pair_codes(device_id)",
    "CREATE INDEX IF NOT EXISTS idx_login_failures_time ON login_failures(username, at)",
    "CREATE INDEX IF NOT EXISTS idx_pair_failures_time ON pair_failures(account_id, at)",
)


def _fold(value: str | None) -> str:
    decomposed = unicodedata.normalize("NFD", value or "")
    return "".join(char for char in decomposed if not unicodedata.combining(char)).replace("đ", "d").replace("Đ", "d").casefold()


def _epoch(now: float | None) -> float:
    return float(time.time() if now is None else now)


def _day_start(day: date) -> float:
    return datetime.combine(day, day_time.min, tzinfo=_VN).timestamp()


def _validate_password(password: str) -> None:
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        raise ValueError("Mật khẩu phải có từ 8 đến 128 ký tự.")


def _dummy_hash() -> str:
    from werkzeug.security import generate_password_hash

    global _DUMMY_HASH
    with _DUMMY_HASH_LOCK:
        if _DUMMY_HASH is None:
            _DUMMY_HASH = generate_password_hash("Emily dummy login password", method="scrypt")
        return _DUMMY_HASH


class LockedOut(Exception):
    """Tên đăng nhập đang bị khoá cho đến thời điểm epoch ``until``."""

    def __init__(self, until: float):
        self.until = float(until)
        super().__init__("Tài khoản tạm thời bị khoá. Vui lòng thử lại sau.")


DAILY_QUESTIONS = 50
# Một lượt hỏi giữ chỗ tối đa gấp đôi thời gian chờ RAG (90 giây); quá hạn coi như đã bỏ.
RESERVATION_SECONDS = 180
REGISTRATIONS_PER_HOUR = 5


class TooManyRegistrations(Exception):
    """Một địa chỉ tạo quá nhiều tài khoản trong một giờ."""

    def __init__(self):
        super().__init__("Bạn đã tạo quá nhiều tài khoản. Hãy thử lại sau một giờ.")


class TooManyAttempts(Exception):
    """Tạm chặn nhập mã liên kết cho đến thời điểm epoch ``until``."""

    def __init__(self, until: float):
        self.until = float(until)
        super().__init__("Bạn nhập sai mã quá nhiều lần.")


class EmilyStore:
    """Store dùng chung được giữa các luồng, không giữ kết nối SQLite."""

    def __init__(self, path: str):
        self.path = os.fspath(path)
        # O_EXCL bảo đảm chỉ đặt quyền cho file mới, không đổi quyền file cũ.
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        with self._connection(write=True) as conn:
            for statement in _SCHEMA:
                conn.execute(statement)
            self._add_robot_owner(conn)
            self._add_session_version(conn)

    @staticmethod
    def _add_robot_owner(conn) -> None:
        # Cuộc trò chuyện robot thuộc tài khoản giữ robot lúc trò chuyện, không đi theo robot khi chuyển chủ.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
        if "owner_id" in columns:
            return
        conn.execute("ALTER TABLE conversations ADD COLUMN owner_id INTEGER REFERENCES accounts(id)")
        # Dữ liệu cũ: gán cho chủ hiện tại của robot, như trước khi nâng cấp.
        conn.execute("""UPDATE conversations SET owner_id =
                          (SELECT d.account_id FROM devices d WHERE d.device_id = conversations.device_id)
                        WHERE source = 'robot'""")

    @staticmethod
    def _add_session_version(conn) -> None:
        # Đổi mật khẩu tăng số này; phiên mang số cũ bị đăng xuất.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(accounts)")}
        if "session_version" not in columns:
            conn.execute("ALTER TABLE accounts ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def _connection(self, *, write: bool = False):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.create_function("fold", 1, _fold, deterministic=True)
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with conn:
                yield conn
        finally:
            conn.close()

    def create_account(self, username: str, display_name: str, password: str, *, now=None, client=None) -> int:
        from werkzeug.security import generate_password_hash

        username = username.strip().lower()
        display_name = display_name.strip()
        if not re.fullmatch(r"[a-z0-9._-]{3,32}", username):
            raise ValueError("Tên đăng nhập phải có từ 3 đến 32 ký tự a-z, 0-9, dấu chấm, gạch dưới hoặc gạch ngang.")
        if not 1 <= len(display_name) <= 50:
            raise ValueError("Tên hiển thị phải có từ 1 đến 50 ký tự.")
        _validate_password(password)
        password_hash = generate_password_hash(password, method="scrypt")
        at = _epoch(now)
        with self._connection(write=True) as conn:
            if client is not None:
                conn.execute("DELETE FROM registrations WHERE at < ?", (at - 3600,))
                made = conn.execute("SELECT COUNT(*) FROM registrations WHERE client = ? AND at > ?",
                                    (client, at - 3600)).fetchone()[0]
                if made >= REGISTRATIONS_PER_HOUR:
                    raise TooManyRegistrations()
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
                raise ValueError("Tên đăng nhập đã tồn tại.")
            cursor = conn.execute(
                "INSERT INTO accounts(username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (username, display_name, password_hash, at),
            )
            if client is not None:
                conn.execute("INSERT INTO registrations(client, at) VALUES (?, ?)", (client, at))
            return cursor.lastrowid

    def get_account(self, account_id: int) -> dict | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, username, display_name, created_at, session_version FROM accounts WHERE id = ?",
                (account_id,)
            ).fetchone()
            return dict(row) if row else None

    def set_display_name(self, account_id: int, display_name: str) -> None:
        if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 50:
            raise ValueError("Tên hiển thị phải có từ 1 đến 50 ký tự.")
        with self._connection(write=True) as conn:
            conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (display_name.strip(), account_id))

    def check_login(self, username: str, password: str, now=None) -> int | None:
        from werkzeug.security import check_password_hash

        username = username.strip().lower()
        at = _epoch(now)
        with self._connection() as conn:
            lock = conn.execute("SELECT locked_until FROM login_locks WHERE username = ?", (username,)).fetchone()
            account = conn.execute("SELECT id, password_hash FROM accounts WHERE username = ?", (username,)).fetchone()
        if lock and at < lock["locked_until"]:
            raise LockedOut(lock["locked_until"])
        # scrypt chạy ngoài giao dịch ghi để không chặn các thao tác ghi khác.
        valid = check_password_hash(account["password_hash"] if account else _dummy_hash(), password)
        locked_until = None
        with self._connection(write=True) as conn:
            lock = conn.execute("SELECT locked_until FROM login_locks WHERE username = ?", (username,)).fetchone()
            if lock:
                if at < lock["locked_until"]:
                    raise LockedOut(lock["locked_until"])
                conn.execute("DELETE FROM login_locks WHERE username = ?", (username,))
                conn.execute("DELETE FROM login_failures WHERE username = ?", (username,))
            if account and valid:
                conn.execute("DELETE FROM login_failures WHERE username = ?", (username,))
                return account["id"]
            conn.execute("DELETE FROM login_failures WHERE username = ? AND at < ?", (username, at - 600))
            conn.execute("INSERT INTO login_failures(username, at) VALUES (?, ?)", (username, at))
            failures = conn.execute(
                "SELECT COUNT(*) FROM login_failures WHERE username = ? AND at >= ? AND at <= ?",
                (username, at - 600, at),
            ).fetchone()[0]
            if failures >= 5:
                locked_until = at + 600
                conn.execute("INSERT INTO login_locks(username, locked_until) VALUES (?, ?)", (username, locked_until))
        # Lần sai thứ năm phải được commit trước khi ném ngoại lệ.
        if locked_until is not None:
            raise LockedOut(locked_until)
        return None

    def change_password(self, account_id: int, old: str, new: str) -> bool:
        from werkzeug.security import check_password_hash, generate_password_hash

        with self._connection() as conn:
            account = conn.execute("SELECT password_hash FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not account or not check_password_hash(account["password_hash"], old):
            return False
        _validate_password(new)
        new_hash = generate_password_hash(new, method="scrypt")
        with self._connection(write=True) as conn:
            # Chỉ ghi nếu mật khẩu chưa bị đổi ở yêu cầu khác trong lúc kiểm tra.
            cursor = conn.execute(
                """UPDATE accounts SET password_hash = ?, session_version = session_version + 1
                   WHERE id = ? AND password_hash = ?""",
                (new_hash, account_id, account["password_hash"]),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _ensure_device(conn, device_id: str) -> None:
        conn.execute("INSERT INTO devices(device_id, name) VALUES (?, 'Emily') ON CONFLICT(device_id) DO NOTHING", (device_id,))

    @staticmethod
    def _insert_conversation(conn, account_id, source, title, device_id, at) -> int:
        cursor = conn.execute(
            """INSERT INTO conversations(account_id, source, title, device_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (account_id, source, title[:80], device_id, at, at),
        )
        return cursor.lastrowid

    def new_conversation(self, account_id: int | None, source: str, title: str, device_id=None, *, now=None) -> int:
        if source not in ("web", "robot"):
            raise ValueError("Nguồn hội thoại không hợp lệ.")
        if source == "web" and account_id is None:
            raise ValueError("Cuộc trò chuyện web phải thuộc một tài khoản.")
        if source == "robot" and not device_id:
            raise ValueError("Cuộc trò chuyện robot phải có mã robot.")
        with self._connection(write=True) as conn:
            if source == "robot":
                account_id = None
                self._ensure_device(conn, device_id)
            return self._insert_conversation(conn, account_id, source, title, device_id, _epoch(now))

    def discard_empty_conversation(self, account_id: int, conversation_id: int) -> None:
        with self._connection(write=True) as conn:
            conn.execute("""DELETE FROM conversations WHERE id = ? AND account_id = ? AND source = 'web'
                            AND NOT EXISTS (SELECT 1 FROM messages WHERE conversation_id = ?)""",
                         (conversation_id, account_id, conversation_id))

    @staticmethod
    def _append_message(conn, conversation_id, question, answer, sources, at) -> int:
        if sources is None:
            sources = []
        if not isinstance(sources, list):
            raise ValueError("Danh sách căn cứ không hợp lệ.")
        sources_json = json.dumps(sources, ensure_ascii=False)
        conn.execute(
            """UPDATE conversations SET
               title = CASE WHEN EXISTS (SELECT 1 FROM messages WHERE conversation_id = ?)
                       THEN title ELSE ? END,
               updated_at = ? WHERE id = ?""",
            (conversation_id, question[:80], at, conversation_id),
        )
        cursor = conn.execute(
            "INSERT INTO messages(conversation_id, question, answer, sources_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (conversation_id, question, answer, sources_json, at),
        )
        return cursor.lastrowid

    def add_message(self, conversation_id: int, question: str, answer: str, sources: list, *, now=None,
                    reservation=None) -> int:
        with self._connection(write=True) as conn:
            if not conn.execute("SELECT 1 FROM conversations WHERE id = ? AND source = 'web'", (conversation_id,)).fetchone():
                raise ValueError("Không tìm thấy cuộc trò chuyện web.")
            if reservation is not None:
                conn.execute("DELETE FROM question_reservations WHERE id = ?", (reservation,))
            return self._append_message(conn, conversation_id, question, answer, sources, _epoch(now))

    def reserve_question(self, account_id: int, now=None) -> int | None:
        """Giữ một lượt hỏi trong hạn mức ngày; None khi đã đủ. Đếm và giữ chỗ trong cùng giao dịch ghi."""
        at = _epoch(now)
        day = datetime.fromtimestamp(at, _VN).date()
        with self._connection(write=True) as conn:
            conn.execute("DELETE FROM question_reservations WHERE at < ?", (at - RESERVATION_SECONDS,))
            used = conn.execute(
                """SELECT COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id
                   WHERE c.source = 'web' AND c.account_id = ? AND m.created_at >= ? AND m.created_at < ?""",
                (account_id, _day_start(day), _day_start(day + timedelta(days=1))),
            ).fetchone()[0]
            held = conn.execute("SELECT COUNT(*) FROM question_reservations WHERE account_id = ?",
                                (account_id,)).fetchone()[0]
            if used + held >= DAILY_QUESTIONS:
                return None
            return conn.execute("INSERT INTO question_reservations(account_id, at) VALUES (?, ?)",
                                (account_id, at)).lastrowid

    def release_question(self, reservation: int) -> None:
        with self._connection(write=True) as conn:
            conn.execute("DELETE FROM question_reservations WHERE id = ?", (reservation,))

    def list_conversations(self, account_id: int, query='', source=None, day_from=None, day_to=None) -> list[dict]:
        if source not in (None, "web", "robot"):
            raise ValueError("Nguồn hội thoại không hợp lệ.")
        sql = "SELECT " + _CONVERSATION_COLUMNS + """,
            (SELECT COUNT(*) FROM messages totals WHERE totals.conversation_id = c.id) AS message_count
            FROM conversations c LEFT JOIN devices d ON d.device_id = c.device_id
            WHERE """ + _OWNERSHIP
        params = [account_id, account_id]
        if source is not None:
            sql += " AND c.source = ?"
            params.append(source)
        message_filters = ["m.conversation_id = c.id"]
        query = query.strip()
        if query:
            message_filters.append("(instr(fold(m.question), fold(?)) > 0 OR instr(fold(m.answer), fold(?)) > 0)")
            params.extend((query, query))
        if day_from is not None:
            message_filters.append("m.created_at >= ?")
            params.append(_day_start(day_from))
        if day_to is not None:
            message_filters.append("m.created_at < ?")
            params.append(_day_start(day_to + timedelta(days=1)))
        if len(message_filters) > 1:
            # Từ khoá và ngày cùng áp dụng lên một tin nhắn trong EXISTS.
            sql += " AND EXISTS (SELECT 1 FROM messages m WHERE " + " AND ".join(message_filters) + ")"
        sql += " ORDER BY c.updated_at DESC, c.id DESC"
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def get_conversation(self, account_id: int, conversation_id: int) -> dict | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT " + _CONVERSATION_COLUMNS + """ FROM conversations c
                    LEFT JOIN devices d ON d.device_id = c.device_id
                    WHERE c.id = ? AND """ + _OWNERSHIP,
                (conversation_id, account_id, account_id),
            ).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["messages"] = []
            for message in conn.execute(
                """SELECT id, question, answer, sources_json, created_at FROM messages
                   WHERE conversation_id = ? ORDER BY created_at, id""", (conversation_id,)
            ):
                item = dict(message)
                item["sources"] = json.loads(item.pop("sources_json"))
                result["messages"].append(item)
            return result

    def questions_today(self, account_id: int, now=None) -> int:
        day = datetime.fromtimestamp(_epoch(now), _VN).date()
        with self._connection() as conn:
            return conn.execute(
                """SELECT COUNT(*) FROM messages m JOIN conversations c ON c.id = m.conversation_id
                   WHERE c.source = 'web' AND c.account_id = ? AND m.created_at >= ? AND m.created_at < ?""",
                (account_id, _day_start(day), _day_start(day + timedelta(days=1))),
            ).fetchone()[0]

    def record_robot_turn(self, device_id: str, conversation_id: int | None, question: str, answer: str, sources: list, *, now=None) -> int:
        at = _epoch(now)
        with self._connection(write=True) as conn:
            self._ensure_device(conn, device_id)
            owner = conn.execute("SELECT account_id FROM devices WHERE device_id = ?", (device_id,)).fetchone()[0]
            if conversation_id is None:
                conversation_id = self._insert_conversation(conn, None, "robot", question, device_id, at)
                conn.execute("UPDATE conversations SET owner_id = ? WHERE id = ?", (owner, conversation_id))
            elif not conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND source = 'robot' AND device_id = ? AND owner_id IS ?",
                (conversation_id, device_id, owner),
            ).fetchone():
                # Robot vừa đổi chủ: gateway sẽ mở cuộc trò chuyện mới cho chủ mới.
                raise ValueError("Cuộc trò chuyện không thuộc robot này.")
            self._append_message(conn, conversation_id, question, answer, sources, at)
            return conversation_id

    def touch_device(self, device_id: str, now=None) -> None:
        with self._connection(write=True) as conn:
            self._ensure_device(conn, device_id)
            conn.execute("UPDATE devices SET last_seen = ? WHERE device_id = ?", (_epoch(now), device_id))

    def new_pair_code(self, device_id: str, now=None) -> str:
        at = _epoch(now)
        with self._connection(write=True) as conn:
            self._ensure_device(conn, device_id)
            conn.execute("DELETE FROM pair_codes WHERE expires_at <= ?", (at,))
            while True:
                code = f"{secrets.randbelow(1_000_000):06d}"
                if not conn.execute("SELECT 1 FROM pair_codes WHERE code = ?", (code,)).fetchone():
                    break
            conn.execute("DELETE FROM pair_codes WHERE device_id = ? AND used_at IS NULL", (device_id,))
            conn.execute("INSERT INTO pair_codes(code, device_id, expires_at, used_at) VALUES (?, ?, ?, NULL)", (code, device_id, at + 300))
            return code

    def redeem_pair_code(self, account_id: int, code: str, now=None) -> str:
        at = _epoch(now)
        with self._connection(write=True) as conn:
            fifth = conn.execute(
                """SELECT at FROM pair_failures WHERE account_id = ? AND at > ? AND at <= ?
                   ORDER BY at DESC LIMIT 1 OFFSET 4""", (account_id, at - 600, at)
            ).fetchone()
            if fifth is not None:
                raise TooManyAttempts(fifth["at"] + 600)
            row = None
            if isinstance(code, str) and re.fullmatch(r"[0-9]{6}", code.strip()):
                code = code.strip()
                row = conn.execute(
                    """SELECT p.device_id, d.account_id FROM pair_codes p
                       JOIN devices d ON d.device_id = p.device_id
                       WHERE p.code = ? AND p.used_at IS NULL AND p.expires_at > ?""", (code, at)
                ).fetchone()
            if row is None:
                conn.execute("DELETE FROM pair_failures WHERE account_id = ? AND at <= ?", (account_id, at - 600))
                conn.execute("INSERT INTO pair_failures(account_id, at) VALUES (?, ?)", (account_id, at))
            else:
                # Mã chỉ hiện trên màn hình robot: nhập đúng là đang cầm robot, nên được chuyển robot
                # từ tài khoản khác sang (lịch sử cũ ở lại tài khoản cũ).
                conn.execute("UPDATE pair_codes SET used_at = ? WHERE code = ?", (at, code))
                conn.execute("UPDATE devices SET account_id = ?, linked_at = ? WHERE device_id = ?", (account_id, at, row["device_id"]))
                # Lượt hỏi lúc robot chưa thuộc ai (dùng thử trước khi liên kết) về chủ mới.
                conn.execute("UPDATE conversations SET owner_id = ? WHERE source = 'robot' AND device_id = ? AND owner_id IS NULL",
                             (account_id, row["device_id"]))
                conn.execute("DELETE FROM pair_failures WHERE account_id = ?", (account_id,))
                device = PairedDevice(row["device_id"])
                device.moved = row["account_id"] is not None and row["account_id"] != account_id
                return device
        # Thoát giao dịch để commit lần nhập sai trước khi trả lỗi.
        raise ValueError(_INVALID_CODE)

    def list_devices(self, account_id: int) -> list[dict]:
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT device_id, name, linked_at, last_seen FROM devices WHERE account_id = ? ORDER BY linked_at DESC, device_id",
                (account_id,),
            )]

    def unlink_device(self, account_id: int, device_id: str, *, now=None) -> bool:
        with self._connection(write=True) as conn:
            cursor = conn.execute("UPDATE devices SET account_id = NULL, linked_at = NULL WHERE account_id = ? AND device_id = ?", (account_id, device_id))
            return cursor.rowcount == 1
