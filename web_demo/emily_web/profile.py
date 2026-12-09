"""Hồ sơ cá nhân và các robot thuộc tài khoản hiện tại."""

import math
import time

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for, session

from .security import current_account, login_required
from .store import TooManyAttempts


profile = Blueprint("profile", __name__)


def _store():
    return current_app.extensions["emily_store"]


@profile.get("/ho-so")
@login_required
def page():
    devices = _store().list_devices(current_account()["id"])
    now = time.time()
    for device in devices:
        seen = device["last_seen"]
        device["online"] = seen is not None and 0 <= now - seen <= 60
    return render_template("ho_so.html", devices=devices)


@profile.post("/ho-so/ten")
@login_required
def change_display_name():
    try:
        _store().set_display_name(current_account()["id"], request.form.get("display_name", ""))
    except ValueError as exc:
        flash(str(exc), "loi")
    else:
        flash("Đã đổi tên hiển thị.", "ok")
    return redirect(url_for("profile.page"), code=303)


@profile.post("/ho-so/mat-khau")
@login_required
def change_password():
    new = request.form.get("new_password", "")
    if new != request.form.get("new_password_confirm", ""):
        flash("Hai mật khẩu mới không khớp.", "loi")
    else:
        try:
            changed = _store().change_password(current_account()["id"], request.form.get("old_password", ""), new)
        except ValueError as exc:
            flash(str(exc), "loi")
        else:
            if changed:
                # Phiên khác của tài khoản bị đăng xuất; phiên đang dùng nhận số phiên mới.
                session["session_version"] = _store().get_account(current_account()["id"])["session_version"]
                flash("Đã đổi mật khẩu.", "ok")
            else:
                flash("Mật khẩu hiện tại không đúng.", "loi")
    return redirect(url_for("profile.page"), code=303)


@profile.post("/ho-so/robot")
@login_required
def link_robot():
    now = time.time()
    try:
        device_id = _store().redeem_pair_code(current_account()["id"], request.form.get("code", ""), now=now)
    except TooManyAttempts as exc:
        minutes = max(1, math.ceil((exc.until - now) / 60))
        flash(f"Bạn nhập sai mã quá nhiều lần. Hãy thử lại sau {minutes} phút.", "loi")
    except ValueError as exc:
        flash(str(exc), "loi")
    else:
        if getattr(device_id, "moved", False):
            flash(f"Đã chuyển robot {device_id} sang tài khoản của bạn.", "ok")
        else:
            flash(f"Đã liên kết robot {device_id}.", "ok")
    return redirect(url_for("profile.page"), code=303)


@profile.post("/ho-so/robot/<device_id>/go")
@login_required
def unlink_robot(device_id):
    if not _store().unlink_device(current_account()["id"], device_id):
        abort(404)
    flash(f"Đã gỡ robot {device_id}.", "ok")
    return redirect(url_for("profile.page"), code=303)
