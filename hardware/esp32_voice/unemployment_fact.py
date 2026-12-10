"""Số tháng và mức hưởng trợ cấp thất nghiệp theo Điều 39 Luật Việc làm số 74/2025/QH15.

Gemini hay tính sai số tháng hưởng (ví dụ đóng 24 tháng nói thành 2 tháng); module này tính
đúng theo công thức trong luật rồi đưa kết quả vào ngữ cảnh, giống tuổi nghỉ hưu.
"""
import calendar
import re
from datetime import date

from doc_names import document_name
from money import salary_vnd, vnd
from paid_time import paid_durations, paid_months
from spoken_quantities import END_EVENT, date_is_bound, date_mentions, duration_mentions, normalize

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


# Chỉ gắn một thời lượng với BHTN khi tên bảo hiểm đi cùng con số.
_BHTN = r'(?:bảo hiểm thất nghiệp|bhtn)'
_BHTN_BEFORE = re.compile(rf'\b(?:{_BHTN}|(?:đóng|tham gia) thất nghiệp)(?:\s+(?:đã|đóng|được|đủ|là|trong|thêm|tổng cộng))*\s*$')
_BHTN_AFTER = re.compile(rf'\s+(?:đóng\s+)?{_BHTN}\b')
_RECEIVING = re.compile(r'\b(?:hưởng|nhận|lĩnh|trợ cấp)(?:\s+trợ cấp)?\s*$')
_UNCONFIRMED_PERIOD = re.compile(
    r'\b(?:chưa|không|thiếu|cần|phải|sắp|sẽ|dự kiến|dự định|muốn)\b')
_CLAUSE_BREAK = re.compile(r'[;?!]|[.,](?!\d)|\b(?:nhưng|sau đó|và)\b')
_SUCCESSIVE = re.compile(r'\b(?:sau đó|tiếp đó|kế tiếp|tiếp theo|đóng (?:tiếp|thêm))\b')
_UNUSED_TOTAL = re.compile(
    rf'\b(?:tổng(?: số tháng| thời gian)?(?: đã)? đóng\s+{_BHTN}\s+(?:còn lại|chưa hưởng)|'
    rf'tổng thời gian (?:đóng )?(?:{_BHTN} )?còn được (?:tính|sử dụng))'
    r'(?:\s+(?:đã |tính |gồm )?(?:cả )?(?:số tháng )?bảo lưu)?(?:\s+(?:là|được|còn))*\s*:?\s*$')
_PAST_BENEFIT = re.compile(
    rf'\b(?:đã|từng|vừa) (?:được )?(?:hưởng|nhận|lĩnh|lãnh)'
    rf'(?:\s+\d+\s+(?:tháng|năm))?\s+(?:trợ cấp(?:\s+thất nghiệp)?|{_BHTN}|thất nghiệp)\b')
_NEGATED_EVENT = re.compile(r'\b(?:chưa|không|chẳng)(?: hề| bao giờ| phải(?: là)?)?\s*$')
_OTHER_SCHEME = re.compile(r'\b(?:bảo hiểm (?:xã hội|y tế|tự nguyện)|bhxh|bhyt)\b')
_LAST_PAYMENT = re.compile(rf'\b(?:tháng (?:cuối(?: cùng)? (?:(?:tôi|em|mình) )?đóng|đóng (?:{_BHTN} )?cuối(?: cùng)?)|'
                           rf'đóng (?:{_BHTN} )?lần cuối)(?:\s+{_BHTN})?\b')
_REGION = re.compile(r'\bvùng\s+(iv|iii|ii|i|[1-4])\b')
_WORK_LINK = re.compile(r'(?:[\s,:]|(?:là|ở|tại|vào|tháng|ngày|thuộc|nơi làm việc|nơi đóng|'
                        r'địa bàn|công ty|làm việc|tôi)\b)*')


def _unemployment_periods(words):
    explicit, implicit = [], []
    paid = set(paid_durations(words)) if not _OTHER_SCHEME.search(words) else set()
    for duration in duration_mentions(words):
        before = words[:duration.start]
        after = words[duration.end:]
        clause = _CLAUSE_BREAK.split(before)[-1]
        label = _BHTN_BEFORE.search(before)
        if (_UNCONFIRMED_PERIOD.search(clause) or re.match(r'\s+(?:sắp )?tới\b', after)
                or _RECEIVING.search(before[:label.start()] if label else before)):
            continue
        if label or _BHTN_AFTER.match(after):
            explicit.append(duration)
        elif duration in paid:
            implicit.append(duration)
    if not explicit:
        return implicit
    # Sau một đợt đóng BHTN, "sau đó đóng thêm …" có thể lược tên bảo hiểm.
    selected = []
    for period in sorted(explicit + implicit, key=lambda p: p.start):
        if period in explicit or (selected and _SUCCESSIVE.search(words[selected[-1].end:period.start])):
            selected.append(period)
    return selected


def _total_months(words, periods):
    if not periods:
        return None
    totals = [p for p in periods if re.search(r'\b(?:tổng cộng|tổng thời gian|cộng dồn)\b[^.,;?!\d]*$', words[:p.start])]
    if len(periods) == 1:
        value = periods[0].value
    elif len(totals) == 1:
        value = totals[0].value
    elif all(_SUCCESSIVE.search(words[a.end:b.start]) for a, b in zip(periods, periods[1:])):
        value = sum(p.value for p in periods)
    else:
        return None
    return int(value) if value == value.to_integral_value() else None


def _monthly_amount(text, salary, today):
    raw = (salary * 60 + 50) // 100
    words = normalize(text)
    for last in _LAST_PAYMENT.finditer(words):
        # Kỳ đóng và vùng phải cùng nói về lần đóng cuối.
        clause = re.split(r'[;?!]|\.(?!\d)', words[last.end():], maxsplit=1)[0]
        months = [m for m in date_mentions(clause, today) if len(m.value) >= 7
                  and not date_is_bound(clause, m.start, m.end)]
        regions = list(_REGION.finditer(clause))
        if len(months) != 1 or len(regions) != 1:
            continue
        month, region = months[0], regions[0]
        # Bỏ hai giá trị đã nhận rồi kiểm phần nối để loại vùng cư trú hay kỳ nộp hồ sơ.
        spans = sorted([(month.start, month.end), region.span()])
        before = clause[:spans[0][0]]
        between = clause[spans[0][1]:spans[1][0]]
        if not all(_WORK_LINK.fullmatch(part) for part in (before, between)):
            continue
        # Vị ngữ sau tên vùng có thể xác định đây là nơi ở, kể cả khi kỳ đóng đứng ngay trước.
        tail = clause[region.end():].lstrip(' ,') if region.start() > month.start else ''
        if (re.match(r'(?:là|chỉ|mới|không|nơi|quê|cư trú|thường trú|tạm trú)\b', tail)
                and not re.match(r'(?:là )?nơi (?:tôi |em |mình )?(?:làm việc|đóng)\b', tail)):
            continue
        code = region[1]
        if code.isdigit():
            code = ('i', 'ii', 'iii', 'iv')[int(code) - 1]
        # Legacy vẫn khởi động độc lập. Chỉ đường tính có đủ kỳ và vùng mới cần bảng lương.
        try:
            from legal_calc.params import NoAuthority, POLICY
        except (ModuleNotFoundError, FileNotFoundError):
            break
        at = date.fromisoformat(month.value[:7] + '-01')
        try:
            wage = POLICY.resolve('min_wage_' + code, at)
            rule = POLICY.resolve('unemployment_amount', at)
        except NoAuthority:
            break
        source = wage.sources[0]
        name = document_name(source.path.rsplit('/', 1)[-1])
        cap = wage.value * rule.value['cap']
        return (f'lương tối thiểu vùng {code.upper()} tháng {at.month}/{at.year} là {vnd(wage.value)} '
                f'theo khoản 1 Điều {source.article} {name}. '
                f'Trần trợ cấp là {vnd(cap)}. Nếu {vnd(salary)} là bình quân lương đóng của 06 tháng gần nhất '
                f'và đủ điều kiện hưởng, mức hưởng mỗi tháng là {vnd(min(raw, cap))}.')
    return (f'nếu {vnd(salary)} là bình quân lương của 06 tháng đóng gần nhất, số tiền trước khi áp trần là {vnd(raw)}. '
            'Mức thực hưởng bị giới hạn ở 05 lần mức lương tối thiểu vùng tại tháng cuối cùng đóng bảo hiểm thất nghiệp. '
            'Cần đối chiếu mức lương vùng của tháng đóng cuối để chốt số tiền.')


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
    words = normalize(text)
    periods = _unemployment_periods(words)
    paid = _total_months(words, periods)
    months = 0
    previous_award = any(not _NEGATED_EVENT.search(words[:m.start()]) for m in _PAST_BENEFIT.finditer(words))
    if previous_award:
        unused = [p for p in duration_mentions(words) if _UNUSED_TOTAL.search(words[:p.start])]
        available = _total_months(words, unused)
        if available is not None:
            paid = available
    if previous_award and available is None:
        declared = f'Người hỏi nêu đã đóng bảo hiểm thất nghiệp {paid} tháng. ' if paid is not None else ''
        parts.append('Theo khoản 1 và khoản 2 Điều 35 Luật Việc làm số 74/2025/QH15, thời gian đã dùng để hưởng trợ cấp không tính lại. '
                     + declared + 'Cần biết số tháng đóng từ sau lần hưởng trước và số tháng còn được bảo lưu để tính lượt này.')
    elif paid is not None:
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
    elif len(periods) > 1:
        parts.append('Cần xác nhận các đợt đóng có nối tiếp nhau hay số tháng đã nêu là tổng thời gian đóng bảo hiểm thất nghiệp.')
    # "BHTN trừ vào lương bao nhiêu", "phần người lao động phải đóng" hỏi tiền đóng, không hỏi tiền hưởng (tầng A 29/11).
    salary = salary_vnd(text) if not _CONTRIBUTION_ASK.search(text) else None
    if salary:
        conclusion = 'Ngoài ra,' if paid is not None else 'Như vậy,'
        rule = _RATE.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else _RATE
        parts.append(f'{rule} {conclusion} ' + _monthly_amount(text, salary, today))
    if _CAP.search(text) and not salary:
        parts.append(_RATE.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else _RATE)
    deadline = _deadline(text, today)
    if deadline:
        if any('Như vậy,' in part for part in parts):
            deadline = deadline.replace('Như vậy,', 'Ngoài ra,')
        parts.append(deadline.replace('Luật Việc làm số 74/2025/QH15', 'Luật này') if parts else deadline)
    if not parts:
        if _OTHER_SCHEME.search(normalize(text)) and paid_months(text) is not None:
            return ('Theo khoản 2 Điều 39 Luật Việc làm số 74/2025/QH15, thời gian hưởng tính theo số tháng đóng bảo hiểm thất nghiệp. '
                    'Cần biết riêng số tháng đã đóng bảo hiểm thất nghiệp để tính thời gian hưởng.')
        return None
    # Người hỏi đủ điều kiện về thời gian đóng hoặc hỏi tiền hưởng thì chắc chắn hỏi tiếp nộp ở đâu, hạn nào, khi nào
    # nhận tiền (tầng C MOC06, NT005, NT020; đối chiếu nguyên văn Luật 74/2025 và Nghị định 374/2025 trong kho).
    if months or (salary and not (paid is not None and not months)):
        parts.append(_NEXT_STEPS.replace('Luật Việc làm số 74/2025/QH15', 'Luật này'))
    return ' '.join(parts)
