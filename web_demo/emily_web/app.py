"""Factory của trang quản trị Emily."""

import fcntl
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from .auth import auth
from .quan_tri import FILTERS, quan_tri
from .security import CSRF_ERROR, init_security
from .store import EmilyStore


def _secret_key(runtime: Path) -> str:
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory_fd = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY)
    try:
        # Hai worker khởi động cùng lúc phải đợi khoá được ghi xong.
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        path = runtime / "secret-key"
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            key = path.read_text(encoding="ascii").strip()
        else:
            key = secrets.token_hex(32)
            with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                stream.write(key)
        if not key:
            raise RuntimeError("File khoá phiên rỗng, không thể khởi động web Emily.")
        return key
    finally:
        os.close(directory_fd)


def create_app(config: dict | None = None) -> Flask:
    root = Path(__file__).resolve().parent.parent
    app = Flask(__name__, template_folder=str(root / "templates"), static_folder=str(root / "static"))
    app.config.from_mapping(
        EMILY_DB=root / "emily.db",
        EMILY_RUNTIME=root / ".runtime",
        EMILY_RAG_URL="http://127.0.0.1:4040",
        # (tên hiển thị, địa chỉ kiểm tra, mã HTTP lớn nhất vẫn coi là đang chạy).
        # Cổng robot từ chối trình duyệt bằng mã 4xx nhưng như vậy vẫn là đang chạy.
        EMILY_SERVICES=(
            ("Nghe câu hỏi và điều phối", "http://127.0.0.1:8877/api/health", 200),
            ("Đọc tiếng nói", "http://127.0.0.1:3636/health", 200),
            ("Cổng robot", "http://127.0.0.1:8766/", 499),
        ),
        TESTING=False,
    )
    app.config.update(config or {})
    app.config.update(
        SECRET_KEY=_secret_key(Path(app.config["EMILY_RUNTIME"])),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=not app.testing,
        SESSION_COOKIE_NAME="emily_session",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
    )
    app.json.ensure_ascii = False
    app.extensions["emily_store"] = EmilyStore(app.config["EMILY_DB"])
    init_security(app)
    app.register_blueprint(auth)
    app.register_blueprint(quan_tri)
    app.jinja_env.filters.update(FILTERS)

    def error_response(error):
        messages = {
            400: "Yêu cầu không hợp lệ.",
            401: "Vui lòng đăng nhập.",
            404: "Không tìm thấy trang bạn yêu cầu.",
        }
        message = CSRF_ERROR if error.code == 400 and error.description == CSRF_ERROR else messages[error.code]
        if request.path.startswith("/api/"):
            return jsonify(error=message), error.code
        return render_template("loi.html", status=error.code, message=message), error.code

    for status in (400, 401, 404):
        app.register_error_handler(status, error_response)

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    return app
