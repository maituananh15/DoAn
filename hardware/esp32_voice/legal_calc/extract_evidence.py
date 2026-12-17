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
from .extract_schema import FACT_FIELDS, alternatives, codes_for, input_fields, number_maximum, unit_for
from .fact_anchors import binds_number, clause_parts, scalar_context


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
_SENTENCE_BREAK = re.compile(r'[;!?]|\.(?!\d)')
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
_INJURY_FUND = re.compile(r'\b(?:đóng|tham gia) (?:vào )?quỹ (?:bảo hiểm )?(?:tai nạn lao động|tnlđ|bệnh nghề nghiệp|bnn)\b')
_INJURY_WAGE_PERIOD = re.compile(r'\btháng (?:liền (?:kề )?trước|(?:ngay )?trước tháng|(?:đầu|trở lại) (?:tiên |sau )?tham gia)\b')
_OTHER_INJURY_WAGE_PERIOD = re.compile(r'\b(?:hiện nay|hiện tại|bây giờ|sau (?:khi |tháng )?(?:bị |xảy ra )?'
                                      r'(?:tai nạn|mắc bệnh nghề nghiệp))\b')
_PAYMENT_FIELDS = {'total_months', 'compulsory_months', 'voluntary_months', 'total_bb', 'unapplied_months'}
_UNUSED = r'(?:bảo lưu|chưa (?:được )?(?:sử dụng|dùng|hưởng|tính hưởng))'
_BALANCE_BEFORE = re.compile(r'\b' + _UNUSED + r'(?: (?:là|được|lại|tổng cộng))*\s*$')
_BALANCE_AFTER = re.compile(r'^\s*(?:(?:đóng(?: bảo hiểm thất nghiệp)?|cũ|mới|đó|này|vẫn|còn|được) )*'
                            + _UNUSED + r'\b')
_BALANCE_BREAK = re.compile(r'[;!?]|[.,](?!\d)|\b(?:và|nhưng|trong đó|riêng)\b')
_SPENT_MONTHS = re.compile(r'\b(?:đã (?:dùng|sử dụng|hưởng|tính hưởng)(?: hết)?|'
                           r'(?:không|chưa|chẳng)(?: còn| được| thể)* bảo lưu|hết (?:số )?tháng bảo lưu)\b')
_WINDOW_MONTHS = re.compile(r'\b(?:trong(?: thời gian)?|cửa sổ|khoảng)\s+(\d+) tháng (?:liền kề )?trước '
                            r'(?:ngày |khi |lúc )?(?:(?P<birth>sinh|nhận (?:nuôi )?con)|'
                            rf'(?P<end>{END_EVENT}|nghỉ(?=\s*(?:[,;.!?]|$)|\s+(?:tôi|em|mình|bạn|đóng)\b)))\b')
_LAST_WAGE_PERIOD = re.compile(r'\b0?6 tháng (?:(?:thực |đã )?đóng (?:bảo hiểm thất nghiệp )?)?'
                               r'(?:cuối|gần nhất|liền kề trước)\b')
_OTHER_WAGE_WINDOW = re.compile(r'\bsau (?:khi |ngày )?(?:nghỉ|thôi việc|chấm dứt)|'
                                r'\btrước (?:khi |ngày )?(?:sinh|nhập viện|nghỉ (?:sinh|thai sản))\b')
_SCHEME = re.compile(r'\bbắt buộc\b|\btự nguyện\b')
_PAY_SCHEME = re.compile(r'\b(?:đóng|tham gia)(?: bảo hiểm xã hội)?\s*$')
_NOT_ASSERTED = re.compile(r'\b(?:không|chưa|chẳng|ngừng|dừng|sẽ|muốn|định|dự kiến)'
                           r'(?: (?:hề|có|được|từng|biết|rõ|nhớ|chắc|tiếp tục|bắt đầu))*\s*$')
_OTHER_COST = re.compile(r'\b(?:viện phí|học phí|chi phí|tiền (?:viện|thuê|thưởng)|thực (?:lĩnh|nhận))\b')
_INSURED_WAGE = re.compile(r'\b(?:lương (?:tháng )?(?:đóng|(?:làm )?căn cứ đóng)|'
                           r'(?:căn cứ|mức lương tham gia) (?:đóng|bảo hiểm xã hội))\b')
_PAID_CALENDAR = re.compile(r'\b(?:đóng|tham gia)(?: bảo hiểm xã hội)?(?: bắt buộc)?'
                            r'(?: (?:của (?:tôi|em|mình)|gồm|là|vào|trong|các|những|tháng))*\s*$')
_LIST_JOIN = re.compile(r'\s*(?:[,;]\s*(?:và\s+)?|và\s+)(?:tháng\s+)?')
_REVERSE_ORDER = re.compile(r'\b(?:(?:mới|gần)(?: nhất)? (?:đến|tới|(?:trở )?về) (?:tháng )?(?:cũ|xa|trước)|'
                            r'đảo (?:thứ tự|ngược)|thứ tự ngược|ngược (?:thời gian|thứ tự))\b')
_PERIOD_JOIN = re.compile(r'\s*(?:đến|tới|về|[-–—])\s*(?:tháng\s+)?')
_WAGE_MONTH = re.compile(r'\btháng (?:\d+|đó|ấy|duy nhất|đầu tiên|cuối cùng|liền (?:kề )?trước|gần nhất)\b')
_REGIONS = ('i', 'ii', 'iii', 'iv')
_REGION = re.compile(r'\b(?:vùng|khu vực)\s+(i{1,3}|iv|[1-4]|một|hai|ba|bốn|tư)\b')
_NEGATED_LABEL = re.compile(r'\b(?:không|chưa|chẳng)(?: (?:hề|có|phải|là|ở|thuộc|nằm|từng|bao giờ|được|đang|còn))*\s*$')
_CORRECTION = re.compile(r'\b(?:đính chính|nói nhầm|nhớ nhầm|sửa lại|ý (?:tôi|em) là|không[,!]|nhầm[,!])')
_NEW_EPISODE = re.compile(r'\b(?:lần|đợt|kỳ) (?:sinh |nghỉ |khám |thất nghiệp )?(khác|mới|này)\b')
_MULTIPLE_BIRTH = re.compile(r'\b(?:sinh|đẻ) (đôi|3)\b')
_WIFES_BIRTH = re.compile(r'\bvợ (?:của )?(?:tôi|mình|em) (?:(?:đã|vừa|mới|sắp) )*(?:sinh|đẻ)\b', re.I)
_OWN_LEAVE = re.compile(r'(?:^|[,.!?]\s*|\bthì\s+)(?:tôi|mình|em) (?:có |sẽ )?được (?:nghỉ|hưởng|nhận)\b', re.I)
_PAYMENT_BOUNDARY = re.compile(r'[;!?]|\.(?!\d)|\b(?:thì|nhưng)\b')
_PART_OF_CAREER = re.compile(r'\b(?:riêng|trùng|trong đó|đã rút|giai đoạn|trước|sau(?! này\b)|từ năm \d{4})\b')
_RETIRE_AT_AGE = re.compile(r'\b(?:nghỉ hưu|về hưu)\s*,?\s*(?:(?:tôi|mình|em|anh|chị|đã|sẽ|ở|lúc|khi|vừa|tròn|đủ|là) )*$')
_LABEL_WORDS = {
    'sex': {'male': 'nam', 'female': 'nữ', 'both': 'nam.*nữ|nữ.*nam|hai giới'},
    'regime': {'compulsory': 'bắt buộc', 'voluntary': 'tự nguyện',
               'mixed': 'hỗn hợp|bắt buộc.*tự nguyện|tự nguyện.*bắt buộc'},
    'work_class': {'normal': r'điều kiện (?:lao động |làm việc )?bình thường|nghề bình thường',
                   'heavy': r'nặng nhọc|độc hại|nguy hiểm'},
    'party': {'employee': r'người lao động|phần (?:tôi|em) đóng', 'employer': r'công ty|người sử dụng lao động',
              'both': r'hai bên|cả (?:hai|người lao động và)'},
    'route': {'registered': r'đúng (?:nơi|tuyến)|nơi đăng ký ban đầu', 'referred': r'chuyển (?:đúng|tuyến)',
              'emergency': r'cấp cứu', 'temporary_residence': r'tạm trú', 'self': r'tự đi|trái tuyến|không đúng (?:tuyến|nơi)'},
    'special_route': {'listed_illness': r'bệnh (?:thuộc|trong) danh mục',
                      'protected_inpatient': r'diện đặc biệt (?:điều trị )?nội trú',
                      'none': r'không thuộc (?:diện đặc biệt|danh mục)|bệnh ngoài danh mục'},
    'tier': {'primary': 'ban đầu', 'basic': 'cơ bản', 'deep': 'chuyên sâu'},
    'old_tier': {'district': 'huyện', 'provincial': 'tỉnh', 'central': r'trung ương', 'other': 'khác'},
    'conditions': {'normal': r'bình thường|văn phòng', 'listed_hazard': r'nặng nhọc|độc hại|nguy hiểm',
                   'hardship_area': 'đặc biệt khó khăn'},
    'role': {'father': r'(?:là|người) (?:cha|bố)|vợ (?:tôi|em|mình)', 'mother': r'(?:là|người) mẹ|(?:tôi|em|mình) sinh'},
    'event': {'birth': r'sinh|đẻ', 'prenatal': 'khám thai', 'iud': 'đặt vòng', 'sterilization': 'triệt sản',
              'loss': r'sảy|mất thai|thai chết', 'eligibility': 'điều kiện',
              'adoption': r'nhận (?:con nuôi|nuôi con)', 'surrogacy': 'mang thai hộ',
              'mother_died': r'mẹ (?:đã )?(?:mất|chết)', 'local_support': 'hỗ trợ của địa phương'},
    'participant_group': {'employee': r'người lao động|nhân viên', 'officer': r'sĩ quan|quân đội|công an'},
    'deceased_status': {'pension': r'hưởng lương hưu', 'active': r'đang đóng', 'reserved': r'bảo lưu',
                        'suspended_pension': r'tạm dừng hưởng lương hưu',
                        'risk_allowance': r'hưởng trợ cấp (?:tai nạn lao động|bệnh nghề nghiệp) hằng tháng',
                        'suspended_risk_allowance': r'tạm dừng hưởng trợ cấp (?:tai nạn lao động|bệnh nghề nghiệp)'},
    'claim_reason': {'emigration': r'ra nước ngoài (?:để )?định cư|định cư (?:ở |tại )?nước ngoài',
                     'listed_disease': r'bệnh (?:thuộc|trong) danh mục', 'disability': r'suy giảm|khuyết tật',
                     'old_age': r'đủ tuổi', 'waiting': r'ngừng|dừng|nghỉ'},
    'after': {'maternity': r'thai sản|nghỉ sinh', 'sickness': r'ốm|bệnh'},
    'last_episode_kind': {'surgery': 'phẫu thuật', 'long': 'dài ngày', 'other': 'khác'},
    'filing_state': {'filed': r'đã nộp', 'not_filed': r'chưa nộp', 'transferred': r'chuyển'},
    'eligible_event': {'sickness': 'nghỉ ốm', 'birth': 'nghỉ sinh', 'loss': r'sảy thai|mất thai',
                       'surrogate_birth': 'mang thai hộ', 'prenatal': 'khám thai'},
    'covered_funds': {'social': r'bhxh|bảo hiểm xã hội', 'health': r'bhyt|bảo hiểm y tế',
                      'unemployment': r'bhtn|bảo hiểm thất nghiệp', 'risk': 'tai nạn lao động'},
    'contract_kind': {'short': 'hợp đồng ngắn hạn', 'regular': r'hợp đồng (?:dài hạn|không xác định thời hạn)'},
    'relation': {'parent': r'mẹ|cha|bố', 'child': 'con', 'spouse': r'vợ|chồng',
                 'parent_in_law': r'(?:bố|mẹ|cha) (?:vợ|chồng)'},
    'other_parent_right': {'none': r'không (?:đủ điều kiện|có quyền|được hưởng)',
                           'compulsory': 'bắt buộc', 'voluntary': 'tự nguyện', 'both': 'cả hai chế độ'},
}
_LABEL_WORDS['registered_tier'] = _LABEL_WORDS['tier']
_LABEL_WORDS['scheme'] = _LABEL_WORDS['last_regime'] = _LABEL_WORDS['regime']
_LABEL_WORDS['buyback_route'] = _LABEL_WORDS['regime']
_LABEL_WORDS['elected_parent'] = _LABEL_WORDS['role']
_KIND_WORDS = {
    'sickness': {'self': r'ốm thông thường|(?:tôi|em|bản thân) (?:bị |nghỉ )?ốm',
                 'long': r'dài ngày|điều trị tiếp', 'child': r'chăm con|con (?:bị )?ốm'},
    'contributions': {'payroll': r'tiền lương|lương (?:đóng|tháng)|người lao động',
                      'manager': r'quản lý', 'commune': 'cấp xã', 'voluntary': 'tự nguyện',
                      'household': 'hộ gia đình', 'late_payment': 'chậm đóng', 'evasion': 'trốn đóng'},
}


def asks_own_birth_leave(text):
    return bool(re.search(r'\bvợ (?:của )?(?:tôi|mình|em)\b', text, re.I) and _OWN_LEAVE.search(text))


def _normalized_evidence(raw):
    # Chuẩn hóa cả mảnh trích và câu đầy đủ khi từ sau “ba” nằm ngoài mảnh trích.
    return re.sub(r'\b((?:sinh|đẻ) )ba\b', r'\g<1>3', normalize(raw))


def owner(match):
    if match[1]:
        return _ROLES[match[1]]
    return 'deceased' if match[2] else 'self'


def _speaker_at(text, pos, end):
    possessive = re.match(r'\s+(?:(?:là|thuộc) )?(?:của|về)\s+', text[end:])
    speaker = _PERSON.match(text, end + possessive.end()) if possessive else None
    if speaker is None:
        speakers = list(_PERSON.finditer(text, 0, pos))
        speaker = speakers[-1] if speakers else None
    return owner(speaker) if speaker else None


def _paid_calendar_prefix(prefix):
    payment = _PAID_CALENDAR.search(prefix)
    return payment and not _NOT_ASSERTED.search(prefix[:payment.start()])


def names_other_subject(text, person):
    for match in _PERSON.finditer(text):
        if owner(match) == person:
            continue
        if match[1] or match[2] or re.search(r'\b(?:cho|của) (?:chính )?$', text[:match.start()]):
            return True
    return False


def valid_person(person):
    return isinstance(person, str) and bool(_PERSON_ID.fullmatch(person))


def _words(quote):
    return re.compile(r'(?<!\w)' + re.escape(quote) + r'(?!\w)')


def nonmonthly_amount(before, after):
    period = r'(?:năm|quý|tuần|ngày)\b'
    return (re.match(r'\s*(?:đồng|vnd)?\s*(?:/\s*|(?:mỗi|một|hằng|hàng|theo|cả|từng) )' + period, after)
            or re.search(r'\b(?:lương|thu nhập|mức hưởng)(?: (?:đóng|bình quân|cả|hằng|hàng|theo))* ' + period, before)
            or re.search(r'\b(?:mỗi|hằng|hàng|theo|cả|từng) ' + period, before))


class Transcript:
    def __init__(self, raw, today, pending=None, op=None, *, verify_labels=False):
        self.raw = raw
        self.text = _normalized_evidence(raw)
        self.today = today
        self.pending = pending
        self.op = op
        self.verify_labels = verify_labels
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
        raw = _words(quote).search(self.raw)
        if not quote.strip() or not raw:
            raise Unconfirmed
        spans = list(_words(_normalized_evidence(quote)).finditer(self.text))
        if len(spans) != 1:
            raise Unconfirmed
        return Excerpt(self, spans[0], person, key, raw)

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

    def short_answer(self, start, end, key):
        suffix = self.text[end:]
        if key == 'avg_last_six':
            suffix = re.sub(r'^\s*(?:/\s*|(?:mỗi|một|hằng|hàng) )tháng\b', '', suffix)
        return (re.fullmatch(r'(?:(?:dạ|vâng|là|ngày|tháng|năm)\s+)*', self.text[:start])
                and re.fullmatch(r'(?:\s+(?:ạ|thôi))?[.!?]*', suffix))

    def calendar_answer(self):
        if not self.pending or self.pending.missing_key != 'contribution_months':
            return False
        dates = self.mentions('date')
        return (dates and re.fullmatch(r'(?:(?:dạ|vâng|các|những|tháng)\s+)*', self.text[:dates[0].start])
                and all(_LIST_JOIN.fullmatch(self.text[left.end:right.start]) for left, right in zip(dates, dates[1:]))
                and re.fullmatch(r'(?: ạ)?[.!?]*', self.text[dates[-1].end:]))

    def declares_paid_month(self, person):
        for m in self.mentions('date'):
            prefix = _CLAUSE_BREAK.split(self.text[:m.start])[-1]
            if (len(m.value) >= 7 and _paid_calendar_prefix(prefix)
                    and _speaker_at(self.text, m.start, m.end) in (None, person)):
                return True
        return False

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
        labels = _KIND_WORDS.get(self.op, {}) if key == 'kind' else _LABEL_WORDS.get(key, {})
        if labels and self.is_correction:
            start, end = excerpt.span.span()
            if quote == self.raw:
                start = _CORRECTION.search(self.text).end()
            return any(excerpt._owner_matches(*match.span()) for pattern in labels.values()
                       for match in re.compile(r'\b(?:' + pattern + r')\b').finditer(self.text, start, end))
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
        types = alternatives(FACT_FIELDS.get(self.op, {}).get(key))
        if date in types or DateRange in types:
            unit = 'date'
        if bool in types:
            return any(confirms_flag(key, flag, self.text, excerpt.span, self.pending) for flag in (True, False))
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
    def __init__(self, transcript, span, person, key, raw):
        self.transcript = transcript
        self.span = span
        self.person = person
        self.key = key
        self.raw = raw
        self.used = set()
        self.window_months = None
        self.last_wage_month = None

    def statement(self):
        """Trích nguyên văn cả lời khai làm căn cứ, giữ riêng mảnh số được đề xuất."""
        start, end = self.raw.span()
        left = _SENTENCE_BREAK.split(self.transcript.raw[:start])[-1]
        right = _SENTENCE_BREAK.split(self.transcript.raw[end:], maxsplit=1)[0]
        return (left + self.raw[0] + right).strip()

    def is_net_balance(self):
        if self.key not in ('total_months', 'voluntary_months', 'compulsory_months') or not self.used:
            return False
        start, end = next(iter(self.used))
        left, right = clause_parts(self.transcript.text, start, end)
        return bool(_BALANCE_BEFORE.search(left) or _BALANCE_AFTER.match(right))

    def confirm_sequence(self, key, typed, wire):
        """Đối chiếu từ cuối để các mức lương bằng nhau vẫn thuộc các tháng riêng."""
        calendar = key == 'contribution_months'
        unit = 'date' if calendar else 'money'
        values = tuple(wire) if calendar else typed
        mentions = self.transcript.mentions(unit)
        if not values or (calendar and self.transcript.calendar_answer() and len(values) != len(mentions)):
            raise Unconfirmed
        single_wage = key == 'insured_wages' and len(values) == 1
        for first in reversed(range(len(mentions) - len(values) + 1)):
            end = first + len(values)
            series = mentions[first:end]
            if series[0].start < self.span.start() or series[-1].end > self.span.end():
                continue
            if tuple(m.value for m in series) == values and all(
                    self._owner_matches(m.start, m.end) and self._context_matches(key, unit, m, single_wage)
                    for m in series):
                break
        else:
            raise Unconfirmed
        text = self.transcript.text
        if calendar and first and _LIST_JOIN.fullmatch(text[mentions[first - 1].end:series[0].start]):
            raise Unconfirmed
        if end < len(mentions) and _LIST_JOIN.fullmatch(text[series[-1].end:mentions[end].start]):
            raise Unconfirmed
        if not calendar:
            if any(self._owner_matches(m.start, m.end) and self._context_matches(key, unit, m, False)
                   for m in mentions[end:]):
                raise Unconfirmed
            while first and _LIST_JOIN.fullmatch(text[mentions[first - 1].end:mentions[first].start]):
                first -= 1
            self._check_wage_dates(mentions[first:end])
        self.used.update((m.start, m.end) for m in series)

    def _check_wage_dates(self, wages):
        text = self.transcript.text
        first, last = wages[0].start, wages[-1].end
        start = first - len(_SENTENCE_BREAK.split(text[:first])[-1])
        stop = last + len(_SENTENCE_BREAK.split(text[last:], maxsplit=1)[0])
        if _REVERSE_ORDER.search(text, start, stop):
            raise Unconfirmed
        dates = [m for m in self.transcript.mentions('date') if start <= m.start < last]
        for earlier, later in zip(dates, dates[1:]):
            interval = _PERIOD_JOIN.fullmatch(text[earlier.end:later.start])
            labelled = any(earlier.end <= wage.start < later.start for wage in wages)
            if not (interval or labelled):
                continue
            if earlier.value > later.value:
                raise Unconfirmed
            if len(later.value) >= 7:
                self.last_wage_month = date.fromisoformat(later.value[:7] + '-01')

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
        who = _speaker_at(self.transcript.text, pos, end)
        # Khi cha xin nghỉ, các ô này mô tả lần sinh của mẹ.
        if (who == 'wife' and self.transcript.op == 'maternity'
                and self.key in ('event', 'event_date', 'surgery', 'gestation_weeks', 'children_this_birth', 'fetal_losses')):
            return self.person in ('self', 'husband', 'father', 'wife')
        return who is None or who == self.person

    def _list_prefix(self, unit, mention):
        """Nối các phần tử có chung cụm giới thiệu qua dấu liệt kê."""
        start = mention.start
        text = self.transcript.text
        for previous in reversed(self.transcript.mentions(unit)):
            if previous.end <= start:
                if not _LIST_JOIN.fullmatch(text[previous.end:start]):
                    break
                start = previous.start
        return _CLAUSE_BREAK.split(text[:start])[-1]

    def _compulsory_scheme(self, mention):
        text = self.transcript.text
        prefix = _SENTENCE_BREAK.split(text[:mention.start])
        sentence_start = mention.start - len(prefix[-1])
        sentence_end = mention.end + len(_SENTENCE_BREAK.split(text[mention.end:], maxsplit=1)[0])

        def schemes(start, end):
            return [s for s in _SCHEME.finditer(text, start, end) if self._owner_matches(*s.span())]

        def asserted(label):
            before = _CLAUSE_BREAK.split(text[:label.start()])[-1]
            pay = _PAY_SCHEME.search(before)
            return not _NOT_ASSERTED.search(before[:pay.start()] if pay else before)

        labels = schemes(sentence_start, sentence_end)
        if not labels and len(prefix) > 1 and not _NEW_EPISODE.search(text[sentence_start:sentence_end]):
            previous = prefix[-2]
            start = sentence_start - 1 - len(previous)
            labels = schemes(start, sentence_start - 1)
            if labels and (len(labels) != 1 or not _PAY_SCHEME.search(text[start:labels[0].start()])
                           or _NEW_EPISODE.search(previous)
                           or any(s[0] == 'tự nguyện' and asserted(s) for s in schemes(0, len(text)))):
                return False
        if not labels:
            pending = self.transcript.pending
            return bool(pending and pending.du_kien.get('scheme') == 'compulsory')
        return all(label[0] == 'bắt buộc' and asserted(label) for label in labels)

    def _paid_window(self, key, m, before, after, standalone):
        if standalone:
            phrase = self.transcript.pending.question or ''
        else:
            pay = list(re.finditer(r'\b(?:đóng|tham gia)\b', before))
            if (m not in self.transcript.mentions('paid') or _OTHER_COST.search(before + after)
                    or (pay and _NOT_ASSERTED.search(before[:pay[-1].start()]))):
                return False
            # Kỳ xét có thể nằm ở đầu câu, trước dấu phẩy ngăn với số tháng thực đóng.
            prefix = self.transcript.text[:m.start - len(before)]
            heading = re.search(r'(?:^|[.!?;])\s*([^,.!?;]+),\s*$', prefix)
            phrase = ((heading[1] if heading else '') + ' ' + before + ' ' + after)
        return self._bind_window(key, phrase, m.value)

    def _bind_window(self, key, phrase, count):
        windows = list(_WINDOW_MONTHS.finditer(phrase.casefold()))
        if len(windows) != 1:
            return False
        window = windows[0]
        if key == 'recent_window_paid':
            if not window['end']:
                return False
            self.window_months = int(window[1])
            return count <= self.window_months
        return bool(window['birth'] and key.endswith('_' + window[1]))

    def _unused_balance(self, m):
        text = self.transcript.text
        start = m.start - len(_BALANCE_BREAK.split(text[:m.start])[-1])
        end = m.end + len(_BALANCE_BREAK.split(text[m.end:], maxsplit=1)[0])
        for other in self.transcript.mentions('months'):
            if other.end <= m.start:
                start = max(start, other.end)
            elif other.start >= m.end:
                end = min(end, other.start)
        before = text[start:m.start]
        label = _BALANCE_BEFORE.search(before)
        if label and _NOT_ASSERTED.search(before[:label.start()]):
            return False
        label = label or _BALANCE_AFTER.match(text[m.end:end])
        return bool(label and not _SPENT_MONTHS.search(text[start:end])
                    and ('bảo lưu' in label[0] or m in self.transcript.mentions('paid')))

    def _context_matches(self, key, unit, m, single_wage):
        text = self.transcript.text
        before = _CLAUSE_BREAK.split(text[:m.start])[-1]
        after = _CLAUSE_BREAK.split(text[m.end:], maxsplit=1)[0]
        literal = text[m.start:m.end]
        clause = before + literal + after
        pending = self.transcript.pending
        answering_slot = bool(pending and pending.missing_key == key)
        standalone = answering_slot and self.transcript.short_answer(m.start, m.end, key)
        if key in ('paid_wages', 'insured_wages', 'contribution_months'):
            left = self._list_prefix(unit, m)
            right = clause_parts(text, m.start, m.end)[1]
        else:
            left, right = scalar_context(text, m, self.transcript.mentions(unit))
        inherited = (standalone or key == 'contribution_months' and self.transcript.calendar_answer()
                     or key == 'avg_last_six' and pending and pending.missing_key == 'paid_wages'
                     and bool(_LAST_WAGE_PERIOD.search(clause)))
        if key == 'avg_insured_wage' and pending and pending.missing_key == 'insured_wages':
            inherited = bool(re.search(r'\b(?:mức )?bình quân\b', clause))
        if key == 'age_at_retirement_months' and _RETIRE_AT_AGE.search(text[:m.start]):
            inherited = True
        if key in _WAGE_FIELDS and re.search(r'\bcòn của (?:tôi|em|mình|vợ tôi|chồng tôi)\b', left):
            inherited = m in self.transcript.mentions('wage')
        if (unit == 'date' and not right.strip() and text[m.end:].lstrip().startswith(',')
                and re.fullmatch(r'\s*(?:(?:kể từ|từ|trong|vào|đến|ngày|tháng|năm)\s+)*', left)):
            following = m.end + text[m.end:].index(',') + 1
            right = clause_parts(text, following, following)[1]
        if key == 'children_this_birth':
            multiple = re.search(r'\b(?:sinh|đẻ) (đôi|3),\s*$', text[:m.start])
            if multiple and m.value == (2 if multiple[1] == 'đôi' else 3):
                left = multiple[0]
        several_children = key == 'child_age_months' and sum(
            'tuổi' in text[n.start:n.end] for n in self.transcript.mentions(unit)) > 1
        if not inherited and not binds_number(self.transcript.op, key, left, literal, right,
                                              several_children=several_children):
            return False
        if single_wage and not _WAGE_MONTH.search(clause):
            return False
        if key in _WAGE_FIELDS | {'avg_insured_wage', 'insured_wages', 'avg_last_six', 'adjusted_average',
                                   'avg_compulsory', 'avg_voluntary', 'chosen_income', 'june_pension',
                                   'after_increase_pension'}:
            if nonmonthly_amount(before, after):
                return False
        if key in _WAGE_FIELDS and not standalone and m not in self.transcript.mentions('wage'):
            return False
        if key in _PAYMENT_FIELDS and re.search(
                r'\b(?:sẽ|muốn|định|dự kiến) (?:tiếp tục |bắt đầu )?(?:đóng|tham gia)\b', before):
            return False
        if key in _PAYMENT_FIELDS - {'unapplied_months'} and not standalone and m not in self.transcript.mentions('paid'):
            if not _PAYMENT_LABEL.search(before) or re.search(r'\b(?:hợp đồng|nghỉ|hưởng)\b', before):
                return False
        if key == 'unapplied_months' and not standalone and not self._unused_balance(m):
            return False
        if key in ('total_bb', 'eligible_bb_months_12', 'eligible_bb_months_24') and not standalone:
            if not self._compulsory_scheme(m):
                return False
        if key in ('eligible_bb_months_12', 'eligible_bb_months_24', 'recent_window_paid'):
            if not self._paid_window(key, m, before, after, standalone):
                return False
        if key == 'contribution_months' and not self.transcript.calendar_answer():
            prefix = self._list_prefix('date', m)
            if not _paid_calendar_prefix(prefix):
                return False
        if key == 'insured_wages' and not standalone:
            prefix = self._list_prefix('money', m)
            wage = _INSURED_WAGE.search(prefix)
            if not wage or _NOT_ASSERTED.search(prefix[:wage.start()]) or _OTHER_COST.search(prefix[wage.start():]):
                return False
        if key == 'avg_last_six' and not standalone:
            periods = re.findall(r'\b(\d+) tháng\b', clause)
            replying_to_wages = pending and pending.missing_key in ('avg_last_six', 'paid_wages')
            if (not _LAST_WAGE_PERIOD.search(clause) or any(int(n) != 6 for n in periods)
                    or _OTHER_WAGE_WINDOW.search(clause) or _OTHER_COST.search(clause)
                    or not ('lương' in clause or replying_to_wages)):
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
        if key == 'after_increase_pension' and not standalone:
            if not re.search(r'\bsau (?:khi )?(?:tăng|điều chỉnh)\b', before) or 'tăng thêm' in before:
                return False
        if key == 'arrears_amount' and not standalone:
            if not re.search(r'(?:chậm|trốn) đóng|tiền gốc', clause) or re.search(r'tiền (?:lãi|phạt)', clause):
                return False
        if key == 'overdue_days' and not standalone and not re.search(r'(?:chậm|trốn) đóng', clause):
            return False
        if key == 'fund_years' and not standalone:
            if not _INJURY_FUND.search(clause) or re.match(r'\s+(?:và )?\d+\s*tháng\b', after):
                return False
            if m.value >= 1 and re.search(r'mới tham gia quỹ[^.!?;]*ngay tháng (?:bị|xảy ra) tai nạn', text):
                return False
        if self.transcript.op == 'occupational_injury' and key == 'insured_wage' and not standalone:
            candidates = set(self.transcript.mentions('wage'))
            if len(candidates) > 1 or _OTHER_INJURY_WAGE_PERIOD.search(text):
                in_clause = [w for w in candidates if m.start - len(before) <= w.start < m.end + len(after)]
                if len(in_clause) != 1 or not _INJURY_WAGE_PERIOD.search(clause):
                    return False
        if key.startswith('avg_') or key == 'adjusted_average':
            if not standalone and not re.search(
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
                before, after = clause_parts(text, *birth.span())
                if (re.match(r'\s*(?:lần|đợt|tuần|tháng|năm|giờ|hôm|ngày(?!\s+\d{1,2}\s*[/.-]))\b', following)
                        or re.search(r'\b(?:trước đây|trước đó|lần (?:sinh )?trước|nếu|giả sử)\b', before + after)
                        or _NEGATED_LABEL.search(text[:birth.start()])):
                    continue
                if value == (2 if birth[1] == 'đôi' else 3) and self._owner_matches(*birth.span()):
                    self.used.add(birth.span())
                    return
        for m in self.transcript.mentions(unit):
            end = m.end
            if key == 'avg_last_six' and self.transcript.text[self.span.end():end] in (' đồng', ' vnd'):
                end = self.span.end()
            if (m.value != value or not self.span.start() <= m.start < end <= self.span.end()
                    or (m.start, m.end) in self.used or not self._owner_matches(m.start, m.end)):
                continue
            if key == 'father_leave_starts' and any(previous_end > m.start for _, previous_end in self.used):
                continue
            if not self._context_matches(key, unit, m, False):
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
                if key in ('eligible_bb_months_12', 'eligible_bb_months_24', 'recent_window_paid'):
                    if not self._bind_window(key, ask, value):
                        raise Unconfirmed
                self.used.add(self.span.span())
                return
        raise Unconfirmed

    def check_label(self, key, value):
        if (key == 'role' and self.transcript.op == 'maternity'
                and any(self.span.start() <= m.start() < self.span.end() for m in _WIFES_BIRTH.finditer(self.transcript.text))
                and re.search(r'\bvợ (?:của )?(?:tôi|mình|em)\b', self.span[0])):
            if self.person == 'self' and value == 'father' and asks_own_birth_leave(self.transcript.text):
                return
            if self.person != 'wife' or value != 'mother':
                raise Unconfirmed
        text = self.span[0]
        labels = _LABEL_WORDS.get(key)
        if key == 'kind' and self.key != 'fetal_losses':
            labels = _KIND_WORDS.get(self.transcript.op)
        if labels and isinstance(value, str):
            words = labels.get(value, re.escape(str(value)))
            pattern = re.compile(r'\b(?:' + words + r')\b')
            before, after = clause_parts(self.transcript.text, *self.span.span())
            context = before + text + after
            match = next((m for m in pattern.finditer(context)
                          if m.start() < len(before) + len(text) and m.end() > len(before)), None)
            if not match:
                raise Unconfirmed
            offset = self.span.start() - len(before)
            end = offset + match.end()
            prefix = clause_parts(self.transcript.text, offset + match.start(), end)[0]
            if not self._owner_matches(end, end) or _NEGATED_LABEL.search(prefix):
                raise Unconfirmed
            if key == 'claim_reason' and value == 'emigration' and re.search(
                    r'\b(?:nếu|giả sử|dự định|ý định|định|sẽ|muốn)\b', prefix):
                raise Unconfirmed
            if key == 'deceased_status' and value == 'pension' and re.search(
                    r'\b(?:tạm dừng|ngừng|thôi|đã từng|định|muốn)\s*$', prefix):
                raise Unconfirmed
        elif not self._owner_matches(self.span.end(), self.span.end()):
            raise Unconfirmed
        if type(value) is bool:
            if not confirms_flag(key, value, self.transcript.text, self.span, self.transcript.pending):
                raise Unconfirmed
        if (isinstance(value, str) and not labels and key not in ('mode', 'claim', 'person', 'kind', 'region', 'last_region')
                and (self.transcript.verify_labels or key in ('groups', 'prior_law_groups', 'province'))):
            match = _words(_normalized_evidence(value)).search(text)
            if not match or _NEGATED_LABEL.search(self.transcript.text[:self.span.start() + match.start()]):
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
    if isinstance(value, str) and (int in types or Decimal in types) and re.fullmatch(r'[0-9]+', value):
        value = int(value)
    if (type(value) is Decimal and int in types and Decimal not in types and value.is_finite()
            and value == value.to_integral_value() and value.adjusted() < 4300):
        value = int(value)
    if type(value) in (int, Decimal) and (type(value) in types or Decimal in types):
        maximum = number_maximum(key)
        if not Decimal(value).is_finite() or value < 0 or (maximum is not None and value > maximum):
            raise ValueError('number domain')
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
        if key in ('contribution_months', 'insured_wages', 'paid_wages'):
            excerpt.confirm_sequence(key, typed, wire)
            return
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
