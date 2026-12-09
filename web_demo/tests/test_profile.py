"""Kiểm thử hồ sơ và liên kết robot bằng Flask và SQLite thật."""

import re
import tempfile
import unittest
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from emily_web.app import create_app



@contextmanager
def frozen_clock(at):
    """Chỉ đổi đồng hồ của store và trang hồ sơ.

    Đổi time.time toàn cục (29/11) làm itsdangerous thấy cookie phiên ký sau giờ giả (tuổi âm) nên coi là hết hạn và
    chuyển về trang đăng nhập; test chỉ trượt khi đồng hồ thật đã qua 26/11/2026 17:00.
    """
    fake = SimpleNamespace(time=lambda: at)
    with patch("emily_web.store.time", fake), patch("emily_web.profile.time", fake):
        yield


class ProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.app = create_app({
            "TESTING": True,
            "EMILY_DB": root / "emily.db",
            "EMILY_RUNTIME": root / "runtime",
        })
        self.client = self.app.test_client()
        self.store = self.app.extensions["emily_store"]
        self.now = datetime(2026, 11, 26, 10, tzinfo=timezone.utc).timestamp()
        self.account_id = self.store.create_account("minh", "Minh Nguyễn", "mat-khau-dung", now=self.now)
        self.token = "csrf-profile-test"
        with self.client.session_transaction() as session:
            session["account_id"] = self.account_id
            session["csrf_token"] = self.token

    def post(self, path, **data):
        return self.client.post(path, data={**data, "csrf_token": self.token})

    def assert_flash(self, response, message, category="ok"):
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, "/ho-so")
        with self.client.session_transaction() as session:
            self.assertIn((category, message), session.get("_flashes", []))
        page = self.client.get(response.location)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn(message, html)
        self.assertIn('role="status"', html)
        if category == "loi":
            self.assertIn('role="alert"', html)
        return html

    def link(self, device_id="emily-01", account_id=None):
        code = self.store.new_pair_code(device_id)
        self.store.redeem_pair_code(account_id or self.account_id, code)

    def test_profile_details_and_forms(self):
        response = self.client.get("/ho-so")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for value in ("minh", "Minh Nguyễn", "26/11/2026 17:00", "Thêm robot",
                      'inputmode="numeric"', 'autocomplete="one-time-code"', 'maxlength="6"',
                      '/static/profile.js',
                      "Trên robot, giữ đồng thời hai nút âm lượng 3 giây. Màn hình hiện LIEN KET và mã 6 số, có hiệu lực 5 phút."):
            self.assertIn(value, html)

    def test_link_with_code(self):
        code = self.store.new_pair_code("emily-01")
        html = self.assert_flash(self.post("/ho-so/robot", code=code), "Đã liên kết robot emily-01.")
        self.assertIn("Emily", html)
        self.assertIn("emily-01", html)
        self.assertIn("Chưa kết nối", html)
        self.assertIn("Ngoại tuyến", html)
        self.assertIn("data-confirm", html)
        self.assertEqual(self.store.list_devices(self.account_id)[0]["device_id"], "emily-01")

    def test_link_wrong_or_expired_code(self):
        with frozen_clock(self.now):
            expired = self.store.new_pair_code("emily-01", now=self.now - 300)
            for code in ("invalid", expired):
                with self.subTest(code=code):
                    self.assert_flash(self.post("/ho-so/robot", code=code), "Mã không đúng hoặc đã hết hạn.", "loi")
            self.assertEqual(self.store.list_devices(self.account_id), [])
            code = self.store.new_pair_code("emily-02")
            self.assert_flash(self.post("/ho-so/robot", code=code), "Đã liên kết robot emily-02.")
            self.assert_flash(self.post("/ho-so/robot", code=code), "Mã không đúng hoặc đã hết hạn.", "loi")

    def test_code_on_robot_moves_it_from_other_account(self):
        other = self.store.create_account("linh", "Linh", "mat-khau-khac")
        self.link(account_id=other)
        fresh = self.store.new_pair_code("emily-01")
        self.assert_flash(self.post("/ho-so/robot", code=fresh), "Đã chuyển robot emily-01 sang tài khoản của bạn.")
        self.assertEqual(self.store.list_devices(self.account_id)[0]["device_id"], "emily-01")
        self.assertEqual(self.store.list_devices(other), [])

    def test_unlink(self):
        other = self.store.create_account("linh", "Linh", "mat-khau-khac")
        self.link("robot-khac", other)
        self.link()
        for device_id in ("robot-khac", "missing"):
            self.assertEqual(self.post(f"/ho-so/robot/{device_id}/go").status_code, 404)
        self.assertEqual(self.store.list_devices(other)[0]["device_id"], "robot-khac")
        html = self.assert_flash(self.post("/ho-so/robot/emily-01/go"), "Đã gỡ robot emily-01.")
        self.assertNotIn('action="/ho-so/robot/emily-01/go"', html)
        self.assertEqual(self.store.list_devices(self.account_id), [])
        self.assertEqual(self.post("/ho-so/robot/emily-01/go").status_code, 404)

    def test_change_password(self):
        for old, new, confirm, message in (
            ("sai", "mat-khau-moi", "mat-khau-moi", "Mật khẩu hiện tại không đúng."),
            ("mat-khau-dung", "mat-khau-moi", "khong-khop", "Hai mật khẩu mới không khớp."),
            ("mat-khau-dung", "ngan", "ngan", "Mật khẩu phải có từ 8 đến 128 ký tự."),
        ):
            with self.subTest(message=message):
                html = self.assert_flash(self.post("/ho-so/mat-khau", old_password=old,
                                         new_password=new, new_password_confirm=confirm), message, "loi")
                self.assertNotIn(f'value="{new}"', html)
                self.assertEqual(self.store.check_login("minh", "mat-khau-dung"), self.account_id)
        self.assert_flash(self.post("/ho-so/mat-khau", old_password="mat-khau-dung",
                                   new_password="mat-khau-moi", new_password_confirm="mat-khau-moi"), "Đã đổi mật khẩu.")
        for password, expected in (("mat-khau-dung", 200), ("mat-khau-moi", 302)):
            client = self.app.test_client()
            page = client.get("/dang-nhap").get_data(as_text=True)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
            response = client.post("/dang-nhap", data={"username": "minh", "password": password, "csrf_token": token})
            self.assertEqual(response.status_code, expected)
            with client.session_transaction() as session:
                self.assertEqual(session.get("account_id"), self.account_id if expected == 302 else None)

    def test_password_change_signs_out_other_sessions(self):
        other = self.app.test_client()
        with other.session_transaction() as session:
            session["account_id"] = self.account_id
            session["csrf_token"] = "khac"
        self.assertEqual(other.get("/ho-so").status_code, 200)
        self.assert_flash(self.post("/ho-so/mat-khau", old_password="mat-khau-dung",
                                   new_password="mat-khau-moi", new_password_confirm="mat-khau-moi"), "Đã đổi mật khẩu.")
        self.assertEqual(self.client.get("/ho-so").status_code, 200)
        self.assertEqual(other.get("/ho-so").status_code, 302)

    def test_change_display_name(self):
        self.assert_flash(self.post("/ho-so/ten", display_name="  Ánh Nguyễn  "), "Đã đổi tên hiển thị.")
        self.assertEqual(self.store.get_account(self.account_id)["display_name"], "Ánh Nguyễn")
        for name in ("", " \t ", "Đ" * 51):
            self.assert_flash(self.post("/ho-so/ten", display_name=name), "Tên hiển thị phải có từ 1 đến 50 ký tự.", "loi")
            self.assertEqual(self.store.get_account(self.account_id)["display_name"], "Ánh Nguyễn")
        html = self.assert_flash(self.post("/ho-so/ten", display_name="<script>alert(1)</script>"), "Đã đổi tên hiển thị.")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_online_status(self):
        self.link()
        with frozen_clock(self.now):
            for last_seen, status in ((self.now, "Đang hoạt động"), (self.now - 60, "Đang hoạt động"),
                                      (self.now - 61, "Ngoại tuyến"), (0, "Ngoại tuyến")):
                with self.subTest(last_seen=last_seen):
                    self.store.touch_device("emily-01", now=last_seen)
                    html = self.client.get("/ho-so").get_data(as_text=True)
                    self.assertIn(status, html)
                    self.assertNotIn("Chưa kết nối", html)
            self.store.touch_device("emily-01", now=self.now)
            self.assertIn("Lần cuối: 26/11/2026 17:00", self.client.get("/ho-so").get_data(as_text=True))

    def test_pair_lockout_message(self):
        for _ in range(5):
            with self.assertRaises(ValueError):
                self.store.redeem_pair_code(self.account_id, "bad", now=self.now)
        with frozen_clock(self.now + 61):
            code = self.store.new_pair_code("emily-01")
            self.assert_flash(self.post("/ho-so/robot", code=code),
                              "Bạn nhập sai mã quá nhiều lần. Hãy thử lại sau 9 phút.", "loi")
        self.assertEqual(self.store.list_devices(self.account_id), [])
        with frozen_clock(self.now + 599):
            self.assert_flash(self.post("/ho-so/robot", code="bad"),
                              "Bạn nhập sai mã quá nhiều lần. Hãy thử lại sau 1 phút.", "loi")

    def test_profile_post_requires_csrf(self):
        self.link()
        fresh = self.store.new_pair_code("emily-02")
        mutations = (
            ("/ho-so/ten", {"display_name": "Changed"}),
            ("/ho-so/mat-khau", {"old_password": "mat-khau-dung", "new_password": "mat-khau-moi", "new_password_confirm": "mat-khau-moi"}),
            ("/ho-so/robot", {"code": fresh}),
            ("/ho-so/robot/emily-01/go", {}),
        )
        for path, data in mutations:
            for token in (None, "invalid"):
                with self.subTest(path=path, token=token):
                    supplied = data if token is None else {**data, "csrf_token": token}
                    self.assertEqual(self.client.post(path, data=supplied).status_code, 400)
        self.assertEqual(self.store.get_account(self.account_id)["display_name"], "Minh Nguyễn")
        self.assertEqual(self.store.check_login("minh", "mat-khau-dung"), self.account_id)
        self.assertEqual([d["device_id"] for d in self.store.list_devices(self.account_id)], ["emily-01"])
        self.assertEqual(self.store.redeem_pair_code(self.account_id, fresh), "emily-02")

    def test_profile_routes_require_login(self):
        client = self.app.test_client()
        for method, path in (("GET", "/ho-so"), ("POST", "/ho-so/ten"), ("POST", "/ho-so/mat-khau"),
                             ("POST", "/ho-so/robot"), ("POST", "/ho-so/robot/emily-01/go")):
            with self.subTest(path=path):
                response = client.open(path, method=method)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.location.startswith("/dang-nhap?next="))

    def test_flash_visible_on_all_pages(self):
        for path in ("/chat", "/lich-su", "/ho-so"):
            self.post("/ho-so/ten", display_name="Tên mới")
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn("Đã đổi tên hiển thị.", html)
            self.assertIn('role="status"', html)
            self.assertNotIn("Đã đổi tên hiển thị.", self.client.get(path).get_data(as_text=True))

    def test_no_placeholder_pages(self):
        for path in ("/chat", "/lich-su", "/ho-so"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Đang xây dựng", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
