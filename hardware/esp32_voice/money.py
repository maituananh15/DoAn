"""Đọc mức lương, số ngày trong câu hỏi và viết số tiền để dữ kiện tính sẵn con số (câu mốc 29/11/2026)."""
import re

from spoken_quantities import money_mentions, normalize

# Khoản 13 Điều 141 Luật BHXH 2024: chưa bỏ lương cơ sở thì mức tham chiếu bằng lương cơ sở; khoản 2 Điều 3
# Nghị định 161/2026/NĐ-CP: từ 01/7/2026 lương cơ sở là 2.530.000 đồng/tháng.
REFERENCE_LEVEL = 2_530_000

_SALARY_WORD = re.compile(r'lương(?!\s+thực\s+(?:nhận|lĩnh))|c[aă]n c[uứ] (?:đóng|dong)|mức đóng', re.I)
_CONTRIBUTION_SALARY = re.compile(r'lương\s+(?:đóng|(?:làm\s+)?c[aă]n c[uứ]\s+đóng)|'
                                  r'c[aă]n c[uứ]\s+(?:đóng|dong)|mức đóng|'
                                  r'đóng\s+(?:bảo hiểm xã hội|bhxh)\b|'
                                  r'đóng(?: cho (?:tôi|em|mình))? theo mức', re.I)
_NEXT_SALARY = re.compile(r'lương|thu nhập|c[aă]n c[uứ]\s+(?:đóng|dong)|mức đóng', re.I)
_SALARY_BREAK = re.compile(r'[?!;]|[.,](?!\d)|\b(?:nhưng|còn|tiền (?:thuê|thưởng)|chi phí)\b')
_OWNER = r'(?:(?:(?:vợ|chồng|cha|bố|mẹ|con)(?: của)? )?(?:tôi|em|mình|tui))'
_NEXT_OWNER = re.compile(rf'\s*(?:(?:là )?của {_OWNER})?,?\s*(?:còn|và|nhưng) (?:của )?{_OWNER}'
                         r'(?: thì| chỉ| có| là| được)*\s*')
_DAYS = re.compile(r'nghỉ[^0-9.?!,]{0,30}?(\d{1,3})\s*ngày', re.I)


def salary_mentions(text):
    """Các khoản gắn với cụm lương trên văn bản đã chuẩn hóa, ưu tiên căn cứ đóng."""
    amounts = tuple(money_mentions(text))
    for word in [*_CONTRIBUTION_SALARY.finditer(text), *_SALARY_WORD.finditer(text)]:
        for index, amount in enumerate(amounts):
            if amount.start < word.end():
                continue
            between = text[word.end():amount.start]
            if _SALARY_BREAK.search(between) or _NEXT_SALARY.search(between):
                break
            yield amount
            for other in amounts[index + 1:]:
                if not _NEXT_OWNER.fullmatch(text[amount.end:other.start]):
                    break
                yield other
                amount = other
            break


def salary_vnd(text: str) -> int | None:
    """Mức lương trong câu, ví dụ "lương 10 triệu", "lương đóng bh 5tr", "lương 6.000.000 đồng"."""
    text = normalize(text)
    for amount in salary_mentions(text):
        if _NEXT_OWNER.match(text, amount.end):
            return None
        if 0 < amount.value <= 500_000_000:
            return int(amount.value)
    return None


def leave_days(text: str) -> int | None:
    """Số ngày nghỉ người hỏi nêu, ví dụ "nghỉ 5 ngày"."""
    match = _DAYS.search(text)
    return int(match.group(1)) if match else None


def vnd(amount: float) -> str:
    """Viết số tiền làm tròn đến đồng, dấu chấm nghìn: 2333333.33 → "2.333.333 đồng"."""
    return f'{int(amount + 0.5):,}'.replace(',', '.') + ' đồng'
