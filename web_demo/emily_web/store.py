"""Lưu tài khoản quản trị, robot và các lượt tư vấn trong SQLite (cổng robot ghi, trang quản trị đọc)."""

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
    """CREATE TABLE IF NOT EXISTS robot_errors (
        id INTEGER PRIMARY KEY,
        device_id TEXT NOT NULL REFERENCES devices(device_id),
        question TEXT NOT NULL,
        reason TEXT NOT NULL,
        created_at REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_messages_conversation_time ON messages(conversation_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_account ON conversations(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_device ON conversations(device_id)",
    "CREATE INDEX IF NOT EXISTS idx_devices_account ON devices(account_id)",
    "CREATE INDEX IF NOT EXISTS idx_pair_codes_device ON pair_codes(device_id)",
    "CREATE INDEX IF NOT EXISTS idx_login_failures_time ON login_failures(username, at)",
    "CREATE INDEX IF NOT EXISTS idx_pair_failures_time ON pair_failures(account_id, at)",
)


# Mọi lượt hỏi của robot: lượt đã trả lời (messages) và lượt hỏng (robot_errors).
# Hội thoại của web người dùng trước đây vẫn nằm trong tệp dữ liệu nhưng không đưa vào đây.
_TURNS = """
    SELECT m.id, c.id AS conversation_id, c.device_id, m.question, m.answer, m.duration_ms, m.status, m.created_at
    FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.source = 'robot'
    UNION ALL
    SELECT id, NULL, device_id, question, reason, NULL, 'loi', created_at FROM robot_errors
"""


def fold(value: str | None) -> str:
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
            self._add_column(conn, "accounts", "session_version", "INTEGER NOT NULL DEFAULT 0")
            # Tài khoản của web người dùng trước đây không có quyền quản trị.
            self._add_column(conn, "accounts", "is_admin", "INTEGER NOT NULL DEFAULT 0")
            self._add_column(conn, "messages", "duration_ms", "INTEGER")
            self._add_column(conn, "messages", "status", "TEXT")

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
    def _add_column(conn, table: str, name: str, kind: str) -> None:
        if name not in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    @contextmanager
    def _connection(self, *, write: bool = False):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.create_function("fold", 1, fold, deterministic=True)
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with conn:
                yield conn
        finally:
            conn.close()

    def create_admin(self, username: str, display_name: str, password: str, *, now=None) -> int:
        from werkzeug.security import generate_password_hash

        username = username.strip().lower()
        display_name = display_name.strip()
        if not re.fullmatch(r"[a-z0-9._-]{3,32}", username):
            raise ValueError("Tên đăng nhập phải có từ 3 đến 32 ký tự a-z, 0-9, dấu chấm, gạch dưới hoặc gạch ngang.")
        if not 1 <= len(display_name) <= 50:
            raise ValueError("Tên hiển thị phải có từ 1 đến 50 ký tự.")
        _validate_password(password)
        password_hash = generate_password_hash(password, method="scrypt")
        with self._connection(write=True) as conn:
            if conn.execute("SELECT 1 FROM accounts WHERE username = ?", (username,)).fetchone():
                raise ValueError("Tên đăng nhập đã tồn tại.")
            return conn.execute(
                "INSERT INTO accounts(username, display_name, password_hash, created_at, is_admin) VALUES (?, ?, ?, ?, 1)",
                (username, display_name, password_hash, _epoch(now)),
            ).lastrowid

    def grant_admin(self, username: str) -> bool:
        """Cấp quyền quản trị cho tài khoản đã có; False khi không có tài khoản đó."""
        with self._connection(write=True) as conn:
            return conn.execute("UPDATE accounts SET is_admin = 1 WHERE username = ?",
                                (username.strip().lower(),)).rowcount == 1

    def get_account(self, account_id: int) -> dict | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, username, display_name, created_at, session_version, is_admin FROM accounts WHERE id = ?",
                (account_id,)
            ).fetchone()
            return dict(row) if row else None

    def check_login(self, username: str, password: str, now=None) -> int | None:
        from werkzeug.security import check_password_hash

        username = username.strip().lower()
        at = _epoch(now)
        with self._connection() as conn:
            lock = conn.execute("SELECT locked_until FROM login_locks WHERE username = ?", (username,)).fetchone()
            account = conn.execute("SELECT id, password_hash FROM accounts WHERE username = ? AND is_admin = 1",
                                   (username,)).fetchone()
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
    def _insert_conversation(conn, device_id, owner_id, title, at) -> int:
        return conn.execute(
            """INSERT INTO conversations(source, title, device_id, owner_id, created_at, updated_at)
               VALUES ('robot', ?, ?, ?, ?, ?)""",
            (title[:80], device_id, owner_id, at, at),
        ).lastrowid

    @staticmethod
    def _append_message(conn, conversation_id, question, answer, sources, at, duration_ms, status) -> int:
        if sources is None:
            sources = []
        if not isinstance(sources, list):
            raise ValueError("Danh sách căn cứ không hợp lệ.")
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (at, conversation_id))
        return conn.execute(
            """INSERT INTO messages(conversation_id, question, answer, sources_json, created_at, duration_ms, status)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (conversation_id, question, answer, json.dumps(sources, ensure_ascii=False), at, duration_ms, status),
        ).lastrowid

    def get_conversation(self, conversation_id: int) -> dict | None:
        with self._connection() as conn:
            row = conn.execute("""SELECT id, title, device_id, created_at, updated_at FROM conversations
                                  WHERE id = ? AND source = 'robot'""", (conversation_id,)).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["messages"] = []
            for message in conn.execute(
                """SELECT id, question, answer, sources_json, duration_ms, status, created_at FROM messages
                   WHERE conversation_id = ? ORDER BY created_at, id""", (conversation_id,)
            ):
                item = dict(message)
                item["sources"] = json.loads(item.pop("sources_json"))
                result["messages"].append(item)
            return result

    def list_turns(self, query="", device_id=None, status=None, day_from=None, day_to=None,
                   limit=50, offset=0) -> tuple[list[dict], int]:
        """Các lượt hỏi robot, mới nhất trước, kèm tổng số lượt khớp bộ lọc."""
        filters, params = [], []
        query = query.strip()
        if query:
            filters.append("(instr(fold(question), fold(?)) > 0 OR instr(fold(answer), fold(?)) > 0)")
            params.extend((query, query))
        if device_id is not None:
            filters.append("device_id = ?")
            params.append(device_id)
        if status is not None:
            filters.append("status = ?")
            params.append(status)
        if day_from is not None:
            filters.append("created_at >= ?")
            params.append(_day_start(day_from))
        if day_to is not None:
            filters.append("created_at < ?")
            params.append(_day_start(day_to + timedelta(days=1)))
        source = f"FROM ({_TURNS})" + (" WHERE " + " AND ".join(filters) if filters else "")
        with self._connection() as conn:
            total = conn.execute("SELECT COUNT(*) " + source, params).fetchone()[0]
            rows = conn.execute("SELECT * " + source + " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                                (*params, limit, offset))
            return [dict(row) for row in rows], total

    def overview(self, now=None) -> dict:
        """Số liệu hôm nay và 7 ngày gần nhất (tính cả hôm nay, giờ Việt Nam)."""
        today = datetime.fromtimestamp(_epoch(now), _VN).date()
        with self._connection() as conn:
            row = conn.execute(
                f"""SELECT COUNT(*) AS week, COALESCE(SUM(created_at >= ?), 0) AS today,
                           COALESCE(SUM(status = 'tu_choi'), 0) AS refused, COALESCE(SUM(status = 'loi'), 0) AS errors,
                           AVG(duration_ms) AS avg_ms
                    FROM ({_TURNS}) WHERE created_at >= ?""",
                (_day_start(today), _day_start(today - timedelta(days=6)))).fetchone()
            problems = conn.execute(
                f"""SELECT * FROM ({_TURNS}) WHERE status IN ('tu_choi', 'loi') AND created_at >= ?
                    ORDER BY created_at DESC, id DESC LIMIT 5""", (_day_start(today - timedelta(days=6)),))
            return {**dict(row), "problems": [dict(problem) for problem in problems]}

    def record_robot_turn(self, device_id: str, conversation_id: int | None, question: str, answer: str, sources: list,
                          *, now=None, duration_ms=None, status="tra_loi") -> int:
        at = _epoch(now)
        with self._connection(write=True) as conn:
            self._ensure_device(conn, device_id)
            owner = conn.execute("SELECT account_id FROM devices WHERE device_id = ?", (device_id,)).fetchone()[0]
            if conversation_id is None:
                conversation_id = self._insert_conversation(conn, device_id, owner, question, at)
            elif not conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND source = 'robot' AND device_id = ? AND owner_id IS ?",
                (conversation_id, device_id, owner),
            ).fetchone():
                # Robot vừa đổi chủ: gateway sẽ mở cuộc trò chuyện mới cho chủ mới.
                raise ValueError("Cuộc trò chuyện không thuộc robot này.")
            self._append_message(conn, conversation_id, question, answer, sources, at, duration_ms, status)
            return conversation_id

    def record_robot_error(self, device_id: str, question: str, reason: str, *, now=None) -> None:
        with self._connection(write=True) as conn:
            self._ensure_device(conn, device_id)
            conn.execute("INSERT INTO robot_errors(device_id, question, reason, created_at) VALUES (?, ?, ?, ?)",
                         (device_id, question, reason, _epoch(now)))

    def fill_missing_status(self, classify) -> None:
        """Phân loại các lượt ghi trước khi có cột status."""
        with self._connection(write=True) as conn:
            rows = conn.execute("""SELECT m.id, m.answer FROM messages m JOIN conversations c ON c.id = m.conversation_id
                                   WHERE c.source = 'robot' AND m.status IS NULL""").fetchall()
            conn.executemany("UPDATE messages SET status = ? WHERE id = ?",
                             [(classify(row["answer"]), row["id"]) for row in rows])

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
                    "SELECT device_id FROM pair_codes WHERE code = ? AND used_at IS NULL AND expires_at > ?", (code, at)
                ).fetchone()
            if row is None:
                conn.execute("DELETE FROM pair_failures WHERE account_id = ? AND at <= ?", (account_id, at - 600))
                conn.execute("INSERT INTO pair_failures(account_id, at) VALUES (?, ?)", (account_id, at))
            else:
                # Mã chỉ hiện trên màn hình robot: nhập đúng là đang cầm robot, nên được chuyển robot
                # từ tài khoản khác sang.
                conn.execute("UPDATE pair_codes SET used_at = ? WHERE code = ?", (at, code))
                conn.execute("UPDATE devices SET account_id = ?, linked_at = ? WHERE device_id = ?", (account_id, at, row["device_id"]))
                # Lượt hỏi lúc robot chưa thuộc ai (dùng thử trước khi liên kết) về chủ mới.
                conn.execute("UPDATE conversations SET owner_id = ? WHERE source = 'robot' AND device_id = ? AND owner_id IS NULL",
                             (account_id, row["device_id"]))
                conn.execute("DELETE FROM pair_failures WHERE account_id = ?", (account_id,))
                return row["device_id"]
        # Thoát giao dịch để commit lần nhập sai trước khi trả lỗi.
        raise ValueError(_INVALID_CODE)

    def list_robots(self) -> list[dict]:
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(
                f"""SELECT d.device_id, d.last_seen, d.linked_at, d.account_id, a.display_name AS owner_name,
                           COUNT(t.id) AS turns, COALESCE(SUM(t.status = 'loi'), 0) AS errors
                    FROM devices d LEFT JOIN accounts a ON a.id = d.account_id
                    LEFT JOIN ({_TURNS}) t ON t.device_id = d.device_id
                    GROUP BY d.device_id ORDER BY d.device_id""")]

    def unlink_device(self, device_id: str) -> bool:
        with self._connection(write=True) as conn:
            return conn.execute("""UPDATE devices SET account_id = NULL, linked_at = NULL
                                   WHERE device_id = ? AND account_id IS NOT NULL""", (device_id,)).rowcount == 1
