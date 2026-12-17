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
        return self.store.create_admin(username, "Người dùng", "matkhau123", now=self.now)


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
        account_id = self.store.create_admin("  Alice_01  ", "  Ánh  ", "matkhau123", now=self.now)
        self.assertIsInstance(account_id, int)
        self.assertEqual(self.store.get_account(account_id), {
            "id": account_id, "username": "alice_01", "display_name": "Ánh",
            "created_at": self.now, "session_version": 0, "is_admin": 1,
        })
        self.assertIsNone(self.store.check_login("ALICE_01", "khongdung", now=self.now))
        self.assertEqual(self.store.check_login(" Alice_01 ", "matkhau123", now=self.now + 1), account_id)
        with self.assertRaisesRegex(ValueError, "Tên đăng nhập đã tồn tại\\."):
            self.store.create_admin("ALICE_01", "Tên", "matkhau123")
        with sqlite3.connect(self.path) as conn:
            password_hash = conn.execute("SELECT password_hash FROM accounts").fetchone()[0]
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0], 0)
        self.assertTrue(password_hash.startswith("scrypt:"))
        self.assertTrue(check_password_hash(password_hash, "matkhau123"))

    def test_account_validation(self):
        for username in ("ab", "x" * 33, "tên", "a b", "a'b", ""):
            with self.subTest(username=username), self.assertRaises(ValueError):
                self.store.create_admin(username, "Tên", "matkhau123")
        for name in ("   ", "a" * 51):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.store.create_admin("valid", name, "matkhau123")
        for password in ("a" * 7, "a" * 129):
            with self.subTest(length=len(password)), self.assertRaises(ValueError):
                self.store.create_admin("valid", "Tên", password)
        for username, name, password in (("abc", "A", "a" * 8), ("x" * 32, "A" * 50, "a" * 128)):
            account_id = self.store.create_admin(username, name, password)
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
                                                                 "session_version", "is_admin"})
        self.assertIsNone(self.store.get_account(99999))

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
        self.assertEqual(self.store.list_robots()[0]["account_id"], winner)

    def test_code_on_robot_moves_it_to_new_account(self):
        # Mã chỉ hiện trên màn hình robot: nhập đúng là đang cầm robot, nên được chuyển robot.
        owner, other = self.account(), self.account("bob")
        code = self.store.new_pair_code("robot-1", now=self.now)
        self.store.redeem_pair_code(owner, code, now=self.now)
        fresh = self.store.new_pair_code("robot-1", now=self.now + 1)
        self.assertEqual(self.store.redeem_pair_code(other, fresh, now=self.now + 2), "robot-1")
        self.assertEqual([r["account_id"] for r in self.store.list_robots()], [other])
        with self.assertRaisesRegex(ValueError, "^Mã không đúng hoặc đã hết hạn\\.$"):
            self.store.redeem_pair_code(owner, fresh, now=self.now + 3)

    def test_db_file_0600(self):
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        os.chmod(self.path, 0o640)
        reopened = EmilyStore(str(self.path))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        account_id = reopened.create_admin("alice", "Tên", "matkhau123")
        self.assertEqual(self.store.get_account(account_id)["username"], "alice")


class HardeningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "emily.db"
        self.store = EmilyStore(self.path)
        self.account_id = self.store.create_admin("alice", "Alice", "mat-khau-dung")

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
