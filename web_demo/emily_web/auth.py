"""Đăng ký bằng mã mời, đăng nhập và kết thúc phiên Emily."""

import math
import secrets
import time
from pathlib import Path

from flask import Blueprint, current_app, redirect, render_template, request, session

from .security import csrf_token, current_account, login_required, safe_next
from .store import LockedOut


auth = Blueprint("auth", __name__)


def _start_session(account_id):
    session.clear()
    session["account_id"] = account_id
    session.permanent = True
    csrf_token()


def _invite_codes():
    path = Path(current_app.config["EMILY_RUNTIME"]) / "invite-codes.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [code for line in lines if (code := line.strip()) and not code.startswith("#")]


@auth.route("/dang-nhap", methods=["GET", "POST"])
def login():
    if current_account() is not None:
        return redirect("/chat")
    username = request.form.get("username", "")
    next_path = safe_next(request.form.get("next", request.args.get("next")))
    error = None
    if request.method == "POST":
        now = time.time()
        try:
            account_id = current_app.extensions["emily_store"].check_login(
                username, request.form.get("password", ""), now
            )
        except LockedOut as exc:
            minutes = max(1, math.ceil((exc.until - now) / 60))
            error = f"Bạn nhập sai quá nhiều lần. Hãy thử lại sau {minutes} phút."
        else:
            if account_id is not None:
                _start_session(account_id)
                return redirect(next_path)
            error = "Tên đăng nhập hoặc mật khẩu không đúng."
    return render_template("dang_nhap.html", username=username, next_path=next_path, error=error)


@auth.route("/dang-ky", methods=["GET", "POST"])
def register():
    if current_account() is not None:
        return redirect("/chat")
    username = request.form.get("username", "")
    display_name = request.form.get("display_name", "")
    error = None
    if request.method == "POST":
        codes = _invite_codes()
        supplied = request.form.get("invite_code", "").strip().encode("utf-8")
        # Kiểm tra tất cả mã, không dừng sớm khi một mã khớp.
        valid_invite = False
        for code in codes:
            valid_invite |= secrets.compare_digest(supplied, code.encode("utf-8"))
        password = request.form.get("password", "")
        if not codes:
            error = "Hiện chưa mở đăng ký."
        elif not valid_invite:
            error = "Mã mời không đúng."
        elif password != request.form.get("password_confirm", ""):
            error = "Hai mật khẩu không khớp."
        else:
            try:
                account_id = current_app.extensions["emily_store"].create_account(username, display_name, password)
            except ValueError as exc:
                error = str(exc)
            else:
                _start_session(account_id)
                return redirect("/chat")
    return render_template("dang_ky.html", username=username, display_name=display_name, error=error)


@auth.post("/dang-xuat")
@login_required
def logout():
    session.clear()
    return redirect("/dang-nhap")
