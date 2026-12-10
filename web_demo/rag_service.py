from __future__ import annotations

import hashlib
import os
from typing import Any

import requests


RAG_BASE_URL = os.getenv(
    "RAG_BASE_URL",
    "http://127.0.0.1:4040"
).rstrip("/")

RAG_CHAT_URL = f"{RAG_BASE_URL}/api/chat"
RAG_HEALTH_URL = f"{RAG_BASE_URL}/api/health"


def ask_rag(
    question: str,
    user_id: str = "",
    device_id: str = "",
    *,
    session: str | None = None,
    history: list | None = None,
    base_url: str | None = None,
    timeout: float = 90,
) -> dict[str, Any]:
    """
    Gửi câu hỏi từ web sang RAG server qua HTTP.

    Web KHÔNG import rag.py.
    Model chỉ được load ở rag_system/rag.py.
    """

    question = (question or "").strip()

    if not question:
        raise ValueError("Câu hỏi không được để trống.")

    payload = {
        "text": question,
        "user_id": user_id or "",
        "device_id": device_id or "",
    }
    if session:
        payload["session"] = session
    if history is not None:
        payload["history"] = [[q, a[:1500]] for q, a in history]
        if any(len(a) > 1500 for _, a in history):
            payload["history_answer_hashes"] = [hashlib.sha256(a.encode()).hexdigest() for _, a in history]

    chat_url = RAG_CHAT_URL if base_url is None else f"{base_url.rstrip('/')}/api/chat"

    try:
        response = requests.post(
            chat_url,
            json=payload,
            timeout=timeout,
        )

    except requests.exceptions.ConnectionError as exc:
        raise RuntimeError(
            f"Không kết nối được RAG server tại {chat_url}. "
            "Hãy kiểm tra rag.py đã chạy chưa."
        ) from exc

    except requests.exceptions.Timeout as exc:
        raise RuntimeError(
            "RAG server phản hồi quá lâu."
        ) from exc

    except requests.RequestException as exc:
        raise RuntimeError(
            f"Lỗi khi gọi RAG server: {exc}"
        ) from exc

    # HTTP error 4xx / 5xx
    if not response.ok:
        try:
            error_data = response.json()

            detail = (
                error_data.get("error")
                or error_data.get("detail")
                or response.text
            )

        except ValueError:
            detail = response.text

        raise RuntimeError(
            f"RAG server trả HTTP {response.status_code}: {detail}"
        )

    content_type = response.headers.get(
        "Content-Type",
        ""
    ).lower()

    if "application/json" not in content_type:
        raise RuntimeError(
            "RAG server không trả JSON. "
            f"Content-Type={content_type}. "
            f"Body={response.text[:300]!r}"
        )

    try:
        data = response.json()

    except ValueError as exc:
        raise RuntimeError(
            "JSON từ RAG server không hợp lệ."
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(
            "Dữ liệu trả về từ RAG server không đúng định dạng."
        )

    answer = data.get("answer")

    if not answer:
        raise RuntimeError(
            "RAG server không trả về trường 'answer'."
        )

    # Đảm bảo app.py luôn nhận được sources
    if not isinstance(data.get("sources"), list):
        data["sources"] = []

    return data


def check_rag_health() -> dict[str, Any]:
    """
    Kiểm tra RAG server có đang hoạt động hay không.
    """

    try:
        response = requests.get(
            RAG_HEALTH_URL,
            timeout=3,
        )

        if not response.ok:
            return {
                "ok": False,
                "status": response.status_code,
                "url": RAG_HEALTH_URL,
            }

        try:
            data = response.json()

            if isinstance(data, dict):
                return data

        except ValueError:
            pass

        return {
            "ok": True,
            "status": response.status_code,
        }

    except requests.RequestException as exc:
        return {
            "ok": False,
            "error": str(exc),
            "url": RAG_HEALTH_URL,
        }
