"""Đối chiếu các đại lượng cùng đơn vị, giữ vị trí trong câu đã chuẩn hóa."""
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from asr_fix import fix_terms, spoken_integer, spoken_numbers


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    value: Decimal | str


_DIGIT = r'(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín)'
_WORD = rf'(?:{_DIGIT}|mười|mươi|trăm|linh|lẻ|nghìn|ngàn)'
_CARDINAL = rf'(?:\d+|{_WORD}(?:\s+{_WORD})*)'
_YEAR = rf'(?:\d{{4}}|(?:một|hai)\s+(?:nghìn|ngàn)(?:\s+{_WORD})*|(?:{_DIGIT}\s+){{3}}{_DIGIT})'
_SPOKEN_DATE = re.compile(
    rf'\b(?:(?:(?:ngày\s+)?(?:mùng|mồng)|ngày)\s+(?P<day>{_CARDINAL})\s+)?'
    rf'tháng\s+(?P<month>{_CARDINAL})\s+năm\s+(?P<year>{_YEAR})\b')
_SPOKEN_DECIMAL = re.compile(rf'\b({_CARDINAL})\s+phẩy\s+({_DIGIT}(?:\s+{_DIGIT})*|\d+)\b')
_SINGLE = re.compile(rf'\b({_DIGIT})(?=\s+(?:năm|tháng|ngày|tuần|tuổi|điểm|con|bé|lần|phần trăm)\b)')
_AMOUNT = r'\d+(?:[.,]\d+)?'
_LEFT = r'(?<!\w)(?<!\d[.,/])(?<!/)'
_RIGHT = r'(?!\w|[.,/]\d)'
_GROUPED = r'\d{1,3}(?:\.\d{3})+'
_OTHER_UNIT = re.compile(r'\s*(?:người|nhân viên|hộ|bộ|hồ sơ|tuổi|năm|tháng|tuần|ngày|điểm|lần|bé|con|chiếc)\b')
_CURRENCY = re.compile(r'\s*(?:đồng|vnd|đ|triệu|nghìn|ngàn)\b')
_MONEY = re.compile(
    _LEFT + rf'(?:(?P<scale>{_AMOUNT})\s*(?P<unit>triệu|tr|củ|nghìn|ngàn)'
    rf'(?:(?P<tail>\d{{1,3}})|\s+(?P<remainder>{_GROUPED}|\d+(?=\s*(?:đồng|vnd|đ)\b))'
    r'|\s+(?P<thousands>\d{1,3})\s*(?:nghìn|ngàn)|\s+(?P<half>rưỡi))?'
    r'(?:\s*(?:đồng|vnd|đ))?'
    rf'|(?P<grouped>{_GROUPED})(?:\s*(?:đồng|vnd|đ))?'
    r'|(?P<dong>\d+)\s*(?:đồng|vnd|đ))' + _RIGHT)
_DURATION = re.compile(
    _LEFT + rf'(?:(?P<years>{_AMOUNT})\s*(?P<unit>năm|tuổi)\b'
    rf'(?:\s+(?P<half>rưỡi)|(?:\s+và)?\s+(?P<extra>\d+)\s*tháng\b)?'
    rf'|(?P<months>{_AMOUNT})\s*tháng\b(?:\s+tuổi\b)?)')
_UNITS = {
    'contribution_years': r'năm',
    'years': r'tuổi', 'days': r'ngày(?:\s+(?:công|làm việc))?', 'weeks': r'tuần',
    'percent': r'%|phần trăm', 'points': r'điểm', 'count': r'con|bé|người|lần|lượt|suất|thai',
}
_MEASURE = {k: re.compile(_LEFT + rf'({_AMOUNT})\s*(?:{v})(?:\s+(rưỡi))?' + _RIGHT)
            for k, v in _UNITS.items()}
_ORDER = re.compile(r'\bthứ\s+(\d+|nhất|nhì)\b')
_ORDINAL_WORDS = {'nhất': 1, 'nhì': 2}
_DATE = re.compile(
    _LEFT + r'(?:(?P<compact>\d{8})|(?P<iso>\d{4}-\d{1,2}(?:-\d{1,2})?)'
    r'|(?:(?P<d>\d{1,2})[/.])?(?P<m>\d{1,2})[/.](?P<y>\d{4})'
    r'|(?P<year>\d{4})|(?P<relative>hôm nay|tháng này|năm nay))' + _RIGHT)
_INEXACT = re.compile(
    r'(?:[-−–—]|\b(?:âm|khoảng|tầm|chừng|gần|hơn|trên|dưới|từ|đến|tới|dao động|tối đa|ít nhất|'
    r'tối thiểu|nhiều nhất|xấp xỉ|không quá|chưa đến|chưa tới|chưa đủ|không đủ|không phải)'
    r'(?:\s+(?:được|đủ))?)\s*$')
_NEGATED_PAYMENT = re.compile(
    r'\b(?:không|chưa)\s+(?:từng\s+)?(?:đóng|tham gia)\b[^,;.!?\d]{0,45}$')
_DATE_BOUND = re.compile(r'\b(?:trước|sau|khoảng|xấp xỉ|chậm nhất|sớm nhất)(?:\s+(?:ngày|hôm|tháng|năm|mốc))*\s*$')
END_EVENT = (r'(?:nghỉ|nghĩ|thôi|mất) việc|chấm dứt(?: hợp đồng(?: lao động| làm việc)?| làm việc)?|'
             r'nghỉ(?=\s+(?:(?:từ|vào|ngày|hôm)\s+)*\d)')


def _decimal(text):
    return Decimal(text.replace(',', '.'))


def _spoken_date(match):
    year = match['year'].split()
    if len(year) == 4 and all(re.fullmatch(_DIGIT, word) for word in year):
        y = int(''.join(str(spoken_integer(word)) for word in year))
    else:
        y = spoken_integer(match['year'])
    m = spoken_integer(match['month'])
    d = spoken_integer(match['day']) if match['day'] else None
    if y is None or m is None or (match['day'] and d is None):
        return match[0]
    return f'{y:04}-{m:02}' + (f'-{d:02}' if d is not None else '')


def _fraction(match):
    whole = spoken_integer(match[1])
    tail = match[2] if match[2].isdigit() else ''.join(str(spoken_integer(w)) for w in match[2].split())
    return f'{whole},{tail}' if whole is not None else match[0]


def normalize(text):
    text = unicodedata.normalize('NFC', ' '.join(text.casefold().split()))
    text = _SPOKEN_DATE.sub(_spoken_date, text)
    text = _SPOKEN_DECIMAL.sub(_fraction, text)
    text = re.sub(r'\bnửa (ngày|năm|tháng)\b', r'0,5 \1', text)
    text = re.sub(r'\bcủ\b', 'triệu', text)
    text = spoken_numbers(fix_terms(text))
    text = _SINGLE.sub(lambda m: str(spoken_integer(m[1])), text)
    text = re.sub(rf'\bthứ ({_DIGIT})\b', lambda m: 'thứ ' + str(spoken_integer(m[1])), text)
    return text


def exact(text, start, end):
    before = text[:start]
    return not (_INEXACT.search(before) or _NEGATED_PAYMENT.search(before)
                or re.match(r'\s*(?:trở (?:lên|xuống)|đổ (?:lại|lên)|(?:[-−–—]|đến|tới)\s*\d)', text[end:]))


def date_is_bound(text, start, end):
    before, after = text[:start].casefold(), text[end:].casefold()
    return bool(_DATE_BOUND.search(before)
                or re.match(r'\s*(?:[-–—]|đến|tới)\s*(?:(?:ngày|tháng|năm)\s+)?\d', after)
                or re.search(r'\d\s*(?:[-–—]|đến|tới)\s*(?:(?:ngày|tháng|năm)\s+)?$', before))


def has_duration(text):
    return _DURATION.search(text) is not None


def money_mentions(text):
    for m in _MONEY.finditer(text):
        explicit_currency = re.search(r'(?:đồng|vnd|đ)$', m[0])
        if not exact(text, *m.span()) or (not explicit_currency and _OTHER_UNIT.match(text, m.end())):
            continue
        if m['scale']:
            unit = 1000 if m['unit'] in ('ngàn', 'nghìn') else 1_000_000
            value = _decimal(m['scale']) * unit
            if m['tail']:
                value += Decimal('0.' + m['tail']) * unit
            elif m['remainder']:
                remainder = int(m['remainder'].replace('.', ''))
                if remainder >= unit:
                    continue
                value += remainder
            elif m['thousands']:
                if unit != 1_000_000:
                    continue
                value += int(m['thousands']) * 1000
            elif m['half']:
                value += unit // 2
        else:
            value = Decimal((m['grouped'] or m['dong']).replace('.', ''))
        if value == value.to_integral_value():
            yield Mention(*m.span(), value)


def duration_mentions(text, *, age=False):
    for m in _DURATION.finditer(text):
        if 'tuổi' in m[0] and not age:
            continue
        if not exact(text, *m.span()) or re.match(r'\s*(?:cuối|gần (?:nhất|đây)|liền (?:kề|trước))\b', text[m.end():]):
            continue
        if re.search(r'\btháng\s*$', text[:m.start()]):
            continue
        value = _decimal(m['months']) if m['months'] else (
            _decimal(m['years']) * 12 + (6 if m['half'] else int(m['extra'] or 0)))
        yield Mention(*m.span(), value)


def date_mentions(text, today):
    for m in _DATE.finditer(text):
        if m['relative']:
            if today is None:
                continue
            n = {'hôm nay': 10, 'tháng này': 7, 'năm nay': 4}[m['relative']]
            value = today.isoformat()[:n]
        elif m['compact']:
            if _CURRENCY.match(text, m.end()) or _OTHER_UNIT.match(text, m.end()):
                continue
            raw = m['compact']
            value = f'{raw[4:]}-{raw[2:4]}-{raw[:2]}'
        elif m['iso']:
            values = [int(v) for v in m['iso'].split('-')]
            value = f'{values[0]:04}-{values[1]:02}'
            if len(values) == 3:
                value += f'-{values[2]:02}'
        elif m['y']:
            value = f"{m['y']}-{int(m['m']):02}" + (f"-{int(m['d']):02}" if m['d'] else '')
        else:
            value = m['year']
        try:
            date.fromisoformat((value + '-01-01')[:10] if len(value) < 10 else value)
        except ValueError:
            continue
        yield Mention(*m.span(), value)


def quantity_mentions(text, unit, today=None):
    if unit == 'date':
        yield from date_mentions(text, today)
    elif unit == 'money':
        yield from money_mentions(text)
    elif unit in ('months', 'age_months'):
        yield from duration_mentions(text, age=unit == 'age_months')
    elif unit == 'ordinal':
        for m in _ORDER.finditer(text):
            if exact(text, *m.span()):
                yield Mention(*m.span(), Decimal(_ORDINAL_WORDS.get(m[1], m[1])))
    else:
        for m in _MEASURE[unit].finditer(text):
            if exact(text, *m.span()) and not re.search(r'\bthứ\s*$', text[:m.start()]):
                yield Mention(*m.span(), _decimal(m[1]) + (Decimal('0.5') if m[2] else 0))
