"""Đọc thời gian đã đóng bảo hiểm trong câu hỏi đời thường ("đóng được 14 năm rưỡi", "đóng BHTN 4,5 năm").

Chỉ nhận khoảng thời gian đứng ngay sau chữ "đóng"/"tham gia", để "nghỉ việc 2 tháng rồi" hay "tháng 6 năm 2025"
không bị hiểu là thời gian đóng (rà soát 28/11/2026).
"""
import re

_PAY = re.compile(r'\b(?:đóng|tham gia)\b', re.I)
# "6 tháng cuối / gần nhất / liền kề" là kỳ tính lương bình quân, không phải thời gian đóng.
_DURATION = re.compile(
    r'(?<!tháng )(?<![\d/])(\d+)(?:[,.](\d+))?\s*năm(\s+rưỡi)?(?:\s*(?:và\s*)?(\d+)\s*tháng)?'
    r'|(?<![\d/])(\d+)\s*tháng(?!\s*(?:cuối|gần|liền))', re.I)
WINDOW = 45
# "tròn 25 năm bảo hiểm xã hội", "có 20 năm BHXH": thời gian đóng nói không kèm chữ "đóng" (tầng A 29/11).
# "14,5 năm BHXH", "14 năm rưỡi bảo hiểm xã hội": đọc trọn số thập phân, không bắt đầu giữa số (M6 lỗi 2).
_YEARS_OF_INSURANCE = re.compile(r'(?<![\d/.,])(?<!thêm )(?<!còn )(\d{1,2})(?:[,.](\d))?\s*năm(\s+rưỡi)?\s+'
                                 r'(?:đóng(?!\s+(?:tiếp|thêm|nữa|góp))|(?:đóng\s+)?(?:bảo hiểm xã hội|bhxh)\b)', re.I)
_THRESHOLD = re.compile(r'\btừ\s+(?:đủ\s+)?$|hợp đồng', re.I)
_AT_LEAST = re.compile(r'\s*trở lên', re.I)


def paid_months(text: str) -> int | None:
    """Số tháng đã đóng nêu trong câu; None nếu không có khoảng thời gian gắn với chữ "đóng"."""
    for pay in _PAY.finditer(text):
        # Cửa sổ chỉ giới hạn chỗ BẮT ĐẦU cụm; cụm được đọc trọn ("14 năm 11 tháng" không bị cắt còn 14 năm).
        match = _DURATION.search(text, pay.end())
        if not match or match.start() - pay.end() > WINDOW:
            continue
        # "từ (đủ) 12 tháng trở lên", "hợp đồng 12 tháng" là ngưỡng luật / loại hợp đồng, không phải đã đóng (tầng A 29/11).
        if _THRESHOLD.search(text[pay.end():match.start()]) or _AT_LEAST.match(text, match.end()):
            continue
        years, fraction, half, extra, months = match.groups()
        if months:
            return int(months)
        total = int(years) * 12 + int(extra or 0)
        if fraction:
            total += round(float('0.' + fraction) * 12)
        elif half:
            total += 6
        return total
    match = _YEARS_OF_INSURANCE.search(text)
    if not match:
        return None
    years, tenth, half = match.groups()
    return int(years) * 12 + (round(int(tenth) * 1.2) if tenth else 6 if half else 0)
