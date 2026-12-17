"""Kiểm thử các trang quản trị: tổng quan, robot, văn bản, lịch sử tư vấn, mật khẩu."""

import json
import re
import sqlite3
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from emily_web.app import create_app


KHO = {
    "success": True, "total_chunks": 8988,
    "documents": [
        {"file": "Luật-41-2024-QH15.docx", "name": "Luật Bảo hiểm xã hội số 41/2024/QH15", "chunks": 700,
         "start": 20250701, "end": 99991231, "draft": False},
        {"file": "cu.docx", "name": "Nghị định cũ", "chunks": 12, "start": 20160101, "end": 20250630, "draft": False},
        {"file": "moi.docx", "name": "Nghị định tương lai", "chunks": 5, "start": 20990101, "end": 99991231, "draft": False},
        {"file": "cv.docx", "name": "Công văn số 890/BHXH-QLT", "chunks": 3, "start": 0, "end": 99991231, "draft": False},
    ],
}


class FakeBackend:
    """Máy chủ HTTP thật trên cổng tạm, thay cho RAG và các dịch vụ giọng nói."""

    def __init__(self, test):
        self.replies = {"/api/kho": (200, KHO), "/health": (200, {}), "/loi": (500, {}), "/tu-choi": (404, {})}
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = backend.replies.get(self.path, (404, {}))
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)


class AdminPageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.backend = FakeBackend(self)
        self.db = root / "emily.db"
        self.app = create_app({
            "TESTING": True, "EMILY_DB": self.db, "EMILY_RUNTIME": root / "runtime",
            "EMILY_RAG_URL": self.backend.url,
            "EMILY_SERVICES": (("Đọc tiếng nói", self.backend.url + "/health", 200),
                               ("Cổng robot", self.backend.url + "/tu-choi", 499)),
        })
        self.store = self.app.extensions["emily_store"]
        self.admin = self.store.create_admin("quantri", "Quản trị", "mat-khau-dung")
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session.update(account_id=self.admin, session_version=0, csrf_token="ma-csrf")
        self.now = time.time()

    def page(self, path, status=200):
        response = self.client.get(path)
        self.assertEqual(response.status_code, status)
        html = response.get_data(as_text=True)
        return re.sub(r"\s+", " ", html)

    def post(self, path, **data):
        return self.client.post(path, data={"csrf_token": "ma-csrf", **data}, follow_redirects=True)

    def service(self, html, name):
        row = re.search(r"<tr[^>]*>(?:(?!</tr>).)*%s.*?</tr>" % re.escape(name), html)
        self.assertIsNotNone(row, name)
        return row.group(0)

    def test_overview_shows_services_robot_and_numbers(self):
        self.store.touch_device("emily-01", now=self.now)
        self.store.record_robot_turn("emily-01", None, "Câu A", "Đáp", [], now=self.now, duration_ms=14200)
        self.store.record_robot_error("emily-01", "Câu bị hỏng", "Quá hạn", now=self.now)
        html = self.page("/")
        self.assertIn("emily-01", html)
        self.assertIn("Đang kết nối", html)
        self.assertIn("14,2 giây", html)
        self.assertIn("Câu bị hỏng", html)
        self.assertIn("8.988 đoạn", html)
        self.assertIn("4 văn bản", html)
        for name in ("Tra cứu và trả lời", "Kho văn bản", "Đọc tiếng nói", "Cổng robot"):
            self.assertIn("Đang chạy", self.service(html, name))

    def test_overview_when_backends_are_down(self):
        self.backend.replies["/health"] = (500, {})
        self.backend.replies["/api/kho"] = (503, {"success": False, "error": "Không kết nối được Qdrant"})
        html = self.page("/")
        self.assertIn("Không chạy", self.service(html, "Đọc tiếng nói"))
        self.assertIn("Đang chạy", self.service(html, "Tra cứu và trả lời"))
        self.assertIn("Không chạy", self.service(html, "Kho văn bản"))
        self.app.config["EMILY_RAG_URL"] = "http://127.0.0.1:9"
        html = self.page("/")
        self.assertIn("Không chạy", self.service(html, "Tra cứu và trả lời"))
        self.assertIn("Chưa rõ", self.service(html, "Kho văn bản"))

    def test_overview_before_any_robot_connects(self):
        html = self.page("/")
        self.assertIn("Chưa có robot nào kết nối", html)
        self.assertIn("Chưa có số đo", html)

    def test_robot_page(self):
        self.store.touch_device("emily-01", now=self.now)
        self.store.touch_device("emily-02", now=self.now - 3600)
        self.store.record_robot_turn("emily-01", None, "Câu A", "Đáp", [], now=self.now)
        html = self.page("/robot")
        self.assertIn("Đang kết nối", self.service(html, "emily-01"))
        self.assertIn("Mất kết nối", self.service(html, "emily-02"))
        self.assertIn('href="/lich-su?robot=emily-01"', html)

    def test_link_and_unlink_robot(self):
        code = self.store.new_pair_code("emily-01")
        html = self.post("/robot/lien-ket", code=code).get_data(as_text=True)
        self.assertIn("Đã liên kết robot emily-01.", html)
        self.assertEqual(self.store.list_robots()[0]["account_id"], self.admin)
        html = self.post("/robot/lien-ket", code="000000").get_data(as_text=True)
        self.assertIn("Mã không đúng hoặc đã hết hạn.", html)
        html = self.post("/robot/emily-01/go").get_data(as_text=True)
        self.assertIn("Đã gỡ liên kết robot emily-01.", html)
        self.assertIsNone(self.store.list_robots()[0]["account_id"])
        self.assertEqual(self.post("/robot/emily-01/go").status_code, 404)

    def test_link_attempts_are_limited(self):
        for _ in range(5):
            self.post("/robot/lien-ket", code="000000")
        html = self.post("/robot/lien-ket", code="000000").get_data(as_text=True)
        self.assertIn("Bạn nhập sai mã quá nhiều lần. Hãy thử lại sau 10 phút.", html)

    def test_documents_page(self):
        html = self.page("/van-ban")
        self.assertIn("4 văn bản, 8.988 đoạn", html)
        row = self.service(html, "Luật Bảo hiểm xã hội số 41/2024/QH15")
        for text in ("700", "01/07/2025", "Đang áp dụng"):
            self.assertIn(text, row)
        self.assertIn("Hết hiệu lực", self.service(html, "Nghị định cũ"))
        self.assertIn("Chưa có hiệu lực", self.service(html, "Nghị định tương lai"))
        self.assertIn("Chưa rõ ngày", self.service(html, "Công văn số 890/BHXH-QLT"))

    def test_documents_search_ignores_accents(self):
        html = self.page("/van-ban?q=cong van")
        self.assertIn("Công văn số 890/BHXH-QLT", html)
        self.assertNotIn("Nghị định cũ", html)

    def test_documents_page_when_rag_is_down(self):
        self.app.config["EMILY_RAG_URL"] = "http://127.0.0.1:9"
        html = self.page("/van-ban")
        self.assertIn("Chưa đọc được kho văn bản", html)
        self.assertNotIn("Traceback", html)

    def test_history_lists_and_filters_turns(self):
        self.store.record_robot_turn("emily-01", None, "Lương hưu", "Đáp", [], now=self.now, duration_ms=3400)
        self.store.record_robot_turn("emily-02", None, "Thai sản", "Đáp", [], now=self.now, status="tu_choi")
        self.store.record_robot_error("emily-01", "Câu hỏng", "Quá hạn", now=self.now)
        html = self.page("/lich-su")
        self.assertIn("3 lượt", html)
        self.assertIn("3,4 giây", self.service(html, "Lương hưu"))
        self.assertIn("Đã trả lời", self.service(html, "Lương hưu"))
        self.assertIn("Chưa trả lời được", self.service(html, "Thai sản"))
        self.assertIn("Lỗi", self.service(html, "Câu hỏng"))
        for query, shown, hidden in (("q=luong", "Lương hưu", "Thai sản"), ("robot=emily-02", "Thai sản", "Lương hưu"),
                                     ("trang_thai=loi", "Câu hỏng", "Lương hưu")):
            with self.subTest(query=query):
                html = self.page("/lich-su?" + query)
                self.assertIn(shown, html)
                self.assertNotIn(hidden, html)

    def test_history_ignores_bad_filters(self):
        self.store.record_robot_turn("emily-01", None, "Lương hưu", "Đáp", [], now=self.now)
        for query in ("tu=2026-13-40", "den=9999-12-31", "trang_thai=xyz", "trang=0", "trang=abc", "trang=99999999999999999999"):
            with self.subTest(query=query):
                self.page("/lich-su?" + query)
        self.assertIn("Ngày không hợp lệ, đã bỏ qua.", self.page("/lich-su?tu=2026-13-40"))

    def test_history_pages_keep_filters(self):
        conversation = None
        for index in range(60):
            conversation = self.store.record_robot_turn("emily-01", conversation, f"Lương {index:02d}", "Đáp", [],
                                                        now=self.now + index)
        html = self.page("/lich-su?q=luong")
        self.assertIn("Lương 59", html)
        self.assertNotIn("Lương 09", html)
        self.assertIn('href="/lich-su?q=luong&amp;trang=2"', html)
        html = self.page("/lich-su?q=luong&trang=2")
        self.assertIn("Lương 09", html)
        self.assertNotIn("Lương 59", html)

    def test_conversation_page_shows_answer_and_sources(self):
        conversation = self.store.record_robot_turn(
            "emily-01", None, "Thai sản <script>", "Dòng một <b>",
            [{"van_ban": "Luật Bảo hiểm xã hội", "dieu": "Điều 53. Thời gian nghỉ", "khoan": "khoản 1"}, "Nguồn cũ", 5],
            now=self.now, duration_ms=2000)
        html = self.page(f"/lich-su/{conversation}")
        self.assertIn("Thai sản &lt;script&gt;", html)
        self.assertIn("Dòng một &lt;b&gt;", html)
        self.assertIn("Luật Bảo hiểm xã hội, Điều 53. Thời gian nghỉ, khoản 1", html)
        self.assertIn("Nguồn cũ", html)
        self.assertIn("2,0 giây", html)
        self.page("/lich-su/99999", status=404)
        self.page("/lich-su/99999999999999999999", status=404)

    def test_change_password(self):
        wrong = self.post("/mat-khau", old_password="sai", new_password="mat-khau-moi", new_password_confirm="mat-khau-moi")
        self.assertIn("Mật khẩu hiện tại không đúng.", wrong.get_data(as_text=True))
        mismatch = self.post("/mat-khau", old_password="mat-khau-dung", new_password="mat-khau-moi", new_password_confirm="khac")
        self.assertIn("Hai mật khẩu mới không khớp.", mismatch.get_data(as_text=True))
        short = self.post("/mat-khau", old_password="mat-khau-dung", new_password="ngan", new_password_confirm="ngan")
        self.assertIn("Mật khẩu phải có từ 8 đến 128 ký tự.", short.get_data(as_text=True))
        other = self.app.test_client()
        with other.session_transaction() as session:
            session.update(account_id=self.admin, session_version=0)
        done = self.post("/mat-khau", old_password="mat-khau-dung", new_password="mat-khau-moi", new_password_confirm="mat-khau-moi")
        self.assertIn("Đã đổi mật khẩu.", done.get_data(as_text=True))
        self.assertEqual(self.client.get("/mat-khau").status_code, 200)
        self.assertEqual(other.get("/mat-khau").status_code, 302)

    def test_posts_require_csrf(self):
        for path in ("/robot/lien-ket", "/robot/emily-01/go", "/mat-khau"):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, data={}).status_code, 400)


class CreateAdminCommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "emily.db"

    def run_command(self, username, *passwords):
        from emily_web.tao_quan_tri import main
        answers = iter(passwords)
        lines = []
        code = main([username, "--db", str(self.db)], ask=lambda prompt: next(answers), say=lines.append)
        return code, " ".join(lines)

    def test_creates_admin(self):
        code, text = self.run_command("quantri", "mat-khau-dung", "mat-khau-dung")
        self.assertEqual(code, 0)
        self.assertIn("quantri", text)
        self.assertNotIn("mat-khau-dung", text)
        from emily_web.store import EmilyStore
        self.assertEqual(EmilyStore(self.db).check_login("quantri", "mat-khau-dung"), 1)

    def test_rejects_mismatched_or_short_password(self):
        self.assertEqual(self.run_command("quantri", "mat-khau-dung", "khac")[0], 1)
        self.assertEqual(self.run_command("quantri", "ngan", "ngan")[0], 1)

    def test_existing_account_only_gains_the_right(self):
        self.run_command("quantri", "mat-khau-dung", "mat-khau-dung")
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE accounts SET is_admin = 0")
        code, text = self.run_command("quantri")
        self.assertEqual(code, 0)
        self.assertIn("mật khẩu cũ", text)


if __name__ == "__main__":
    unittest.main()
