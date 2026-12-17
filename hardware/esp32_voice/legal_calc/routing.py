"""Chọn phần dữ kiện của một lượt. Truy vấn do bộ trích viết không phải lời khai."""
import re

from question_text import NUMBER_WORDS, QUANTITY_ANSWER, is_follow_up, states_quantity
from spoken_quantities import normalize, quantity_mentions
from .answer import _steps_for, requested_values
from .extract_evidence import names_other_subject
from .extract_schema import RULE_TARGETS
from .types import Status

_TOPICS = {
    'retirement_age': r'(?:tuổi.*(?:nghỉ|về) hưu|(?:nghỉ|về) hưu.*tuổi|đã nghỉ hưu được chưa)',
    'pension': r'lương hưu|(?:nghỉ|về) hưu',
    'pension_shortfall': r'(?:còn|đóng|thời gian) thiếu|đóng (?:bù|thêm|tiếp)',
    'lump_sum': r'(?:bảo hiểm xã hội|bhxh|rút bảo hiểm) (?:một|1) lần',
    'contributions': r'mức đóng|tỷ lệ đóng|đóng.*(?:tiền|phần trăm|thu nhập)|bị trừ|hỗ trợ đóng|(?:chậm|trốn) đóng|lương cơ sở|bhyt hộ gia đình',
    'occupational_injury': r'tai nạn lao động|bệnh nghề nghiệp',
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
    'start_window': r'bắt đầu nghỉ|thời hạn nghỉ', 'recipient_limit': r'(?:mấy|bao nhiêu|số) (?:thân nhân|người)',
    'funeral_factor': r'(?:mấy|bao nhiêu|số|hệ số) lần|hệ số mai táng',
    'monthly_rates': r'tỷ lệ|tỉ lệ|phần trăm|mấy phần|bao nhiêu %',
    'duration_cap': r'tối đa|tối nhiều|nhiều nhất|trần thời gian', 'wage_period': r'tháng lương|tháng.*bình quân',
    'filing_window': r'thời hạn nộp|nộp.*(?:bao lâu|mấy tháng|bao nhiêu tháng)',
    'qualifying_period': r'đóng.*(?:bao lâu|mấy tháng|bao nhiêu tháng)',
    'base_salary': r'lương cơ sở', 'household_share': r'(?:người|thành viên) thứ nhất|người đầu tiên',
    'route_rate': r'(?:tỷ lệ|tỉ lệ|phần trăm|%)|mức hưởng (?:trên|của) thẻ',
    'year_factors': r'mỗi năm|(?:mấy|bao nhiêu) tháng mức bình quân',
    'benefit_type': r'chi trả|chế độ|một lần|hằng tháng|hàng tháng|trả thay',
    'daily': r'mỗi ngày|một ngày|đồng/ngày', 'estimate': r'tối đa|nghỉ đủ|ước tính',
    'schedule': _TOPICS['retirement_age'], 'retirement_month': r'khi nào|tháng nào|ngày nào|tháng mấy',
    'eligibility': r'điều kiện|được (?:không|chưa)|có (?:được|thuộc)|đủ tuổi',
    'rate': r'tỷ lệ|tỉ lệ|phần trăm|bao nhiêu %|mức hưởng',
    'amount': _MONEY, 'gross': _MONEY, 'all': _MONEY, 'grant': r'trợ cấp|một lần',
    'shortfall': _TOPICS['pension_shortfall'], 'options': r'đóng (?:bù|tiếp)|phương thức',
    'projection': r'nếu|tiếp tục|bảo lưu', 'adjustment': r'tăng|điều chỉnh',
    'deadline': r'hạn|ngày nào', 'duration': _DAYS, 'leave': _DAYS, 'limit': _DAYS,
    'group': r'nhóm|mức hưởng', 'local': r'địa phương|tỉnh', 'funeral': r'mai táng',
    'monthly': r'(?:mỗi|một|hằng|hàng) tháng|đồng/tháng', 'lump_sum': r'tuất.*(?:một|1) lần',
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
_SURVIVING_PARENT = re.compile(r'\b(?:mẹ|vợ)(?: (?:của|người|tôi|em|mình|đã|vừa))* (?:chết|mất|qua đời|từ trần)\b'
                               r'|\bchỉ (?:có )?(?:người )?(?:mẹ|vợ) (?:đang |có )?(?:tham gia|đóng)\b')
_INJURY_EXCLUSION = re.compile(r'mâu thuẫn (?:cá nhân|của chính nạn nhân)|không liên quan (?:đến )?(?:việc thực hiện |nhiệm vụ |công việc)'
                               r'|tự (?:hủy hoại|gây (?:thương tích|tổn hại))|ma t[uú]y|chất gây nghiện')
_SICKNESS_EXCLUSION = re.compile(r'tự gây (?:thương tích|tổn hại)|không (?:đủ điều kiện|được) hưởng (?:chế độ )?ốm đau')


def mentions_special_work(text):
    return any(not _NEGATED.search(text[:m.start()]) for m in _SPECIAL_WORK.finditer(text))


def unsupported_work(op, facts, text):
    if (op == 'sickness' and facts.get('conditions') == 'listed_hazard'
            and facts.get('participant_group') == 'employee' and not re.search(r'công an|quân đội|lực lượng vũ trang', text)):
        return False
    return mentions_special_work(text)


def personal_request(question):
    return bool(_PERSONAL.search(_ASKING.sub('', question)))


def repeats_pending_question(prior, utterance, reply):
    if not prior or not prior.question or not reply.rstrip().endswith('?'):
        return False
    if names_other_subject(utterance.casefold(), prior.chu_the):
        return False
    for text in (utterance.casefold(), reply.casefold()):
        topics = {op for op, words in _TOPICS.items() if re.search(words, text)}
        if topics and prior.bai_toan not in topics:
            return False
    question = normalize(reply).rstrip(' ?')
    if question == normalize(prior.question).rstrip(' ?'):
        return True
    if prior.missing_key in ('as_of', 'period', 'pay_month'):
        return bool(re.search(r'\b(?:năm|tháng|ngày|thời điểm)\b', question)
                    and re.search(r'\b(?:tra|áp dụng|muốn tính|muốn xét)\b', question)
                    and any(quantity_mentions(normalize(utterance), 'date')))
    # Hai câu hỏi khác cách xưng hô vẫn có thể gọi tên cùng một dữ kiện.
    terms = (r'giới tính|nam hay nữ|nam hay là nữ', r'ngày sinh|tháng sinh|năm sinh',
             r'lương (?:đóng|bình quân)|bình quân lương', r'tháng (?:thực |đã )?đóng',
             r'số con|mấy con', r'mức suy giảm|tỷ lệ suy giảm')
    return any(re.search(term, question) and re.search(term, normalize(prior.question)) for term in terms)


def asks_father_pay_rule(question, history=()):
    """Chỉ nhận câu hỏi chung về tiền nghỉ của người chồng khi vợ sinh."""
    text = question.casefold()
    other_period = r'\b(?:19\d\d|20\d\d|năm (?:hai nghìn|nay|sau|trước|ngoái)|tháng (?:sau|trước)|trước đây)\b'
    if _SURVIVING_PARENT.search(text):
        return False
    if history and is_follow_up(question) and (re.search(other_period, history[-1][0], re.I)
                                               or _SURVIVING_PARENT.search(history[-1][0].casefold())):
        return False
    if re.search(other_period, text) or re.search(r'\d|một lần|tự nguyện|mang thai hộ|nhận nuôi|dưỡng sức|sảy|thai chết|'
                 r'qua đời|mất sau sinh|thủ tục|hồ sơ|trước đây|năm (?:nay|sau|trước|ngoái)|'
                 r'không (?:đóng|nghỉ|tham gia)|chưa (?:đóng|tham gia)|lương (?:tôi|của)|triệu|nghìn', text):
        return False
    father = r'(?:chồng|người cha|người bố|lao động nam)'
    birth = r'vợ\s+(?:vừa\s+|mới\s+)?(?:sinh|đẻ)'
    return (bool(re.search(r'\b' + father + r'\b.{0,30}\bnghỉ\b.{0,25}\b' + birth +
                           r'\b|\b' + birth + r'\b.{0,25}\b' + father + r'\b.{0,20}\bnghỉ\b', text))
            and bool(re.search(r'\b(?:(?:được|nhận|hưởng) (?:tiền|trợ cấp)(?: thai sản| cho ngày nghỉ)?'
                               r'(?: hay)? không|(?:tiền nghỉ|trợ cấp thai sản|mức hưởng) '
                               r'(?:được )?tính (?:như |thế )?nào)(?: ạ)?[?!.\s]*$', text)))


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
    requests = [s for s in re.split(r'[?;]+|\bvà (?=(?:mức|tỷ lệ|tiền|điều kiện|thủ tục|chồng|tuất))|\b(?:cũng|còn) muốn biết', text)
                if s.strip(' .!')]
    for part in requests if len(requests) > 1 else ():
        topics = {name for name, pattern in _TOPICS.items() if re.search(pattern, part)}
        if topics and op not in topics:
            return 'multiple_topics'
    topics_now = {name for name, pattern in _TOPICS.items() if re.search(pattern, text)}
    if state.rule_only and (op, target) in (('maternity', 'father_rule'), ('pension', 'topup_example')):
        if topics_now - {op}:
            return 'multiple_topics'
        if result.status == Status.OK and result.values and all(_steps_for(result, v) for v in result.values):
            return 'verified'
        return 'unverified_basis'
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
    if op == 'contributions' and state.du_kien.get('kind') in ('late_payment', 'evasion'):
        if re.search(r'(?:xử|tiền|mức) phạt|phạt (?:tiền|vi phạm|hành chính)', text):
            return 'wrong_target'
        if target == 'amount':
            normalized = normalize(text)
            if (re.search(r'\b(?:(?:hai|nhiều|các|\d+) khoản|khoản thứ (?:hai|2))\b', normalized)
                    or any(len({m.value for m in quantity_mentions(normalized, unit)}) > 1
                           for unit in ('money', 'days'))):
                return 'multiple_arrears'
        if (not re.search(r'\b(?:bhxh|bhtn|bảo hiểm xã hội|bảo hiểm thất nghiệp)\b', text)
                or re.search(r'\b(?:bhyt|bảo hiểm y tế|tự nguyện)\b', text)):
            return 'wrong_topic'
    if op == 'occupational_injury':
        if _INJURY_EXCLUSION.search(text) or re.search(r'(?:tái giám định|giám định (?:lại|tổng hợp))', text):
            return 'uncertain'
        if re.search(r'bồi thường|viện phí|chi phí (?:y tế|điều trị)', text):
            return 'wrong_target'
        if re.search(r'\b(?:ai|bên nào|trả thay)\b', text) and state.du_kien.get('employer_failed_to_insure') is not True:
            return 'unconfirmed'
    if op == 'maternity' and _SURVIVING_PARENT.search(text):
        return 'uncertain'
    if op == 'sickness' and _SICKNESS_EXCLUSION.search(text):
        return 'uncertain'
    if (_MONEY_REQUEST.search(text) and target not in ('amount', 'all', 'grant', 'gross', 'monthly', 'daily', 'estimate', 'funeral', 'base_salary')
            or _RATE_REQUEST.search(text) and target in ('schedule', 'shortfall', 'leave', 'limit', 'duration')
            or op == 'pension' and re.search(r'tuất|thẻ bhyt|hưu trí xã hội', text)
            or op == 'retirement_age' and re.search(r'lương hưu|đóng.*(?:thiếu|đủ chế độ)', text)):
        return 'wrong_target'
    if extracted.status == 'need_input':
        if state.rule_only:
            return 'general_rule'
        if not (continuing and not prior.rule_only or personal_request(text)) or _RULE.search(text):
            return 'general_rule'
        if (target in ('leave', 'limit', 'group') or (target == 'eligibility' and op != 'retirement_age')
                or not state.missing_key or not extracted.question):
            return 'general_rule'
        return 'missing_personal'
    public_lookup = state.rule_only and (op == 'unemployment' and target in RULE_TARGETS[op]
                                         or (op, target) == ('contributions', 'base_salary'))
    if (result.status != Status.OK or not result.sources or not result.values or result.missing_slots
            or result.missing_params or state.missing_key or state.unconfirmed or (not state.evidence and not public_lookup)
            or state.du_kien.keys() != state.evidence.keys()):
        return 'unconfirmed'
    utterances = {question, *(q for q, _ in history)}
    if any(e.utterance not in utterances or not e.quote for e in state.evidence.values()):
        return 'unconfirmed'
    if (unsupported_work(op, state.du_kien, text)
            or (_RULE.search(text) and target != 'schedule' and target not in RULE_TARGETS.get(op, ()))):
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
