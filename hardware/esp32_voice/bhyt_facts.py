"""Dữ kiện nêu sẵn về bảo hiểm y tế: mức hưởng khi khám đúng quy định và nhóm do cơ quan BHXH đóng.

Điều 22 Luật BHYT ghi mức hưởng theo mã nhóm của Điều 12 ("điểm a khoản 2 Điều 12"...). Gemini không nối được mã
với người hỏi nên trả lời người hưởng lương hưu 80%, trẻ dưới 6 tuổi 80% (chẩn đoán 28/11/2026).
"""
import re

from money import vnd

LAW = 'Luật Bảo hiểm y tế, Văn bản hợp nhất số 40/VBHN-VPQH'

_BHYT = re.compile(r'bhyt|bảo hiểm y tế|thẻ (?:bảo hiểm|bh)\b', re.I)
_TREAT = re.compile(r'khám|chữa bệnh|điều trị|nằm viện|nhập viện|viện phí|mức hưởng|thanh toán|chi trả|được trả', re.I)
_HOW_MUCH = re.compile(r'phần trăm|%|bao nhiêu|mấy|mức hưởng|hưởng thế nào|được trả|chi trả', re.I)
# Mức đóng, giá thẻ: chủ đề khác. Khám không đúng nơi đăng ký, cấp cứu: khoản 4, khoản 5 Điều 22 có tỷ lệ riêng.
_NOT_RATE = re.compile(r'\bđóng\b|\bmua\b|trái tuyến|sai tuyến|không đúng nơi|khác tỉnh|tỉnh khác|cấp cứu|vượt tuyến|'
                       r'tự (?:đi )?khám|tuyến tỉnh|tuyến huyện|tuyến trung ương|chuyên sâu|chuyển viện|chuyển tuyến|'
                       r'giấy chuyển', re.I)
# "nội trú đúng tuyến chuyên sâu" (tầng A 29/11) là khám đúng quy định, vẫn áp khoản 1 Điều 22.
_CORRECT_ROUTE = re.compile(r'(?<!không )(?<!chưa )(?:đúng tuyến|đúng nơi đăng ký|có giấy chuyển)', re.I)
_NEGATED_ROUTE = re.compile(r'(?:không|chưa)\s+(?:đi\s+)?(?:đúng tuyến|đúng nơi đăng ký|có giấy chuyển)', re.I)
_RATE_WORDS = re.compile(r'tỷ lệ|tỉ lệ|phần trăm|%|chi trả theo mức|mức hưởng', re.I)
_CHILD_AGE = re.compile(r'(?:con|bé|cháu|trẻ|em bé)\D{0,20}?(\d+)\s*tuổi', re.I)
_MONTH_AGE = re.compile(r'(\d+)\s*tháng tuổi', re.I)
_INFANT = re.compile(r'trẻ (?:em )?dưới 6 tuổi|sơ sinh', re.I)
_RELATIVE_MARTYR = re.compile(r'thân nhân (?:của )?liệt sĩ', re.I)
_RELATIVE_MERIT = re.compile(r'thân nhân (?:của )?người có công', re.I)
_MERIT = re.compile(r'người có công|cựu chiến binh|thương binh|bệnh binh', re.I)
_NEAR_POOR = re.compile(r'cận nghèo', re.I)
_POOR = re.compile(r'hộ (?:gia đình )?nghèo', re.I)
_PENSION = re.compile(r'lương hưu|hưu trí(?! xã hội)|nghỉ hưu|mất sức lao động', re.I)
_STUDENT = re.compile(r'học sinh|sinh viên', re.I)
_EVERYONE = re.compile(r'ai cũng|mọi người|tất cả', re.I)
_FIVE_YEARS = re.compile(r'(?<!chưa đủ )(?<!chưa )(?<!dưới )(?<!không đủ )(?<!chưa tới )\b(?:5 năm|năm năm)', re.I)

_GENERAL = (f'Theo khoản 1 Điều 22 {LAW}, mức hưởng khi khám bệnh, chữa bệnh đúng quy định phụ thuộc nhóm đối tượng. '
            'Quỹ thanh toán 100% chi phí trong phạm vi được hưởng cho các nhóm tại điểm a. '
            'Đó là trẻ em dưới 6 tuổi, người có công với cách mạng, cựu chiến binh, người thuộc hộ nghèo, người hưởng trợ cấp xã hội hằng tháng. '
            'Mức 95% dành cho các nhóm tại điểm đ. '
            'Đó là người hưởng lương hưu, trợ cấp mất sức lao động hằng tháng, thân nhân người có công và người thuộc hộ cận nghèo. '
            'Mức 80% dành cho các đối tượng khác tại điểm e. '
            'Đó là người lao động, học sinh, sinh viên, người tham gia theo hộ gia đình.')
_EXTRA_100 = ('Ngoài ra, theo các điểm b, c và d khoản 1 Điều 22 Luật này, có các trường hợp mọi người tham gia đều được thanh toán 100%. '
              'Trường hợp thứ nhất là chi phí một lần khám thấp hơn mức Chính phủ quy định. '
              'Trường hợp thứ hai là khám tại cơ sở thuộc cấp khám bệnh, chữa bệnh ban đầu như trạm y tế. '
              'Trường hợp thứ ba là đã tham gia bảo hiểm y tế 5 năm liên tục trở lên và đủ điều kiện cùng chi trả. '
              'Số tiền cùng chi trả trong năm phải lớn hơn 6 lần mức tham chiếu. '
              'Theo khoản 2 Điều 22 Luật này, người thuộc nhiều nhóm thì hưởng theo nhóm có quyền lợi cao nhất.')

# (điểm của khoản 1 Điều 22, tỷ lệ, nhóm, mã nhóm tại Điều 12)
_CHILD = ('a', '100%', 'trẻ em dưới 6 tuổi', 'điểm h khoản 3 Điều 12')
_GROUPS = (
    (_RELATIVE_MARTYR, ('a', '100%', 'thân nhân của liệt sĩ', 'điểm i khoản 3 Điều 12')),
    (_RELATIVE_MERIT, ('đ', '95%', 'thân nhân của người có công với cách mạng', 'điểm k khoản 3 Điều 12')),
    (_MERIT, ('a', '100%', 'người có công với cách mạng, cựu chiến binh', 'điểm e khoản 3 Điều 12')),
    (_NEAR_POOR, ('đ', '95%', 'người thuộc hộ gia đình cận nghèo', 'điểm a khoản 4 Điều 12')),
    (_POOR, ('a', '100%', 'người thuộc hộ gia đình nghèo', 'điểm o khoản 3 Điều 12')),
    (_PENSION, ('đ', '95%', 'người đang hưởng lương hưu, trợ cấp mất sức lao động hằng tháng', 'điểm a khoản 2 Điều 12')),
    (_STUDENT, ('e', '80%', 'học sinh, sinh viên', 'điểm b khoản 4 Điều 12')),
)


def _group(text: str):
    months = _MONTH_AGE.search(text)
    if _INFANT.search(text) or (months and int(months.group(1)) < 72):
        return _CHILD
    age = _CHILD_AGE.search(text)
    if age and int(age.group(1)) < 6:
        return _CHILD
    for pattern, group in _GROUPS:
        if pattern.search(text):
            return group
    if months or age:
        return ('e', '80%', 'người tham gia thuộc nhóm thông thường', 'đối tượng khác tại Điều 12')
    return None


def bhyt_rate_fact(text: str) -> str | None:
    """Tỷ lệ quỹ BHYT thanh toán khi khám đúng quy định (khoản 1 Điều 22) theo nhóm người hỏi."""
    if not (_BHYT.search(text) and _TREAT.search(text) and _HOW_MUCH.search(text)):
        return None
    if _NEGATED_ROUTE.search(text):
        return None
    if _NOT_RATE.search(text) and not _CORRECT_ROUTE.search(text):
        return None
    group = _group(text)
    if group is None:
        if _FIVE_YEARS.search(text):
            verdict = ('đủ 5 năm tham gia liên tục chưa đủ để được thanh toán 100%. '
                       'Còn cần số tiền cùng chi trả trong năm lớn hơn 6 lần mức tham chiếu. '
                       'Khoản tiền này tính trên các lần khám đúng quy định, theo điểm d khoản 1 Điều 22.')
        elif _EVERYONE.search(text):
            verdict = ('không phải ai cũng được thanh toán 100%: mức hưởng là 100%, 95% hoặc 80% tùy nhóm đối tượng, '
                       'trừ các trường hợp 100% chung nêu dưới đây.')
        else:
            verdict = ('người lao động và đa số người tham gia khác khám đúng quy định được thanh toán 80% chi phí trong '
                       'phạm vi được hưởng. Nếu thuộc nhóm được 100% hoặc 95% thì hưởng theo nhóm đó.')
        return f'{_GENERAL} Như vậy, {verdict} {_EXTRA_100}'
    point, rate, name, code = group
    return (f'Theo điểm {point} khoản 1 Điều 22 {LAW}, quỹ bảo hiểm y tế thanh toán {rate} chi phí trong phạm vi được hưởng. '
            f'Mức này dành cho {name}, thuộc {code}. '
            f'Như vậy, {name} khám bệnh, chữa bệnh đúng quy định được thanh toán {rate} chi phí trong phạm vi được hưởng. {_EXTRA_100}')


_PAYER_ASK = re.compile(r'nhóm nào|ai đóng|ai trả|ai chi|chuyển sang|báo giảm|cắt thẻ|khóa thẻ|còn (?:được )?(?:dùng|hưởng|'
                        r'quyền lợi|thẻ|bhyt|bảo hiểm y tế)|có (?:còn )?(?:thẻ|bhyt|bảo hiểm y tế)|mất thẻ|hết thẻ', re.I)
# (dấu hiệu, mô tả người hỏi, mã nhóm)
_PAYER_CASES = (
    (re.compile(r'thất nghiệp', re.I), 'người đang hưởng trợ cấp thất nghiệp', 'điểm d khoản 2 Điều 12'),
    (re.compile(r'ốm đau|nghỉ ốm|bệnh dài ngày|chữa trị dài ngày', re.I),
     'người nghỉ việc hưởng chế độ ốm đau từ 14 ngày làm việc trở lên trong tháng hoặc do bệnh cần chữa trị dài ngày',
     'điểm b khoản 2 Điều 12'),
    (re.compile(r'thai sản|nghỉ sinh|sinh con', re.I),
     'người nghỉ việc hưởng chế độ thai sản từ 14 ngày làm việc trở lên trong tháng', 'điểm b khoản 2 Điều 12'),
    (_PENSION, 'người đang hưởng lương hưu, trợ cấp mất sức lao động hằng tháng', 'điểm a khoản 2 Điều 12'),
)


def bhyt_payer_fact(text: str) -> str | None:
    """Người đang hưởng thất nghiệp, ốm đau, thai sản, lương hưu: BHYT do cơ quan BHXH đóng (khoản 2 Điều 12)."""
    if not (_BHYT.search(text) and _PAYER_ASK.search(text)) or _RATE_WORDS.search(text):
        return None
    case = next(((who, code) for pattern, who, code in _PAYER_CASES if pattern.search(text)), None)
    if case is None:
        return None
    who, code = case
    return (f'Theo khoản 2 Điều 12 {LAW}, cơ quan bảo hiểm xã hội đóng bảo hiểm y tế cho các nhóm được liệt kê. '
            'Gồm người đang hưởng lương hưu, trợ cấp mất sức lao động hằng tháng. '
            'Gồm cả người nghỉ việc hưởng trợ cấp tai nạn lao động, bệnh nghề nghiệp hằng tháng. '
            'Người nghỉ việc hưởng chế độ ốm đau do bệnh cần chữa trị dài ngày cũng thuộc nhóm này. '
            'Tương tự với người nghỉ hưởng chế độ ốm đau từ 14 ngày làm việc trở lên trong tháng. '
            'Còn có người nghỉ hưởng chế độ thai sản từ 14 ngày làm việc trở lên trong tháng và người đang hưởng trợ cấp thất nghiệp. '
            'Như vậy, cơ quan bảo hiểm xã hội đóng bảo hiểm y tế cho trường hợp này. '
            f'Người được đóng là {who}. '
            f'Nhóm này tại {code}. Người thuộc nhóm này vẫn có thẻ và được hưởng quyền lợi bảo hiểm y tế trong thời gian đó. '
            'Theo khoản 2 Điều 22 Luật này, người thuộc nhiều nhóm thì hưởng quyền lợi theo nhóm cao nhất.')


_JOB = re.compile(r'hợp đồng|đi làm|làm thêm|công ty|\bcty\b|doanh nghiệp', re.I)
_FOREIGN = re.compile(r'người nước ngoài|công dân nước ngoài', re.I)
_CONTRACT_TERM = re.compile(r'hợp đồng(?: lao động)?(?: xác định thời hạn)?'
                            r'(?: có thời hạn| thời hạn| từ đủ| từ| trong| là)?\s*(\d+)\s*(tháng|năm)', re.I)


def bhyt_multi_group_fact(text: str) -> str | None:
    """Học sinh, sinh viên có hợp đồng lao động: đóng BHYT theo đối tượng đầu tiên (khoản 5 Điều 13)."""
    if not (_BHYT.search(text) and _STUDENT.search(text) and _JOB.search(text)):
        return None
    if _FOREIGN.search(text):
        rule = (f'Theo điểm c khoản 1 Điều 12 {LAW}, người lao động là công dân nước ngoài có thể thuộc nhóm lao động. '
                'Điều kiện là làm việc tại Việt Nam theo hợp đồng lao động xác định thời hạn từ đủ 12 tháng trở lên. '
                'Hợp đồng này ký với người sử dụng lao động tại Việt Nam. '
                'Loại trừ trường hợp di chuyển trong nội bộ doanh nghiệp, đã đủ tuổi nghỉ hưu khi giao kết hợp đồng hoặc điều ước quốc tế có quy định khác. '
                'Theo điểm a khoản 5 Điều 13 Luật này, khi đồng thời thuộc nhiều đối tượng thì đóng theo đối tượng đầu tiên tại Điều 12.')
        term = _CONTRACT_TERM.search(text)
        months = int(term.group(1)) * (12 if term.group(2).lower() == 'năm' else 1) if term else None
        if months is not None and months < 12:
            return (f'{rule} Như vậy, hợp đồng {months} tháng của sinh viên người nước ngoài chưa đủ ngưỡng 12 tháng '
                    'để đóng theo nhóm lao động tại điểm c khoản 1 Điều 12. Cần xác định nhóm tham gia còn lại, '
                    'không thể chỉ dựa vào hợp đồng này để kết luận đóng theo công ty.')
        return (f'{rule} Như vậy, sinh viên người nước ngoài chỉ đóng theo nhóm lao động tại công ty nếu đáp ứng '
                'điều kiện hợp đồng từ đủ 12 tháng. Đồng thời không thuộc các trường hợp loại trừ nêu trên. Cần xác định '
                'đủ các điều kiện này trước khi chọn nhóm đóng.')
    return (f'Theo điểm a khoản 5 Điều 13 {LAW}, người đồng thời thuộc nhiều đối tượng thì đóng theo đối tượng đầu tiên tại Điều 12. '
            'Người lao động có hợp đồng lao động từ đủ 01 tháng trở lên thuộc khoản 1 Điều 12, do người sử dụng lao động và người lao động đóng. '
            'Nhóm này đứng trước học sinh, sinh viên tại điểm b khoản 4 Điều 12. '
            'Như vậy, sinh viên đi làm có hợp đồng lao động từ đủ 01 tháng trở lên thì đóng theo đối tượng đầu tiên là người lao động. '
            'Bảo hiểm y tế đóng tại nơi làm việc, theo công ty. Không phải đóng thêm theo diện học sinh, sinh viên ở trường.')


_SELF_REFERRAL = re.compile(r'tự (?:đi )?khám|không có giấy chuyển|không giấy chuyển|trái tuyến|sai tuyến|vượt tuyến|'
                            r'không đúng nơi đăng ký', re.I)
_PROVINCE = re.compile(r'(?:bệnh viện|bv|tuyến) tỉnh|viện tỉnh', re.I)
_INPATIENT = re.compile(r'nội trú|nằm viện|nhập viện', re.I)
DECREE_188 = 'Nghị định số 188/2025/NĐ-CP'


def _percent(value: float) -> str:
    return (f'{value:.1f}'.rstrip('0').rstrip('.')).replace('.', ',') + '%'


def bhyt_self_referral_fact(text: str) -> str | None:
    """Câu mốc M07: tự đi khám ngoại trú ở bệnh viện trước đây là tuyến tỉnh, từ 01/7/2026 được 50% mức hưởng
    (khoản 3, 4 Điều 19 NĐ 188/2025); biết nhóm thì nhân với mức hưởng của nhóm (khoản 1 Điều 22)."""
    if not (_BHYT.search(text) and (_SELF_REFERRAL.search(text) or _NEGATED_ROUTE.search(text))
            and _PROVINCE.search(text)) or _INPATIENT.search(text):
        return None
    group = _group(text)
    rule = (f'Theo khoản 3 và khoản 4 Điều 19 {DECREE_188}, tự đi khám ngoại trú tại một số cơ sở được thanh toán 50% mức hưởng. '
            'Quy định áp dụng từ ngày 01/7/2026 tại cơ sở cấp cơ bản hoặc cấp chuyên sâu. '
            'Cơ sở đó trước ngày 01/01/2025 đã được xác định là tuyến tỉnh. '
            'Người tham gia tự đi khám không đúng nơi đăng ký ban đầu, không có giấy chuyển thì áp dụng mức trên. '
            f'Theo khoản 5 Điều 22 {LAW}, trường hợp cấp cứu được hưởng 100% mức hưởng tại bất kỳ cơ sở nào. '
            'Theo điểm a khoản 4 Điều 22 Luật này, một số bệnh hiếm, bệnh hiểm nghèo được 100% mức hưởng. '
            'Bệnh cần phẫu thuật hoặc kỹ thuật cao do Bộ trưởng Bộ Y tế quy định cũng được mức này.')
    if group is None:
        return (f'{rule} Như vậy, tự đi khám ngoại trú ở bệnh viện tuyến tỉnh cũ không có giấy chuyển thì quỹ thanh toán 50% mức hưởng của nhóm. '
                'Mức hưởng theo nhóm đối tượng là 100%, 95% hoặc 80% tùy nhóm. '
                'Nếu đó là nơi đăng ký khám ban đầu hoặc là cấp cứu thì hưởng đủ mức của nhóm.')
    point, rate, who, code = group
    paid = int(rate.rstrip('%')) * 0.5
    return (f'{rule} Theo điểm {point} khoản 1 Điều 22 Luật này, {who} có mức hưởng {rate}. '
            f'Nhóm này thuộc {code}. '
            f'Như vậy, {who} tự đi khám ngoại trú ở bệnh viện tuyến tỉnh cũ không có giấy chuyển thì quỹ trả {_percent(paid)}. '
            f'Đây là tỷ lệ chi phí trong phạm vi được hưởng, tính bằng {rate} × 50%. '
            f'Ví dụ chi phí 1.000.000 đồng thì quỹ trả {vnd(10_000 * paid)}. '
            f'Nếu đó là nơi đăng ký khám ban đầu hoặc là cấp cứu thì hưởng đủ {rate}.')


# C14 NT016 (29/11): "quên mang thẻ" thì Gemini dẫn khoản 2 Điều 38 (ứng dụng lỗi) và bỏ ý chính là dùng căn cước, VNeID.
_FORGOT_CARD = re.compile(r'(?:quên|để quên|mất|thất lạc|không|chưa)\s+(?:có\s+|mang\s+)?(?:theo\s+)?thẻ', re.I)
_VISIT = re.compile(r'khám|chữa bệnh|bệnh viện|trạm y tế|điều trị', re.I)


def bhyt_forgot_card_fact(text: str) -> str | None:
    """Quên thẻ BHYT vẫn khám được bằng căn cước, VNeID mức 2 hoặc thẻ điện tử (khoản 1 Điều 37 NĐ 188/2025)."""
    if not (_FORGOT_CARD.search(text) and _VISIT.search(text)) or _HOW_MUCH_PRICE.search(text):
        return None
    return ('Theo khoản 1 Điều 37 Nghị định số 188/2025/NĐ-CP, khi khám bảo hiểm y tế, người bệnh xuất trình thông tin thẻ và giấy tờ chứng minh nhân thân. '
            'Có thể dùng căn cước, căn cước công dân hoặc tài khoản định danh điện tử VNeID mức độ 2 đã tích hợp thông tin thẻ. '
            'Hoặc dùng thẻ bảo hiểm y tế bản điện tử hoặc bản giấy. '
            'Như vậy, quên mang thẻ giấy thì bạn vẫn được khám bảo hiểm y tế bằng căn cước hoặc căn cước công dân. '
            'Bạn cũng có thể dùng VNeID mức độ 2 đã tích hợp thông tin thẻ, hoặc thẻ bảo hiểm y tế bản điện tử.')


_HOW_MUCH_PRICE = re.compile(r'\bmua\b|giá|bao nhiêu tiền|mức đóng', re.I)
