"""Chat web và lịch sử chỉ dành cho chủ cuộc trò chuyện."""

import re
import time
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, abort, current_app, jsonify, render_template, request

from rag_service import ask_rag

from .security import current_account, login_required


chat = Blueprint("chat", __name__)
_VN = timezone(timedelta(hours=7))
_NOT_FOUND = "Không tìm thấy cuộc trò chuyện."
_RAG_ERROR = "Emily chưa trả lời được lúc này. Bạn thử lại sau nhé."
_HISTORY_TURNS = 3
_HISTORY_ANSWER_CHARS = 1500


def gio_vn(epoch):
    return datetime.fromtimestamp(epoch, _VN).strftime("%d/%m/%Y %H:%M")


def _store():
    return current_app.extensions["emily_store"]


def _conversation(account_id, conversation_id):
    # SQLite chỉ nhận số nguyên có dấu 64 bit, kể cả ID lấy từ URL.
    if not 0 < conversation_id <= 2 ** 63 - 1:
        return None
    return _store().get_conversation(account_id, conversation_id)


@chat.get("/chat", defaults={"id": None})
@chat.get("/chat/<int:id>")
@login_required
def page(id):
    account_id = current_account()["id"]
    conversation = _conversation(account_id, id) if id is not None else None
    if id is not None and conversation is None:
        abort(404)
    return render_template(
        "chat.html",
        conversation=conversation,
        conversations=_store().list_conversations(account_id),
        remaining=max(0, 50 - _store().questions_today(account_id, time.time())),
    )


@chat.post("/api/hoi")
@login_required
def ask():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Yêu cầu không hợp lệ."), 400
    question = data.get("question")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1000:
        return jsonify(error="Câu hỏi phải có từ 1 đến 1000 ký tự."), 400
    question = question.strip()
    account_id = current_account()["id"]
    conversation_id = data.get("conversation_id")
    conversation = None
    if conversation_id is not None:
        if type(conversation_id) is not int or not 0 < conversation_id <= 2 ** 63 - 1:
            return jsonify(error="Yêu cầu không hợp lệ."), 400
        conversation = _conversation(account_id, conversation_id)
        if conversation is None:
            return jsonify(error=_NOT_FOUND), 404
    store = _store()
    # Giữ chỗ trước khi hỏi RAG: hai yêu cầu song song không vượt được 50 câu/ngày.
    reservation = store.reserve_question(account_id, time.time())
    if reservation is None:
        return jsonify(error="Bạn đã hỏi đủ 50 câu hôm nay. Hãy quay lại vào ngày mai."), 429
    try:
        # Emily chỉ nhớ đúng cuộc trò chuyện đang mở; cuộc mới không mang câu cũ theo.
        if conversation is None:
            session, history = f"web-{account_id}-moi-{time.time_ns()}", []
        else:
            session = f"web-{account_id}-{conversation['id']}"
            history = [(m["question"], m["answer"][:_HISTORY_ANSWER_CHARS])
                       for m in conversation["messages"][-_HISTORY_TURNS:]]
        result = ask_rag(question, user_id=str(account_id), session=session, history=history,
                         base_url=current_app.config["EMILY_RAG_URL"])
        if not isinstance(result, dict):
            raise ValueError()
        answer = result.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError()
    except Exception as exc:
        # Mọi lỗi từ dịch vụ ngoài đều phải trả thông điệp chung, không lộ dữ liệu.
        current_app.logger.warning("RAG: %s", type(exc).__name__)
        store.release_question(reservation)
        return jsonify(error=_RAG_ERROR), 502
    sources = result.get("sources")
    if not isinstance(sources, list):
        sources = []
    # Chỉ tạo sau khi có câu trả lời; câu hỏi web không đi theo robot khi đổi chủ.
    if conversation is None or conversation["source"] == "robot":
        conversation_id = store.new_conversation(account_id, "web", question)
    store.add_message(conversation_id, question, answer, sources, reservation=reservation)
    return jsonify(
        conversation_id=conversation_id, answer=answer, sources=sources,
        remaining=50 - store.questions_today(account_id, time.time()),
    )


@chat.get("/api/cuoc/<int:id>")
@login_required
def detail(id):
    conversation = _conversation(current_account()["id"], id)
    if conversation is None:
        return jsonify(error=_NOT_FOUND), 404
    return jsonify(conversation)


@chat.get("/lich-su")
@login_required
def history():
    query = request.args.get("q", "")[:200]
    source = request.args.get("nguon", "")
    if source not in ("web", "robot"):
        source = ""
    days = {}
    invalid_date = False
    for name in ("tu", "den"):
        value = request.args.get(name, "")
        days[name] = None
        if value:
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                    raise ValueError()
                parsed = date.fromisoformat(value)
                # Store dùng đầu ngày kế tiếp để lọc ngày kết thúc.
                if name == "den" and parsed == date.max:
                    raise ValueError()
                days[name] = parsed
            except ValueError:
                invalid_date = True
    return render_template(
        "lich_su.html", query=query, source=source, day_from=days["tu"], day_to=days["den"],
        invalid_date=invalid_date,
        conversations=_store().list_conversations(
            current_account()["id"], query=query, source=source or None,
            day_from=days["tu"], day_to=days["den"],
        ),
    )
