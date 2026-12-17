"""Đăng nhập và kết thúc phiên quản trị."""

import math
import time

from flask import Blueprint, current_app, redirect, render_template, request, session

from .security import csrf_token, current_account, login_required, safe_next
from .store import LockedOut


auth = Blueprint("auth", __name__)


def _start_session(account_id):
    session.clear()
    session["account_id"] = account_id
    session["session_version"] = current_app.extensions["emily_store"].get_account(account_id)["session_version"]
    session.permanent = True
    csrf_token()


@auth.route("/dang-nhap", methods=["GET", "POST"])
def login():
    if current_account() is not None:
        return redirect("/")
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


@auth.post("/dang-xuat")
@login_required
def logout():
    session.clear()
    return redirect("/dang-nhap")
