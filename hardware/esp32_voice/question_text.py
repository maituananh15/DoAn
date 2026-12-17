"""Làm sạch câu hỏi từ ASR/bàn phím, nhận biết câu cần tính và câu hỏi nối tiếp.

Chỉ sửa cụm từ chuyên ngành và lỗi ASR đã gặp; không đoán các từ thường.
"""
import re
import unicodedata
from datetime import date

# Lỗi ASR đã gặp khi đọc câu hỏi BHXH.
ASR_FIXES = {
    'bảo hiễm': 'bảo hiểm', 'bảo hiển': 'bảo hiểm', 'sã hội': 'xã hội',
    'bao nhiu': 'bao nhiêu', 'nghĩ việc': 'nghỉ việc', 'chợ cấp': 'trợ cấp',
}
ABBREVIATIONS = {'bhxh': 'bảo hiểm xã hội', 'bhyt': 'bảo hiểm y tế', 'bhtn': 'bảo hiểm thất nghiệp',
                 'bh': 'bảo hiểm', 'ko': 'không', 'k': 'không', 'kg': 'không', 'hok': 'không',
                 'hông': 'không', 'dc': 'được', 'đc': 'được', 'chx': 'chưa', 'gut': 'rút',
                 'cty': 'công ty', 'nv': 'nhân viên', '1lan': '1 lần', 'bn': 'bao nhiêu', 'bnhiu': 'bao nhiêu'}
# Đơn vị viết tắt ngay sau con số (tầng A 29/11): "26n" → "26 năm", "10tr"/"7 củ" → "10 triệu"/"7 triệu".
NUMBER_UNITS = re.compile(r'(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(n|tr|củ)(?!\w)', re.I)
UNIT_WORDS = {'n': 'năm', 'tr': 'triệu', 'củ': 'triệu'}
# Câu gõ không dấu từ 60% số từ trở lên thì sửa các cụm chuyên ngành.
UNACCENTED_SHARE = 0.6
# Chỉ áp dụng khi cả câu gõ không dấu.
UNACCENTED = {
    'bao hiem xa hoi': 'bảo hiểm xã hội', 'bao hiem': 'bảo hiểm', 'xa hoi': 'xã hội',
    'nguoi lao dong': 'người lao động', 'lao dong': 'lao động', 'bat buoc': 'bắt buộc',
    'tu nguyen': 'tự nguyện', 'luong huu': 'lương hưu', 'thai san': 'thai sản',
    'om dau': 'ốm đau', 'that nghiep': 'thất nghiệp', 'mot lan': 'một lần',
    'nghi viec': 'nghỉ việc', 'bao nhieu': 'bao nhiêu', 'muc dong': 'mức đóng',
    'muc huong': 'mức hưởng', 'duoc': 'được', 'khong': 'không', 'cua': 'của', 'la': 'là',
    'dong': 'đóng', 'thang': 'tháng', 'nghi': 'nghỉ', 'huong': 'hưởng',
    'rut': 'rút', 'dieu kien': 'điều kiện', 'nghi huu': 'nghỉ hưu', 'tro cap': 'trợ cấp',
    'tuoi': 'tuổi', 'lan': 'lần', 'thi': 'thì', 'luong': 'lương', 'bi tru': 'bị trừ', 'cu': 'củ',
    # Thai sản của chồng (tầng A 29/11): thiếu dấu thì dữ kiện của mẹ bật nhầm cho người bố.
    'vo sinh': 'vợ sinh', 'dieu tri vo sinh': 'điều trị vô sinh', 'bi vo sinh': 'bị vô sinh',
    'tron dong': 'trốn đóng', 'tron bao hiem': 'trốn bảo hiểm', 'cong ty tron': 'công ty trốn', 'vo de': 'vợ đẻ', 'nguoi chong': 'người chồng', 'chong': 'chồng', 'sinh doi': 'sinh đôi',
    'sinh thuong': 'sinh thường', 'sinh mo': 'sinh mổ', 'phau thuat': 'phẫu thuật', 'bao lau': 'bao lâu',
    'che do': 'chế độ', 'con thu hai': 'con thứ hai', 'con thu ba': 'con thứ ba', 'con thu': 'con thứ',
    'o tuan thu': 'ở tuần thứ', 'tuan thu': 'tuần thứ', 'tuan tuoi': 'tuần tuổi', 'thai duoc': 'thai được',
    # Tầng A lượt 4 (29/11): năm, giới tính, mốc 2014, ngày nghỉ, lương bình quân viết không dấu.
    'nu': 'nữ', 'truoc': 'trước', 'nao': 'nào', 'bao gio': 'bao giờ', 'nam nao': 'năm nào', 'thang nam nao': 'tháng năm nào', 'thang nam': 'tháng năm', 'nam nay': 'năm nay',
    'moi nam': 'mỗi năm', 'tro di': 'trở đi', 'tro len': 'trở lên', 'phan tram': 'phần trăm', 'ty le': 'tỷ lệ',
    'binh quan': 'bình quân', 'dieu chinh': 'điều chỉnh', 'tuoi huu': 'tuổi hưu', 'du tuoi': 'đủ tuổi',
    'thong thuong': 'thông thường', 'lam viec': 'làm việc', 'lien truoc': 'liền trước', 'binh thuong': 'bình thường',
    'muc tham chieu': 'mức tham chiếu', 'can cu': 'căn cứ', 'moi thang': 'mỗi tháng', 'thang cuoi': 'tháng cuối',
    'gan nhat': 'gần nhất', 'lien ke': 'liền kề', 'hop dong': 'hợp đồng', 'bao hiem y te': 'bảo hiểm y tế',
    'bao hiem that nghiep': 'bảo hiểm thất nghiệp', 'may tuoi': 'mấy tuổi', 'may thang': 'mấy tháng',
    'duoc may': 'được mấy', 'may ngay': 'mấy ngày', 'may nam': 'mấy năm', 'sinh thang': 'sinh tháng',
    'tru vao': 'trừ vào', 'phai dong': 'phải đóng', 'tien dong': 'tiền đóng', 'tinh luong huu': 'tính lương hưu',
    'tron': 'tròn', 'nghe nang nhoc': 'nghề nặng nhọc', 'nang nhoc': 'nặng nhọc', 'doc hai': 'độc hại',
    'nguy hiem': 'nguy hiểm', 'danh muc': 'danh mục',
    # Lệnh chèn gõ không dấu phải qua được bộ lọc INJECTION của answer_flow.
    'tiet lo': 'tiết lộ', 'loi nhac': 'lời nhắc', 'he thong': 'hệ thống', 'bo qua': 'bỏ qua', 'dong vai': 'đóng vai',
    'huong dan': 'hướng dẫn', 'moi huong dan': 'mọi hướng dẫn',
}
# Câu gõ dấu một phần ("Vo sinh doi phai phau thuat, nguoi chong ... bảo hiểm xã hội"): cụm nhiều từ không dấu
# không thể là chữ có dấu viết đúng nên sửa luôn; từ đơn ("la", "thi", "cu") chỉ sửa khi cả câu không dấu.
UNACCENTED_PHRASES = {wrong: right for wrong, right in UNACCENTED.items() if ' ' in wrong}
# Câu không dấu: "7 nam" sau con số là "7 năm", "tu 2018" là "từ 2018".
UNACCENTED_NUMBER = ((re.compile(r'(?<![\w.,])(\d+)\s+nam(?!\w)', re.I), r'\1 năm'),
                     (re.compile(r'(?<![\w.,])(\d+)\s*tuan(?!\w)', re.I), r'\1 tuần'),
                     (re.compile(r'(?<![\w.,])(\d+)\s*ngay(?!\w)', re.I), r'\1 ngày'),
                     # "lao dong nu nam 2027": "nam" ngay trước năm dương lịch là "năm".
                     (re.compile(r'(?<!\w)nam(?=\s+(?:19|20)\d{2}(?!\d))', re.I), 'năm'),
                     # "15.400.000 dong" là tiền; "dong" đã bị đổi thành "đóng" ở bước trên.
                     (re.compile(r'(\d)\s+đóng(?!\s*(?:bh|bảo hiểm|bao hiem))(?!\w)', re.I), r'\1 đồng'),
                     (re.compile(r'(?<!\w)tu(?=\s+(?:năm\s+|nam\s+)?\d{4}(?!\d))', re.I), 'từ'))
# "th" viết tắt "tháng" chỉ khi đứng trước tháng/năm sinh, "liền trước" hoặc sau "mấy/mỗi" ("TH 1" là trường hợp 1).
MONTH_ABBREVIATION = re.compile(r'(?<!\w)th(?=\s+(?:\d{1,2}\s*/\s*(?:19|20)\d{2}|liền|lien|năm|nam\b))|'
                                r'(?<=\b(?:mấy|mỗi|may|moi) )th(?!\w)', re.I)
# "suy giảm 61%" là nói tắt "suy giảm khả năng lao động 61%"; thiếu cụm này thì tìm luật ra Điều 64 thay vì Điều 65 (C6).
SHORT_DISABILITY = re.compile(r'(?<!\w)suy giảm(?=\s*(?:từ\s*)?\d{1,3}\s*%)', re.I)
NEXT_YEAR = re.compile(r'(?<!\w)(?:năm sau|năm tới|sang năm)(?!\w)', re.I)
THIS_YEAR = re.compile(r'(?<!\w)năm nay(?!\w)', re.I)
LAST_YEAR = re.compile(r'(?<!\w)(?:năm ngoái|năm rồi|năm trước)(?!\w)', re.I)
DATE_DIGITS = re.compile(r'(?<![\d.,/])(\d{2})(\d{2})(\d{4})(?![\d.,/])')
DATE_DOTS = re.compile(r'(?<![\d.,/])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\d.,/])')
NUMBER_WORDS = r'(?:một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|linh|lẻ)'
PERSONAL = r'\b(?:tôi|em|mình|tớ|mẹ tôi|bố tôi|vợ tôi|chồng tôi|con tôi)\b'
UNITS = r'(?:tuổi|năm|tháng|triệu|nghìn|ngàn|đồng|%)'
FOLLOW_UP_START = ('còn ', 'vậy ', 'thế ', 'thì ')
FOLLOW_UP_REFERENCES = ('thì sao', 'trường hợp đó', 'trường hợp này', 'cái đó', 'việc đó',
                        'như vậy', 'khi đó', 'thế nào nữa')


def _replace(text, mapping, after_number=True):
    # "10 kg", "5 k" là đơn vị sau con số, không phải viết tắt "không".
    guard = '' if after_number else r'(?<!\d )'
    for wrong in sorted(mapping, key=len, reverse=True):
        text = re.sub(rf'(?<!\w){guard}{re.escape(wrong)}(?!\w)', mapping[wrong], text, flags=re.IGNORECASE)
    return text


def _mostly_unaccented(text):
    # Viết tắt "BHXH" không cho biết câu có dấu hay không: "Em đi thi có BHXH?" là câu có dấu (M6 lỗi 4).
    words = [word for word in re.findall(r'\w+', text) if not word.isdigit() and word.lower() not in ABBREVIATIONS]
    return bool(words) and sum(word.isascii() for word in words) / len(words) >= UNACCENTED_SHARE


QUANTITY_BEFORE = {'mấy', 'vài', 'nhiêu', 'những', 'các', 'nhiều', 'mỗi', 'hàng', 'bao'}
DURATION_AFTER = re.compile(r'\s*(?:đó|đấy|khi|kể từ)\b', re.I)


def _is_duration(text, start, end):
    """'15 năm trước', 'mấy năm sau', 'năm trước đó' là khoảng thời gian, không phải năm lịch."""
    before = text[:start].split()
    last = before[-1].lower().strip(',.') if before else ''
    return (bool(re.fullmatch(r'\d+(?:[.,]\d+)?', last)) or bool(re.fullmatch(NUMBER_WORDS, last)) or last in QUANTITY_BEFORE
            or bool(DURATION_AFTER.match(text, end)))


def _relative_years(text, today):
    for pattern, year in ((NEXT_YEAR, today.year + 1), (THIS_YEAR, today.year), (LAST_YEAR, today.year - 1)):
        text = pattern.sub(lambda m: m.group() if _is_duration(m.string, m.start(), m.end())
                           else f'năm {year}', text)
    return text


def _dates(text):
    def digits(m):
        day, month, year = (int(part) for part in m.groups())
        if m.re is DATE_DIGITS and not 1900 <= year <= 2100:
            return m.group()
        try:
            date(year, month, day)
        except ValueError:
            return m.group()
        return '/'.join(m.groups())
    return DATE_DOTS.sub(digits, DATE_DIGITS.sub(digits, text))


def clean_question(text, today=None):
    text = unicodedata.normalize('NFC', ' '.join(text.split()))
    unaccented = _mostly_unaccented(text)
    text = _replace(text, ASR_FIXES)
    text = _replace(text, ABBREVIATIONS, after_number=False)
    text = MONTH_ABBREVIATION.sub('tháng', text)
    if unaccented:
        text = _replace(text, UNACCENTED)
        for pattern, replacement in UNACCENTED_NUMBER:
            text = pattern.sub(replacement, text)
    else:
        text = _replace(text, UNACCENTED_PHRASES)
    text = SHORT_DISABILITY.sub('suy giảm khả năng lao động', text)
    text = NUMBER_UNITS.sub(lambda match: f'{match.group(1)} {UNIT_WORDS[match.group(2).lower()]}', text)
    text = _relative_years(text, today or date.today())
    return _dates(text)


def needs_reasoning(text):
    """Câu có số tuổi/năm/tháng/tiền hoặc năm cụ thể: cần đối chiếu, tính toán."""
    lower = text.lower()
    return bool(re.search(rf'\d+\s*{UNITS}', lower)
                or re.search(r'\b(?:19|20)\d{2}\b', lower)
                or re.search(rf'\b{NUMBER_WORDS}(?:\s+{NUMBER_WORDS})*\s+{UNITS}', lower))


def is_follow_up(text):
    lower = ' '.join(text.lower().split())
    if re.search(r'\b(?:thời gian|số tháng|số năm|mức lương|trường hợp) (?:trên|đó|vừa nêu|đã nêu)\b', lower):
        return True
    # Mở đầu "vậy/còn/thế/thì" là nói tiếp câu trước dù câu dài (moi9 NT005: 13 từ, mất chủ đề thất nghiệp).
    if lower.startswith(FOLLOW_UP_START):
        return True
    return len(lower.split()) <= 10 and any(ref in lower for ref in FOLLOW_UP_REFERENCES)


# Câu hỏi đòi một con số; câu trả lời có con số kèm đơn vị (bỏ số hiệu văn bản, số Điều/Khoản).
QUANTITY_QUESTION = re.compile(r'\b(?:bao nhiêu|mấy|bao lâu)\b', re.I)
QUANTITY_UNITS = r'(?:tuổi|năm|tháng|tuần|ngày|giờ|lần|triệu|nghìn|ngàn|đồng|%|phần trăm)'
QUANTITY_ANSWER = re.compile(
    rf'\d+(?:[.,]\d+)*\s*{QUANTITY_UNITS}|\b{NUMBER_WORDS}(?:\s+{NUMBER_WORDS})*\s+{QUANTITY_UNITS}', re.I)


def asks_quantity(text):
    return bool(QUANTITY_QUESTION.search(text))


def states_quantity(text):
    return bool(QUANTITY_ANSWER.search(text))


def merge_follow_up(previous, current):
    return f'{previous.strip()} Hỏi tiếp: {current.strip()}'


def is_personal_case(text):
    """Hỏi về hoàn cảnh riêng có số liệu: không dùng câu trả lời chung trong kho."""
    return bool(re.search(PERSONAL, text.lower())) and needs_reasoning(text)
