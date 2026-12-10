"""Kết xuất kết quả đã kiểm và căn cứ cho cùng một lượt web/robot."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import PurePosixPath
import re

from doc_names import document_name
from .common import spoken
from .types import Status


_LABELS = {
    'max_recipients': 'Số thân nhân hưởng tuất hằng tháng tối đa khi một người mất',
    'funeral_factor': 'Hệ số trợ cấp mai táng',
    'normal_monthly_rate': 'Mức tuất hằng tháng thông thường cho mỗi thân nhân đủ điều kiện',
    'without_carer_rate': 'Mức tuất cho thân nhân đủ điều kiện không có người trực tiếp nuôi dưỡng',
    'duration_cap': 'Thời gian hưởng trợ cấp thất nghiệp tối đa', 'wage_months': 'Số tháng lương đóng BHTN lấy bình quân',
    'filing_months': 'Thời hạn nộp đủ hồ sơ',
    'required_months': 'Số tháng đóng BHTN tối thiểu trong khoảng xét',
    'normal_window_months': 'Khoảng xét đóng trước khi nghỉ việc theo quy định chung',
    'short_window_months': 'Khoảng xét đóng đối với hợp đồng từ đủ một tháng đến dưới mười hai tháng',
    'base_salary': 'Mức lương cơ sở', 'household_share': 'Mức đóng của thành viên hộ gia đình',
    'before_year_factor': 'Hệ số mỗi năm đóng trước năm 2014', 'since_year_factor': 'Hệ số mỗi năm đóng từ năm 2014',
    'combined_amount': 'Tổng tiền nghỉ và trợ cấp một lần',
    'maximum_leave_amount': 'Tiền nghỉ nếu nghỉ đủ số ngày được hưởng',
    'additional_pension': 'Khoản tăng thêm mỗi tháng sau lần điều chỉnh đầu',
    'daily_rate': 'Tỷ lệ đơn vị phải nộp thêm mỗi ngày', 'surcharge': 'Khoản tiền người sử dụng lao động phải nộp thêm',
    'support_limit_months': 'Thời gian được hỗ trợ tối đa',
    'support_remaining_months': 'Thời gian hỗ trợ còn lại',
    'injury_benefit_type': 'Chế độ trợ cấp', 'injury_benefit': 'Mức trợ cấp tai nạn lao động, bệnh nghề nghiệp',
    'payer': 'Bên có trách nhiệm chi trả',
    'daily_amount': 'Mức hưởng một ngày', 'long_daily_amount': 'Mức một ngày điều trị tiếp',
    'rate': 'Tỷ lệ hưởng', 'amount': 'Số tiền hưởng', 'pension': 'Lương hưu',
    'adjusted_pension': 'Lương hưu sau điều chỉnh', 'projected_rate': 'Tỷ lệ nếu tiếp tục đóng',
    'preserved_rate': 'Tỷ lệ nếu bảo lưu', 'monthly_amount': 'Mức hưởng hằng tháng',
    'monthly_cap': 'Mức hưởng tối đa', 'months': 'Thời gian hưởng', 'window_months': 'Khoảng xét đóng',
    'retirement_on': 'Ngày cuối tháng đủ tuổi', 'age_qualified': 'Đủ điều kiện về tuổi',
    'missing_months': 'Thời gian đóng còn thiếu', 'shortfall_months': 'Thời gian đóng còn thiếu',
    'buyback_months': 'Thời gian được đóng bù', 'payment': 'Số tiền cần đóng',
    'gross_payment': 'Tiền đóng trước hỗ trợ', 'state_support': 'Tiền hỗ trợ của Nhà nước',
    'method': 'Phương thức đóng', 'lump_sum': 'Khoản hưởng một lần',
    'voluntary_rate': 'Tỷ lệ đóng tự nguyện', 'support_rate': 'Tỷ lệ hỗ trợ',
    'national_support': 'Mức hỗ trợ của Nhà nước', 'local_support': 'Mức hỗ trợ của địa phương',
    'gross_premium': 'Mức đóng trước hỗ trợ', 'voluntary_premium': 'Mức tự đóng',
    'household_premium': 'Mức đóng bảo hiểm y tế hộ gia đình', 'household_rate': 'Tỷ lệ đóng của hộ',
    'benefit_rate': 'Mức hưởng bảo hiểm y tế', 'route_rate': 'Tỷ lệ thanh toán theo tuyến',
    'effective_rate': 'Tỷ lệ quỹ thanh toán', 'fund_payment': 'Số tiền quỹ thanh toán',
    'group_rate': 'Mức hưởng theo nhóm', 'annual_limit': 'Số ngày nghỉ tối đa trong năm',
    'remaining_days': 'Số ngày nghỉ còn lại', 'ordinary_days': 'Thời gian hưởng theo mức thông thường',
    'long_days': 'Thời gian hưởng tiếp', 'long_rate': 'Tỷ lệ hưởng tiếp', 'paid_days': 'Thời gian được trả trợ cấp',
    'max_days': 'Thời gian nghỉ tối đa', 'max_visits': 'Số lần tối đa', 'benefit_year': 'Năm xét hưởng',
    'start_window_days': 'Thời hạn bắt đầu nghỉ', 'leave_months': 'Thời gian nghỉ sinh',
    'extra_months': 'Thời gian nghỉ thêm', 'grant_recipient': 'Người nhận trợ cấp',
    'birth_grant': 'Trợ cấp một lần khi sinh', 'voluntary_grant': 'Trợ cấp thai sản tự nguyện',
    'funeral_grant': 'Trợ cấp mai táng', 'additional_monthly_amount': 'Tiền tuất hằng tháng được xét thêm',
    'topup_amount': 'Số tiền đóng một lần', 'start_on': 'Ngày bắt đầu hưởng',
    'start_workday': 'Thời điểm bắt đầu hưởng', 'nominal_deadline': 'Hạn nộp tính theo tháng lịch',
    'personal_eligibility': 'Điều kiện nhân thân', 'eligible': 'Đủ điều kiện hưởng',
    'national_amount': 'Mức hưởng chung cả nước', 'selected_scheme': 'Chế độ được hưởng',
}
_FUND = {'social': 'bảo hiểm xã hội', 'health': 'bảo hiểm y tế', 'unemployment': 'bảo hiểm thất nghiệp',
         'risk': 'quỹ tai nạn lao động', 'retirement': 'quỹ hưu trí và tử tuất',
         'sickness': 'quỹ ốm đau và thai sản', 'pension': 'quỹ hưu trí và tử tuất',
         'total': 'tổng cộng', 'rate': 'theo tỷ lệ'}
_PERSON = {'self': 'bạn', 'wife': 'vợ bạn', 'husband': 'chồng bạn', 'mother': 'mẹ bạn',
           'father': 'cha bạn', 'deceased': 'người mất', 'surviving_family': 'gia đình người mất',
           'organizer': 'người lo mai táng'}
_CODES = {'yes': 'có', 'eligible': 'đã đáp ứng', 'mother': 'người mẹ', 'father': 'người cha',
          'compulsory': 'đóng bảo hiểm xã hội bắt buộc', 'voluntary': 'đóng bảo hiểm xã hội tự nguyện',
          'continue': 'tiếp tục đóng', 'social_pension': 'trợ cấp hưu trí xã hội',
          'social_allowance': 'trợ cấp xã hội'}
_END = 'Bạn có muốn biết thêm gì không?'
_REQUESTED_VALUES = {
    ('maternity', 'start_window'): {'start_window_days'}, ('sickness', 'daily'): {'daily_amount', 'long_daily_amount'},
    ('health_coverage', 'route_rate'): {'route_rate'},
    ('maternity', 'daily'): {'daily_amount'}, ('maternity', 'monthly'): {'monthly_amount'},
    ('maternity', 'estimate'): {'max_days', 'maximum_leave_amount'},
    ('retirement_age', 'schedule'): {'age_months', 'male_age_months', 'female_age_months'},
    ('pension', 'rate'): {'rate'}, ('pension_shortfall', 'shortfall'): {'missing_months'},
    ('health_coverage', 'rate'): {'effective_rate'}, ('health_coverage', 'amount'): {'fund_payment'},
    ('health_coverage', 'group'): {'group_rate'},
    ('unemployment', 'duration'): {'months'},
    ('unemployment', 'amount'): {'monthly_amount', 'monthly_cap'},
    ('recovery', 'limit'): {'max_days'},
    ('recovery', 'amount'): {'paid_days', 'amount'},
    ('maternity', 'leave'): {'leave_months', 'extra_months', 'max_days', 'max_visits'},
    ('maternity', 'grant'): {'birth_grant', 'voluntary_grant'},
    ('sickness', 'rate'): {'rate', 'long_rate'},
    ('sickness', 'limit'): {'annual_limit', 'remaining_days'},
}
_DAILY = re.compile(r'(?:mỗi|một|từng) ngày|đồng/ngày', re.I)
_MONTHLY = re.compile(r'(?:mỗi|một|từng|hằng|hàng) tháng|đồng/tháng', re.I)
_TOTAL = re.compile(r'tổng (?:tiền|số tiền|cộng (?:được |là )?bao nhiêu)|cả (?:đợt|kỳ)', re.I)
_PROCEDURE = re.compile(r'\b(?:nộp|gửi|chuẩn bị|tiếp nhận|giải quyết)\b.{0,35}\b(?:hồ sơ|giấy tờ|đơn)\b'
                        r'|\b(?:hồ sơ|giấy tờ|đơn)\b.{0,28}\b(?:gồm|gửi|nộp|cần|tiếp nhận)\b', re.I)
_BASIS = re.compile(r'\b(?:tính trên|căn cứ vào|áp dụng khi|với điều kiện|chỉ áp dụng|ngoài ra)\b', re.I)
_SEPARATE_DETAILS = re.compile(r'(?<=[.!?;])\s+|\n+|(?:,\s*|\s+(?:và|còn)\s+)'
                               r'(?=(?:hồ sơ|giấy tờ|đơn |nộp |gửi |thủ tục))', re.I)
_CONDITION = re.compile(r',?\s+(?=(?:sau khi|trước khi|khi|nếu|miễn là)\b)', re.I)
_QUANTITY_IN_PROSE = re.compile(r'\d|\b(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s+(?:mươi|trăm|tuổi|triệu|tháng|ngày)\b', re.I)
_CONCLUSION = re.compile(r'\b(?:như vậy|kết luận|chưa đủ|đủ điều kiện|không (?:được|đủ)|được hưởng|mức hưởng là)\b', re.I)
_UNIT_TERMS = {'tuổi': r'\btuổi\b', 'đồng': r'\b(?:đồng|triệu|nghìn|ngàn|tỷ|tiền)\b',
               '%': r'%|phần trăm|tỷ lệ|tỉ lệ', 'ngày': r'\bngày\b', 'tháng': r'\b(?:tháng|năm)\b'}


def requested_values(extraction, question):
    state, result = extraction.state, extraction.result
    op, target = getattr(state, 'bai_toan', None), getattr(state, 'muc_tieu', None)
    keys = _REQUESTED_VALUES.get((op, target))
    if op in ('sickness', 'maternity') and target == 'amount':
        clauses = re.split(r'(?<=[.?!;])\s+', question)
        question = ' '.join(s for s in clauses if re.search(r'\?|bao nhiêu|mấy|muốn biết|tính (?:cả|giúp)', s, re.I)) or question
        keys = set()
        if _DAILY.search(question):
            keys.update(('daily_amount', 'long_daily_amount'))
            if any(v.key == 'long_daily_amount' for v in result.values):
                keys.update(('ordinary_days', 'long_days'))
        if _MONTHLY.search(question):
            keys.add('monthly_amount')
        if not keys or _TOTAL.search(question):
            keys.add('amount')
        if re.search(r'(?:bao nhiêu|mấy|số) ngày (?:nghỉ|làm việc)|nghỉ (?:bao nhiêu|mấy) ngày', question, re.I):
            keys.update(('max_days', 'paid_days'))
        available = {v.key for v in result.values}
        if (keys - {'long_daily_amount', 'max_days', 'paid_days'}) - available:
            return ()
    return tuple(v for v in result.values if keys is None or v.key in keys)

# Chỉ cho thay cụm từ đồng nghĩa. Mọi dấu phủ định, căn cứ, con số và chủ thể
# phải vẫn khớp nguyên câu do bộ tính kết xuất.
_EQUIVALENT = {
    'ở ngưỡng': 'ở mốc', 'tương đương với': 'được tính thành',
    'trước khi xem xét': 'trước khi xét', 'mỗi tháng': 'hằng tháng',
}
_WORDING = re.compile(r'\b(?:' + '|'.join(map(re.escape, _EQUIVALENT)) + r')\b')


def _canonical_wording(text):
    return _WORDING.sub(lambda m: _EQUIVALENT[m[0]], ' '.join(text.casefold().split()))


def source_item(source):
    article = 'Điều ' + source.article if source.article.isdigit() else source.article
    clause = source.clause
    if source.point:
        clause = f'điểm {source.point} khoản {source.paragraph}'
    elif clause and clause[0].isdigit():
        clause = 'khoản ' + clause
    return {'van_ban': document_name(PurePosixPath(source.path).name), 'dieu': article, 'khoan': clause}


def _cite(source):
    item = source_item(source)
    return ' '.join(item[key] for key in ('khoan', 'dieu', 'van_ban') if item[key] != 'đoạn duy nhất')


def _steps_for(result, value):
    source_keys = {s.key for s in result.sources}
    linked = [s for s in result.steps if s.value_key == value.key and s.person in (None, value.person)
              and s.result == value.amount and isinstance(s.result, bool) == isinstance(value.amount, bool)
              and s.text and s.param_keys and source_keys.issuperset(s.param_keys)]
    if linked or any(s.value_key is not None for s in result.steps):
        return linked
    # Đối tượng cũ có đúng một bước cho mỗi đầu ra theo thứ tự khai báo.
    if len(result.steps) == len(result.values) and all(
            s.result == v.amount and isinstance(s.result, bool) == isinstance(v.amount, bool) for v, s in zip(result.values, result.steps)):
        return [result.steps[result.values.index(value)]]
    return []


def clarification_basis(results, value_key):
    """Dẫn ngắn các điều làm căn cứ cho con số nêu trong câu hỏi lại."""
    articles = {}
    for result in results:
        value = next((v for v in result.values if v.key == value_key), None)
        step = next(iter(reversed(_steps_for(result, value))), None) if value else None
        if step is None:
            return ''
        sources = result.sources_for(step)
        if not set(step.param_keys).issubset(s.key for s in sources):
            return ''
        for source in sources:
            item = source_item(source)
            articles.setdefault(item['van_ban'], {})[item['dieu']] = None
    return ' và '.join(' và '.join(group) + ' ' + document for document, group in articles.items())


def _person(who):
    if who in _PERSON:
        return _PERSON[who]
    return who.replace('child_', 'con thứ ').replace('relative_', 'thân nhân thứ ')


def _amount(value):
    amount, unit = value.amount, value.unit
    if type(amount) is bool:
        return 'có' if amount else 'chưa'
    if isinstance(amount, str):
        return _CODES.get(amount, amount)
    if isinstance(amount, date):
        return spoken(amount)
    if unit.startswith('đồng'):
        number = Decimal(amount)
        rounded = number.to_integral_value(rounding=ROUND_HALF_UP)
        prefix = 'khoảng ' if number != rounded else ''
        return prefix + format(rounded, ',f').replace(',', '.') + ' ' + unit
    if value.key == 'start_workday':
        return f'ngày làm việc thứ {spoken(amount)}'
    if value.key == 'benefit_year':
        return spoken(amount)
    return spoken(amount) + ('' if unit.startswith('%') else ' ') + unit


def retirement_scope(result, months):
    if any(step.result == months and 'voluntary_transition' in step.param_keys for step in result.steps):
        return 'theo diện chuyển tiếp'
    return 'trong điều kiện lao động bình thường'


def _statement(value, state, result):
    if value.kind == 'rule':
        return value.amount
    if value.key.endswith('age_months'):
        sex = value.key.partition('_')[0] if value.key != 'age_months' else state.du_kien.get('sex')
        years, months = divmod(value.amount, 12)
        age = f'{years} tuổi' + (f' {months} tháng' if months else '')
        sex = {'male': 'nam', 'female': 'nữ'}.get(sex, '')
        subject = _person(value.person) if value.person != 'self' else f'lao động {sex}'.strip()
        return f'Tuổi nghỉ hưu của {subject} {retirement_scope(result, value.amount)} là {age}.'
    label = _LABELS.get(value.key)
    if value.party:
        party = 'người lao động' if value.party == 'employee' else 'người sử dụng lao động'
        fund = value.key.removeprefix(value.party + '_').removesuffix('_rate')
        label = f'Phần {party} đóng ' + _FUND.get(fund, 'vào quỹ')
    subject = f' của {_person(value.person)}' if value.person != 'self' else ''
    condition = ' nếu đủ các điều kiện hưởng' if value.kind == 'conditional' else ''
    if getattr(state, 'muc_tieu', None) == 'topup_example':
        condition = ' nếu thuộc diện tăng thêm theo khoản 2 Điều 1'
    return f'{label or "Mức hưởng"}{subject}{condition} là {_amount(value)}.'


class GroundedAnswer:
    def __init__(self, extraction, question=""):
        result, state = extraction.result, extraction.state
        self.target = getattr(state, 'muc_tieu', None)
        values = requested_values(extraction, question) or result.values
        units = {'tuổi' if v.key.endswith('age_months') else v.unit.split('/')[0].split()[0] for v in values}
        self.unit_terms = tuple(re.compile(_UNIT_TERMS[u], re.I) for u in units if u in _UNIT_TERMS)
        descriptions = [_statement(v, state, result) for v in values]
        self.statements = tuple(dict.fromkeys(descriptions))
        if result.status == Status.INELIGIBLE:
            self.statements = (result.reason.rstrip('.') + '.',)
            if state.chu_the != 'self':
                self.statements = (f'Với {_person(state.chu_the)}, ' + self.statements[0][:1].lower()
                                   + self.statements[0][1:],)
        self.rules = {}
        self.main_rule = None
        self.multiple = ()
        cited, other, used = [], [], []
        for value, statement in zip(values, descriptions):
            linked = _steps_for(result, value)
            sources = []
            for step in linked:
                citations = result.sources_for(step)
                if citations:
                    sources.extend(citations)
                    self.rules[step.text] = ' và '.join(dict.fromkeys(_cite(s) for s in citations))
                    self.main_rule = step.text
            if sources:
                used.extend(sources)
                basis = ' và '.join(dict.fromkeys(_cite(s) for s in sources))
                cited.append(f'Theo {basis}, {statement[:1].lower()}{statement[1:]}')
            else:
                other.append(statement)
        if result.status == Status.OK and len(self.statements) > 1 and cited:
            self.multiple = tuple(dict.fromkeys(cited + other))
        if result.status == Status.INELIGIBLE:
            self.main_rule = None
            self.rules.clear()
        initial = result.sources[-1] if result.status == Status.INELIGIBLE else result.sources[0]
        self.sources = tuple(dict.fromkeys(used)) if used else (initial,)
        self.basis = _cite(initial)

    def render(self, rule=None, wording=None):
        if self.multiple:
            return ' '.join((*self.multiple, _END))
        first, *rest = self.statements
        rule = rule or self.main_rule
        if rule:
            wording = wording or rule
            return ' '.join([f'Theo {self.rules[rule]}, {wording[:1].lower()}{wording[1:]}',
                             f'Như vậy, {first[:1].lower()}{first[1:]}', *rest, _END])
        return ' '.join([f'Theo {self.basis}, {first[:1].lower()}{first[1:]}', *rest, _END])

    def context(self, retrieval):
        anchors = '\n'.join(dict.fromkeys(f'Nguồn: {_cite(s)}\n{s.quote}' for s in self.sources))
        return (f'{anchors}\n\n{retrieval}\n\n[DỮ KIỆN TÍNH SẴN THEO LUẬT]\n' + self.render()
                + '\nCác câu giải thích đã đối chiếu:\n' + '\n'.join(self.rules)
                + '\nChỉ diễn giải ngắn một bước tính phù hợp. Giữ nguyên số, chủ thể, điều kiện và căn cứ.')

    def checked(self, generated):
        # Chỉ ghép một câu có căn cứ đã gắn với bước tính. So khớp cả câu
        # giữ đúng phủ định, người nhận và cặp số/đơn vị khi có nhiều kết quả.
        text = ' '.join(generated.split())
        fallback = self.render()
        if self.multiple or not self.main_rule:
            return fallback
        rule = self.main_rule
        prefix = f'Theo {self.rules[rule]}, '
        _, separator, conclusion = fallback.partition(' Như vậy, ')
        if text.startswith(prefix) and separator and text.endswith(separator + conclusion):
            text = text[len(prefix):-len(separator + conclusion)]
        if _canonical_wording(text) == _canonical_wording(rule):
            return self.render(rule, wording=text)
        return fallback

    def overlay(self, legacy, legacy_sources):
        """Giữ các chỉ dẫn độc lập với phép tính và các nguồn được dẫn ở phần giữ lại."""
        from question_text import states_quantity
        from refusal import is_refusal
        verified = self.checked(legacy)
        if self.target in ('father_rule', 'topup_example') or not legacy or legacy == verified or is_refusal(legacy):
            return verified, []
        details = []
        for sentence in _SEPARATE_DETAILS.split(legacy):
            if not sentence or sentence.endswith('?') or sentence.casefold() in verified.casefold():
                continue
            if _PROCEDURE.search(sentence):
                if self.target in ('deadline', 'eligibility'):
                    continue
                instruction, *conditions = _CONDITION.split(sentence, maxsplit=1)
                if conditions and _QUANTITY_IN_PROSE.search(conditions[0]):
                    sentence = instruction.rstrip(' ,;') + '.'
                if not _PROCEDURE.search(sentence):
                    continue
            quantified = states_quantity(sentence) or _QUANTITY_IN_PROSE.search(sentence)
            if quantified and (not _PROCEDURE.search(sentence) or any(unit.search(sentence) for unit in self.unit_terms)
                               or not states_quantity(sentence)):
                continue
            if not _BASIS.search(sentence) and _CONCLUSION.search(sentence):
                continue
            detail = sentence.strip(' ,;')
            if detail and detail not in details:
                details.append(detail[:1].upper() + detail[1:] + ('' if detail.endswith(('.', '!')) else '.'))
        if not details:
            return verified, []
        detail = ' '.join(details)
        cited = [s for s in legacy_sources if s['van_ban'] and s['van_ban'].casefold() in detail.casefold()
                 and (not s['dieu'] or re.search(r'\b' + re.escape(s['dieu'].split('.')[0]) + r'\b', detail, re.I))]
        return verified.removesuffix(_END) + detail + ' ' + _END, cited
