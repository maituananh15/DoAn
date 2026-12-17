"""Kiểm tra tài khoản, chuyển hướng nội bộ và CSRF cho mọi request."""

import secrets
from functools import wraps
from urllib.parse import urlsplit

from flask import abort, current_app, g, redirect, request, session, url_for


CSRF_ERROR = "Phiên làm việc đã hết hạn, hãy tải lại trang."
_PUBLIC_ENDPOINTS = {"auth.login", "static"}
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def current_account() -> dict | None:
    if "emily_account" not in g:
        account_id = session.get("account_id")
        account = None
        if account_id is not None:
            account = current_app.extensions["emily_store"].get_account(account_id)
            # Phiên tạo trước lần đổi mật khẩu gần nhất, hoặc của tài khoản không có quyền quản trị, không còn hiệu lực.
            if account is not None and (not account["is_admin"]
                                        or session.get("session_version", 0) != account["session_version"]):
                account = None
            if account is None:
                session.clear()
        g.emily_account = account
    return g.emily_account


def safe_next(value) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        return "/"
    try:
        parts = urlsplit(value)
    except ValueError:
        return "/"
    return value if not parts.scheme and not parts.netloc else "/"


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _login_redirect():
    if request.path.startswith("/api/"):
        abort(401)
    path = request.full_path if request.query_string else request.path
    return redirect(url_for("auth.login", next=path))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_account() is None:
            return _login_redirect()
        return view(*args, **kwargs)

    return wrapped


def init_security(app):
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.context_processor
    def account_context():
        return {"account": current_account()}

    @app.before_request
    def protect_request():
        if request.endpoint not in _PUBLIC_ENDPOINTS and current_account() is None:
            return _login_redirect()
        if request.method in _UNSAFE_METHODS:
            expected = session.get("csrf_token", "")
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8")):
                abort(400, description=CSRF_ERROR)
