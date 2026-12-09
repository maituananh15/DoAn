"""Kiểm thử đăng nhập, phiên và hàng rào bảo mật của web Emily."""

import re
import sqlite3
import stat
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from flask import abort

from emily_web.app import create_app
from emily_web.security import current_account, login_required, safe_next


class AuthTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = {
            "TESTING": True,
            "EMILY_DB": self.root / "emily.db",
            "EMILY_RUNTIME": self.root / "runtime",
        }
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.store = self.app.extensions["emily_store"]

    def csrf(self, client=None, path="/dang-nhap"):
        response = (client or self.client).get(path)
        self.assertEqual(response.status_code, 200)
        match = re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))
        self.assertIsNotNone(match)
        return match.group(1)

    def login(self, *, client=None, next_path=None, password="mat-khau-dung"):
        client = client or self.client
        return client.post("/dang-nhap", data={
            "username": "minh",
            "password": password,
            "csrf_token": self.csrf(client),
            "next": next_path or "",
        })

    def create_account(self):
        return self.store.create_account("minh", "Minh Nguyễn", "mat-khau-dung")

    def register(self, **overrides):
        data = {
            "username": "linh",
            "display_name": "Linh Nguyễn",
            "password": "mat-khau-moi",
            "password_confirm": "mat-khau-moi",
            "csrf_token": self.csrf(path="/dang-ky"),
        }
        data.update(overrides)
        return self.client.post("/dang-ky", data=data)

    def test_pages_require_login(self):
        for path in ("/", "/chat", "/lich-su", "/ho-so", "/khong-co", "/lich-su?q=a"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                target = urlsplit(response.location)
                self.assertEqual(target.path, "/dang-nhap")
                self.assertEqual(parse_qs(target.query)["next"], [path])
        for path in ("/api/hoi", "/api/khong-co"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json, {"error": "Vui lòng đăng nhập."})
        for path in ("/dang-nhap", "/dang-ky", "/static/emily.css"):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)

    def test_register_without_invite(self):
        page = self.client.get("/dang-ky").get_data(as_text=True)
        self.assertNotIn("invite_code", page)
        self.assertNotIn("Mã mời", page)
        response = self.register()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/chat")
        self.assertIn("Linh Nguyễn", self.client.get("/chat").get_data(as_text=True))
        with self.client.session_transaction() as session:
            self.assertEqual(session["account_id"], 1)
            self.assertTrue(session.permanent)

    def test_registration_limited_per_client_ip(self):
        def register_from(ip, index):
            client = self.app.test_client()
            page = client.get("/dang-ky").get_data(as_text=True)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
            return client.post("/dang-ky", headers={"CF-Connecting-IP": ip}, data={
                "username": f"linh{index}", "display_name": "Linh", "password": "mat-khau-moi",
                "password_confirm": "mat-khau-moi", "csrf_token": token})

        for index in range(5):
            self.assertEqual(register_from("203.0.113.7", index).status_code, 302)
        blocked = register_from("203.0.113.7", 9)
        self.assertEqual(blocked.status_code, 200)
        self.assertIn("Bạn đã tạo quá nhiều tài khoản", blocked.get_data(as_text=True))
        self.assertEqual(register_from("198.51.100.1", 8).status_code, 302)

    def test_register_validation(self):
        for overrides, message in (
            ({"password_confirm": "khong-khop"}, "Hai mật khẩu không khớp."),
            ({"password": "ngan", "password_confirm": "ngan"}, "Mật khẩu phải có từ 8 đến 128 ký tự."),
            ({"display_name": ""}, "Tên hiển thị phải có từ 1 đến 50 ký tự."),
        ):
            with self.subTest(overrides=overrides):
                response = self.register(**overrides)
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, response.get_data(as_text=True))
                self.assertNotIn('value="mat-khau-moi"', response.get_data(as_text=True))
        self.create_account()
        response = self.register(username="minh")
        self.assertIn("Tên đăng nhập đã tồn tại.", response.get_data(as_text=True))

    def test_login_logout(self):
        account_id = self.create_account()
        old_token = self.csrf()
        with self.client.session_transaction() as session:
            session["old_data"] = "remove-on-login"
        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/chat")
        with self.client.session_transaction() as session:
            self.assertEqual(session["account_id"], account_id)
            self.assertTrue(session.permanent)
            self.assertNotEqual(session["csrf_token"], old_token)
            self.assertNotIn("old_data", session)
        for path in ("/chat", "/lich-su", "/ho-so"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Minh Nguyễn", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/").location, "/chat")
        self.assertEqual(self.client.get("/dang-nhap").location, "/chat")
        response = self.client.post("/dang-xuat", data={"csrf_token": self.csrf(path="/chat")})
        self.assertEqual(response.location, "/dang-nhap")
        with self.client.session_transaction() as session:
            self.assertEqual(dict(session), {})
        self.assertEqual(self.client.get("/chat").status_code, 302)

    def test_invalid_login_keeps_only_username(self):
        self.create_account()
        response = self.login(password="sai-mat-khau")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Tên đăng nhập hoặc mật khẩu không đúng.", html)
        self.assertIn('value="minh"', html)
        self.assertNotIn("sai-mat-khau", html)
        self.assertEqual(self.client.get("/chat").status_code, 302)

    def test_csrf_required(self):
        self.create_account()
        for path in ("/dang-nhap", "/dang-ky"):
            self.csrf(path=path)
            for token in (None, "sai-token", "mã-sai"):
                with self.subTest(path=path, token=token):
                    data = {"username": "minh", "password": "mat-khau-dung"}
                    if token is not None:
                        data["csrf_token"] = token
                    response = self.client.post(path, data=data)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("Phiên làm việc đã hết hạn, hãy tải lại trang.", response.get_data(as_text=True))
        self.login()
        for data in ({}, {"csrf_token": "sai-token"}):
            self.assertEqual(self.client.post("/dang-xuat", data=data).status_code, 400)
            self.assertEqual(self.client.get("/chat").status_code, 200)

    def test_csrf_protects_all_mutations_and_accepts_header(self):
        @self.app.route("/api/test", methods=["POST", "PUT", "PATCH", "DELETE"])
        def mutation():
            return {"ok": True}

        self.create_account()
        self.assertEqual(self.client.post("/api/test").status_code, 401)
        self.login()
        token = self.csrf(path="/chat")
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                response = self.client.open("/api/test", method=method)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json, {"error": "Phiên làm việc đã hết hạn, hãy tải lại trang."})
                response = self.client.open("/api/test", method=method, headers={"X-CSRF-Token": "sai"})
                self.assertEqual(response.status_code, 400)
                response = self.client.open("/api/test", method=method, headers={"X-CSRF-Token": token})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json, {"ok": True})

    def test_cookie_flags(self):
        self.create_account()
        for testing in (True, False):
            with self.subTest(testing=testing):
                app = create_app({**self.config, "TESTING": testing})
                response = self.login(client=app.test_client())
                cookie = response.headers["Set-Cookie"]
                self.assertTrue(cookie.startswith("emily_session="))
                self.assertIn("HttpOnly", cookie)
                self.assertIn("SameSite=Lax", cookie)
                self.assertIn("Expires=", cookie)
                self.assertEqual("Secure" in cookie, not testing)
                self.assertEqual(app.permanent_session_lifetime, timedelta(days=14))

    def test_secret_key_created_0600(self):
        runtime = self.root / "runtime"
        key_file = runtime / "secret-key"
        self.assertEqual(stat.S_IMODE(runtime.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(key_file.stat().st_mode), 0o600)
        key = key_file.read_text(encoding="ascii")
        self.assertRegex(key, r"^[a-f0-9]{64}$")
        self.assertEqual(self.app.secret_key, key)
        self.create_account()
        self.login()
        app = create_app(self.config)
        self.assertEqual(app.secret_key, key)
        client = app.test_client()
        client.set_cookie("emily_session", self.client.get_cookie("emily_session").value)
        self.assertEqual(client.get("/chat").status_code, 200)

    def test_lockout_message(self):
        self.create_account()
        with patch("emily_web.auth.time.time", return_value=1000):
            for _ in range(5):
                response = self.login(password="sai-mat-khau")
        self.assertIn("Hãy thử lại sau 10 phút.", response.get_data(as_text=True))
        with patch("emily_web.auth.time.time", return_value=1061):
            response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Bạn nhập sai quá nhiều lần. Hãy thử lại sau 9 phút.", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/chat").status_code, 302)

    def test_next_redirect_is_safe(self):
        self.create_account()
        cases = (
            ("//evil.com", "/chat"),
            ("https://evil.com", "/chat"),
            ("/\\evil.com", "/chat"),
            ("///evil.com", "/chat"),
            ("\n//evil.com", "/chat"),
            ("/\n/evil.com", "/chat"),
            ("/lich-su?q=a", "/lich-su?q=a"),
        )
        for target, expected in cases:
            with self.subTest(target=target):
                response = self.login(client=self.app.test_client(), next_path=target)
                self.assertEqual(response.location, expected)
                self.assertEqual(safe_next(target), expected)
        self.assertEqual(safe_next(None), "/chat")
        response = self.client.get("/dang-nhap", query_string={"next": "/lich-su?q=a"})
        self.assertIn('name="next" value="/lich-su?q=a"', response.get_data(as_text=True))
        response = self.client.post("/dang-nhap?next=/lich-su?q=a", data={
            "username": "minh", "password": "mat-khau-dung", "csrf_token": self.csrf(),
        })
        self.assertEqual(response.location, "/lich-su?q=a")

    def test_security_headers(self):
        responses = [
            self.client.get("/dang-nhap"), self.client.get("/chat"),
            self.client.get("/api/khong-co"), self.client.post("/dang-nhap"),
            self.client.get("/static/emily.css"),
        ]
        self.create_account()
        self.login()
        responses.extend((self.client.get("/khong-co"), self.client.get("/dang-xuat")))
        for response in responses:
            self.addCleanup(response.close)
            with self.subTest(status=response.status_code):
                self.assertEqual(response.headers["Content-Security-Policy"],
                                 "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                                 "base-uri 'none'; form-action 'self'")
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
                self.assertEqual(response.headers["X-Frame-Options"], "DENY")

    def test_logout_get_not_allowed(self):
        self.create_account()
        self.login()
        self.assertEqual(self.client.get("/dang-xuat").status_code, 405)
        self.assertEqual(self.client.get("/chat").status_code, 200)

    def test_deleted_account_session_cleared(self):
        account_id = self.create_account()
        self.login()
        with sqlite3.connect(self.config["EMILY_DB"]) as connection:
            connection.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        response = self.client.get("/api/khong-co")
        self.assertEqual(response.status_code, 401)
        with self.client.session_transaction() as session:
            self.assertEqual(dict(session), {})
        self.assertEqual(self.client.get("/chat").status_code, 302)

    def test_error_pages_and_json(self):
        @self.app.get("/api/test/<int:status>")
        @self.app.get("/test/<int:status>")
        def error(status):
            abort(status)

        self.create_account()
        self.login()
        for status in (400, 401, 404):
            with self.subTest(status=status):
                response = self.client.get(f"/api/test/{status}")
                self.assertEqual(response.status_code, status)
                self.assertEqual(set(response.json), {"error"})
                self.assertTrue(any(ord(char) > 127 for char in response.json["error"]))
                response = self.client.get(f"/test/{status}")
                self.assertEqual(response.status_code, status)
                self.assertIn('lang="vi"', response.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/khong-co").status_code, 404)

    def test_account_cache_and_login_required(self):
        @self.app.get("/api/account")
        @login_required
        def account():
            first = current_account()
            return {"id": first["id"], "cached": first is current_account()}

        account_id = self.create_account()
        self.assertEqual(self.client.get("/api/account").status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/api/account").json, {"id": account_id, "cached": True})


if __name__ == "__main__":
    unittest.main()
