"""Đọc thời gian đã đóng bảo hiểm trong câu hỏi đời thường ("đóng được 14 năm rưỡi", "đóng BHTN 4,5 năm").

Chỉ nhận khoảng thời gian đứng ngay sau chữ "đóng"/"tham gia", để "nghỉ việc 2 tháng rồi" hay "tháng 6 năm 2025"
không bị hiểu là thời gian đóng (rà soát 28/11/2026).
"""
import re

from spoken_quantities import duration_mentions, has_duration, normalize

_PAY = re.compile(r'\b(?:đóng|tham gia)\b', re.I)
_INSURANCE = re.compile(r'\s+(?:đóng(?!\s+(?:tiếp|thêm|nữa|góp))|(?:bảo hiểm xã hội|bhxh)\b)')
_THRESHOLD = re.compile(r'\btừ\s+(?:đủ\s+)?$|hợp đồng')
_BREAK = re.compile(r'[?!;]|\.(?!\d)|,(?!\d|\s*(?:tổng(?: cộng)?|cộng (?:lại|dồn))\b)|'
                    r'\b(?:thì|nhưng|nghỉ|ngừng đóng|thôi việc|tiền lương|ký hợp đồng)\b')


def paid_durations(text):
    """Các thời lượng gắn với việc đóng trong cùng mệnh đề đã chuẩn hóa."""
    mentions = list(duration_mentions(text))
    for pay in _PAY.finditer(text):
        if re.search(r'\b(?:lương|mức|căn cứ|(?:không|chưa|chẳng)(?: hề| từng)*)\s*$', text[:pay.start()]):
            continue
        for item in mentions:
            if item.start < pay.end():
                continue
            between = text[pay.end():item.start]
            if _BREAK.search(between) or _THRESHOLD.search(between) or has_duration(between):
                break
            yield item
            break
    for item in mentions:
        if (re.search(r'\bnăm\b', text[item.start:item.end]) and _INSURANCE.match(text, item.end)
                and not re.search(r'\b(?:thêm|còn|thiếu)\s*$', text[:item.start])):
            yield item


def paid_months(text: str) -> int | None:
    """Thời gian thực đóng. Chỉ tính số tháng nguyên có căn cứ trong câu."""
    return next((int(m.value) for m in paid_durations(normalize(text))
                 if m.value == m.value.to_integral_value()), None)
