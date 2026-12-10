"""Cụm từ xác định số đang đo đại lượng nào trong mệnh đề của người nói."""
import re


# Dấu @ biểu diễn đúng vị trí của số đang đối chiếu, không phải một số khác trong câu.
_PAID = (r'bảo lưu|tổng (?:cộng|thời gian đóng)|(?:đóng|tham gia)(?: (?:bảo hiểm xã hội|'
         r'bảo hiểm thất nghiệp|bảo hiểm|bắt buộc|tự nguyện|đến nay|được|đủ|liên tục|tổng cộng|là))*\s*@|'
         r'(?:bắt buộc|tự nguyện)(?: (?:đã đóng|được|có|là))*\s*@|@\s*(?:đóng|bảo hiểm xã hội)')
_WAGE = r'lương|(?:đóng cho|đóng theo mức)|căn cứ đóng'
_PENSION = r'lương hưu|trợ cấp (?:bảo hiểm xã hội|bhxh)(?: hằng tháng| hàng tháng)?'
_IMPAIRMENT = r'suy giảm|giám định'
_AGE = r'@\s*tuổi|(?:tuổi|tuổi tròn)(?: là)?\s*@'
_BIRTH = r'sinh|đẻ|chuyển dạ|nhận (?:nuôi )?con|mang thai hộ|sảy thai|mất thai|khám thai|đặt vòng|triệt sản'
_END_JOB = r'nghỉ việc|nghĩ việc|mất việc|thôi việc|chấm dứt|nghỉ (?:từ )?(?:ngày|hôm)'
_RECOVERY = r'dưỡng sức|phục hồi'
_RETIRE = r'(?:nghỉ|về) hưu|tuổi hưu'
_VISIT = r'(?:đi |lượt |lần )?khám|điều trị|nhập viện|thẻ (?:bảo hiểm y tế|bhyt)'
_QUERY = r'(?:muốn |cần )?tra(?: cứu)?|xét (?:chế độ|hưởng)|tính (?:theo|tại|cho)|thời điểm áp dụng'
_SIX_WAGES = r'lương|bình quân (?:của )?(?:0?6|sáu) tháng (?:cuối|gần nhất)'

_COMMON = {
    'birth': r'(?:ngày |năm |tháng )?sinh',
    'age_months': _AGE, 'age_on_event': _AGE, 'age_years': _AGE,
    'age_on': r'tuổi|đủ tuổi', 'age_at_retirement_months': _RETIRE,
    'compulsory_months': _PAID, 'voluntary_months': _PAID, 'total_months': _PAID,
    'total_bb': _PAID, 'withdrawn_compulsory': r'rút|đã (?:được )?hưởng.*một lần',
    'withdrawn_voluntary': r'rút|đã (?:được )?hưởng.*một lần', 'overlap_months': r'trùng',
    'voluntary_start': r'(?:bắt đầu|từ).*tự nguyện|tự nguyện.*(?:từ|bắt đầu)',
    'impairment_pct': _IMPAIRMENT, 'risk_impairment': _IMPAIRMENT, 'impairment': _IMPAIRMENT,
    'retire_on': _RETIRE, 'started_pension': r'(?:bắt đầu |đang |đã )?hưởng (?:lương )?hưu',
    'adjusted_average': r'bình quân|trung bình', 'avg_compulsory': _WAGE, 'avg_voluntary': r'thu nhập|bình quân',
    'floor_group_months': r'áp sàn|nhóm hưởng sàn', 'special_job_months': r'nặng nhọc|độc hại|nguy hiểm|đặc biệt',
    'additional_months': r'đóng (?:thêm|tiếp)|tiếp tục đóng', 'june_pension': _PENSION,
    'after_increase_pension': r'lương hưu|mức (?:sau|đã) (?:tăng|điều chỉnh)',
    'pay_month': r'đóng|nộp|bảo lưu|đến (?:ngày|tháng)|' + _QUERY,
    'qualifying_month': r'đủ (?:điều kiện|tuổi)', 'last_pension_contribution': r'(?:mức|tiền) đóng.*(?:cuối|gần nhất)',
    'chosen_income': r'thu nhập|mức (?:chọn|lựa chọn) đóng',
    'used_support_months': r'(?:đã |được )?hỗ trợ', 'decision_on': r'quyết định|đề nghị|xin hưởng|giải quyết|hưởng.*một lần',
    'months_pre2014': r'trước (?:năm )?2014', 'months_since2014': r'(?:sau|từ) (?:năm )?2014',
    'gap_months': r'ngừng đóng|dừng đóng|không (?:còn )?(?:đóng|tham gia)|gián đoạn',
    'paid_amount': r'(?:tiền|mức|khoản) (?:đã |thực )?đóng', 'state_support': r'nhà nước.*hỗ trợ|ngân sách.*hỗ trợ',
    'insured_wage': _WAGE, 'salary_basis': _WAGE, 'unemployment_wage': _WAGE,
    'hire_month_number': r'tháng\s*@.*(?:tuyển dụng|tuyển người)|(?:tuyển dụng|tuyển người).*tháng\s*@',
    'household_rank': (r'(?:người|thành viên)(?: tham gia)?\s*@\s+(?:(?:tham gia|đóng) (?:bảo hiểm y tế|theo hộ)|'
                       r'(?:trong|của) (?:hộ|gia đình))|(?:mua thẻ|hộ gia đình|bảo hiểm y tế)'
                       r'(?: (?:cho|của))? (?:người|thành viên)(?: tham gia)?\s*@'),
    'months': r'đóng|tham gia|hỗ trợ', 'paid_on': r'(?:nộp|thanh toán|đóng) (?:tiền|ngày|vào|hôm)',
    'arrears_amount': r'chậm đóng|trốn đóng|tiền gốc', 'overdue_days': r'chậm đóng|trốn đóng|quá hạn',
    'end_on': _END_JOB, 'filing_on': r'nộp', 'recent_window_paid': _PAID,
    'unapplied_months': r'bảo lưu|chưa (?:được )?(?:dùng|sử dụng|hưởng|tính hưởng)',
    'employer_confirmation_on': r'(?:công ty|đơn vị|người sử dụng lao động).*xác nhận',
    'last_contrib_month': r'(?:tháng đóng|đóng.*tháng) cuối|đóng.*(?:cuối cùng|gần nhất)',
    'avg_last_six': _SIX_WAGES, 'paid_wages': _WAGE, 'visit_on': _VISIT,
    'treatment_end': r'ra viện|kết thúc (?:đợt )?(?:khám|điều trị)',
    'rating': r'(?:xếp|chấm|đánh giá|xếp hạng).*@|điểm (?:xếp hạng|đánh giá)',
    'eligible_cost': r'(?:chi phí|tiền|phí).*(?:phạm vi|được hưởng|được thanh toán)|(?:phạm vi hưởng|chi phí hợp lệ)',
    'copay_ytd': r'(?:đã |lũy kế|luỹ kế|tích lũy).*(?:cùng |đồng )?chi trả|cùng chi trả.*(?:lũy kế|trong năm)',
    'copay_remaining': r'(?:còn|phần còn lại).*(?:cùng |đồng )?chi trả|(?:cùng |đồng )chi trả.*còn lại',
    'leave_on': r'nghỉ|ốm|bệnh|chăm con', 'overlap_days': r'trùng', 'overlap_fractions': r'trùng',
    'child_age_months': r'bé|cháu|con', 'year_days_used': r'đã (?:nghỉ|hưởng|dùng)|nghỉ.*trong năm',
    'transition_long_days': r'dài ngày|chuyển tiếp', 'approved_work_days': r'(?:cho |xác nhận )?nghỉ',
    'workday_fractions': r'ca làm|ngày công|nghỉ', 'event_date': _BIRTH,
    'children_this_birth': r'sinh|đẻ|lần này', 'prior_children': r'trước|đã có',
    'gestation_weeks': r'thai|(?:lúc|khi) sinh|sinh non', 'weeks': r'thai|tử cung|chuyển dạ',
    'eligible_bb_months_12': _PAID, 'eligible_bb_months_24': _PAID, 'voluntary_or_mixed_12': _PAID,
    'contribution_months': r'đóng|tham gia', 'insured_wages': _WAGE, 'avg_insured_wage': _WAGE,
    'prenatal_months': r'nghỉ trước sinh', 'paid_full_months': r'(?:tháng trọn|hưởng trọn|thực hưởng)',
    'approved_days': r'nghỉ|hưởng|chỉ định', 'visits_used': r'khám thai',
    'father_leave_starts': r'(?:bắt đầu )?nghỉ', 'last_leave_end': r'kết thúc|hết (?:đợt|thời gian) nghỉ',
    'recovery_start': _RECOVERY, 'sickness_days_in_year': r'nghỉ ốm|nghỉ.*ốm đau',
    'used_recovery_days': _RECOVERY, 'actual_days': r'thực (?:tế )?nghỉ|nghỉ thực tế|' + _RECOVERY,
    'death_on': r'qua đời|mất|chết|từ trần', 'last_insured_wage': _WAGE,
    'pension_vnd': _PENSION, 'pension_month_index': r'tháng (?:hưởng|thứ).*hưu|hưởng lương hưu.*tháng',
    'income_vnd': r'thu nhập|lương|trợ cấp', 'qualifying_deaths': r'@\s*(?:đã )?(?:mất|chết)|người (?:mất|chết)',
    'prior_awards': r'@\s*tuất|suất (?:tuất|đã hưởng|đã giải quyết)', 'prior_survivor_total': r'(?:trợ cấp|suất) tuất',
    'decision_signed_on': r'ký (?:quyết định|văn bản)|quyết định.*ký',
    'pension_or_monthly_bhxh': _PENSION, 'existing_social_allowance': r'trợ cấp xã hội|trợ giúp xã hội',
    'fund_years': r'quỹ (?:bảo hiểm )?(?:tai nạn lao động|bệnh nghề nghiệp)',
}
_PER_CALCULATOR = {
    ('retirement_age', 'as_of'): _RETIRE + '|' + _QUERY + '|chọn lộ trình',
    ('pension', 'as_of'): _PENSION + '|' + _RETIRE + '|' + _QUERY,
    ('unemployment', 'as_of'): r'thất nghiệp|nghỉ việc|' + _QUERY,
    ('social_pension', 'as_of'): r'hưu trí|trợ cấp|tuổi|' + _QUERY,
    ('occupational_injury', 'as_of'): r'tai nạn|bệnh nghề nghiệp|giám định|suy giảm|' + _QUERY,
    ('contributions', 'period'): r'đóng|tham gia|lương cơ sở|mức tham chiếu|' + _QUERY,
}
_ANCHORS = {key: re.compile(r'(?<!\w)(?:' + pattern + ')') for key, pattern in {**_COMMON, **_PER_CALCULATOR}.items()}
_BREAK = re.compile(r'[;!?\n]|(?<!\d)[.,]|[.,](?!\d)|\b(?:nhưng|trong khi|rồi|sau đó|và|'
                    r'còn (?=(?:bé|cháu|con|người|em|anh|chị|tôi|gia đình)\b))\b')
_NEGATED = re.compile(r'\b(?:không|chẳng|chưa)(?: (?:hề|từng|bao giờ|có|được|phải|là|đang|còn|'
                      r'nhận|hưởng|đóng|tham gia|giám định|xác nhận|mức|tỷ lệ))*\s*$')
_FACT_LINK = re.compile(r'\b(?:kèm(?: theo)?|so với|còn|trong đó|riêng|trước khi|sau khi|tính trên|'
                        r'cộng thêm|thay vì)\b')
_OTHER_EVENT = re.compile(r'\b(?:trước khi|kèm theo|so với|thay vì)\b')
_SCHEME_NAME = re.compile(r'\bbảo hiểm (xã hội|thất nghiệp|y tế)\b')
_UNCERTAIN = re.compile(r'\b(?:giả sử|giả định|(?:chưa|không) (?:rõ|nhớ|chắc|biết))\b')
_OTHER_PAYMENT = re.compile(r'\b(?:nhân thọ|bảo hiểm (?:ô tô|xe|thương mại)|học phí|viện phí|'
                            r'tiền (?:thuê|nhà|điện|nước)|đóng phí|đảng phí|đoàn phí)\b')
_OTHER_CHILD = re.compile(r'\b(?:khỏe|khoẻ|không (?:bị )?ốm|bé (?:khác|còn lại)|con (?:khác|còn lại))\b')
_SICK_CHILD = re.compile(r'\b(?:chăm|trông|ốm|bệnh)\b')
_OLD_BIRTH = re.compile(r'\b(?:trước đây|trước đó|lần (?:sinh )?trước|đợt (?:sinh )?trước)\b')
_PAID_KEYS = {k for k, v in _COMMON.items() if v == _PAID}
_COUNT_NOUN = {'children_this_birth': r'con|bé', 'prior_children': r'con|bé', 'visits_used': r'lần|lượt',
               'qualifying_deaths': r'người', 'prior_awards': r'suất'}


def clause_parts(text, start, end):
    return _BREAK.split(text[:start])[-1], _BREAK.split(text[end:], maxsplit=1)[0]


def scalar_context(text, mention, mentions):
    """Giới hạn cụm neo tại các số cùng đơn vị và chỗ chuyển sang dữ kiện khác."""
    left, right = clause_parts(text, mention.start, mention.end)
    for other in mentions:
        if mention.start - len(left) < other.end <= mention.start:
            left = _FACT_LINK.split(text[other.end:mention.start])[-1]
        if mention.end <= other.start < mention.end + len(right):
            # Khi hai số liền mệnh đề, cụm giới thiệu số sau không xác nhận số trước.
            gap = text[mention.end:other.start]
            link = _FACT_LINK.search(gap)
            right = gap[:link.start()] if link else ''
            break
    return left, _OTHER_EVENT.split(right, maxsplit=1)[0]


def binds_number(op, key, before, literal, after, *, several_children=False):
    anchor = _ANCHORS.get((op, key), _ANCHORS.get(key))
    if anchor is None:
        return False
    clause = before + '@' + after
    if _UNCERTAIN.search(clause) or _NEGATED.search(before):
        return False
    if key in _PAID_KEYS and _OTHER_PAYMENT.search(clause):
        return False
    if key in _PAID_KEYS or key == 'unapplied_months':
        expected = 'thất nghiệp' if op == 'unemployment' else 'xã hội'
        if any(scheme != expected for scheme in _SCHEME_NAME.findall(clause)):
            return False
    if key == 'pension_or_monthly_bhxh' and re.search(r'\b(?:trước đây|(?:đã )?từng hưởng)\b', clause):
        if not re.search(r'\b(?:đến nay|hiện (?:nay )?vẫn)\b', clause):
            return False
    if key == 'child_age_months' and (_OTHER_CHILD.search(clause) or several_children and not _SICK_CHILD.search(clause)):
        return False
    if key in _COUNT_NOUN and not re.search(r'\b(?:' + _COUNT_NOUN[key] + r')\b', literal):
        return False
    if key == 'children_this_birth' and _OLD_BIRTH.search(clause):
        return False
    # Khi đơn vị là tuổi, chữ "tuổi" nằm trong chính biểu thức số.
    if key in ('age_months', 'age_on_event', 'age_years') and 'tuổi' in literal:
        return True
    for match in anchor.finditer(clause):
        if not _NEGATED.search(clause[:match.start()]):
            return True
    return False
