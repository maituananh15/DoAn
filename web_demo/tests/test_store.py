"""Kiểm thử hợp đồng lưu trữ Emily bằng SQLite thật."""

import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash

from emily_web import store as store_module
from emily_web.store import EmilyStore, LockedOut


def epoch(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()


class EmilyStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "emily.db"
        self.store = EmilyStore(str(self.path))
        self.now = epoch("2026-11-26T10:00:00")

    def account(self, username="alice"):
        return self.store.create_account(username, "Người dùng", "matkhau123", now=self.now)

    def conversation(self, account_id, question="Câu hỏi", answer="Trả lời", now=None):
        at = self.now if now is None else now
        conversation_id = self.store.new_conversation(account_id, "web", "", now=at)
        self.store.add_message(conversation_id, question, answer, [], now=at)
        return conversation_id

    def test_store_imports_without_werkzeug(self):
        script = """
import sqlite3
import sys
sys.modules['werkzeug'] = None
from emily_web.store import EmilyStore
store = EmilyStore(sys.argv[1])
conversation_id = store.record_robot_turn('emily-01', None, 'Question', 'Answer', [])
with sqlite3.connect(sys.argv[1]) as conn:
    assert conn.execute(
        'SELECT question, answer FROM messages WHERE conversation_id = ?',
        (conversation_id,),
    ).fetchall() == [('Question', 'Answer')]
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(self.path)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_account_and_login(self):
        account_id = self.store.create_account("  Alice_01  ", "  Ánh  ", "matkhau123", now=self.now)
        self.assertIsInstance(account_id, int)
        self.assertEqual(self.store.get_account(account_id), {
            "id": account_id, "username": "alice_01", "display_name": "Ánh",
            "created_at": self.now, "session_version": 0,
        })
        self.assertIsNone(self.store.check_login("ALICE_01", "khongdung", now=self.now))
        self.assertEqual(self.store.check_login(" Alice_01 ", "matkhau123", now=self.now + 1), account_id)
        with self.assertRaisesRegex(ValueError, "Tên đăng nhập đã tồn tại\\."):
            self.store.create_account("ALICE_01", "Tên", "matkhau123")
        with sqlite3.connect(self.path) as conn:
            password_hash = conn.execute("SELECT password_hash FROM accounts").fetchone()[0]
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0], 0)
        self.assertTrue(password_hash.startswith("scrypt:"))
        self.assertTrue(check_password_hash(password_hash, "matkhau123"))

    def test_account_validation(self):
        for username in ("ab", "x" * 33, "tên", "a b", "a'b", ""):
            with self.subTest(username=username), self.assertRaises(ValueError):
                self.store.create_account(username, "Tên", "matkhau123")
        for name in ("   ", "a" * 51):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.store.create_account("valid", name, "matkhau123")
        for password in ("a" * 7, "a" * 129):
            with self.subTest(length=len(password)), self.assertRaises(ValueError):
                self.store.create_account("valid", "Tên", password)
        for username, name, password in (("abc", "A", "a" * 8), ("x" * 32, "A" * 50, "a" * 128)):
            account_id = self.store.create_account(username, name, password)
            self.assertEqual(self.store.check_login(username, password), account_id)

    def test_change_password(self):
        account_id = self.account()
        self.assertFalse(self.store.change_password(account_id, "saimatkhau", "matkhaumoi"))
        for password in ("short", "x" * 129):
            with self.subTest(length=len(password)), self.assertRaises(ValueError):
                self.store.change_password(account_id, "matkhau123", password)
        self.assertTrue(self.store.change_password(account_id, "matkhau123", "matkhaumoi"))
        self.assertIsNone(self.store.check_login("alice", "matkhau123", now=self.now))
        self.assertEqual(self.store.check_login("alice", "matkhaumoi", now=self.now), account_id)
        self.assertFalse(self.store.change_password(99999, "matkhau123", "matkhaumoi"))

    def test_set_display_name(self):
        owner, other = self.account(), self.account("bob")
        for name in ("  Ánh Nguyễn  ", "A", "Đ" * 50):
            with self.subTest(name=name):
                self.assertIsNone(self.store.set_display_name(owner, name))
                self.assertEqual(self.store.get_account(owner)["display_name"], name.strip())
        for name in ("", " \t ", "Đ" * 51, None):
            with self.subTest(name=name), self.assertRaisesRegex(
                ValueError, "^Tên hiển thị phải có từ 1 đến 50 ký tự\\.$"
            ):
                self.store.set_display_name(owner, name)
        self.assertEqual(self.store.get_account(owner)["display_name"], "Đ" * 50)
        self.assertEqual(self.store.get_account(other)["display_name"], "Người dùng")

    def test_lockout_after_5(self):
        account_id = self.account()
        self.assertIsNone(self.store.check_login("alice", "sai", now=self.now - 601))
        for offset in range(4):
            self.assertIsNone(self.store.check_login(" ALICE ", "sai", now=self.now + offset))
        with self.assertRaises(LockedOut) as fifth:
            self.store.check_login("alice", "sai", now=self.now + 4)
        self.assertEqual(fifth.exception.until, self.now + 604)
        # A new store instance must retain the lock even as old failures leave the window.
        store = EmilyStore(str(self.path))
        for offset, password in ((5, "matkhau123"), (603, "sai")):
            with self.subTest(offset=offset), self.assertRaises(LockedOut) as blocked:
                store.check_login("alice", password, now=self.now + offset)
            self.assertEqual(blocked.exception.until, self.now + 604)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0], 5)
        self.assertEqual(store.check_login("alice", "matkhau123", now=self.now + 604), account_id)

    def test_unknown_username_is_also_locked(self):
        for offset in range(4):
            self.assertIsNone(self.store.check_login(" Missing ", "sai", now=self.now + offset))
        with self.assertRaises(LockedOut) as fifth:
            self.store.check_login("missing", "sai", now=self.now + 4)
        self.assertEqual(fifth.exception.until, self.now + 604)
        with self.assertRaises(LockedOut):
            self.store.check_login("MISSING", "anything", now=self.now + 603)

    def test_successful_login_resets_failures(self):
        account_id = self.account()
        for offset in range(4):
            self.assertIsNone(self.store.check_login("alice", "sai", now=self.now + offset))
        self.assertEqual(self.store.check_login("alice", "matkhau123", now=self.now + 4), account_id)
        for offset in range(5, 9):
            self.assertIsNone(self.store.check_login("alice", "sai", now=self.now + offset))

    def test_get_account_hides_hash(self):
        account_id = self.account()
        self.assertEqual(set(self.store.get_account(account_id)), {"id", "username", "display_name", "created_at",
                                                                 "session_version"})
        self.assertIsNone(self.store.get_account(99999))

    def test_cannot_read_other_account(self):
        owner, stranger = self.account(), self.account("bob")
        conversation_id = self.conversation(owner)
        self.assertIsNone(self.store.get_conversation(stranger, conversation_id))
        self.assertIsNone(self.store.get_conversation(stranger, 99999))
        self.assertEqual(self.store.list_conversations(stranger), [])
        self.assertEqual(self.store.get_conversation(owner, conversation_id)["id"], conversation_id)

    def test_conversation_shape_title_and_order(self):
        account_id = self.account()
        question = "Bảo hiểm " * 12
        conversation_id = self.store.new_conversation(account_id, "web", "Tạm", now=self.now)
        sources = [{"title": "Luật bảo hiểm", "url": "https://example.test/luat"}]
        first = self.store.add_message(conversation_id, question, "Đáp án", sources, now=self.now + 10)
        second = self.store.add_message(conversation_id, "Tiếp tục", "Nội dung", [], now=self.now + 20)
        result = self.store.get_conversation(account_id, conversation_id)
        self.assertEqual(set(result), {"id", "title", "source", "device_id", "created_at", "updated_at", "messages"})
        self.assertEqual(result["title"], question[:80])
        self.assertEqual(result["created_at"], self.now)
        self.assertEqual(result["updated_at"], self.now + 20)
        self.assertEqual(result["messages"], [
            {"id": first, "question": question, "answer": "Đáp án", "sources": sources, "created_at": self.now + 10},
            {"id": second, "question": "Tiếp tục", "answer": "Nội dung", "sources": [], "created_at": self.now + 20},
        ])
        older = self.conversation(account_id, now=self.now - 1)
        empty = self.store.new_conversation(account_id, "web", "Chưa hỏi", now=self.now - 2)
        listed = self.store.list_conversations(account_id)
        self.assertEqual([row["id"] for row in listed], [conversation_id, older, empty])
        self.assertEqual(listed[0], {"id": conversation_id, "title": question[:80], "source": "web", "device_id": None,
                                  "created_at": self.now, "updated_at": self.now + 20, "message_count": 2})
        self.assertEqual(listed[-1]["message_count"], 0)

    def test_search_and_filter(self):
        account_id = self.account()
        before = epoch("2026-11-25T16:59:59")  # 23:59:59 ngày 25 ở Việt Nam.
        start = epoch("2026-11-25T17:00:00")
        end = epoch("2026-11-26T16:59:59")
        after = epoch("2026-11-26T17:00:00")
        conversation_id = self.conversation(account_id, "Bảo hiểm", "DONG phí", before)
        self.store.add_message(conversation_id, "Giữa cuộc", "BẢO HIỂM trong đáp án", [], now=start)
        self.store.add_message(conversation_id, "Cuối ngày", "Hoàn thành", [], now=end)
        self.store.add_message(conversation_id, "Kết thúc", "Khác", [], now=after)
        other = self.conversation(account_id, "Trợ cấp", "Không liên quan", after)
        self.store.touch_device("robot-1", now=self.now)
        code = self.store.new_pair_code("robot-1", now=self.now)
        self.store.redeem_pair_code(account_id, code, now=self.now)
        robot = self.store.record_robot_turn("robot-1", None, "Nghỉ hưu", "Trợ cấp", [], now=start)
        for query in ("bao hiem", "BẢO HIỂM", "hiể", "bảo hiểm trong đáp án"):
            with self.subTest(query=query):
                self.assertEqual([row["id"] for row in self.store.list_conversations(account_id, query=query)], [conversation_id])
        self.assertEqual([row["id"] for row in self.store.list_conversations(account_id, query="đóng")], [conversation_id])
        self.assertEqual({r["id"] for r in self.store.list_conversations(account_id, query=" \t ")}, {conversation_id, other, robot})
        self.assertEqual([r["id"] for r in self.store.list_conversations(account_id, source="robot")], [robot])
        self.assertEqual({r["id"] for r in self.store.list_conversations(account_id, source="web")}, {conversation_id, other})
        day = date(2026, 11, 26)
        self.assertEqual({r["id"] for r in self.store.list_conversations(account_id, day_from=day, day_to=day)}, {conversation_id, robot})
        self.assertEqual([r["id"] for r in self.store.list_conversations(account_id, query="bao hiem", day_from=day, day_to=day)], [conversation_id])
        self.assertEqual(self.store.list_conversations(account_id, query="đóng", day_from=day, day_to=day), [])
        self.assertEqual({r["id"] for r in self.store.list_conversations(account_id, day_from=date(2026, 11, 27))}, {conversation_id, other})
        self.assertEqual([r["id"] for r in self.store.list_conversations(account_id, day_to=date(2026, 11, 25))], [conversation_id])
        self.assertEqual(self.store.list_conversations(account_id, query="%' OR 1=1 --"), [])

    def test_search_treats_sql_wildcards_literally(self):
        account_id = self.account()
        percent = self.conversation(account_id, "Tỷ lệ 5%", "Đúng")
        underscore = self.conversation(account_id, "Mã a_b", "Đúng")
        for query, expected in (("%", percent), ("_", underscore)):
            with self.subTest(query=query):
                self.assertEqual([r["id"] for r in self.store.list_conversations(account_id, query=query)], [expected])

    def test_pair_code_expiry_and_single_use(self):
        account_id = self.account()
        code = self.store.new_pair_code("robot-1", now=self.now)
        self.assertRegex(code, r"^[0-9]{6}$")
        with self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
            self.store.redeem_pair_code(account_id, code, now=self.now + 300)
        code = self.store.new_pair_code("robot-1", now=self.now + 301)
        self.assertEqual(self.store.redeem_pair_code(account_id, " " + code + " ", now=self.now + 600), "robot-1")
        with self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
            self.store.redeem_pair_code(account_id, code, now=self.now + 600)
        for invalid in ("", "12345", "1234567", "abcdef", "１２３４５６"):
            with self.subTest(code=invalid), self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
                self.store.redeem_pair_code(account_id, invalid, now=self.now)

    def test_new_pair_code_replaces_old_and_avoids_collision(self):
        account_id = self.account()
        with patch("emily_web.store.secrets.randbelow", side_effect=[7, 7, 8, 9]):
            old = self.store.new_pair_code("robot-1", now=self.now)
            other = self.store.new_pair_code("robot-2", now=self.now)
            fresh = self.store.new_pair_code("robot-1", now=self.now + 1)
        self.assertEqual((old, other, fresh), ("000007", "000008", "000009"))
        with self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
            self.store.redeem_pair_code(account_id, old, now=self.now + 2)
        self.assertEqual(self.store.redeem_pair_code(account_id, fresh, now=self.now + 2), "robot-1")
        self.assertEqual(self.store.redeem_pair_code(account_id, other, now=self.now + 2), "robot-2")

    def test_pair_attempts_limited(self):
        owner, other = self.account(), self.account("bob")
        with self.assertRaises(ValueError):
            self.store.redeem_pair_code(owner, "old", now=self.now - 601)
        for offset, invalid in enumerate(("", "12345", "abcdef", "１２３４５６", None)):
            with self.subTest(offset=offset), self.assertRaisesRegex(
                ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"
            ):
                self.store.redeem_pair_code(owner, invalid, now=self.now + offset)
        reopened = EmilyStore(str(self.path))
        code = reopened.new_pair_code("robot-1", now=self.now + 590)
        for offset, supplied in ((590, code), (599, "invalid")):
            with self.subTest(offset=offset), self.assertRaises(store_module.TooManyAttempts) as blocked:
                reopened.redeem_pair_code(owner, supplied, now=self.now + offset)
            self.assertEqual(blocked.exception.until, self.now + 600)
        other_code = reopened.new_pair_code("robot-2", now=self.now + 590)
        self.assertEqual(reopened.redeem_pair_code(other, other_code, now=self.now + 590), "robot-2")
        self.assertEqual(reopened.redeem_pair_code(owner, code, now=self.now + 600), "robot-1")
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM pair_failures WHERE account_id = ?", (owner,)).fetchone()[0], 0)
        for offset in range(5):
            with self.assertRaises(ValueError):
                reopened.redeem_pair_code(owner, "bad", now=self.now + 601 + offset)
        with self.assertRaises(store_module.TooManyAttempts):
            reopened.redeem_pair_code(owner, "bad", now=self.now + 606)

    def test_invalid_pair_codes_commit_failures(self):
        owner = self.account()
        used = self.store.new_pair_code("robot-1", now=self.now)
        self.store.redeem_pair_code(owner, used, now=self.now)
        expired = self.store.new_pair_code("robot-2", now=self.now)
        cases = ((used, self.now + 1), (expired, self.now + 300), ("12345", self.now + 301),
                 ("1234567", self.now + 302), ("000000", self.now + 303))
        for count, (code, at) in enumerate(cases, 1):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
                self.store.redeem_pair_code(owner, code, now=at)
            with sqlite3.connect(self.path) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM pair_failures WHERE account_id = ?", (owner,)).fetchone()[0], count)

    def test_pair_attempts_race(self):
        owner = self.account()
        barrier = threading.Barrier(8, timeout=10)

        def redeem():
            barrier.wait()
            try:
                self.store.redeem_pair_code(owner, "invalid", now=self.now)
            except Exception as exc:
                return type(exc)

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(lambda _: redeem(), range(8)))
        self.assertEqual(results.count(ValueError), 5)
        self.assertEqual(results.count(store_module.TooManyAttempts), 3)

    def test_code_single_use_race(self):
        accounts = [self.account(), self.account("bob")]
        code = self.store.new_pair_code("robot-1", now=self.now)
        barrier = threading.Barrier(2, timeout=10)

        def redeem(account_id):
            barrier.wait()
            try:
                return (account_id, self.store.redeem_pair_code(account_id, code, now=self.now + 1))
            except ValueError as exc:
                return (account_id, exc)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(redeem, account_id) for account_id in accounts]
            results = [future.result(timeout=15) for future in futures]
        successes = [(account_id, result) for account_id, result in results if result == "robot-1"]
        failures = [result for _, result in results if isinstance(result, ValueError)]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)
        self.assertEqual(str(failures[0]), "Mã không đúng hoặc đã hết hạn.")
        winner = successes[0][0]
        self.assertEqual(self.store.list_devices(winner)[0]["device_id"], "robot-1")
        loser = next(account_id for account_id in accounts if account_id != winner)
        self.assertEqual(self.store.list_devices(loser), [])

    def test_robot_history_stays_with_owner_of_the_time(self):
        first, second = self.account(), self.account("bob")
        # Lượt hỏi lúc robot chưa thuộc ai (dùng thử trước khi liên kết) về người liên kết kế tiếp.
        conversation_id = self.store.record_robot_turn("robot-1", None, "Câu đầu", "Đáp", [], now=self.now)
        self.assertEqual(self.store.list_conversations(first), [])
        code = self.store.new_pair_code("robot-1", now=self.now)
        self.store.redeem_pair_code(first, code, now=self.now)
        self.assertEqual(self.store.record_robot_turn("robot-1", conversation_id, "Câu sau", "Đáp", [], now=self.now + 2), conversation_id)
        self.assertEqual([r["id"] for r in self.store.list_conversations(first)], [conversation_id])
        # Chuyển robot bằng mã trên màn hình: lịch sử cũ ở lại tài khoản cũ.
        code = self.store.new_pair_code("robot-1", now=self.now + 3)
        self.assertEqual(self.store.redeem_pair_code(second, code, now=self.now + 3), "robot-1")
        self.assertEqual(len(self.store.get_conversation(first, conversation_id)["messages"]), 2)
        self.assertEqual(self.store.list_conversations(second), [])
        self.assertIsNone(self.store.get_conversation(second, conversation_id))
        # Phiên đang mở của chủ cũ không được nối tiếp sang chủ mới.
        with self.assertRaises(ValueError):
            self.store.record_robot_turn("robot-1", conversation_id, "Câu của chủ mới", "Đáp", [], now=self.now + 4)
        fresh = self.store.record_robot_turn("robot-1", None, "Câu của chủ mới", "Đáp", [], now=self.now + 4)
        self.assertEqual([r["id"] for r in self.store.list_conversations(second)], [fresh])
        self.assertEqual([r["id"] for r in self.store.list_conversations(first)], [conversation_id])
        # Gỡ robot không xoá lịch sử của mình.
        self.assertTrue(self.store.unlink_device(second, "robot-1", now=self.now + 5))
        self.assertEqual([r["id"] for r in self.store.list_conversations(second)], [fresh])
        with sqlite3.connect(self.path) as conn:
            self.assertIsNone(conn.execute("SELECT account_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0])

    def test_old_database_keeps_robot_history_for_current_owner(self):
        old = Path(self.directory.name) / "old.db"
        with sqlite3.connect(old) as conn:
            conn.executescript("""
                CREATE TABLE accounts (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL, password_hash TEXT NOT NULL, created_at REAL NOT NULL);
                CREATE TABLE devices (device_id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT 'Emily',
                    account_id INTEGER REFERENCES accounts(id), linked_at REAL, last_seen REAL);
                CREATE TABLE conversations (id INTEGER PRIMARY KEY, device_id TEXT REFERENCES devices(device_id),
                    account_id INTEGER REFERENCES accounts(id),
                    source TEXT NOT NULL CHECK (source IN ('web', 'robot')), title TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL,
                    CHECK ((source = 'web' AND account_id IS NOT NULL)
                        OR (source = 'robot' AND account_id IS NULL AND device_id IS NOT NULL)));
                INSERT INTO accounts VALUES (1, 'huy', 'Huy', 'x', 0);
                INSERT INTO devices VALUES ('emily-01', 'Emily', 1, 0, 0);
                INSERT INTO conversations VALUES (7, 'emily-01', NULL, 'robot', 'Cũ', 0, 0);
            """)
        reopened = EmilyStore(str(old))
        self.assertEqual([r["id"] for r in reopened.list_conversations(1)], [7])
        EmilyStore(str(old))  # mở lại lần nữa không nâng cấp lặp
        self.assertEqual([r["id"] for r in reopened.list_conversations(1)], [7])

    def test_robot_turn_rejects_foreign_conversation(self):
        owner = self.account()
        web = self.conversation(owner)
        robot = self.store.record_robot_turn("robot-1", None, "Robot", "Đáp", [], now=self.now)
        for conversation_id in (web, robot, 99999):
            with self.subTest(conversation_id=conversation_id), self.assertRaises(ValueError):
                self.store.record_robot_turn("robot-2", conversation_id, "Sai robot", "Đáp", [], now=self.now)
        with self.assertRaises(ValueError):
            self.store.add_message(robot, "Web", "Đáp", [], now=self.now)
        self.assertEqual(len(self.store.get_conversation(owner, web)["messages"]), 1)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 2)

    def test_code_on_robot_moves_it_to_new_account(self):
        # Mã chỉ hiện trên màn hình robot: nhập đúng là đang cầm robot, nên được chuyển robot.
        owner, other = self.account(), self.account("bob")
        code = self.store.new_pair_code("robot-1", now=self.now)
        self.store.redeem_pair_code(owner, code, now=self.now)
        fresh = self.store.new_pair_code("robot-1", now=self.now + 1)
        self.assertEqual(self.store.redeem_pair_code(other, fresh, now=self.now + 2), "robot-1")
        self.assertEqual(self.store.list_devices(owner), [])
        self.assertEqual(self.store.list_devices(other)[0]["device_id"], "robot-1")
        with self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
            self.store.redeem_pair_code(owner, fresh, now=self.now + 3)

    def test_device_touch_and_unlink(self):
        owner, other = self.account(), self.account("bob")
        self.store.touch_device("robot-1", now=self.now)
        self.store.touch_device("robot-1", now=self.now + 1)
        code = self.store.new_pair_code("robot-1", now=self.now + 2)
        self.store.redeem_pair_code(owner, code, now=self.now + 3)
        self.assertEqual(self.store.list_devices(owner), [{"device_id": "robot-1", "name": "Emily",
                                                         "linked_at": self.now + 3, "last_seen": self.now + 1}])
        self.assertFalse(self.store.unlink_device(other, "robot-1", now=self.now + 4))
        self.assertTrue(self.store.unlink_device(owner, "robot-1", now=self.now + 5))
        self.assertFalse(self.store.unlink_device(owner, "robot-1", now=self.now + 6))
        self.assertEqual(self.store.list_devices(owner), [])
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT account_id, linked_at, last_seen FROM devices").fetchone(),
                             (None, None, self.now + 1))

    def test_questions_today_vn_timezone(self):
        owner, other = self.account(), self.account("bob")
        now = epoch("2026-11-26T00:00:00")
        conversation_id = self.conversation(owner, now=epoch("2026-11-25T16:30:00"))
        self.store.add_message(conversation_id, "Đầu ngày", "Đáp", [], now=epoch("2026-11-25T17:00:00"))
        self.store.add_message(conversation_id, "Cuối ngày", "Đáp", [], now=epoch("2026-11-26T16:59:59"))
        self.store.add_message(conversation_id, "Ngày mai", "Đáp", [], now=epoch("2026-11-26T17:00:00"))
        self.conversation(other, now=now)
        robot = self.store.record_robot_turn("robot-1", None, "Robot", "Đáp", [], now=now)
        code = self.store.new_pair_code("robot-1", now=now)
        self.store.redeem_pair_code(owner, code, now=now)
        self.assertIsNotNone(self.store.get_conversation(owner, robot))
        self.assertEqual(self.store.questions_today(owner, now), 2)

    def test_db_file_0600(self):
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        os.chmod(self.path, 0o640)
        reopened = EmilyStore(str(self.path))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        account_id = reopened.create_account("alice", "Tên", "matkhau123")
        self.assertEqual(self.store.get_account(account_id)["username"], "alice")

    def test_default_times_are_epoch_seconds(self):
        with patch("emily_web.store.time.time", return_value=self.now):
            account_id = self.store.create_account("alice", "Tên", "matkhau123")
            conversation_id = self.store.new_conversation(account_id, "web", "")
            self.store.add_message(conversation_id, "Hỏi", "Đáp", [])
            robot = self.store.record_robot_turn("robot-1", None, "Robot", "Đáp", [])
            self.store.touch_device("robot-1")
            code = self.store.new_pair_code("robot-1")
            self.store.redeem_pair_code(account_id, code)
            self.assertEqual(self.store.check_login("alice", "matkhau123"), account_id)
            self.assertEqual(self.store.questions_today(account_id, self.now), 1)
            self.assertEqual(self.store.get_account(account_id)["created_at"], self.now)
            self.assertEqual(self.store.get_conversation(account_id, conversation_id)["messages"][0]["created_at"], self.now)
            self.assertEqual(self.store.get_conversation(account_id, robot)["created_at"], self.now)
            self.assertEqual(self.store.list_devices(account_id)[0]["linked_at"], self.now)
            self.assertTrue(self.store.unlink_device(account_id, "robot-1"))


if __name__ == "__main__":
    unittest.main()


class HardeningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "emily.db"
        self.store = EmilyStore(self.path)
        self.account_id = self.store.create_account("alice", "Alice", "mat-khau-dung")

    def fill(self, count, now):
        cid = self.store.new_conversation(self.account_id, "web", "Câu 1", now=now)
        for index in range(count):
            self.store.add_message(cid, f"Câu {index}", "Trả lời", [], now=now)
        return cid

    def test_reservation_counts_toward_daily_limit(self):
        now = epoch("2026-12-10T10:00:00")
        self.fill(49, now)
        first = self.store.reserve_question(self.account_id, now)
        self.assertIsNotNone(first)
        self.assertIsNone(self.store.reserve_question(self.account_id, now))
        self.store.release_question(first)
        self.assertIsNotNone(self.store.reserve_question(self.account_id, now))

    def test_concurrent_reservations_never_exceed_limit(self):
        now = epoch("2026-12-10T10:00:00")
        self.fill(45, now)
        with ThreadPoolExecutor(max_workers=10) as pool:
            got = list(pool.map(lambda _: self.store.reserve_question(self.account_id, now), range(10)))
        self.assertEqual(sum(item is not None for item in got), 5)

    def test_message_consumes_its_reservation(self):
        now = epoch("2026-12-10T10:00:00")
        cid = self.fill(48, now)
        reservation = self.store.reserve_question(self.account_id, now)
        self.store.add_message(cid, "Câu 49", "Trả lời", [], now=now, reservation=reservation)
        self.assertEqual(self.store.questions_today(self.account_id, now), 49)
        self.assertIsNotNone(self.store.reserve_question(self.account_id, now))
        self.assertIsNone(self.store.reserve_question(self.account_id, now))

    def test_stale_reservation_expires(self):
        now = epoch("2026-12-10T10:00:00")
        self.fill(49, now)
        self.assertIsNotNone(self.store.reserve_question(self.account_id, now))
        self.assertIsNotNone(self.store.reserve_question(self.account_id, now + 600))

    def test_registrations_limited_per_client(self):
        from emily_web.store import TooManyRegistrations
        for index in range(5):
            self.store.create_account(f"user{index}", "Người dùng", "mat-khau-dung", client="1.2.3.4", now=100.0)
        with self.assertRaises(TooManyRegistrations):
            self.store.create_account("user9", "Người dùng", "mat-khau-dung", client="1.2.3.4", now=200.0)
        self.store.create_account("user8", "Người dùng", "mat-khau-dung", client="5.6.7.8", now=200.0)
        self.store.create_account("user7", "Người dùng", "mat-khau-dung", client="1.2.3.4", now=100.0 + 3601)

    def test_password_check_does_not_hold_the_write_lock(self):
        # scrypt tốn ~50-100 ms; giữ BEGIN IMMEDIATE suốt lúc đó làm mọi thao tác ghi khác phải chờ.
        free = []
        real = check_password_hash

        def probe(hashed, password):
            conn = sqlite3.connect(self.path, timeout=0)
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.rollback()
                free.append(True)
            except sqlite3.OperationalError:
                free.append(False)
            finally:
                conn.close()
            return real(hashed, password)

        with patch("werkzeug.security.check_password_hash", probe):
            self.assertEqual(self.store.check_login("alice", "mat-khau-dung"), self.account_id)
            self.assertIsNone(self.store.check_login("alice", "sai-mat-khau"))
            self.assertTrue(self.store.change_password(self.account_id, "mat-khau-dung", "mat-khau-moi"))
        self.assertEqual(free, [True, True, True])

    def test_password_change_bumps_session_version(self):
        before = self.store.get_account(self.account_id)["session_version"]
        self.assertTrue(self.store.change_password(self.account_id, "mat-khau-dung", "mat-khau-moi"))
        self.assertEqual(self.store.get_account(self.account_id)["session_version"], before + 1)
