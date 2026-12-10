"""Kiểm giá trị theo kiểu Input và căn cứ của đúng người, đúng lượt."""
import re
from dataclasses import fields, is_dataclass, MISSING
from datetime import date
from decimal import Decimal
from typing import get_args, get_origin

from asr_fix import spoken_integer
from spoken_quantities import normalize, quantity_mentions

from .dates import DateRange
from .extract_schema import alternatives, codes_for, input_fields, unit_for


class Unconfirmed(ValueError):
    """Đúng kiểu nhưng chứng cứ chưa đủ để dùng ô này."""


# Chỉ dùng vai trò để kiểm chủ sở hữu của số. Các từ này không định tuyến bài toán.
_PERSON = re.compile(
    r'\b(?:(vợ|chồng|mẹ|bố|cha|con)(?: của)? (?:tôi|em|mình)|'
    r'(người mất|người chết|người đã mất)|'
    r'(tôi|mình))\b')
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


def owner(match):
    if match[1]:
        return _ROLES[match[1]]
    return 'deceased' if match[2] else 'self'


def valid_person(person):
    return isinstance(person, str) and bool(_PERSON_ID.fullmatch(person))


def _words(quote):
    return re.compile(r'(?<!\w)' + re.escape(quote) + r'(?!\w)')


class Transcript:
    def __init__(self, raw, today, pending=None):
        self.raw = raw
        self.text = normalize(raw)
        self.today = today
        self.pending = pending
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
        spans = list(_words(normalize(quote)).finditer(self.text))
        if len(spans) != 1:
            raise Unconfirmed
        return Excerpt(self, spans[0], person, key)

    def mentions(self, unit):
        if unit not in self.by_unit:
            self.by_unit[unit] = tuple(quantity_mentions(self.text, unit, self.today))
        return self.by_unit[unit]


class Excerpt:
    def __init__(self, transcript, span, person, key):
        self.transcript = transcript
        self.span = span
        self.person = person
        self.key = key
        self.used = set()

    def _owner_matches(self, pos):
        speakers = list(_PERSON.finditer(self.transcript.text, 0, pos))
        if not speakers or self.key in ('relatives', 'child_age_months', 'fetal_losses'):
            return True
        who = owner(speakers[-1])
        # Khi cha xin nghỉ, các ô này mô tả lần sinh của mẹ.
        if self.key in ('surgery', 'gestation_weeks', 'children_this_birth') and who == 'wife':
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
        if key in _OTHER_REGIME and _OTHER_REGIME[key] in clause:
            return False
        if key == 'months_pre2014' and re.search(r'\b(?:sau|từ) (?:năm )?2014\b', clause):
            return False
        if key == 'months_since2014' and re.search(r'\btrước (?:năm )?2014\b', clause):
            return False
        if unit == 'money' and re.search(r'(?:thực (?:lĩnh|nhận|lãnh)|lương net)[^,.;!?\d]{0,25}$', before):
            return False
        if key.startswith('avg_') or key == 'adjusted_average':
            if not answering_slot and not re.search(
                    r'bình quân|trung bình|(?:6|sáu) tháng cuối', clause):
                return False
        if unit == 'date' and re.search(r'\b(?:trước|sau|khoảng|luật|nghị định)\s*$', before):
            return False
        if unit in ('months', 'years', 'age_months') and re.search(
                r'\b(?:phải đóng|yêu cầu|ngưỡng|quy định|hỏi)(?:\s+(?:đủ|tối thiểu|là))?\s*$', before):
            return False
        return True

    def confirm(self, key, unit, value):
        for m in self.transcript.mentions(unit):
            if (m.value != value or not self.span.start() <= m.start < m.end <= self.span.end()
                    or (m.start, m.end) in self.used or not self._owner_matches(m.start)):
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
            if (reply and reply[1] == self.span[0] and number == value
                    and _ANSWER_UNITS[unit] in ask and not ('tháng' in ask and 'năm' in ask)):
                self.used.add(self.span.span())
                return
        raise Unconfirmed

    def check_label(self, key, value):
        if not self._owner_matches(self.span.end()):
            raise Unconfirmed
        text = self.span[0]
        # Câu trả lời phủ định ngắn, hoặc một bằng chứng mổ/không mổ đối lập.
        if type(value) is bool:
            if text in ('không', 'chưa', 'không có') and value:
                raise Unconfirmed
            if text in ('có', 'đúng', 'rồi') and not value:
                raise Unconfirmed
            if key == 'surgery':
                before = _CLAUSE_BREAK.split(self.transcript.text[:self.span.start()])[-1]
                negative = re.search(r'\b(?:sinh thường|(?:không|chưa)(?: phải| có| sinh| đẻ)* mổ)\b', before + text)
                if negative and value or 'mổ' in text and not negative and not value:
                    raise Unconfirmed
        if key in ('sex', 'regime', 'scheme', 'last_regime'):
            labels = {'male': 'nam', 'female': 'nữ', 'both': 'nam.*nữ|nữ.*nam|hai giới',
                      'compulsory': 'bắt buộc', 'voluntary': 'tự nguyện',
                      'mixed': 'hỗn hợp|bắt buộc.*tự nguyện|tự nguyện.*bắt buộc'}
            if value not in labels or not re.search(r'\b(?:' + labels[value] + r')\b', text):
                raise Unconfirmed
        if key in ('groups', 'prior_law_groups', 'province') and str(value).casefold() not in text:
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


def _object(cls, value):
    hints = input_fields(cls)
    required = {f.name for f in fields(cls) if f.default is MISSING and f.default_factory is MISSING}
    if value.keys() - hints.keys() - {'trich_dan'} or not required.issubset(value):
        raise ValueError('nested fields')
    if 'trich_dan' in value and not isinstance(value['trich_dan'], str):
        raise ValueError('nested evidence')
    return cls(**{k: decode_value(k, h, value[k]) for k, h in hints.items() if k in value})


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
    if type(value) in (int, Decimal) and (type(value) in types or Decimal in types):
        unit = unit_for(key)
        if not Decimal(value).is_finite() or value < 0 or (unit == 'percent' and value > 100):
            raise ValueError('number domain')
        if key == 'workday_fractions' and value > 1:
            raise ValueError('day fraction')
        return value
    for item in types:
        if isinstance(value, list) and get_origin(item) is tuple:
            if not value:
                raise Unconfirmed
            child = get_args(item)[0]
            return tuple(decode_value(key, child, x) for x in value)
        if isinstance(value, dict) and is_dataclass(item):
            return _object(item, value)
    raise ValueError('field type')


def confirm_value(key, typed, wire, excerpt):
    if typed is None:
        return
    if isinstance(typed, (date, DateRange)):
        excerpt.confirm(key, 'date', wire)
    elif type(typed) in (int, Decimal):
        excerpt.confirm(key, unit_for(key), typed)
    elif isinstance(typed, tuple):
        rows = set()
        for item, raw in zip(typed, wire):
            if isinstance(raw, dict) and len(typed) > 1:
                quote = raw.get('trich_dan')
                if not quote or quote in rows:
                    raise Unconfirmed
                rows.add(quote)
            confirm_value(key, item, raw, excerpt)
    elif is_dataclass(typed):
        if 'trich_dan' in wire:
            child = excerpt.transcript.excerpt(wire['trich_dan'], excerpt.person, key)
            if not excerpt.span.start() <= child.span.start() < child.span.end() <= excerpt.span.end():
                raise Unconfirmed
            excerpt = child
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
