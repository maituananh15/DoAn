"""Đọc thời gian đã đóng bảo hiểm trong câu hỏi đời thường ("đóng được 14 năm rưỡi", "đóng BHTN 4,5 năm").

Chỉ nhận khoảng thời gian đứng ngay sau chữ "đóng"/"tham gia", để "nghỉ việc 2 tháng rồi" hay "tháng 6 năm 2025"
không bị hiểu là thời gian đóng (rà soát 28/11/2026).
"""
import re

from spoken_quantities import duration_mentions, normalize

_PAY = re.compile(r'\b(?:đóng|tham gia)\b', re.I)
WINDOW = 45
_INSURANCE = re.compile(r'\s+(?:đóng(?!\s+(?:tiếp|thêm|nữa|góp))|(?:bảo hiểm xã hội|bhxh)\b)')
_THRESHOLD = re.compile(r'\btừ\s+(?:đủ\s+)?$|hợp đồng')
_BREAK = re.compile(r'[?!;]|[.,](?!\d)|\b(?:thì|nghỉ việc|ngừng đóng|thôi việc)\b')


def paid_months(text: str) -> int | None:
    """Thời gian thực đóng. Chỉ tính số tháng nguyên có căn cứ trong câu."""
    text = normalize(text)
    mentions = list(duration_mentions(text))
    for pay in _PAY.finditer(text):
        for item in mentions:
            if not 0 <= item.start - pay.end() <= WINDOW:
                continue
            between = text[pay.end():item.start]
            if _BREAK.search(between) or _THRESHOLD.search(between):
                break
            if item.value == item.value.to_integral_value():
                return int(item.value)
    for item in mentions:
        if (re.search(r'\bnăm\b', text[item.start:item.end]) and _INSURANCE.match(text, item.end)
                and not re.search(r'\b(?:thêm|còn|thiếu)\s*$', text[:item.start])
                and item.value == item.value.to_integral_value()):
            return int(item.value)
    return None
