"""Kết xuất kết quả đã kiểm và căn cứ cho cùng một lượt web/robot."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import PurePosixPath
import re

from doc_names import document_name
from .common import spoken
from .types import Status


_LABELS = {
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
    ('unemployment', 'duration'): {'months'},
    ('unemployment', 'amount'): {'monthly_amount', 'monthly_cap'},
    ('recovery', 'limit'): {'max_days'},
    ('recovery', 'amount'): {'paid_days', 'amount'},
    ('maternity', 'leave'): {'leave_months', 'extra_months', 'max_days', 'max_visits'},
    ('sickness', 'rate'): {'rate', 'long_rate'},
}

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
    elif clause[0].isdigit():
        clause = 'khoản ' + clause
    return {'van_ban': document_name(PurePosixPath(source.path).name), 'dieu': article, 'khoan': clause}


def _cite(source):
    item = source_item(source)
    return ' '.join(item[key] for key in ('khoan', 'dieu', 'van_ban') if item[key] != 'đoạn duy nhất')


def clarification_basis(results, value_key):
    """Dẫn ngắn các điều làm căn cứ cho con số nêu trong câu hỏi lại."""
    articles = {}
    for result in results:
        value = result.value(value_key)
        step = next((s for s in reversed(result.steps) if s.param_keys and s.result == value), None)
        if step is None:
            return ''
        primary = {source.key: source for source in reversed(result.sources)}
        for key in step.param_keys:
            if key not in primary:
                return ''
            item = source_item(primary[key])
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
    return f'{label or "Mức hưởng"}{subject}{condition} là {_amount(value)}.'


class GroundedAnswer:
    def __init__(self, extraction):
        result, state = extraction.result, extraction.state
        self.sources = result.sources
        keys = _REQUESTED_VALUES.get((getattr(state, 'bai_toan', None), getattr(state, 'muc_tieu', None)))
        values = tuple(v for v in result.values if not keys or v.key in keys) or result.values
        descriptions = [_statement(v, state, result) for v in values]
        self.statements = tuple(dict.fromkeys(descriptions))
        if result.status == Status.INELIGIBLE:
            self.statements = (result.reason.rstrip('.') + '.',)
            if state.chu_the != 'self':
                self.statements = (f'Với {_person(state.chu_the)}, ' + self.statements[0][:1].lower()
                                   + self.statements[0][1:],)
        steps = [s for s in result.steps if s.text and s.param_keys]
        by_key = {s.key: s for s in reversed(result.sources)}
        self.rules = {s.text: ' và '.join(dict.fromkeys(_cite(by_key[k]) for k in s.param_keys if k in by_key))
                      for s in steps if any(k in by_key for k in s.param_keys)}
        self.main_rule = None
        self.multiple = ()
        cited, other = [], []
        for value, statement in zip(values, descriptions):
            matching = [step.text for step in steps if step.text in self.rules and step.result == value.amount
                        and isinstance(step.result, bool) == isinstance(value.amount, bool)]
            if matching:
                self.main_rule = matching[-1]
                basis = ' và '.join(dict.fromkeys(self.rules[text] for text in matching))
                cited.append(f'Theo {basis}, {statement[:1].lower()}{statement[1:]}')
            else:
                other.append(statement)
        if result.status == Status.OK and len(self.statements) > 1 and cited:
            self.multiple = tuple(dict.fromkeys(cited + other))
        if result.status == Status.INELIGIBLE:
            self.main_rule = None
            self.rules.clear()
        self.basis = _cite(result.sources[-1] if result.status == Status.INELIGIBLE else result.sources[0])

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
