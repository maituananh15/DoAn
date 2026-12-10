"""Số tháng và mức hưởng trợ cấp thất nghiệp theo Điều 39 Luật Việc làm số 74/2025/QH15.

Gemini hay tính sai số tháng hưởng (ví dụ đóng 24 tháng nói thành 2 tháng); module này tính
đúng theo công thức trong luật rồi đưa kết quả vào ngữ cảnh, giống tuổi nghỉ hưu.
"""
import calendar
import re
from datetime import date

from money import salary_vnd, vnd
from paid_time import paid_months
from spoken_quantities import END_EVENT, date_is_bound

_TOPIC = re.compile(r'thất nghiệp|\bbhtn\b', re.I)
# Hỏi tiền tối đa ("tối đa được bao nhiêu tiền"), không phải thời gian hưởng tối đa (T041).
_CAP = re.compile(r'tối đa[^.?!]*(?:tiền|mức hưởng)|(?:tiền|mức hưởng)[^.?!]*tối đa', re.I)
_CONTRIBUTION_ASK = re.compile(r'trừ vào lương|bị trừ|phải đóng|tiền đóng|mức đóng|đóng (?:là |hết )?bao nhiêu|'
                               r'người lao động đóng|công ty đóng|doanh nghiệp đóng', re.I)
_RATE = ('Theo khoản 1 Điều 39 Luật Việc làm số 74/2025/QH15, trợ cấp thất nghiệp hằng tháng bằng 60% bình quân lương đóng. '
         'Bình quân này tính theo tiền lương tháng đóng bảo hiểm thất nghiệp của 06 tháng gần nhất. '
         'Mức hưởng tối đa không quá 05 lần mức lương tối thiểu vùng.')
_NEXT_STEPS = ('Theo điểm c khoản 1 Điều 38 Luật Việc làm số 74/2025/QH15, hồ sơ hưởng trợ cấp thất nghiệp phải nộp đủ trong 03 tháng. '
               'Thời hạn này tính từ ngày chấm dứt hợp đồng lao động. '
               'Theo Điều 16 Nghị định số 374/2025/NĐ-CP, hồ sơ nộp tại tổ chức dịch vụ việc làm công. '
               'Hồ sơ được xem xét trong 15 ngày làm việc kể từ ngày nhận đủ. '
               'Theo khoản 3 Điều 39 Luật Việc làm này, thời điểm hưởng là ngày làm việc thứ 11 kể từ ngày nộp đủ hồ sơ. '
               'Theo Điều 40 Luật này, hằng tháng phải thông báo tìm kiếm việc làm cho tổ chức dịch vụ việc làm công nơi đang hưởng.')
# "nghỉ việc ngày 30/4", "nghỉ 28/02/2026", "chấm dứt hợp đồng từ 15/3/2026"; nghỉ thai sản/phép/ốm không tính.
_QUIT_DATE = re.compile(rf'\b(?:{END_EVENT})\s+(?:(?:kể từ|từ|vào|hôm|ngày|đúng|là)\s+)*'
                        r'(\d{1,2})/(\d{1,2})(?:/((?:19|20)\d{2}))?\b', re.I)


def benefit_months(paid_months: int) -> int:
    """Khoản 2 Điều 39: đủ 12–36 tháng hưởng 3 tháng, mỗi 12 tháng thêm 1 tháng, tối đa 12 tháng."""
    if paid_months < 12:
        return 0
    return min(3 + max(0, paid_months - 36) // 12, 12)


def _add_months(year: int, month: int, day: int, months: int) -> tuple[int, int, int]:
    total = month - 1 + months
    year, month = year + total // 12, total % 12 + 1
    return year, month, min(day, calendar.monthrange(year, month)[1])


def _deadline(text: str, today: date | None) -> str | None:
    """Hạn nộp hồ sơ: 03 tháng kể từ ngày chấm dứt hợp đồng (điểm c khoản 1 Điều 38 Luật Việc làm 2025)."""
    match = _QUIT_DATE.search(text)
    if not match or date_is_bound(text, match.start(1), match.end()):
        return None
    day, month = int(match.group(1)), int(match.group(2))
    year = int(match.group(3)) if match.group(3) else None
    # Năm không nêu thì chỉ tính ngày/tháng (dùng năm nhuận để 29/2 không lỗi), không kết luận đã quá hạn.
    try:
        date(year or 2024, month, day)
    except ValueError:
        return None
    end_year, end_month, end_day = _add_months(year or 2024, month, day, 3)
    when = f'{end_day}/{end_month}' + (f'/{end_year}' if year else '')
    sentence = ('Theo điểm c khoản 1 Điều 38 Luật Việc làm số 74/2025/QH15, hồ sơ hưởng trợ cấp thất nghiệp phải nộp '
                'trong 03 tháng. Thời hạn này tính từ ngày chấm dứt hợp đồng lao động. '
                f'Như vậy, nghỉ việc ngày {day}/{month}{f"/{year}" if year else ""} thì nộp đến hết ngày {when}. '
                'Mốc tính là ngày chấm dứt hợp đồng lao động, không phải ngày nhận quyết định thôi việc.')
    if year and today and date(end_year, end_month, end_day) < today:
        sentence += f' Tính đến ngày {today.day}/{today.month}/{today.year} thì thời hạn này đã qua.'
    return sentence


def unemployment_fact(text: str, today: date | None = None) -> str | None:
    """Dòng dữ kiện tính sẵn cho câu hỏi về thời gian/mức hưởng trợ cấp thất nghiệp; None nếu không tính được."""
    if not _TOPIC.search(text):
        return None
    parts = []
    paid = paid_months(text)
    months = 0
    if paid is not None:
        months = benefit_months(paid)
        if months:
            parts.append('Theo khoản 2 Điều 39 Luật Việc làm số 74/2025/QH15, đóng từ đủ 12 tháng đến đủ 36 tháng được hưởng 3 tháng trợ cấp thất nghiệp. '
                         'Sau đó cứ đủ thêm 12 tháng đóng được hưởng thêm 1 tháng. Tối đa là 12 tháng. '
                         f'Như vậy, đóng bảo hiểm thất nghiệp {paid} tháng thì được hưởng {months} tháng trợ cấp thất nghiệp, nếu đủ điều kiện hưởng tại Điều 38. '
                         'Các điều kiện gồm chấm dứt hợp đồng đúng luật, nộp hồ sơ đúng hạn, chưa có việc làm.')
        else:
            parts.append('Theo Điều 38 Luật Việc làm số 74/2025/QH15, người lao động phải đóng bảo hiểm thất nghiệp từ '
                         'đủ 12 tháng trở lên mới đủ điều kiện hưởng trợ cấp thất nghiệp. '
                         f'Như vậy, đóng bảo hiểm thất nghiệp {paid} tháng là chưa đủ 12 tháng nên chưa đủ điều kiện '
                         'hưởng trợ cấp thất nghiệp.')
    # "BHTN trừ vào lương bao nhiêu", "phần người lao động phải đóng" hỏi tiền đóng, không hỏi tiền hưởng (tầng A 29/11).
    salary = salary_vnd(text) if not _CONTRIBUTION_ASK.search(text) else None
    if salary:
        conclusion = 'Ngoài ra,' if paid is not None else 'Như vậy,'
        parts.append((_RATE.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else _RATE) + f' {conclusion} với bình quân lương đóng {vnd(salary)}, mức hưởng mỗi tháng là {vnd(salary * 0.6)}. '
                     'Bình quân này tính theo 06 tháng đóng bảo hiểm thất nghiệp gần nhất. Mức này không quá '
                     '05 lần mức lương tối thiểu vùng.')
    if _CAP.search(text) and not salary:
        parts.append(_RATE.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else _RATE)
    deadline = _deadline(text, today)
    if deadline:
        if any('Như vậy,' in part for part in parts):
            deadline = deadline.replace('Như vậy,', 'Ngoài ra,')
        parts.append(deadline.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else deadline)
    if not parts:
        return None
    # Người hỏi đủ điều kiện về thời gian đóng hoặc hỏi tiền hưởng thì chắc chắn hỏi tiếp nộp ở đâu, hạn nào, khi nào
    # nhận tiền (tầng C MOC06, NT005, NT020; đối chiếu nguyên văn Luật 74/2025 và Nghị định 374/2025 trong kho).
    if months or (salary and not (paid is not None and not months)):
        parts.append(_NEXT_STEPS.replace('Luật Việc làm số 74/2025/QH15', 'Luật này'))
    return ' '.join(parts)
