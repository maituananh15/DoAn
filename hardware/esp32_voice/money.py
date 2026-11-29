"""Đọc mức lương, số ngày trong câu hỏi và viết số tiền để dữ kiện tính sẵn con số (câu mốc 29/11/2026)."""
import re

# Khoản 13 Điều 141 Luật BHXH 2024: chưa bỏ lương cơ sở thì mức tham chiếu bằng lương cơ sở; khoản 2 Điều 3
# Nghị định 161/2026/NĐ-CP: từ 01/7/2026 lương cơ sở là 2.530.000 đồng/tháng.
REFERENCE_LEVEL = 2_530_000

_SALARY_WORD = re.compile(r'lương(?!\s+thực\s+(?:nhận|lĩnh))|c[aă]n c[uứ] (?:đóng|dong)|mức đóng', re.I)
_CONTRIBUTION_SALARY = re.compile(r'lương\s+(?:đóng|(?:làm\s+)?c[aă]n c[uứ]\s+đóng)|'
                                  r'c[aă]n c[uứ]\s+(?:đóng|dong)|mức đóng|'
                                  r'đóng\s+(?:bảo hiểm xã hội|bhxh)\b', re.I)
_NEXT_SALARY = re.compile(r'lương|thu nhập|c[aă]n c[uứ]\s+(?:đóng|dong)|mức đóng', re.I)
_MONEY = re.compile(r'(?<![\d.,])(\d{1,3}(?:\.\d{3}){2,})(?![\d.,]\d)|(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(triệu|tr\b|củ)', re.I)
# Cửa sổ sau chữ "lương": dừng ở cuối câu ("?", "!", dấu chấm không nằm trong số).
_SENTENCE_END = re.compile(r'[?!]|\.(?!\d)')
_WINDOW = 70
_DAYS = re.compile(r'nghỉ[^0-9.?!,]{0,30}?(\d{1,3})\s*ngày', re.I)


def salary_vnd(text: str) -> int | None:
    """Mức lương trong câu, ví dụ "lương 10 triệu", "lương đóng bh 5tr", "lương 6.000.000 đồng"."""
    # Ưu tiên căn cứ đóng rõ ràng. Không mượn số tiền của cụm lương/thu nhập khác trong cùng cửa sổ.
    for word in [*_CONTRIBUTION_SALARY.finditer(text), *_SALARY_WORD.finditer(text)]:
        window = text[word.end():word.end() + _WINDOW]
        end = _SENTENCE_END.search(window)
        window = window[:end.start()] if end else window
        next_salary = _NEXT_SALARY.search(window)
        if next_salary:
            window = window[:next_salary.start()]
        for money in _MONEY.finditer(window):
            if money.group(1):
                return int(money.group(1).replace('.', ''))
            value = round(float(money.group(2).replace(',', '.')) * 1_000_000)
            if 1_000_000 <= value <= 500_000_000:
                return value
    return None


def leave_days(text: str) -> int | None:
    """Số ngày nghỉ người hỏi nêu, ví dụ "nghỉ 5 ngày"."""
    match = _DAYS.search(text)
    return int(match.group(1)) if match else None


def vnd(amount: float) -> str:
    """Viết số tiền làm tròn đến đồng, dấu chấm nghìn: 2333333.33 → "2.333.333 đồng"."""
    return f'{int(amount + 0.5):,}'.replace(',', '.') + ' đồng'
