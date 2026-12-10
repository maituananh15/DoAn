"""Kiểm giá trị theo kiểu Input và căn cứ của đúng người, đúng lượt."""
import re
from dataclasses import fields, is_dataclass, MISSING
from datetime import date
from decimal import Decimal
from typing import get_args, get_origin

from asr_fix import spoken_integer
from money import salary_mentions
from paid_time import paid_durations
from spoken_quantities import END_EVENT, date_is_bound, normalize, quantity_mentions

from .dates import DateRange
from .extract_predicates import confirms_flag, confirms_no_fetal_loss
from .extract_schema import alternatives, codes_for, input_fields, unit_for


class Unconfirmed(ValueError):
    """Đúng kiểu nhưng chứng cứ chưa đủ để dùng ô này."""


# Chỉ dùng vai trò để kiểm chủ sở hữu của số. Các từ này không định tuyến bài toán.
_PERSON = re.compile(
    r'\b(?:(vợ|chồng|mẹ|bố|cha|con)(?: của)? (?:tôi|em|mình)|'
    r'(người mất|người chết|người đã mất)|'
    r'(tôi|mình|tui|(?<=của )em))\b')
_ROLES = {'vợ': 'wife', 'chồng': 'husband', 'mẹ': 'mother', 'bố': 'father',
          'cha': 'father', 'con': 'child_1'}
_PERSON_ID = re.compile(r'self|wife|husband|mother|father|deceased|(?:child|relative)_[1-9]\d*')
_CLAUSE_BREAK = re.compile(r'[;!?]|[,.](?!\d)|\b(?:và|nhưng|còn)\b')
_COUNT_SUFFIX = re.compile(r'\s*(?:người|hồ sơ|tuổi|năm|tháng|tuần|ngày|điểm|lần|bé|con)\b')
_MONEY_CONTEXT = re.compile(r'\b(?:lương|thu nhập|tiền|trợ cấp|chi phí|mức đóng|hỗ trợ|thanh toán|chi trả)\b')
_OTHER_REGIME = {'compulsory_months': 'tự nguyện', 'voluntary_months': 'bắt buộc',
                 'avg_compulsory': 'tự nguyện', 'avg_voluntary': 'bắt buộc'}
_ANSWER_UNITS = {'years': 'tuổi', 'age_months': 'tháng tuổi', 'months': 'tháng', 'days': 'ngày',
                 'money': 'đồng', 'weeks': 'tuần', 'percent': 'phần trăm', 'points': 'điểm'}
_DATE_ROLES = {
    'end_on': END_EVENT,
    'filing_on': r'nộp(?: đủ)?(?: hồ sơ| đơn)?',
    'birth': r'ngày sinh|sinh',
    'death_on': r'(?:qua đời|mất|chết|từ trần)',
    'retire_on': r'nghỉ hưu|về hưu',
    'event_date': r'sinh|đẻ|chuyển dạ|nhận (?:nuôi )?con|mang thai hộ|sảy thai|mất thai|'
                  r'thai (?:chết|mất)|khám thai|đặt vòng|triệt sản|phá thai',
}
_DATE_ROLE = re.compile('|'.join(rf'(?P<{k}>\b(?:{v})\b)' for k, v in _DATE_ROLES.items() if k != 'birth'))
_PAYMENT_LABEL = re.compile(r'\b(?:bảo lưu|bắt buộc|tự nguyện|tổng (?:cộng|thời gian đóng))\b')
_WAGE_FIELDS = {'insured_wage', 'salary_basis', 'unemployment_wage'}
_PAYMENT_FIELDS = {'total_months', 'compulsory_months', 'voluntary_months', 'total_bb', 'unapplied_months'}
_REGIONS = ('i', 'ii', 'iii', 'iv')
_REGION = re.compile(r'\b(?:vùng|khu vực)\s+(i{1,3}|iv|[1-4]|một|hai|ba|bốn|tư)\b')
_NEGATED_LABEL = re.compile(r'\b(?:không|chưa|chẳng)(?: (?:hề|có|phải|là|ở|thuộc|nằm))*\s*$')
_CORRECTION = re.compile(r'\b(?:đính chính|nói nhầm|nhớ nhầm|sửa lại|ý (?:tôi|em) là|không[,!]|nhầm[,!])')
_NEW_EPISODE = re.compile(r'\b(?:lần|đợt|kỳ) (?:sinh |nghỉ |khám |thất nghiệp )?(khác|mới|này)\b')
_MULTIPLE_BIRTH = re.compile(r'\b(?:sinh|đẻ) (đôi|3)\b')
_WIFES_BIRTH = re.compile(r'\bvợ (?:của )?(?:tôi|mình|em) (?:(?:đã|vừa|mới|sắp) )*(?:sinh|đẻ)\b', re.I)
_OWN_LEAVE = re.compile(r'(?:^|[,.!?]\s*|\bthì\s+)(?:tôi|mình|em) (?:có |sẽ )?được (?:nghỉ|hưởng|nhận)\b', re.I)
_PAYMENT_BOUNDARY = re.compile(r'[;!?]|\.(?!\d)|\b(?:thì|nhưng)\b')
_PART_OF_CAREER = re.compile(r'\b(?:riêng|trùng|trong đó|đã rút|giai đoạn|trước|sau(?! này\b)|từ năm \d{4})\b')
_RETIRE_AT_AGE = re.compile(r'\b(?:nghỉ hưu|về hưu)\s*,?\s*(?:(?:tôi|mình|em|anh|chị|đã|sẽ|ở|lúc|khi|vừa|tròn|đủ|là) )*$')


def asks_own_birth_leave(text):
    return bool(re.search(r'\bvợ (?:của )?(?:tôi|mình|em)\b', text, re.I) and _OWN_LEAVE.search(text))


def _normalized_evidence(raw):
    # Chuẩn hóa cả mảnh trích và câu đầy đủ khi từ sau “ba” nằm ngoài mảnh trích.
    return re.sub(r'\b((?:sinh|đẻ) )ba\b', r'\g<1>3', normalize(raw))


def owner(match):
    if match[1]:
        return _ROLES[match[1]]
    return 'deceased' if match[2] else 'self'


def valid_person(person):
    return isinstance(person, str) and bool(_PERSON_ID.fullmatch(person))


def _words(quote):
    return re.compile(r'(?<!\w)' + re.escape(quote) + r'(?!\w)')


class Transcript:
    def __init__(self, raw, today, pending=None, op=None):
        self.raw = raw
        self.text = _normalized_evidence(raw)
        self.today = today
        self.pending = pending
        self.op = op
        self.by_unit = {}

    def names_person(self, person):
        if person == 'self' or self.pending and self.pending.chu_the == person:
            return True
        if any(owner(m) == person for m in _PERSON.finditer(self.text)):
            return True
        if person == 'deceased':
            return bool(re.search(r'\b(?:mất|chết|qua đời)\b', self.text))
        if '_' in person:
            role, index = person.split('_')
            term = 'con' if role == 'child' else 'thân nhân'
            return bool(re.search(rf'\b{term} (?:thứ )?{index}\b', self.text))
        return any(v == person and re.search(rf'\b{k}\b', self.text) for k, v in _ROLES.items())

    def excerpt(self, quote, person, key):
        if not quote.strip() or not _words(quote).search(self.raw):
            raise Unconfirmed
        spans = list(_words(_normalized_evidence(quote)).finditer(self.text))
        if len(spans) != 1:
            raise Unconfirmed
        return Excerpt(self, spans[0], person, key)

    def mentions(self, unit):
        if unit not in self.by_unit:
            if unit == 'wage':
                mentions = salary_mentions(self.text)
            elif unit == 'paid':
                mentions = paid_durations(self.text)
            else:
                mentions = quantity_mentions(self.text, unit, self.today)
            self.by_unit[unit] = tuple(mentions)
        return self.by_unit[unit]

    def short_answer(self, start, end):
        return (re.fullmatch(r'(?:(?:dạ|vâng|là|ngày|tháng|năm)\s+)*', self.text[:start])
                and re.fullmatch(r'(?:\s+(?:ạ|thôi))?[.!?]*', self.text[end:]))

    def corrects(self, key, quote):
        """Một đề xuất sai chỉ mở lại ô cũ khi người nói thực sự đề cập đến ô ấy."""
        if self.pending and self.pending.missing_key == key:
            return True
        if not self.pending or not quote.strip():
            return False
        try:
            excerpt = self.excerpt(quote, self.pending.chu_the, key)
        except Unconfirmed:
            return False
        if not excerpt._owner_matches(excerpt.span.end(), excerpt.span.end()):
            return False
        unit = unit_for(key)
        evidence = excerpt.span[0]
        if key in _WAGE_FIELDS:
            return bool(re.search(r'\blương\b', self.text)
                        and (self.is_correction or re.search(r'\blương\b|\d', evidence)))
        if key in _PAYMENT_FIELDS and re.search(r'\b(?:đóng|bảo lưu|tham gia)\b', self.text):
            return bool(self.is_correction or re.search(r'\b(?:đóng|năm|tháng)\b', evidence))
        if not self.is_correction:
            return False
        if unit != 'count':
            return any(excerpt.span.start() <= m.start < m.end <= excerpt.span.end() for m in self.mentions(unit))
        return False

    @property
    def is_correction(self):
        return bool(_CORRECTION.search(self.text))

    def corrects_episode_date(self):
        return self.is_correction and not _NEW_EPISODE.search(self.text)

    def names_new_episode(self, previous):
        marker = _NEW_EPISODE.search(self.text)
        if not marker or self.is_correction:
            return False
        if marker[1] != 'này':
            return True
        return not any(_NEW_EPISODE.search(item.utterance.casefold()) for item in previous.evidence.values())


class Excerpt:
    def __init__(self, transcript, span, person, key):
        self.transcript = transcript
        self.span = span
        self.person = person
        self.key = key
        self.used = set()

    def pension_duration_key(self, key, proposed):
        """Xác định đây là tổng thời gian hay thời gian đóng theo một chế độ."""
        text = self.transcript.text
        clause = (_PAYMENT_BOUNDARY.split(text[:self.span.start()])[-1] + self.span[0]
                  + _PAYMENT_BOUNDARY.split(text[self.span.end():], maxsplit=1)[0])
        label = {'compulsory_months': 'bắt buộc', 'voluntary_months': 'tự nguyện'}[key]
        if label in clause:
            return key
        if (_OTHER_REGIME[key] in clause
                or _PART_OF_CAREER.search(clause)
                or len(proposed.keys() & {'compulsory_months', 'voluntary_months', 'total_months'}) != 1
                or len(set(self.transcript.mentions('paid'))) != 1):
            raise Unconfirmed
        return 'total_months'

    def _owner_matches(self, pos, end):
        if self.key in ('relatives', 'child_age_months'):
            return True
        text = self.transcript.text
        possessive = re.match(r'\s+(?:(?:là|thuộc) )?(?:của|về)\s+', text[end:])
        speaker = _PERSON.match(text, end + possessive.end()) if possessive else None
        if speaker is None:
            speakers = list(_PERSON.finditer(text, 0, pos))
            if not speakers:
                return True
            speaker = speakers[-1]
        who = owner(speaker)
        # Khi cha xin nghỉ, các ô này mô tả lần sinh của mẹ.
        if (who == 'wife' and self.transcript.op == 'maternity'
                and self.key in ('event', 'event_date', 'surgery', 'gestation_weeks', 'children_this_birth', 'fetal_losses')):
            return self.person in ('self', 'husband', 'father', 'wife')
        return who == self.person

    def _context_matches(self, key, unit, m):
        text = self.transcript.text
        before = _CLAUSE_BREAK.split(text[:m.start])[-1]
        after = _CLAUSE_BREAK.split(text[m.end:], maxsplit=1)[0]
        literal = text[m.start:m.end]
        clause = before + literal + after
        pending = self.transcript.pending
        answering_slot = bool(pending and pending.missing_key == key)
        standalone = answering_slot and self.transcript.short_answer(m.start, m.end)
        if key in _WAGE_FIELDS and not standalone and m not in self.transcript.mentions('wage'):
            return False
        if key in _PAYMENT_FIELDS and re.search(
                r'\b(?:sẽ|muốn|định|dự kiến) (?:tiếp tục |bắt đầu )?(?:đóng|tham gia)\b', before):
            return False
        if key in _PAYMENT_FIELDS and not standalone and m not in self.transcript.mentions('paid'):
            if not _PAYMENT_LABEL.search(before) or re.search(r'\b(?:hợp đồng|nghỉ|hưởng)\b', before):
                return False
        if unit in ('money', 'date') and re.fullmatch(r'\d{4}|\d{1,3}(?:\.\d{3})+', literal):
            if _COUNT_SUFFIX.match(after):
                return False
            if unit == 'money' and not answering_slot and not _MONEY_CONTEXT.search(clause):
                return False
        if unit == 'age_months' and 'tuổi' not in literal:
            if re.search(r'\b(?:đóng|tham gia|bảo lưu|công tác|làm việc)\b', clause):
                return False
            if not answering_slot and not re.search(r'\b(?:tuổi|bé|cháu|con)\b', before):
                return False
        if key == 'age_at_retirement_months' and not standalone:
            if not (_RETIRE_AT_AGE.search(text[:m.start])
                    or re.match(r'\s+(?:khi|lúc|thì|mới) (?:nghỉ hưu|về hưu)\b', after)):
                return False
        if key in _OTHER_REGIME and _OTHER_REGIME[key] in clause:
            return False
        if key == 'months_pre2014' and re.search(r'\b(?:sau|từ) (?:năm )?2014\b', clause):
            return False
        if key == 'months_since2014' and re.search(r'\btrước (?:năm )?2014\b', clause):
            return False
        if unit == 'money' and re.search(r'(?:thực (?:lĩnh|nhận|lãnh)|lương net)[^,.;!?\d]{0,25}$', before):
            return False
        if key == 'june_pension' and not standalone:
            june = re.search(r'\btháng (?:0?6|sáu)(?:[/ -](?:năm )?2026)\b', clause)
            if not june or re.search(r'\bsau (?:khi )?(?:tăng|điều chỉnh)\b', clause):
                return False
        if key.startswith('avg_') or key == 'adjusted_average':
            if not answering_slot and not re.search(
                    r'bình quân|trung bình|(?:6|sáu) tháng cuối', clause):
                return False
        if unit == 'date':
            if date_is_bound(text, m.start, m.end) or re.search(r'\b(?:luật|nghị định)\s*$', before):
                return False
            if literal.isdecimal() and len(literal) == 8 and not standalone:
                if not (re.search(r'\b(?:ngày|hôm|mốc)\s*$', before) or _DATE_ROLE.search(before)):
                    return False
                if re.search(r'\b(?:mã|số hồ sơ|số tài khoản)\b', before):
                    return False
            if key in _DATE_ROLES and not standalone:
                roles = list(_DATE_ROLE.finditer(before))
                role = roles[-1] if roles else _DATE_ROLE.search(after)
                expected = 'event_date' if key == 'birth' else key
                if role is None or role.lastgroup != expected:
                    return False
                if key == 'birth' and not re.search(r'\bsinh\b', role[0]):
                    return False
        if unit in ('months', 'years', 'age_months') and re.search(
                r'\b(?:phải đóng|yêu cầu|ngưỡng|quy định|hỏi)(?:\s+(?:đủ|tối thiểu|là))?\s*$', before):
            return False
        return True

    def confirm(self, key, unit, value):
        if key == 'children_this_birth':
            text = self.transcript.text
            for birth in _MULTIPLE_BIRTH.finditer(text, self.span.start(), self.span.end()):
                following = text[birth.end():]
                if (re.match(r'\s*(?:tuần|tháng|năm|giờ|hôm|ngày(?!\s+\d{1,2}\s*[/.-]))\b', following)
                        or _NEGATED_LABEL.search(text[:birth.start()])):
                    continue
                if value == (2 if birth[1] == 'đôi' else 3) and self._owner_matches(*birth.span()):
                    self.used.add(birth.span())
                    return
        for m in self.transcript.mentions(unit):
            if (m.value != value or not self.span.start() <= m.start < m.end <= self.span.end()
                    or (m.start, m.end) in self.used or not self._owner_matches(m.start, m.end)):
                continue
            if not self._context_matches(key, unit, m):
                continue
            self.used.add((m.start, m.end))
            return
        # "Bảy mươi ba ạ" chỉ xác nhận tuổi nếu chính câu hỏi lại đã xác định đơn vị.
        pending = self.transcript.pending
        if pending and pending.missing_key == key and unit in _ANSWER_UNITS and not self.used:
            ask = pending.question.casefold()
            reply = re.fullmatch(r'(?:dạ |vâng )?(.+?)(?: ạ)?[.!?]*', self.transcript.text)
            number = spoken_integer(self.span[0])
            if (reply and reply[1] == self.span[0] and self.span[0] != 'không' and number == value
                    and _ANSWER_UNITS[unit] in ask and not ('tháng' in ask and 'năm' in ask)):
                self.used.add(self.span.span())
                return
        raise Unconfirmed

    def check_label(self, key, value):
        if key == 'role' and self.transcript.op == 'maternity' and _WIFES_BIRTH.search(self.span[0]):
            if self.person == 'self' and value == 'father' and asks_own_birth_leave(self.transcript.text):
                return
            if self.person != 'wife' or value != 'mother':
                raise Unconfirmed
        if not self._owner_matches(self.span.end(), self.span.end()):
            raise Unconfirmed
        text = self.span[0]
        if type(value) is bool:
            if not confirms_flag(key, value, self.transcript.text, self.span, self.transcript.pending):
                raise Unconfirmed
        if key in ('sex', 'regime', 'scheme', 'last_regime'):
            labels = {'male': 'nam', 'female': 'nữ', 'both': 'nam.*nữ|nữ.*nam|hai giới',
                      'compulsory': 'bắt buộc', 'voluntary': 'tự nguyện',
                      'mixed': 'hỗn hợp|bắt buộc.*tự nguyện|tự nguyện.*bắt buộc'}
            if value not in labels or not re.search(r'\b(?:' + labels[value] + r')\b', text):
                raise Unconfirmed
        if key in ('groups', 'prior_law_groups', 'province') and str(value).casefold() not in text:
            raise Unconfirmed
        if key in ('region', 'last_region'):
            matches = [m for m in _REGION.finditer(self.transcript.text)
                       if m.start(1) < self.span.end() and self.span.start() < m.end(1)]
            if any(_NEGATED_LABEL.search(self.transcript.text[:m.start()]) for m in matches):
                raise Unconfirmed
            regions = {(_REGIONS.index(m[1]) + 1 if m[1] in _REGIONS else spoken_integer(m[1]))
                       for m in matches}
            if regions != {_REGIONS.index(value.lower()) + 1}:
                raise Unconfirmed
        if key == 'kind' and self.key == 'fetal_losses':
            required = {'in_utero': 'trong tử cung', 'in_labor': 'chuyển dạ'}
            if required[value] not in text or re.search(r'\b(?:không|chưa)\b', text):
                raise Unconfirmed


def _date(key, value, types):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}(?:-\d{2}(?:-\d{2})?)?', value):
        raise ValueError('date type')
    parts = [int(n) for n in value.split('-')]
    if len(parts) == 3:
        parsed = date(*parts)
    elif key == 'contribution_months' and len(parts) == 2:
        # C9 dùng ngày đầu tháng làm khóa sổ đóng. Không dùng quy ước này cho ngày sự kiện.
        parsed = date(*parts, 1)
    elif DateRange not in types:
        raise Unconfirmed
    else:
        parsed = DateRange.year(*parts) if len(parts) == 1 else DateRange.month(*parts)
    return parsed


def _object(cls, value, op):
    hints = input_fields(cls)
    required = {f.name for f in fields(cls) if f.default is MISSING and f.default_factory is MISSING}
    if value.keys() - hints.keys() - {'trich_dan'} or not required.issubset(value):
        raise ValueError('nested fields')
    if 'trich_dan' in value and not isinstance(value['trich_dan'], str):
        raise ValueError('nested evidence')
    return cls(**{k: decode_value(k, h, value[k], op) for k, h in hints.items() if k in value})


def decode_value(key, hint, value, op=None):
    types = alternatives(hint)
    if value is None and type(None) in types:
        return None
    if date in types or DateRange in types:
        return _date(key, value, types)
    if type(value) is bool and bool in types:
        return value
    if isinstance(value, str) and str in types:
        codes = codes_for(key, op)
        if not value.strip() or (codes and value not in codes):
            raise ValueError('category domain')
        return value
    if (type(value) is Decimal and int in types and Decimal not in types and value.is_finite()
            and value == value.to_integral_value() and value.adjusted() < 4300):
        value = int(value)
    if type(value) in (int, Decimal) and (type(value) in types or Decimal in types):
        unit = unit_for(key)
        if not Decimal(value).is_finite() or value < 0 or (unit == 'percent' and value > 100):
            raise ValueError('number domain')
        if key == 'workday_fractions' and value > 1:
            raise ValueError('day fraction')
        return value
    for item in types:
        if isinstance(value, list) and get_origin(item) is tuple:
            child = get_args(item)[0]
            return tuple(decode_value(key, child, x, op) for x in value)
        if isinstance(value, dict) and is_dataclass(item):
            return _object(item, value, op)
    raise ValueError('field type')


def confirm_value(key, typed, wire, excerpt):
    if typed is None:
        return
    if isinstance(typed, (date, DateRange)):
        excerpt.confirm(key, 'date', wire)
    elif type(typed) in (int, Decimal):
        excerpt.confirm(key, unit_for(key), typed)
    elif isinstance(typed, tuple):
        if not typed:
            if (key != 'fetal_losses' or not excerpt._owner_matches(excerpt.span.end(), excerpt.span.end())
                    or not confirms_no_fetal_loss(excerpt.transcript.text, excerpt.span)):
                raise Unconfirmed
        spans = []
        for item, raw in zip(typed, wire):
            child = excerpt
            if isinstance(raw, dict):
                if 'trich_dan' in raw:
                    child = excerpt.transcript.excerpt(raw['trich_dan'], excerpt.person, key)
                    lo, hi = child.span.span()
                    if (not excerpt.span.start() <= lo < hi <= excerpt.span.end()
                            or any(lo < end and start < hi for start, end in spans)):
                        raise Unconfirmed
                    spans.append((lo, hi))
                    child.used = excerpt.used
                elif len(typed) > 1:
                    raise Unconfirmed
            confirm_value(key, item, raw, child)
    elif is_dataclass(typed):
        if 'person' in wire:
            names = {owner(m) for m in _PERSON.finditer(excerpt.span[0])}
            literal = _words(normalize(wire['person'])).search(excerpt.span[0])
            if names != {wire['person']} and (names or not literal):
                raise Unconfirmed
        for k, raw in wire.items():
            if k != 'trich_dan':
                confirm_value(k, getattr(typed, k), raw, excerpt)
    else:
        excerpt.check_label(key, typed)
