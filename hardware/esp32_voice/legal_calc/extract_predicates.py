"""Đối chiếu một cờ với vị từ trong lời khai, kể cả khi trích dẫn bỏ mất chữ phủ định."""
import re


# Mỗi mẫu gọi tên chính điều kiện của ô. Một số cách nói diễn đạt điều ngược lại.
_POSITIVE = {
    'ordinary_exhausted': r'(?:dùng |hưởng )?hết (?:hạn|thời hạn|số ngày) (?:hưởng |nghỉ )?(?:ốm đau )?(?:thông )?thường',
    'first_assessment': r'giám định (?:mức suy giảm )?lần đầu',
    'employer_failed_to_insure': r'(?:công ty|doanh nghiệp|người sử dụng lao động|đơn vị) (?:đã )?không đóng',
    'official_incomplete': r'hồ sơ (?:gốc |chính thức )?(?:chỉ (?:có|ghi) năm sinh|thiếu (?:ngày|tháng) sinh)',
    'elect_normal': r'chọn (?:lộ trình|tuổi nghỉ hưu) (?:chung|bình thường)',
    'start_before_reform': r'đóng bắt buộc theo nhóm (?:được )?áp sàn trước',
    'early': r'nghỉ hưu (?:sớm|trước tuổi) do suy giảm',
    'continue_paying': r'tiếp tục đóng (?:bảo hiểm xã hội )?đến (?:lúc|khi|tuổi) nghỉ',
    'continued_pre1995': r'nghỉ hưởng mất sức trước mốc chuyển tiếp (?:và|rồi) (?:vẫn |tiếp tục )?hưởng',
    'has_pre_reform': r'(?:tháng đóng|thời gian đóng|thời gian bảo lưu) trước (?:cải cách|mốc chuyển tiếp)',
    'paid_net_support': r'trừ (?:phần |khoản )?(?:nhà nước )?hỗ trợ',
    'risk_approval': r'quyết định giảm (?:mức )?đóng còn hiệu lực',
    'disability_hire_relief': r'đăng ký giảm đóng khi tuyển người khuyết tật',
    'joint_fiscal_year': r'cùng tham gia trong (?:cùng |một )?năm tài chính',
    'insured_at_end': r'(?:xác nhận )?đang đóng (?:bảo hiểm thất nghiệp )?khi nghỉ',
    'exclusion_in_wait': r'(?:thuộc|có) (?:trường hợp|diện) (?:bị )?loại trừ trong thời gian chờ',
    'pending_at_transition': r'(?:chờ|đợi) quyết định (?:khi|lúc) luật mới có hiệu lực',
    'child_card_extended': r'thẻ (?:theo diện )?trẻ em (?:được gia hạn|còn hiệu lực)',
    'primary_facility': r'(?:thuộc diện )?hưởng đủ tại cơ sở ban đầu',
    'temporary_basic': r'(?:được )?tạm xếp (?:vào )?cấp cơ bản',
    'low_cost': r'chi phí (?:một lượt )?(?:đã được xác nhận )?dưới ngưỡng',
    'continuous_5y': r'(?:liên tục (?:đủ )?(?:5|năm) năm|(?:5|năm) năm liên tục)',
    'copay_above_threshold': r'(?:xác nhận )?vượt ngưỡng cùng chi trả',
    'own_compulsory_right': r'(?:đủ|có) (?:quyền|điều kiện hưởng) thai sản bắt buộc',
    'employment_ended_before_birth': r'(?:chấm dứt hợp đồng|thôi việc) trước khi sinh',
    'posthumous': r'sinh sau khi (?:cha|bố|người được bảo hiểm) (?:mất|chết)',
    'maintenance_duty': r'nghĩa vụ nuôi dưỡng',
    'salaried_and_compulsory': r'(?:hưởng|nhận) lương (?:và|vừa) tham gia (?:bảo hiểm xã hội )?bắt buộc',
    'shortfall_paid': r'đóng (?:tiếp|bù) (?:một lần |1 lần )?(?:cho )?(?:số )?tháng (?:còn )?thiếu',
    'active_card': r'(?:còn |đang |có )?(?:hiệu lực|giá trị sử dụng)|còn hạn',
    'surgery': r'(?:(?:sinh|đẻ|phải) )?mổ|phẫu thuật',
    'stopped': r'(?:ngừng|dừng|thôi) (?:đóng|tham gia)',
    'requested': r'(?:đề nghị|yêu cầu|xin) hưởng',
    'vn_citizen': r'công dân việt nam|quốc tịch việt nam',
    'compulsory': r'(?:đóng|tham gia) (?:bảo hiểm xã hội )?bắt buộc',
    'current_bb': r'đang (?:đóng|tham gia) (?:bảo hiểm xã hội )?bắt buộc',
    'currently_compulsory': r'đang (?:đóng|tham gia) (?:bảo hiểm xã hội )?bắt buộc',
    'currently_voluntary': r'đang (?:đóng|tham gia) (?:bảo hiểm xã hội )?tự nguyện',
    'eligible_event': r'(?:xác nhận nghỉ hưởng|đủ điều kiện hưởng|thuộc diện hưởng) ốm đau',
    'overlapping': r'trùng(?: với)? (?:thời gian|chế độ|đợt nghỉ)',
    'still_unwell': r'(?:sức khỏe|sức khoẻ) (?:còn )?(?:yếu|kém)',
    'other_leave': r'nghỉ (?:theo |hưởng )?chế độ khác',
    'inpatient': r'(?:điều trị )?nội trú',
    'poor_or_near_poor': r'hộ (?:cận )?nghèo',
    'age_qualified': r'đủ (?:điều kiện về )?tuổi (?:nghỉ )?hưu',
    'pension_eligible': r'đủ điều kiện hưởng lương hưu',
    'confirmed_preserved': r'(?:đã |được )?(?:xác nhận )?bảo lưu',
    'severe_disability': r'khuyết tật đặc biệt nặng',
    'prescribed_rest': r'chỉ định (?:nghỉ )?dưỡng thai',
    'infertility_leave': r'nghỉ (?:để )?điều trị vô sinh',
    'returned_early': r'(?:đi|trở lại) làm (?:sớm|trước hạn)',
    'listed_long_illness': r'(?:thuộc|trong) danh mục bệnh (?:cần chữa trị )?dài ngày',
    'filing_timely': r'nộp (?:đủ )?(?:hồ sơ )?(?:đúng|trong) (?:thời )?hạn',
    'lawful_end': r'(?:nghỉ việc|chấm dứt hợp đồng) (?:đúng|hợp) (?:pháp|luật)',
    'occupational_death': r'(?:mất|chết) (?:vì|do) (?:tai nạn lao động|bệnh nghề nghiệp)',
    'court_declared': r'(?:tòa|toà) án tuyên bố (?:đã )?chết',
    'left_work': r'nghỉ việc|thôi việc',
    'wants_lump_sum': r'(?:muốn|đề nghị|chọn) (?:nhận|hưởng) (?:tuất |trợ cấp )?(?:một|1) lần',
}
TRANSITION_ELECTION = r'chọn (?:diện|lộ trình|tuổi(?: nghỉ hưu)?) chuyển tiếp'
_OPPOSITE = {
    'elect_normal': TRANSITION_ELECTION,
    'employer_unable_to_pay': r'(?:còn )?khả năng đóng',
    'without_carer': r'(?:có )?người trực tiếp nuôi dưỡng',
    'active_card': r'(?:hết|mất) (?:hiệu lực|giá trị sử dụng|hạn(?: sử dụng)?)',
    'surgery': r'(?:sinh|đẻ) thường',
    'stopped': r'(?:đang|vẫn|tiếp tục) đóng',
    'still_unwell': r'phục hồi|hồi phục|khỏe lại|khoẻ lại',
    'inpatient': r'(?:điều trị )?ngoại trú',
    'lawful_end': r'(?:nghỉ việc|chấm dứt hợp đồng) trái (?:pháp luật|luật)',
}
_NEGATION = re.compile(r'\b(?:không|chưa|chẳng)(?: (?:hề|có|phải|là|còn|được|bị|từng|đã))*\s*$')
_UNCERTAIN = re.compile(r'\b(?:nếu|giả sử|có thể|(?:không|chưa) (?:biết|rõ|chắc|nhớ))\b')
_BREAK = re.compile(r'[;!?]|[.,](?!\d)|\b(?:nhưng|còn của)\b')
_NO_LOSS = re.compile(r'\bkhông (?:có (?:thai (?:nào )?(?:bị )?(?:chết|mất)|mất thai)|mất thai)\b')


def _clause(text, span):
    start = max((m.end() for m in _BREAK.finditer(text, 0, span.start())), default=0)
    boundary = _BREAK.search(text, span.end())
    end = boundary.start() if boundary else len(text)
    return start, end, text[start:end]


def confirms_no_fetal_loss(text, span):
    _, end, clause = _clause(text, span)
    if not _NO_LOSS.search(span[0]) or _UNCERTAIN.search(clause):
        return False
    if ('trong tử cung' in clause) != ('chuyển dạ' in clause):
        return False
    return not re.search(r'\bnhưng\b[^.!?]*\b(?:mất|chết)\b', clause + text[end:])


def confirms_flag(key, value, text, span, pending):
    short = re.fullmatch(r'(?:dạ |vâng )?(có|đúng|rồi|không|chưa|không có)(?: ạ)?[.!]?', text)
    if short:
        return bool(pending and pending.missing_key == key and
                    span.start() <= short.start(1) < short.end(1) <= span.end() and
                    (short[1] in ('có', 'đúng', 'rồi')) == value)

    start, end, clause = _clause(text, span)
    if key == 'employer_failed_to_insure' and (not re.search(r'thuộc (?:đối tượng|diện) (?:tham gia )?(?:bắt buộc|phải đóng)', text)
                                               or re.search(r'không thuộc (?:đối tượng|diện)', text)):
        return False
    if _UNCERTAIN.search(clause) or (text[end:end + 1] == '?' and re.search(r'\b(?:không|chưa)$', clause)):
        return False
    if key == 'active_card' and not re.search(r'\b(?:thẻ|bảo hiểm y tế)\b', clause):
        if not pending or pending.missing_key != key:
            return False
    matches = []
    for polarity, patterns in ((True, _POSITIVE), (False, _OPPOSITE)):
        pattern = patterns.get(key)
        if not pattern:
            continue
        for m in re.finditer(r'\b(?:' + pattern + r')\b', clause):
            if start + m.start() < span.end() and span.start() < start + m.end():
                matches.append((m.start(), m.end(), polarity != bool(_NEGATION.search(clause[:m.start()]))))
    # "hiệu lực" nằm trong "hết hiệu lực". Chỉ vị từ đầy đủ mang dấu.
    signs = {sign for lo, hi, sign in matches if not any(
        a <= lo and hi <= b and b - a > hi - lo for a, b, _ in matches)}
    return signs == {value}
