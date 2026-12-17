"""Hỏi trạng thái các dịch vụ của Emily qua HTTP. Trang quản trị không truy cập Qdrant trực tiếp."""

from concurrent.futures import ThreadPoolExecutor

import requests


_TIMEOUT = (2, 3)
# Lần đầu dịch vụ tra cứu phải đọc lại toàn bộ kho văn bản.
_KHO_TIMEOUT = (2, 15)


def _get(url, timeout):
    with requests.Session() as session:
        # Dịch vụ nằm trên chính máy này, không đi qua proxy của hệ thống.
        session.trust_env = False
        return session.get(url, timeout=timeout, allow_redirects=False)


def _running(url, highest_status) -> bool:
    try:
        return _get(url, _TIMEOUT).status_code <= highest_status
    except requests.RequestException:
        return False


def read_documents(rag_url: str) -> tuple[bool, bool | None, dict | None]:
    """(dịch vụ tra cứu có chạy, kho văn bản có đọc được, nội dung kho).

    Kho là None khi dịch vụ tra cứu tắt hoặc là bản cũ chưa có đường dẫn này: không kết luận được.
    """
    try:
        response = _get(rag_url.rstrip("/") + "/api/kho", _KHO_TIMEOUT)
    except requests.RequestException:
        return False, None, None
    if response.status_code == 503:
        return True, False, None
    try:
        data = response.json() if response.ok else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("documents"), list):
        return True, None, None
    return True, True, data


def check_services(rag_url: str, services) -> tuple[list[dict], dict | None]:
    with ThreadPoolExecutor(max_workers=len(services) + 1) as pool:
        documents = pool.submit(read_documents, rag_url)
        others = [(name, pool.submit(_running, url, highest)) for name, url, highest in services]
        rag, readable, kho = documents.result()
        rows = [{"name": "Tra cứu và trả lời", "running": rag}, {"name": "Kho văn bản", "running": readable}]
        rows += [{"name": name, "running": future.result()} for name, future in others]
    return rows, kho
