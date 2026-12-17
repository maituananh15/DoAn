"""Các trang quản trị: tổng quan, robot, văn bản, lịch sử tư vấn và mật khẩu."""

import math
import re
import time
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for

from .dich_vu import check_services, read_documents
from .security import current_account
from .store import TooManyAttempts, fold


quan_tri = Blueprint("quan_tri", __name__)
_VN = timezone(timedelta(hours=7))
# Robot gửi nhịp 10 giây một lần; quá 60 giây không thấy thì coi là mất kết nối.
_ONLINE_SECONDS = 60
_PAGE_SIZE = 50
TRANG_THAI = {"tra_loi": "Đã trả lời", "tu_choi": "Chưa trả lời được", "loi": "Lỗi"}


def gio_vn(epoch):
    return datetime.fromtimestamp(epoch, _VN).strftime("%d/%m/%Y %H:%M")


def giay(milliseconds):
    return f"{milliseconds / 1000:.1f}".replace(".", ",") + " giây"


def so(value):
    return f"{value:,}".replace(",", ".")


def ngay(value):
    """Ngày lưu trong kho dạng số yyyymmdd."""
    return f"{value % 100:02d}/{value // 100 % 100:02d}/{value // 10000}"


def can_cu(source):
    if isinstance(source, dict):
        parts = [source.get(key) for key in ("van_ban", "dieu", "khoan")]
        if not any(parts):
            parts = list(source.values())
        return ", ".join(str(part) for part in parts if part)
    return str(source)


FILTERS = {"gio_vn": gio_vn, "giay": giay, "so": so, "ngay": ngay, "can_cu": can_cu,
           "trang_thai": lambda status: TRANG_THAI.get(status, "Chưa ghi")}


def _store():
    return current_app.extensions["emily_store"]


def _robots():
    now = time.time()
    robots = _store().list_robots()
    for robot in robots:
        seen = robot["last_seen"]
        robot["online"] = seen is not None and 0 <= now - seen <= _ONLINE_SECONDS
    return robots


@quan_tri.get("/")
def overview():
    services, kho = check_services(current_app.config["EMILY_RAG_URL"], current_app.config["EMILY_SERVICES"])
    return render_template("tong_quan.html", services=services, kho=kho, robots=_robots(),
                           numbers=_store().overview(), checked_at=time.time())


@quan_tri.get("/robot")
def robots():
    return render_template("robot.html", robots=_robots())


@quan_tri.post("/robot/lien-ket")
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
        flash(f"Đã liên kết robot {device_id}.", "ok")
    return redirect(url_for("quan_tri.robots"), code=303)


@quan_tri.post("/robot/<device_id>/go")
def unlink_robot(device_id):
    if not _store().unlink_device(device_id):
        abort(404)
    flash(f"Đã gỡ liên kết robot {device_id}.", "ok")
    return redirect(url_for("quan_tri.robots"), code=303)


def _validity(document, today):
    if document.get("draft"):
        return "Dự thảo"
    if document["end"] < today:
        return "Hết hiệu lực"
    if not document["start"]:
        return "Chưa rõ ngày"
    return "Đang áp dụng" if document["start"] <= today else "Chưa có hiệu lực"


@quan_tri.get("/van-ban")
def documents():
    query = request.args.get("q", "")[:200].strip()
    _, _, kho = read_documents(current_app.config["EMILY_RAG_URL"])
    rows = []
    if kho is not None:
        today = int(datetime.now(_VN).strftime("%Y%m%d"))
        rows = [{**document, "validity": _validity(document, today)} for document in kho["documents"]
                if fold(query) in fold(document["name"])]
        rows.sort(key=lambda document: fold(document["name"]))
    return render_template("van_ban.html", kho=kho, documents=rows, query=query)


def _day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError()
    parsed = date.fromisoformat(value)
    # Kho lưu trữ dùng đầu ngày kế tiếp để lọc ngày kết thúc.
    if parsed == date.max:
        raise ValueError()
    return parsed


@quan_tri.get("/lich-su")
def history():
    query = request.args.get("q", "")[:200].strip()
    robot = request.args.get("robot", "")[:64]
    status = request.args.get("trang_thai", "")
    if status not in TRANG_THAI:
        status = ""
    days, invalid_date = {}, False
    for name in ("tu", "den"):
        value, days[name] = request.args.get(name, ""), None
        if value:
            try:
                days[name] = _day(value)
            except ValueError:
                invalid_date = True
    page = request.args.get("trang", "")
    page = min(max(int(page), 1), 10 ** 6) if re.fullmatch(r"[0-9]{1,30}", page) else 1
    filters = {"query": query, "device_id": robot or None, "status": status or None,
               "day_from": days["tu"], "day_to": days["den"], "limit": _PAGE_SIZE}
    turns, total = _store().list_turns(**filters, offset=(page - 1) * _PAGE_SIZE)
    pages = max(1, math.ceil(total / _PAGE_SIZE))
    if page > pages:
        page = pages
        turns, total = _store().list_turns(**filters, offset=(page - 1) * _PAGE_SIZE)
    kept = {"q": query or None, "robot": robot or None, "trang_thai": status or None,
            "tu": days["tu"], "den": days["den"]}

    def page_url(number):
        return url_for("quan_tri.history", **kept, trang=number)

    return render_template(
        "lich_su.html", turns=turns, total=total, page=page, pages=pages, page_url=page_url, query=query, robot=robot,
        status=status, day_from=days["tu"], day_to=days["den"], invalid_date=invalid_date, statuses=TRANG_THAI,
        robots=[item["device_id"] for item in _store().list_robots()])


@quan_tri.get("/lich-su/<int:conversation_id>")
def conversation(conversation_id):
    # SQLite chỉ nhận số nguyên có dấu 64 bit, kể cả mã lấy từ địa chỉ trang.
    found = _store().get_conversation(conversation_id) if 0 < conversation_id <= 2 ** 63 - 1 else None
    if found is None:
        abort(404)
    return render_template("cuoc_tro_chuyen.html", conversation=found)


@quan_tri.route("/mat-khau", methods=["GET", "POST"])
def password():
    if request.method == "GET":
        return render_template("mat_khau.html")
    account_id = current_account()["id"]
    new = request.form.get("new_password", "")
    if new != request.form.get("new_password_confirm", ""):
        flash("Hai mật khẩu mới không khớp.", "loi")
    else:
        try:
            changed = _store().change_password(account_id, request.form.get("old_password", ""), new)
        except ValueError as exc:
            flash(str(exc), "loi")
        else:
            if changed:
                # Phiên khác bị đăng xuất; phiên đang dùng nhận số phiên mới.
                session["session_version"] = _store().get_account(account_id)["session_version"]
                flash("Đã đổi mật khẩu.", "ok")
            else:
                flash("Mật khẩu hiện tại không đúng.", "loi")
    return redirect(url_for("quan_tri.password"), code=303)
