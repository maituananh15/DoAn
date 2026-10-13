from __future__ import annotations

import os
from flask import Flask, jsonify, render_template, request

from database import (
    init_db,
    create_user,
    delete_user,
    list_users,
    get_user,
    touch_user,
    add_history,
    list_history,
    clear_history,
)
from rag_service import ask_rag, check_rag_health

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "demo.db")

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

init_db(DB_PATH)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({
        "ok": True,
        "service": "web_demo",
        "rag": check_rag_health(),
    })


# =========================
# USERS
# =========================

@app.get("/api/users")
def api_list_users():
    return jsonify({"users": list_users(DB_PATH)})


@app.post("/api/users")
def api_create_user():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    device_id = (data.get("device_id") or "").strip()

    if not name:
        return jsonify({"error": "Tên người dùng không được để trống."}), 400

    user = create_user(DB_PATH, name=name, device_id=device_id)
    return jsonify({"user": user}), 201


@app.delete("/api/users/<int:user_pk>")
def api_delete_user(user_pk: int):
    if not get_user(DB_PATH, user_pk):
        return jsonify({"error": "Không tìm thấy user."}), 404

    delete_user(DB_PATH, user_pk)
    return jsonify({"ok": True})


# =========================
# CHAT
# =========================

@app.post("/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    user_pk = data.get("user_pk")
    question = (data.get("question") or "").strip()

    if not question:
        return jsonify({"error": "Câu hỏi không được để trống."}), 400

    if user_pk is None:
        return jsonify({"error": "Vui lòng chọn người dùng."}), 400

    try:
        user_pk = int(user_pk)
    except (TypeError, ValueError):
        return jsonify({"error": "User không hợp lệ."}), 400

    user = get_user(DB_PATH, user_pk)
    if not user:
        return jsonify({"error": "Không tìm thấy user."}), 404

    try:
        result = ask_rag(
            question,
            user_id=user.get("user_id", ""),
            device_id=user.get("device_id", ""),
        )
    except Exception as exc:
        app.logger.exception("RAG error")
        return jsonify({
            "error": "RAG đang gặp lỗi.",
            "detail": str(exc),
        }), 500

    answer = result.get("answer", "")
    sources = result.get("sources", [])

    if not answer:
        return jsonify({
            "error": "RAG không trả về câu trả lời."
        }), 500

    touch_user(DB_PATH, user_pk)
    history = add_history(
        DB_PATH,
        user_pk=user_pk,
        question=question,
        answer=answer,
        sources=sources,
    )

    return jsonify({
        "answer": answer,
        "sources": sources,
        "history": history,
    })


# =========================
# HISTORY
# =========================

@app.get("/api/history")
def api_history():
    user_pk = request.args.get("user_pk")
    if user_pk:
        try:
            user_pk = int(user_pk)
        except ValueError:
            return jsonify({"error": "user_pk không hợp lệ."}), 400

    return jsonify({"history": list_history(DB_PATH, user_pk=user_pk)})


@app.delete("/api/history")
def api_clear_history():
    user_pk = request.args.get("user_pk")
    if user_pk:
        try:
            user_pk = int(user_pk)
        except ValueError:
            return jsonify({"error": "user_pk không hợp lệ."}), 400

    clear_history(DB_PATH, user_pk=user_pk)
    return jsonify({"ok": True})


if __name__ == "__main__":
    host = os.getenv("WEB_HOST", "0.0.0.0")
    port = int(os.getenv("WEB_PORT", "5000"))
    debug = os.getenv("WEB_DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug, threaded=True)