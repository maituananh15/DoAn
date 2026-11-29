"""Dữ kiện nêu sẵn về đối tượng tham gia BHXH (chẩn đoán 28/11/2026, nhóm B).

Câu hỏi gọi tên nhóm người, luật gọi bằng mã điểm: đoạn đúng không vào ngữ cảnh hoặc Gemini không nối được.
"""
import re

from persona import normalized

LAW = 'Luật Bảo hiểm xã hội số 41/2024/QH15'

_COMMUNE = re.compile(r'không chuyên trách', re.I)
_RATE = re.compile(r'%|phần trăm|tỷ lệ|tỉ lệ|đóng bao nhiêu|mức đóng|đóng vào quỹ', re.I)
_HEALTH = re.compile(r'bhyt|bảo hiểm y tế|thất nghiệp|bhtn', re.I)


def commune_part_time_rate_fact(text: str) -> str | None:
    """Người hoạt động không chuyên trách cấp xã, thôn, tổ dân phố (điểm k) đóng 8% vào quỹ hưu trí, tử tuất."""
    if not (_COMMUNE.search(text) and _RATE.search(text)) or _HEALTH.search(text):
        return None
    return (f'Theo điểm a khoản 1 Điều 33 {LAW}, mức đóng hằng tháng vào quỹ hưu trí và tử tuất là 8% tiền lương làm căn cứ đóng. '
            'Mức này áp dụng cho người lao động thuộc các điểm a, b, c, d, i, k và l khoản 1 và khoản 2 Điều 2. '
            'Người hoạt động không chuyên trách ở cấp xã, ở thôn, tổ dân phố thuộc điểm k khoản 1 Điều 2. '
            'Như vậy, người hoạt động không chuyên trách ở cấp xã, thôn, tổ dân phố tự đóng 8% tiền lương làm căn cứ đóng bảo hiểm xã hội. '
            'Khoản đóng này vào quỹ hưu trí và tử tuất.')


_OWNER = re.compile(r'chủ hộ kinh doanh|chủ hộ|hộ kinh doanh', re.I)
_CONTRACT = re.compile(r'hợp đồng lao động|hđlđ|công ty|\bcty\b|đi làm công', re.I)


def business_owner_with_contract_fact(text: str) -> str | None:
    """Chủ hộ kinh doanh đồng thời làm theo hợp đồng lao động: tham gia theo thứ tự đến trước (NĐ 158 Điều 3 k3)."""
    if not (_OWNER.search(text) and _CONTRACT.search(text)):
        return None
    return ('Theo điểm a khoản 3 Điều 3 Nghị định số 158/2025/NĐ-CP, chủ hộ kinh doanh có đăng ký kinh doanh có thể đồng thời thuộc nhiều đối tượng bắt buộc. '
            'Khi đó, họ tham gia bảo hiểm xã hội bắt buộc theo đối tượng tương ứng theo thứ tự đến trước. '
            'Các đối tượng này tại các điểm b, c, d, đ, e, i, a, l, k, n, h và g khoản 1 Điều 2 Luật Bảo hiểm xã hội. '
            f'Người làm việc theo hợp đồng lao động từ đủ 01 tháng trở lên thuộc điểm a khoản 1 Điều 2 {LAW}. '
            'Như vậy, chủ hộ kinh doanh đang làm việc theo hợp đồng lao động và đã đóng ở công ty thì tham gia theo diện hợp đồng lao động. '
            'Họ không phải đóng thêm bảo hiểm xã hội bắt buộc theo diện chủ hộ kinh doanh.')


_VOLUNTARY = re.compile(r'tự nguyện', re.I)
_REGIMES = re.compile(r'(?:những|các) chế độ|chế độ (?:gì|nào)|quyền lợi gì|được hưởng (?:gì|những gì)|hưởng những gì|'
                      r'gồm những gì', re.I)


def voluntary_regimes_fact(text: str) -> str | None:
    """Các chế độ của BHXH tự nguyện (khoản 3 Điều 4), khác bắt buộc (khoản 2 Điều 4)."""
    if not (_VOLUNTARY.search(text) and _REGIMES.search(text)):
        return None
    return (f'Theo khoản 3 Điều 4 {LAW}, bảo hiểm xã hội tự nguyện có trợ cấp thai sản, hưu trí và tử tuất. '
            'Còn có bảo hiểm tai nạn lao động theo quy định của Luật An toàn, vệ sinh lao động. '
            'Theo khoản 2 Điều 4 Luật này, bảo hiểm xã hội bắt buộc có các chế độ ốm đau, thai sản, hưu trí, tử tuất. '
            'Còn có bảo hiểm tai nạn lao động, bệnh nghề nghiệp. '
            'Như vậy, bảo hiểm xã hội tự nguyện có trợ cấp thai sản, hưu trí, tử tuất và bảo hiểm tai nạn lao động. '
            'Không có chế độ ốm đau như bảo hiểm xã hội bắt buộc.')


_UNIT = re.compile(r'đơn vị|công ty|\bcty\b|doanh nghiệp', re.I)
# Thông tin của đơn vị đổi (địa bàn, địa chỉ, trụ sở, tên đơn vị); "tôi chuyển công ty", "tôi đổi tên" là chuyện người lao động.
_UNIT_CHANGE = re.compile(r'chuyển địa bàn|chuyển (?:sang|về) (?:quận|huyện|tỉnh|phường|xã)|(?:đổi|thay đổi|chuyển) '
                          r'(?:địa chỉ|trụ sở)|đổi tên (?:đơn vị|công ty|cty|doanh nghiệp)|(?:đơn vị|công ty|cty|doanh '
                          r'nghiệp)\s+\w*\s*(?:thay đổi|điều chỉnh) thông tin', re.I)


def unit_info_change_fact(text: str) -> str | None:
    """Đơn vị đổi thông tin đăng ký (địa bàn, địa chỉ, tên): Điều 29 Luật BHXH và Mẫu TK3-TS của QĐ 366."""
    if not (_UNIT.search(text) and _UNIT_CHANGE.search(text)):
        return None
    return (f'Theo khoản 1 Điều 29 {LAW}, khi thông tin đăng ký kê khai tham gia bảo hiểm xã hội thay đổi thì phải nộp tờ khai điều chỉnh. '
            'Người đăng ký kê khai gửi kèm bản sao giấy tờ liên quan cho cơ quan bảo hiểm xã hội. '
            'Theo điểm a khoản 2 Điều 4 Quyết định số 366/QĐ-BHXH, đơn vị sử dụng lao động kê khai Mẫu TK3-TS. '
            'Đó là Tờ khai đơn vị đăng ký, điều chỉnh thông tin tham gia bảo hiểm xã hội, bảo hiểm y tế, bảo hiểm thất nghiệp. '
            'Đơn vị lập Danh sách tham gia, điều chỉnh đóng, Mẫu D02-LT, kèm hồ sơ nếu có và nộp cho cơ quan bảo hiểm xã hội. '
            'Như vậy, đơn vị thay đổi thông tin như địa bàn, địa chỉ cần kê khai Mẫu TK3-TS kèm giấy tờ liên quan đến thay đổi. '
            'Đơn vị nộp cho cơ quan bảo hiểm xã hội. '
            'Về chuyển nơi quản lý thu, nên hỏi cơ quan bảo hiểm xã hội đang quản lý đơn vị hoặc tổng đài 1900 9068.')


_COMPULSORY_NOW = re.compile(r'đang (?:đóng|tham gia)[^,.?]{0,20}bắt buộc|đang đóng[^,.?]{0,25}(?:ở|tại) (?:công ty|cty)', re.I)
_ADD_MORE = re.compile(r'đóng thêm|cùng lúc|đồng thời|cùng thời gian|song song|vừa đóng', re.I)
_SELF_EMPLOYED = re.compile(r'làm tự do|lao động tự do|nghề tự do|buôn bán|bán hàng|bán buôn|bán lẻ|tiểu thương|làm nông|'
                            r'làm ruộng|nông dân|chạy xe ôm|xe ôm|chạy grab|nội trợ|làm thuê theo ngày', re.I)
_JOIN = re.compile(r'(?:đóng|tham gia|mua)\s+(?:được\s+)?(?:bảo hiểm xã hội|bhxh)', re.I)
# Người làm công ăn lương ("thưởng doanh số bán hàng ... lương đóng bhxh") không phải người làm tự do (GQ057).
_EMPLOYEE = re.compile(r'lương|thưởng|công ty|\bcty\b|hợp đồng|người sử dụng lao động|doanh nghiệp', re.I)
_ELIGIBILITY_RULE = (f'Theo điểm a khoản 4 Điều 2 {LAW}, công dân Việt Nam từ đủ 15 tuổi trở lên có thể tham gia bảo hiểm xã hội tự nguyện. '
                     'Điều kiện là không thuộc đối tượng tham gia bảo hiểm xã hội bắt buộc. '
                     'Đồng thời không phải người đang hưởng lương hưu, trợ cấp bảo hiểm xã hội, trợ cấp hằng tháng.')


def voluntary_eligibility_fact(text: str) -> str | None:
    """Ai được đóng BHXH tự nguyện (điểm a khoản 4 Điều 2): người làm tự do được; người đang đóng bắt buộc thì không."""
    if _VOLUNTARY.search(text) and _COMPULSORY_NOW.search(text) and _ADD_MORE.search(text):
        return (f'{_ELIGIBILITY_RULE} Như vậy, người đang đóng bảo hiểm xã hội bắt buộc không thuộc đối tượng tham gia '
                'bảo hiểm xã hội tự nguyện. Vì vậy, không được đồng thời đóng thêm bảo hiểm xã hội tự nguyện trong cùng thời '
                'gian đó. Khi không còn thuộc diện bắt buộc thì có thể chuyển sang đóng tự nguyện.')
    if _SELF_EMPLOYED.search(text) and _JOIN.search(text) and not _EMPLOYEE.search(text):
        return (f'{_ELIGIBILITY_RULE} Như vậy, người làm tự do, buôn bán không thuộc diện bắt buộc thì được tham gia bảo hiểm xã hội tự nguyện. '
                'Họ phải là công dân Việt Nam từ đủ 15 tuổi trở lên và không đang hưởng lương hưu, trợ cấp bảo hiểm xã hội hằng tháng. '
                'Riêng chủ hộ kinh doanh có đăng ký kinh doanh có thể thuộc diện bắt buộc theo điểm m khoản 1 Điều 2. '
                'Có thể liên hệ cơ quan bảo hiểm xã hội nơi cư trú hoặc tổng đài 1900 9068 để được hướng dẫn đăng ký.')
    return None


# GQ026 (moi7): tìm luật ra khoản 2 Điều 32 (tự nguyện 22%) thay vì khoản 4 Điều 33.
_MANAGER = re.compile(r'giám đốc|người quản lý doanh nghiệp|kiểm soát viên|thành viên hội đồng quản trị', re.I)
_UNPAID = re.compile(r'không (?:hưởng|nhận|có|lĩnh|ăn) (?:tiền )?lương', re.I)


def unpaid_manager_rate_fact(text: str) -> str | None:
    """Người quản lý không hưởng tiền lương đóng 3% và 22% (điểm n khoản 1 Điều 2, điểm a khoản 4 Điều 33)."""
    if not (_MANAGER.search(text) and _UNPAID.search(text) and _RATE.search(text)) or _HEALTH.search(text):
        return None
    return (f'Theo điểm n khoản 1 Điều 2 {LAW}, người quản lý không hưởng tiền lương thuộc các nhóm liệt kê phải tham gia bắt buộc. '
            'Các nhóm gồm người quản lý doanh nghiệp, kiểm soát viên, người đại diện phần vốn. '
            'Còn có thành viên Hội đồng quản trị, Tổng giám đốc, Giám đốc, thành viên Ban kiểm soát của hợp tác xã, liên hiệp hợp tác xã. '
            'Theo điểm a khoản 4 Điều 33 Luật này, mức đóng vào quỹ ốm đau và thai sản là 3% tiền lương làm căn cứ đóng. '
            'Mức đóng vào quỹ hưu trí và tử tuất là 22%. '
            'Như vậy, giám đốc không hưởng lương tự đóng tổng cộng 25% tiền lương làm căn cứ đóng. '
            'Trong đó, 3% vào quỹ ốm đau và thai sản. Còn 22% vào quỹ hưu trí và tử tuất.')


# S006 (moi7): tìm luật ra mức phạt theo số người vi phạm (Nghị định 283) và Gemini coi đó là ngưỡng.
_EMPLOYER = re.compile(r'doanh nghiệp|công ty|\bcty\b|hộ kinh doanh|cơ sở|xưởng', re.I)
_HEADCOUNT = re.compile(r'(?:bao nhiêu|mấy|từ \d+|dưới \d+|ít hơn \d+|chỉ có \d+|có \d+|chỉ có (?:một|hai|ba))\s*'
                        r'(?:người|nhân viên|lao động|nhân sự|công nhân)', re.I)
_MUST_JOIN = re.compile(r'phải (?:đăng ký|tham gia|đóng)|bắt buộc (?:phải )?(?:đăng ký|tham gia|đóng)|có phải đóng', re.I)
_PENALTY = re.compile(r'phạt|nợ|chậm đóng|trốn đóng', re.I)


def employer_any_size_fact(text: str) -> str | None:
    """Mọi người sử dụng lao động theo hợp đồng lao động đều phải tham gia, không có ngưỡng số lao động (khoản 3 Điều 2)."""
    if not (_EMPLOYER.search(text) and _HEADCOUNT.search(text) and _MUST_JOIN.search(text)) or _PENALTY.search(text):
        return None
    return (f'Theo khoản 3 Điều 2 {LAW}, người sử dụng lao động theo hợp đồng lao động phải tham gia bảo hiểm xã hội bắt buộc. '
            'Đối tượng gồm doanh nghiệp, hợp tác xã, hộ kinh doanh, tổ chức khác và cá nhân có thuê mướn, sử dụng lao động theo hợp đồng. '
            'Luật không đặt ngưỡng số lao động tối thiểu. '
            'Như vậy, doanh nghiệp chỉ cần sử dụng từ 01 người lao động thuộc diện tham gia bảo hiểm xã hội bắt buộc là phải đăng ký. '
            'Doanh nghiệp phải đóng bảo hiểm xã hội bắt buộc cho người đó.')


# Hồi quy moi8 (DT057, H020): câu "công ty trừ lương mà không đóng" và "trốn đóng thì sao" phụ thuộc may rủi tìm luật.
_EVADE = re.compile(r'trốn đóng', re.I)
_DEDUCTED = re.compile(r'(?:công ty|\bcty\b|doanh nghiệp|chủ|sếp|đơn vị)\b.{0,40}\b(?:trừ|trích|thu)\b.{0,40}'
                       r'\b(?:không|chưa)\s+(?:đóng|nộp)', re.I)
# So khớp trên chữ bỏ dấu: câu gõ không dấu ("phai lam gi") không được phục hồi dấu hết.
_WHAT_TO_DO = re.compile(r'\b(?:lam gi|lam sao|phai lam|o dau|bao ai|to cao|khieu nai)\b')
_EVADE_SKIP = re.compile(r'là gì|thế nào là|hành vi nào|kiểm tra|tra cứu|thai sản|ốm đau|hưu|thất nghiệp|trợ cấp|'
                         r'\bhưởng\b|chậm đóng', re.I)


def evasion_fact(text: str) -> str | None:
    """Hậu quả trốn đóng; người lao động bị trừ lương mà công ty không đóng thì chỉ thêm nơi tố cáo."""
    deducted = bool(_DEDUCTED.search(text))
    worker = deducted or bool(_EVADE.search(text) and _WHAT_TO_DO.search(normalized(text)))
    if not (worker or _EVADE.search(text)) or _EVADE_SKIP.search(text):
        return None
    consequences = ('Người trốn đóng bị buộc đóng đủ số tiền trốn đóng. '
                    'Họ phải nộp thêm 0,03% mỗi ngày, tính trên số tiền và số ngày trốn đóng. '
                    'Họ còn bị xử phạt vi phạm hành chính hoặc truy cứu trách nhiệm hình sự. ')
    if worker:
        return (f'Theo điểm đ khoản 1 Điều 39 {LAW}, người sử dụng lao động không đóng số tiền bảo hiểm xã hội đã đăng ký '
                'sau 60 ngày và đã bị đôn đốc là trốn đóng. '
                'Theo khoản 1 và khoản 2 Điều 41 Luật này, ' + consequences[0].lower() + consequences[1:] +
                'Theo khoản 2 Điều 131 Luật này, cơ quan bảo hiểm xã hội giải quyết tố cáo về vi phạm pháp luật bảo hiểm xã hội. '
                + ('Như vậy, công ty trừ tiền bảo hiểm trong lương mà không đóng thì có thể bị xử lý vì trốn đóng. ' if deducted
                   else 'Như vậy, công ty trốn đóng thì bị xử lý như trên. ') +
                'Bạn có thể tố cáo với cơ quan bảo hiểm xã hội, hoặc gọi tổng đài 1900 9068 để được hướng dẫn.')
    return (f'Theo khoản 1, khoản 2 và khoản 3 Điều 41 {LAW}, ' + consequences[0].lower() + consequences[1:] +
            'Họ cũng không được xét tặng danh hiệu thi đua, hình thức khen thưởng. '
            'Như vậy, trốn đóng thì người sử dụng lao động phải đóng đủ và nộp thêm 0,03% mỗi ngày. '
            'Họ có thể bị xử phạt hành chính hoặc truy cứu trách nhiệm hình sự.')
