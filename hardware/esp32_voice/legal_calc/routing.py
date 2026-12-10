"""Chọn phần dữ kiện của một lượt. Truy vấn do bộ trích viết không phải lời khai."""
import re

from question_text import NUMBER_WORDS, QUANTITY_ANSWER, is_follow_up, states_quantity
from .answer import _steps_for, requested_values
from .types import Status

_TOPICS = {
    'retirement_age': r'(?:tuổi.*(?:nghỉ|về) hưu|(?:nghỉ|về) hưu.*tuổi|đã nghỉ hưu được chưa)',
    'pension': r'lương hưu|(?:nghỉ|về) hưu',
    'pension_shortfall': r'(?:còn|đóng|thời gian) thiếu|đóng (?:bù|thêm|tiếp)',
    'lump_sum': r'(?:bảo hiểm xã hội|bhxh|rút bảo hiểm) (?:một|1) lần',
    'contributions': r'mức đóng|tỷ lệ đóng|đóng.*(?:tiền|phần trăm|thu nhập)|bị trừ|hỗ trợ đóng',
    'unemployment': r'thất nghiệp|bhtn',
    'health_coverage': r'bảo hiểm y tế|bhyt|mức hưởng.*thẻ',
    'sickness': r'ốm|bệnh dài ngày|nghỉ chăm con',
    'maternity': r'thai sản|sinh (?:con|đôi|ba|lần|thường|mổ|\d)|nghỉ sinh|vợ.*(?:sinh|đẻ)|khám thai|đặt vòng|triệt sản',
    'recovery': r'dưỡng sức|phục hồi sức',
    'survivor': r'tuất|mai táng',
    'social_pension': r'(?:trợ cấp )?hưu trí xã hội',
}
_MONEY = r'tiền|đồng|mức hưởng|mức đóng|bị trừ|mỗi (?:tháng|ngày).{0,24}bao nhiêu'
_DAYS = r'bao lâu|mấy (?:ngày|tháng)|bao nhiêu (?:ngày|tháng)|tối đa|thời gian (?:nghỉ|hưởng)'
_TARGETS = {
    'schedule': _TOPICS['retirement_age'], 'retirement_month': r'khi nào|tháng nào|ngày nào|tháng mấy',
    'eligibility': r'điều kiện|được (?:không|chưa)|có (?:được|thuộc)|đủ tuổi',
    'rate': r'tỷ lệ|tỉ lệ|phần trăm|bao nhiêu %|mức hưởng',
    'amount': _MONEY, 'gross': _MONEY, 'all': _MONEY, 'grant': r'trợ cấp|một lần',
    'shortfall': _TOPICS['pension_shortfall'], 'options': r'đóng (?:bù|tiếp)|phương thức',
    'projection': r'nếu|tiếp tục|bảo lưu', 'adjustment': r'tăng|điều chỉnh',
    'deadline': r'hạn|ngày nào', 'duration': _DAYS, 'leave': _DAYS, 'limit': _DAYS,
    'group': r'nhóm|mức hưởng', 'local': r'địa phương|tỉnh', 'funeral': r'mai táng',
    'monthly': r'tuất.*(?:hằng|hàng) tháng', 'lump_sum': r'tuất.*(?:một|1) lần',
}
_PERSONAL = re.compile(r'\b(?:tôi|mình|em|tui|của (?:anh|chị|cháu)|anh năm nay|chị là)\b', re.I)
_ASKING = re.compile(r'\b(?:(?:cho|giúp) (?:tôi|em|mình) (?:hỏi|biết)|(?:tôi|em|mình) '
                     r'(?:(?:chỉ |xin |muốn |cần )?(?:hỏi|biết|tìm hiểu)))\b', re.I)
_RULE = re.compile(r'công thức|quy (?:tắc|định) chung|đối tượng nào|kể từ khi|'
                   r'trong bao lâu kể từ|bao nhiêu lần mức tham chiếu|tối đa.*(?:mỗi|trong) năm', re.I)
_MONEY_REQUEST = re.compile(r'(?:bao nhiêu|mấy) (?:tiền|đồng)|số tiền|tiền (?:nghỉ|trợ cấp)|lương hưu bao nhiêu tiền')
_RATE_REQUEST = re.compile(r'(?:bao nhiêu|mấy) (?:phần trăm|%)|(?:tỷ|tỉ) lệ')
_SPECIAL_WORK = re.compile(r'nặng nhọc|độc hại|nguy hiểm|hầm lò|công an|quân đội|lực lượng vũ trang')
_NEGATED = re.compile(r'(?:không|chưa)(?: (?:làm|làm việc|thuộc|phải|trong|điều kiện|nghề))*\s*$')


def mentions_special_work(text):
    return any(not _NEGATED.search(text[:m.start()]) for m in _SPECIAL_WORK.finditer(text))


def personal_request(question):
    return bool(_PERSONAL.search(_ASKING.sub('', question)))


def comparison_rule(rule, question):
    return rule if is_follow_up(question) and not personal_request(question) else None


def check_request(extracted, question, history, prior):
    if extracted.status not in ('ok', 'need_input'):
        return extracted.status
    state, result = extracted.state, extracted.result
    if not state or not result:
        return 'uncertain'
    op, target = state.bai_toan, state.muc_tieu
    text = question.casefold()
    # Một bộ tính chỉ trả một chủ đề. Giữ cả lời đáp legacy nếu câu có thêm yêu cầu độc lập.
    requests = re.split(r'[?]+|\bvà (?=(?:mức|tỷ lệ|tiền|điều kiện|thủ tục))|\b(?:cũng|còn) muốn biết', text)
    for part in requests[1:]:
        if part.strip(' .') and any(name != op and re.search(pattern, part) for name, pattern in _TOPICS.items()):
            return 'multiple_topics'
    topics_now = {name for name, pattern in _TOPICS.items() if re.search(pattern, text)}
    if prior and topics_now and op not in topics_now:
        return 'wrong_topic'
    continuing = prior and state.turn > 1 and (op, state.chu_the) == (prior.bai_toan, prior.chu_the)
    if continuing and history and (prior.question or is_follow_up(question)):
        evidence_texts = dict.fromkeys(ev.utterance.casefold() for ev in prior.evidence.values())
        text = ' '.join([*evidence_texts, history[-1][0].casefold(), text])
    if op not in _TOPICS or not re.search(_TOPICS[op], text):
        return 'wrong_topic'
    if target not in _TARGETS or not re.search(_TARGETS[target], text):
        return 'wrong_target'
    if (_MONEY_REQUEST.search(text) and target not in ('amount', 'all', 'grant', 'gross', 'monthly', 'funeral')
            or _RATE_REQUEST.search(text) and target in ('schedule', 'shortfall', 'leave', 'limit', 'duration')
            or op == 'pension' and re.search(r'tuất|thẻ bhyt|hưu trí xã hội', text)
            or op == 'retirement_age' and re.search(r'lương hưu|đóng.*(?:thiếu|đủ chế độ)', text)):
        return 'wrong_target'
    if extracted.status == 'need_input':
        if not (continuing and not prior.rule_only or personal_request(text)) or _RULE.search(text):
            return 'general_rule'
        if (target in ('leave', 'limit', 'group') or (target == 'eligibility' and op != 'retirement_age')
                or not state.missing_key or not extracted.question):
            return 'general_rule'
        return 'missing_personal'
    if (result.status != Status.OK or not result.sources or not result.values or result.missing_slots
            or result.missing_params or state.missing_key or state.unconfirmed or not state.evidence
            or state.du_kien.keys() != state.evidence.keys()):
        return 'unconfirmed'
    utterances = {question, *(q for q, _ in history)}
    if any(e.utterance not in utterances or not e.quote for e in state.evidence.values()):
        return 'unconfirmed'
    if mentions_special_work(text) or (_RULE.search(text) and target != 'schedule'):
        return 'uncertain'
    if op == 'retirement_age' and target != 'schedule' and 'work_class' not in state.evidence:
        return 'unconfirmed_work'
    if target == 'schedule' and 'sex' not in state.evidence:
        return 'unconfirmed'
    if (op in ('retirement_age', 'pension') and state.du_kien.get('sex') != 'both'
            and re.search(r'\b(?:nam\s*(?:,|và|lẫn|hay|hoặc|/)\s*nữ|nữ\s*(?:,|và|lẫn|hay|hoặc|/)\s*nam|hai giới)\b', text)):
        return 'multiple_subjects'
    values = requested_values(extracted, question)
    if not values:
        return 'wrong_unit'
    if any(not any(s.value_key == v.key for s in _steps_for(result, v)) for v in values):
        return 'unverified_basis'
    if op == 'pension' and ('suy giảm' in text or 'trước tuổi' in text or 'nghỉ sớm' in text):
        if not state.du_kien.get('early'):
            return 'unconfirmed'
    return 'verified'


def should_clarify(extracted, legacy_answer):
    if not extracted.question:
        return False
    answer = (legacy_answer or '').casefold()
    target = extracted.state.muc_tieu
    units = {'schedule': r'tuổi', 'rate': r'%|phần trăm', 'amount': r'đồng|triệu|nghìn|ngàn|tỷ|tỉ',
             'shortfall': r'tháng|năm', 'retirement_month': r'tháng|ngày'}
    if target == 'schedule' and re.search(rf'\btuổi\s+(?:\d+|{NUMBER_WORDS})\b', answer):
        return False
    if target not in units:
        return not states_quantity(answer)
    return not any(re.search(units[target], m[0]) for m in QUANTITY_ANSWER.finditer(answer))
