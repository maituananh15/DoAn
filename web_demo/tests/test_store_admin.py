"""Kiểm thử phần lưu trữ dành cho trang quản trị: quyền, lượt hỏi của robot, lỗi và số liệu tổng quan."""

import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from emily_web.store import EmilyStore


VN = timezone(timedelta(hours=7))


def gio(text):
    return datetime.fromisoformat(text).replace(tzinfo=VN).timestamp()


class AdminStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "emily.db"
        self.store = EmilyStore(self.path)
        self.now = gio("2026-12-18T10:00:00")

    def insert_old_account(self, username="nguoidung"):
        from werkzeug.security import generate_password_hash
        with sqlite3.connect(self.path) as conn:
            return conn.execute(
                "INSERT INTO accounts(username, display_name, password_hash, created_at) VALUES (?, ?, ?, 0)",
                (username, "Người dùng cũ", generate_password_hash("matkhau123", method="scrypt"))).lastrowid

    def turn(self, question, *, robot="emily-01", conversation=None, now=None, **fields):
        return self.store.record_robot_turn(robot, conversation, question, fields.pop("answer", "Trả lời"),
                                            fields.pop("sources", []), now=self.now if now is None else now, **fields)

    def test_old_user_account_cannot_login(self):
        self.insert_old_account()
        self.assertIsNone(self.store.check_login("nguoidung", "matkhau123", now=self.now))

    def test_grant_admin_to_existing_account(self):
        account_id = self.insert_old_account()
        self.assertTrue(self.store.grant_admin(" NguoiDung "))
        self.assertEqual(self.store.check_login("nguoidung", "matkhau123", now=self.now), account_id)
        self.assertFalse(self.store.grant_admin("khong-co"))

    def test_old_database_gains_admin_columns(self):
        old = self.path.with_name("cu.db")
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
                CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
                    question TEXT NOT NULL, answer TEXT NOT NULL, sources_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL);
                INSERT INTO accounts VALUES (1, 'huy', 'Huy', 'x', 0);
                INSERT INTO devices VALUES ('emily-01', 'Emily', 1, 0, 0);
                INSERT INTO conversations VALUES (7, 'emily-01', NULL, 'robot', 'Cũ', 0, 0);
                INSERT INTO conversations VALUES (8, NULL, 1, 'web', 'Riêng tư', 0, 0);
                INSERT INTO messages VALUES (1, 7, 'Câu cũ', 'Đáp cũ', '[]', 0);
                INSERT INTO messages VALUES (2, 8, 'Câu riêng trên web', 'Đáp', '[]', 0);
            """)
        for _ in range(2):  # mở lại lần nữa không nâng cấp lặp
            store = EmilyStore(old)
            self.assertEqual(store.get_account(1)["is_admin"], 0)
            rows, total = store.list_turns()
            self.assertEqual((total, rows[0]["question"], rows[0]["duration_ms"], rows[0]["status"]),
                             (1, "Câu cũ", None, None))

    def test_list_turns_newest_first_with_details(self):
        first = self.turn("Câu một", now=self.now, sources=[{"van_ban": "Luật"}], duration_ms=14200)
        self.turn("Câu hai", conversation=first, now=self.now + 5, status="tu_choi")
        rows, total = self.store.list_turns()
        self.assertEqual(total, 2)
        self.assertEqual([r["question"] for r in rows], ["Câu hai", "Câu một"])
        self.assertEqual([r["status"] for r in rows], ["tu_choi", "tra_loi"])
        self.assertEqual(rows[1]["duration_ms"], 14200)
        self.assertEqual(rows[1]["conversation_id"], first)
        self.assertEqual(rows[1]["device_id"], "emily-01")

    def test_web_conversations_of_old_users_stay_private(self):
        account_id = self.insert_old_account()
        with sqlite3.connect(self.path) as conn:
            web = conn.execute("INSERT INTO conversations(account_id, source, title, created_at, updated_at) "
                               "VALUES (?, 'web', 'Riêng', 0, 0)", (account_id,)).lastrowid
            conn.execute("INSERT INTO messages(conversation_id, question, answer, created_at) "
                         "VALUES (?, 'Riêng', 'Riêng', 0)", (web,))
        self.assertEqual(self.store.list_turns(), ([], 0))
        self.assertIsNone(self.store.get_conversation(web))

    def test_robot_error_is_listed_as_failed_turn(self):
        self.store.record_robot_error("emily-01", "Câu bị lỗi", "Quá hạn 40 giây", now=self.now)
        rows, total = self.store.list_turns()
        self.assertEqual(total, 1)
        self.assertEqual((rows[0]["status"], rows[0]["question"], rows[0]["answer"], rows[0]["conversation_id"]),
                         ("loi", "Câu bị lỗi", "Quá hạn 40 giây", None))
        self.assertEqual(self.store.list_robots()[0]["device_id"], "emily-01")

    def test_filter_turns(self):
        self.turn("Lương hưu tính thế nào", now=gio("2026-12-17T23:59:00"))
        self.turn("Thai sản nghỉ mấy tháng", robot="emily-02", now=gio("2026-12-18T00:00:00"), status="tu_choi")
        self.store.record_robot_error("emily-01", "Lương tối thiểu", "Lỗi", now=gio("2026-12-18T09:00:00"))

        def questions(**filters):
            rows, total = self.store.list_turns(**filters)
            self.assertEqual(len(rows), total)
            return {r["question"] for r in rows}

        self.assertEqual(questions(query="LUONG"), {"Lương hưu tính thế nào", "Lương tối thiểu"})
        self.assertEqual(questions(query="%"), set())
        self.assertEqual(questions(device_id="emily-02"), {"Thai sản nghỉ mấy tháng"})
        self.assertEqual(questions(status="loi"), {"Lương tối thiểu"})
        self.assertEqual(questions(status="tu_choi"), {"Thai sản nghỉ mấy tháng"})
        self.assertEqual(questions(day_from=date(2026, 12, 18)), {"Thai sản nghỉ mấy tháng", "Lương tối thiểu"})
        self.assertEqual(questions(day_to=date(2026, 12, 17)), {"Lương hưu tính thế nào"})

    def test_turns_are_paged(self):
        conversation = self.turn("Câu 0")
        for index in range(1, 7):
            self.turn(f"Câu {index}", conversation=conversation, now=self.now + index)
        rows, total = self.store.list_turns(limit=3, offset=3)
        self.assertEqual(total, 7)
        self.assertEqual([r["question"] for r in rows], ["Câu 3", "Câu 2", "Câu 1"])

    def test_get_conversation(self):
        conversation = self.turn("Câu một", sources=[{"title": "Luật"}], duration_ms=900)
        self.turn("Câu hai", conversation=conversation, now=self.now + 1)
        found = self.store.get_conversation(conversation)
        self.assertEqual((found["title"], found["device_id"]), ("Câu một", "emily-01"))
        self.assertEqual([m["question"] for m in found["messages"]], ["Câu một", "Câu hai"])
        self.assertEqual(found["messages"][0]["sources"], [{"title": "Luật"}])
        self.assertEqual(found["messages"][0]["duration_ms"], 900)
        self.assertIsNone(self.store.get_conversation(99999))

    def test_fill_missing_status_keeps_recorded_ones(self):
        conversation = self.turn("Một", answer="Tôi chưa tìm thấy đủ thông tin")
        self.turn("Hai", conversation=conversation, answer="Đáp", now=self.now + 1)
        self.turn("Ba", conversation=conversation, answer="Đáp", now=self.now + 2, status="tu_choi")
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE messages SET status = NULL WHERE question IN ('Một', 'Hai')")
        self.store.fill_missing_status(lambda answer: "tu_choi" if "chưa tìm thấy" in answer else "tra_loi")
        rows, _ = self.store.list_turns()
        self.assertEqual({r["question"]: r["status"] for r in rows},
                         {"Một": "tu_choi", "Hai": "tra_loi", "Ba": "tu_choi"})

    def test_list_robots(self):
        admin = self.store.create_admin("quantri", "Quản trị", "matkhau123")
        self.store.touch_device("emily-01", now=self.now)
        self.turn("Câu một", now=self.now - 60)
        self.store.record_robot_error("emily-01", "Câu hai", "Lỗi", now=self.now - 30)
        self.store.touch_device("emily-02", now=self.now - 900)
        self.store.redeem_pair_code(admin, self.store.new_pair_code("emily-01", now=self.now), now=self.now)
        robots = self.store.list_robots()
        self.assertEqual([r["device_id"] for r in robots], ["emily-01", "emily-02"])
        first, second = robots
        self.assertEqual((first["turns"], first["errors"], first["last_seen"]), (2, 1, self.now))
        self.assertEqual((first["account_id"], first["owner_name"], first["linked_at"]),
                         (admin, "Quản trị", self.now))
        self.assertEqual((second["turns"], second["errors"], second["owner_name"]), (0, 0, None))

    def test_unlink_robot_of_any_account(self):
        owner = self.insert_old_account()
        self.store.redeem_pair_code(owner, self.store.new_pair_code("emily-01", now=self.now), now=self.now)
        self.assertTrue(self.store.unlink_device("emily-01"))
        self.assertFalse(self.store.unlink_device("emily-01"))
        self.assertIsNone(self.store.list_robots()[0]["account_id"])

    def test_robot_turn_rejects_foreign_conversation(self):
        robot = self.turn("Robot", robot="robot-1")
        for conversation_id in (robot, 99999):
            with self.subTest(conversation_id=conversation_id), self.assertRaises(ValueError):
                self.turn("Sai robot", robot="robot-2", conversation=conversation_id)
        self.assertEqual(self.store.list_turns()[1], 1)

    def test_robot_changing_owner_starts_new_conversation(self):
        owner = self.store.create_admin("quantri", "Quản trị", "matkhau123")
        conversation = self.turn("Trước khi liên kết")
        self.store.redeem_pair_code(owner, self.store.new_pair_code("emily-01", now=self.now), now=self.now)
        self.assertEqual(self.turn("Sau khi liên kết", conversation=conversation), conversation)
        self.store.unlink_device("emily-01")
        with self.assertRaises(ValueError):
            self.turn("Sau khi gỡ", conversation=conversation)

    def test_overview_counts_last_seven_vietnam_days(self):
        self.turn("Ngoài 7 ngày", now=gio("2026-12-11T23:59:59"), duration_ms=99000)
        self.turn("Đầu kỳ", now=gio("2026-12-12T00:00:00"), duration_ms=10000)
        self.turn("Hôm qua", now=gio("2026-12-17T23:59:59"), duration_ms=20000, status="tu_choi")
        self.turn("Hôm nay, chưa đo", now=gio("2026-12-18T00:00:00"))
        self.store.record_robot_error("emily-01", "Hỏng", "Lỗi", now=gio("2026-12-18T08:00:00"))
        overview = self.store.overview(now=self.now)
        self.assertEqual({k: overview[k] for k in ("today", "week", "refused", "errors", "avg_ms")},
                         {"today": 2, "week": 4, "refused": 1, "errors": 1, "avg_ms": 15000})
        self.assertEqual([r["question"] for r in overview["problems"]], ["Hỏng", "Hôm qua"])

    def test_overview_without_turns(self):
        overview = self.store.overview(now=self.now)
        self.assertEqual((overview["today"], overview["week"], overview["avg_ms"], overview["problems"]),
                         (0, 0, None, []))


if __name__ == "__main__":
    unittest.main()
