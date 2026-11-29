"""Dữ kiện nêu sẵn về chế độ ốm đau: mức hưởng (Điều 45) và dưỡng sức sau ốm đau (Điều 46 Luật BHXH 2024).

Chẩn đoán 28/11/2026: Gemini lấy mức 50/55/65% (bệnh dài ngày) cho ốm đau thông thường; dưỡng sức tính theo đợt mổ
trước đó thay vì lần nghỉ cuối cùng (khoản 2 Điều 7 Thông tư 12/2025/TT-BNV).
"""
import re

from money import leave_days, salary_vnd, vnd
from paid_time import paid_months

LAW = 'Luật Bảo hiểm xã hội số 41/2024/QH15'

_SICK = re.compile(r'ốm đau|nghỉ ốm|bị ốm|ốm\b', re.I)
# M05 (29/11): "bị sốt xuất huyết nghỉ 5 ngày có giấy bác sĩ, lương đóng 7 triệu" là ốm đau dù không có chữ "ốm".
_ILLNESS = re.compile(r'bị sốt|sốt xuất huyết|bị bệnh|bị cúm|giấy bác sĩ|giấy nghỉ ốm|giấy chứng nhận nghỉ việc', re.I)
_OFF_WITH_PAY = re.compile(r'\bnghỉ\b.*\blương\b|\blương\b.*\bnghỉ\b', re.I)
_RECOVERY = re.compile(r'dưỡng sức|phục hồi sức', re.I)
_HEAVY = re.compile(r'nặng nhọc|độc hại|nguy hiểm|đặc biệt khó khăn', re.I)
_NEGATED_HEAVY = re.compile(r'(?:không|chưa)\s+(?:làm\s+)?(?:nghề\s+|công việc\s+)?'
                            r'(?:nặng nhọc|độc hại|nguy hiểm)(?:\s*(?:,|và)?\s*(?:độc hại|nguy hiểm))*', re.I)
_BIRTH = re.compile(r'sau sinh|sinh con|thai sản|sảy thai|sẩy thai|phá thai|\bsinh\b', re.I)
# Tầng A24: "được bao nhiêu ngày" là hỏi số ngày, không phải hỏi tiền.
_RATE_ASK = re.compile(r'tỷ lệ|tỉ lệ|phần trăm|%|bao nhiêu tiền|mức hưởng|hưởng bao nhiêu(?!\s*ng[aà]y)|được bao nhiêu(?!\s*ng[aà]y)|mỗi ngày|một ngày|'
                       r'cách tính|tính thế nào|tính như thế nào|tính ra sao|bao nhiêu lương', re.I)
_DAYS_ASK = re.compile(r'số ngày[^.?!,;]{0,20}tối đa|tối đa\s+(?:\d+\s*)?ngày|mấy ng[aà]y|(?<!chia )bao nhiêu ng[aà]y', re.I)
# Tầng A24: nghỉ chăm con ốm là chế độ khác (Điều 44), không dùng hạn ngày của người lao động ốm.
_CHILD_SICK = re.compile(r'\bcon\b[^.?!]{0,30}(?:ốm|bệnh)|chăm (?:con|bé|cháu)|con (?:dưới|từ) \d+ tuổi', re.I)
_FILING_ASK = re.compile(r'hồ sơ|thủ tục|\bnộp\b|giấy tờ', re.I)
_NORMAL_WORK = re.compile(r'(?:điều kiện|công việc|làm việc) bình thường', re.I)
_BHYT = re.compile(r'bhyt|bảo hiểm y tế|khám', re.I)
_LONG_SICKNESS = re.compile(r'bệnh (?:cần chữa trị )?dài ngày|chữa trị dài ngày', re.I)
_EXHAUSTED = re.compile(r'(?<!chưa )(?<!không )hết (?:thời )?hạn (?:hưởng|ốm đau)', re.I)
_VOLUNTARY_ONLY = re.compile(r'chỉ (?:có )?(?:đóng|tham gia)\s+(?:bhxh|bảo hiểm xã hội)\s+tự nguyện', re.I)
# C14 M6-11a: câu viết lại "Người tham gia bảo hiểm xã hội tự nguyện ..." không có chữ "chỉ"; không nhắc bắt buộc,
# công ty hay hợp đồng thì cũng là người chỉ đóng tự nguyện.
_VOLUNTARY = re.compile(r'(?:đóng|tham gia)\s+(?:bhxh|bảo hiểm xã hội)\s+tự nguyện', re.I)
_COMPULSORY = re.compile(r'bắt buộc|công ty|\bcty\b|hợp đồng lao động|doanh nghiệp|cơ quan', re.I)


def sickness_rate_fact(text: str) -> str | None:
    """Mức trợ cấp ốm đau: 75% (thông thường), 65/55/50% (bệnh dài ngày sau thời hạn), một ngày chia 24."""
    sick = _SICK.search(text) or (_ILLNESS.search(text) and _OFF_WITH_PAY.search(text))
    if not (sick and (_RATE_ASK.search(text) or _DAYS_ASK.search(text))) or _RECOVERY.search(text) or _BHYT.search(text):
        return None
    if _CHILD_SICK.search(text) and not _RATE_ASK.search(text):
        return None
    if _VOLUNTARY_ONLY.search(text) or (_VOLUNTARY.search(text) and not _COMPULSORY.search(text)):
        return (f'Theo khoản 3 Điều 4 {LAW}, bảo hiểm xã hội tự nguyện có các chế độ trợ cấp thai sản, hưu trí, '
                'tử tuất. Còn có bảo hiểm tai nạn lao động theo pháp luật về an toàn, vệ sinh lao động. Như vậy, bảo hiểm '
                'xã hội tự nguyện không có chế độ ốm đau. Người chỉ đóng bảo hiểm xã hội tự nguyện không được tính '
                'trợ cấp ốm đau từ khoản đóng này.')
    extended = bool(_LONG_SICKNESS.search(text) and _EXHAUSTED.search(text))
    if not _RATE_ASK.search(text):
        # Hạn năm ở khoản 1 Điều 43 không phải hạn của bệnh dài ngày đã hết thời gian hưởng thông thường.
        if extended:
            return None
        rule, limit = _sickness_limits(text)
        return f'{rule}{_sickness_filing(text)} Như vậy, {limit}.'
    if extended:
        paid = paid_months(text)
        if paid is None:
            rates = ('65% nếu đã đóng bảo hiểm xã hội bắt buộc từ đủ 30 năm trở lên. '
                     'Mức 55% áp dụng nếu từ đủ 15 năm đến dưới 30 năm. Mức 50% áp dụng nếu dưới 15 năm')
        else:
            rate, band = ((50, 'dưới 15 năm') if paid < 15 * 12 else
                          (55, 'từ đủ 15 năm đến dưới 30 năm') if paid < 30 * 12 else
                          (65, 'từ đủ 30 năm trở lên'))
            rates = f'{rate}% nếu đã đóng bảo hiểm xã hội bắt buộc {band}'
        rule = (f'Theo khoản 3 Điều 45 {LAW}, bệnh cần chữa trị dài ngày được hưởng tiếp sau khi hết thời hạn hưởng thông thường. '
                f'Điều kiện là vẫn tiếp tục điều trị. Mức hưởng là {rates}')
        verdict = f'người bệnh dài ngày vẫn tiếp tục điều trị sau khi hết thời hạn hưởng thông thường được hưởng tiếp. Mức hưởng là {rates}'
    else:
        rule = (f'Theo khoản 2 Điều 45 {LAW}, trợ cấp ốm đau thông thường bằng 75% tiền lương làm căn cứ đóng bảo hiểm xã hội. '
                'Theo khoản 1 Điều 45 Luật này, dùng tiền lương của tháng gần nhất trước tháng nghỉ việc')
        verdict = 'ốm đau thông thường được hưởng 75% tiền lương tháng đóng bảo hiểm xã hội gần nhất'
    rule += ('. Theo khoản 5 Điều 45 Luật này, mức hưởng một ngày bằng mức hưởng theo tháng chia cho 24 ngày. '
             'Nghỉ dưới nửa ngày tính là nửa ngày.')
    return (f'{rule} Như vậy, {verdict}. Mỗi ngày nghỉ được tính bằng mức tháng đó chia cho 24 ngày.'
            + _sickness_amount(text))


def _sickness_limits(text: str, law: str = LAW) -> tuple[str, str]:
    """Chỉ liệt kê các mức còn có thể áp dụng theo thời gian đóng và điều kiện làm việc đã biết."""
    paid = paid_months(text)
    heavy = bool(_HEAVY.search(_NEGATED_HEAVY.sub('', text)))
    normal = bool(_NORMAL_WORK.search(text) or _NEGATED_HEAVY.search(text))
    rules, limits = [], []
    for is_heavy, point, condition, days in (
            (False, 'điểm a khoản 1', 'làm việc trong điều kiện bình thường', (30, 40, 60)),
            (True, 'điểm b khoản 1', 'làm nghề, công việc nặng nhọc, độc hại, nguy hiểm thuộc danh mục hoặc ở vùng '
                                   'đặc biệt khó khăn', (40, 50, 70))):
        if (heavy and not is_heavy) or (normal and not heavy and is_heavy):
            continue
        if paid is None:
            levels = (f'{days[0]} ngày một năm nếu đã đóng dưới 15 năm. Mức {days[1]} ngày nếu từ đủ 15 năm đến dưới '
                      f'30 năm. Mức {days[2]} ngày nếu từ đủ 30 năm')
            if is_heavy:
                levels = '40, 50, 70 ngày tương ứng' if rules else levels
            limit = f'người {condition} có mức tối đa theo thời gian đóng. Mức tối đa là {levels}'
        else:
            years = paid // 12
            days_for_worker = days[0 if paid < 15 * 12 else 1 if paid < 30 * 12 else 2]
            levels = f'{days_for_worker} ngày ốm đau thông thường mỗi năm'
            limit = f'đã đóng {years} năm. Trường hợp áp dụng là {condition}. Được hưởng tối đa {levels}'
        citation = law if not rules else 'Luật này'
        rules.append(f'Theo {point} Điều 43 {citation}, số ngày nghỉ ốm đau tối đa phụ thuộc thời gian đóng. '
                     f'Áp dụng khi {condition}. Mức tối đa là {levels}.')
        limits.append(limit)
    return ' '.join(rules), '. '.join(limits)


def _sickness_filing(text: str) -> str:
    if not _FILING_ASK.search(text):
        return ''
    return (' Theo khoản 1 Điều 48, người lao động nộp hồ sơ cho người sử dụng lao động chậm nhất 45 ngày kể từ '
            'ngày trở lại làm việc.')


def _sickness_amount(text: str) -> str:
    """Có lương thì giữ tiền đã tính; chỉ thêm hạn hưởng trong năm hoặc hồ sơ khi được hỏi."""
    salary, paid = salary_vnd(text), paid_months(text)
    parts, rule = [], ''
    extended = bool(_LONG_SICKNESS.search(text) and _EXHAUSTED.search(text))
    rate = (None if paid is None else 50 if paid < 15 * 12 else 55 if paid < 30 * 12 else 65) if extended else 75
    if extended:
        if rate is None:
            parts.append('bệnh dài ngày đã hết hạn hưởng thông thường nhưng chưa đủ thông tin về thời gian đóng '
                         'bảo hiểm xã hội bắt buộc. Cần thông tin này để chọn mức 50%, 55% hay 65% và tính tiền')
        else:
            parts.append(f'bệnh dài ngày đã hết hạn hưởng thông thường, áp dụng mức {rate}% theo khoản 3 Điều 45')
    if salary is not None and rate is not None:
        daily = salary * rate / 100 / 24
        days = leave_days(text)
        condition = 'nếu đều là ngày làm việc' if extended else 'nếu đều là ngày làm việc và còn trong hạn hưởng của năm'
        total = f'nghỉ {days} ngày, {condition}, được {vnd(daily * days)}. ' if days else ''
        parts.insert(0, f'{total}mỗi ngày nghỉ được {vnd(daily)} theo lương làm căn cứ đóng tháng gần nhất '
                        f'{vnd(salary)}')
    if _DAYS_ASK.search(text) and not extended:
        rule, limit = _sickness_limits(text, law='Luật này')
        parts.append(limit)
    rule = (f' {rule}' if rule else '') + _sickness_filing(text)
    return rule + (f' Cụ thể, {". ".join(parts)}.' if parts else '')


_LAST = re.compile(r'(?:đợt|lần)\s+(?:nghỉ\s+)?(?:ốm\s+)?cuối(?:\s+cùng)?(.{0,50})', re.I)
_LAST_TYPES = (
    (re.compile(r'dài ngày', re.I), '10 ngày', 'bệnh cần chữa trị dài ngày'),
    (re.compile(r'mổ|phẫu thuật', re.I), '07 ngày', 'ốm đau do phải phẫu thuật'),
    (re.compile(r'thông thường|bình thường|cảm|sốt|ốm thường|khác', re.I), '05 ngày', 'ốm đau thông thường'),
)


def sickness_recovery_fact(text: str) -> str | None:
    """Dưỡng sức sau ốm đau: điều kiện, 10/07/05 ngày theo lần nghỉ cuối, nghỉ liên tục, 30% mức tham chiếu."""
    if not (_RECOVERY.search(text) and (_SICK.search(text) or 'bệnh' in text.lower())) or _BIRTH.search(text):
        return None
    rule = (f'Theo khoản 2 Điều 46 {LAW}, thời gian dưỡng sức sau ốm đau có các mức tối đa tùy trường hợp. '
            'Nếu sức khỏe chưa phục hồi sau ốm đau do bệnh cần chữa trị dài ngày thì tối đa 10 ngày. '
            'Nếu sau ốm đau do phải phẫu thuật thì tối đa 07 ngày. Trường hợp khác tối đa 05 ngày. '
            'Theo khoản 2 Điều 7 Thông tư số 12/2025/TT-BNV, số ngày tối đa tính theo lần nghỉ việc hưởng chế độ ốm đau cuối cùng trước khi dưỡng sức. '
            'Theo khoản 1 Điều 46 Luật này, điều kiện là đã nghỉ hưởng chế độ ốm đau từ đủ 30 ngày trở lên trong một năm. '
            'Đồng thời trong 30 ngày kể từ khi hết thời gian nghỉ ốm mà sức khỏe chưa phục hồi. '
            'Thời gian nghỉ dưỡng sức là liên tục, tính cả ngày nghỉ lễ, tết, nghỉ hằng tuần, tối đa 10 ngày trong một năm. '
            'Theo khoản 3 Điều 46 Luật này, mỗi ngày được hưởng 30% mức tham chiếu.')
    last = _LAST.search(text)
    # Lấy loại bệnh nói gần chữ "cuối" nhất: "đợt cuối là bệnh thông thường, trước đó có mổ" là 05 ngày.
    found = [] if not last else sorted(
        (match.start(), days, kind) for pattern, days, kind in _LAST_TYPES
        for match in [pattern.search(last.group(1))] if match)
    if found:
        _, days, kind = found[0]
        return (f'{rule} Như vậy, lần nghỉ ốm cuối cùng là {kind} nên được nghỉ dưỡng sức tối đa {days}. '
                'Không tính theo các đợt ốm trước đó. Số ngày cụ thể do người sử dụng lao động và công đoàn cơ sở '
                'quyết định.')
    return (f'{rule} Như vậy, nếu lần nghỉ ốm cuối cùng là bệnh cần chữa trị dài ngày thì tối đa 10 ngày. Do phẫu thuật '
            'thì tối đa 07 ngày. Ốm đau khác thì tối đa 05 ngày. Mỗi ngày hưởng 30% mức tham chiếu.')
