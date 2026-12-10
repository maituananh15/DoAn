"""Chuẩn hóa cách đọc số tiếng Việt, không sửa giá trị hay suy diễn căn cứ luật."""
import re

DIGITS = ('không', 'một', 'hai', 'ba', 'bốn', 'năm', 'sáu', 'bảy', 'tám', 'chín')
UNITS = ('', 'nghìn', 'triệu', 'tỷ', 'nghìn tỷ')


def _tens(n):
    tens, unit = divmod(n, 10)
    head = 'mười' if tens == 1 else f'{DIGITS[tens]} mươi'
    if unit == 0:
        return head
    if unit == 5:
        return f'{head} lăm'
    if tens > 1 and unit == 1:
        return f'{head} mốt'
    if tens > 1 and unit == 4:
        return f'{head} tư'
    return f'{head} {DIGITS[unit]}'


def _hundreds(n, leading):
    hundred, rest = divmod(n, 100)
    parts = []
    # Nhóm sau nhóm đầu luôn đọc đủ hàng trăm: 2026 → "hai nghìn không trăm hai mươi sáu".
    if hundred or not leading:
        parts.append(f'{DIGITS[hundred]} trăm')
    if 0 < rest < 10:
        parts.append(f'lẻ {DIGITS[rest]}' if parts else DIGITS[rest])
    elif rest >= 10:
        parts.append(_tens(rest))
    return ' '.join(parts)


def read_number(n):
    """Đọc số nguyên không âm theo cách đọc chuẩn tiếng Việt."""
    if n == 0:
        return 'không'
    groups = []
    while n:
        n, group = divmod(n, 1000)
        groups.append(group)
    words, leading = [], True
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if group == 0:
            continue
        words.append(_hundreds(group, leading))
        if UNITS[index]:
            words.append(UNITS[index])
        leading = False
    return ' '.join(words)


def _read_fraction(digits):
    """Phần sau dấu phẩy: "03" đọc từng chữ số ("không ba"), "5" đọc như số ("năm")."""
    if digits.startswith('0') or len(digits) > 3 * len(UNITS):
        return ' '.join(DIGITS[int(d)] for d in digits)
    return read_number(int(digits))


MONTHS = {4: 'tư'}
# Tên chữ cái khi đánh vần mã biểu mẫu (TK3-TS, C18-TS...).
LETTERS = {'A': 'a', 'B': 'bê', 'C': 'xê', 'D': 'đê', 'Đ': 'đê', 'E': 'e', 'F': 'ép', 'G': 'giê',
           'H': 'hát', 'I': 'i', 'J': 'gi', 'K': 'ca', 'L': 'e lờ', 'M': 'em mờ', 'N': 'en nờ',
           'O': 'o', 'P': 'pê', 'Q': 'quy', 'R': 'e rờ', 'S': 'ét', 'T': 'tê', 'U': 'u', 'V': 'vê',
           'W': 'vê kép', 'X': 'ích', 'Y': 'i dài', 'Z': 'dét'}
# Tên riêng đọc theo cách người Việt hay nói, không đánh vần.
SPOKEN_NAMES = (('HIV/AIDS', 'hát i vê, ết'), ('VssID', 'vê ét ét ai đi'), ('VNeID', 'vê nê ai đi'),
                ('AIDS', 'ết'), ('HIV', 'hát i vê'), ('COVID-19', 'cô vít mười chín'), ('COVID', 'cô vít'),
                ('TP.HCM', 'thành phố Hồ Chí Minh'), ('OK', 'ô kê'))
# Viết tắt đọc đầy đủ. Chat vẫn giữ chữ viết tắt.
ABBREVIATIONS = (('NSDLĐ', 'người sử dụng lao động'), ('NLĐ', 'người lao động'),
                 ('HĐLĐ', 'hợp đồng lao động'), ('UBND', 'ủy ban nhân dân'),
                 ('CCCD', 'căn cước công dân'), ('CMND', 'chứng minh nhân dân'),
                 ('KCB', 'khám chữa bệnh'), ('TNLĐ', 'tai nạn lao động'), ('BNN', 'bệnh nghề nghiệp'),
                 ('VBHN', 'văn bản hợp nhất'), ('NĐ-CP', 'nghị định của Chính phủ'), ('QĐ', 'quyết định'))
_CODE = re.compile(r'(?<![\w/-])(?=[A-ZĐ0-9-]*(?:[A-ZĐ]{2}|[A-ZĐ]\d|\d[A-ZĐ]))'
                   r'[A-ZĐ0-9]+(?:-[A-ZĐ0-9]+)*(?![\w/-])')


def _spell(match):
    words = []
    for run in re.findall(r'[A-ZĐ]+|\d+', match.group()):
        if run[0].isdigit():
            words.append(' '.join(DIGITS[int(d)] for d in run) if run.startswith('0') and len(run) > 1
                         else read_number(int(run)))
        else:
            words.extend(LETTERS[letter] for letter in run)
    return ' '.join(words)


def speak_letters(text):
    """Tên ứng dụng, bệnh, viết tắt và mã biểu mẫu: đổi sang lời đọc được."""
    for written, spoken in SPOKEN_NAMES:
        text = re.sub(r'(?<![\w/])' + re.escape(written) + r'(?![\w/])', spoken, text)
    # "CMND/CCCD", "BHXH/BHYT": đọc "hoặc" giữa hai chữ viết tắt.
    text = re.sub(r'(?<![\w/-])([A-ZĐ]{2,})/(?=[A-ZĐ]{2,}(?![\w/-]))', r'\1 hoặc ', text)
    for short, full in (('BHXH', 'bảo hiểm xã hội'), ('BHYT', 'bảo hiểm y tế'),
                        ('BHTN', 'bảo hiểm thất nghiệp')):
        text = re.sub(r'\b' + short + r'\b', full, text, flags=re.IGNORECASE)
    for short, full in ABBREVIATIONS:
        text = re.sub(r'(?<![\w/-])' + re.escape(short) + r'(?![\w/-])', full, text)
    return _CODE.sub(_spell, text)
_START = r'(?<![\w.,/:-])'
_YEAR = r'((?:19|20)\d{2})'
_AGENCY = r'[A-ZĐ][A-ZĐa-z0-9]*(?:-[A-ZĐ][A-ZĐa-z0-9]*)*'


_ROMAN = {'I': 1, 'V': 5, 'X': 10, 'L': 50}


def _roman(numeral):
    values = [_ROMAN[c] for c in numeral]
    return sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))


def _speak_roman(match):
    return f'{match.group(1)} {read_number(_roman(match.group(2)))}'


def _speak_range_day(match):
    day, month = int(match.group(2)), int(match.group(3))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return match.group()
    return f'{match.group(1)}ngày {read_number(day)} tháng {_month(month)}'


def _month(n):
    return MONTHS.get(n, read_number(n))


def _speak_date(match):
    day, month, year = (int(g) for g in match.groups())
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return match.group()
    spoken = f'{read_number(day)} tháng {_month(month)} năm {read_number(year)}'
    before = match.string[:match.start()]
    return spoken if re.search(r'ngày\s*$', before, re.IGNORECASE) else f'ngày {spoken}'


def _speak_day_month(match):
    day, month = int(match.group(2)), int(match.group(3))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return match.group()
    return f'{match.group(1)} {read_number(day)} tháng {_month(month)}'


def _speak_month_year(match):
    month, year = int(match.group(2)), int(match.group(3))
    if not 1 <= month <= 12:
        return match.group()
    return f'{match.group(1)} {_month(month)} năm {read_number(year)}'


_DOC_TYPE = re.compile(r'(?:luật|nghị định|thông tư|quyết định|nghị quyết)\s*$', re.IGNORECASE)


def _doc_prefix(match):
    # "Nghị định 158/2025/NĐ-CP" đọc thành "Nghị định số một trăm năm mươi tám năm ...".
    return 'số ' if _DOC_TYPE.search(match.string[:match.start()]) else ''


def _without_brackets(match):
    # Người nghe không thấy dấu ngoặc: đổi thành chỗ ngắt nghỉ.
    inner = match.group(1).strip()
    tail = ',' if re.match(r'\s*\w', match.string[match.end():]) else ''
    head = '' if match.start() == 0 else ', '
    return f'{head}{inner}{tail}'


def _round_thousand(match):
    value = int(match.group(1).replace('.', ''))
    rounded = (value + 500) // 1000 * 1000
    if rounded >= 1000 ** len(UNITS):
        return match.group()
    return f'khoảng {read_number(rounded)}'


def _grouped_number(match):
    value = int(match.group().replace('.', ''))
    approximate = re.search(r'\bkhoảng\s*$', match.string[:match.start()], re.I)
    limit = 1000 ** len(UNITS)
    if value >= limit or (approximate and (value + 500) // 1000 * 1000 >= limit):
        return match.group()
    return read_number(value)


_CITATION_LEAD = re.compile(r'(^|[.?!]\s+)(Theo [^.,;?!]{0,160}?\bsố \d+/[\w/-]+),\s+(\w)')


def split_citation_lead(text):
    """Câu "Theo [trích dẫn có số hiệu], [nội dung]": ngắt sau số hiệu để người nghe có chỗ nghỉ."""
    return _CITATION_LEAD.sub(lambda m: f'{m.group(1)}{m.group(2)}. {m.group(3).upper()}', text)


# Nhãn khối dữ liệu nội bộ ("[DỮ KIỆN TÍNH SẴN THEO LUẬT]", "[BẢNG]") không phải lời để đọc.
# Chỉ bỏ nhãn có tiền tố nội bộ; cụm chữ hoa khác trong ngoặc ("[GIẤY KHAI SINH]") là lời, đọc chữ thường.
_LABEL = r'\[(?:BẢNG|NGỮ CẢNH|CÂU HỎI|DỮ KIỆN|KHÔNG LIÊN QUAN)[A-ZĐ\u00C0-\u1EF9 ]*\]'
_CAPS_BRACKET = r'\[([A-ZĐ\u00C0-\u1EF9][A-ZĐ\u00C0-\u1EF9 ]{2,})\]'


def _drop_labels(text):
    text = re.sub(r'(^|[.?!]\s+)(?:Theo|Căn cứ)\s+' + _LABEL + r'\s*,\s*(\w)',
                  lambda m: m.group(1) + m.group(2).upper(), text)
    text = re.sub(r'\s*' + _LABEL + r'\s*', ' ', text).strip()
    text = re.sub(r' +([.,;:?!])', r'\1', text)
    return re.sub(_CAPS_BRACKET, lambda m: m.group(1).lower(), text)


def normalize_speech(text, *, round_approximate=False):
    text = _drop_labels(text)
    text = split_citation_lead(text)
    # Nghỉ ngắn giữa số khoản/điều và nhãn dẫn chiếu kế tiếp.
    text = re.sub(r'\b((?:khoản|điều|mục|chương)\s+\d+(?:\.\d+)*)\s+(?=(?:khoản|điều|luật)\b)',
                  r'\1, ', text, flags=re.IGNORECASE)
    # "Chương II", "vùng IV": số La Mã đọc thành số, không đánh vần chữ cái.
    text = re.sub(r'\b(chương|mục|phần|phụ lục|vùng|khu vực)\s+([IVXL]+)(?![\w/-])', _speak_roman, text,
                  flags=re.IGNORECASE)
    # Số mục con "khoản 5.2" đọc "khoản năm chấm hai".
    text = re.sub(r'\b(khoản|mục|điểm|tiết|phần)\s+(\d+(?:\.\d+)+)(?![\w.]|\.\d)',
                  lambda m: f"{m.group(1)} {' chấm '.join(read_number(int(p)) for p in m.group(2).split('.'))}",
                  text, flags=re.IGNORECASE)
    # Số hiệu viết bằng gạch ngang "188-2025-NĐ-CP" đọc như "188/2025/NĐ-CP".
    text = re.sub(_START + r'(\d{1,4})-' + _YEAR + r'-(' + _AGENCY + r')(?![\w/])', r'\1/\2/\3', text)
    text = re.sub(r'\b((?:nghị định|thông tư|quyết định|nghị quyết|luật)\s+(?:số\s+)?)(\d{1,4})-' + _YEAR
                  + r'(?![\w/-]|[.,]\d)', r'\1\2/\3', text, flags=re.IGNORECASE)
    # Đọc cho người nghe (29/11/2026): ngày, số hiệu văn bản, ngoặc, số tiền "khoảng".
    text = re.sub(_START + r'(\d{1,2})/(\d{1,2})/' + _YEAR + r'(?![\w/])', _speak_date, text)
    text = re.sub(r'\b(ngày)\s+(\d{1,2})/(\d{1,2})(?![\w/]|[.,]\d)', _speak_day_month, text, flags=re.IGNORECASE)
    # "Từ 1/7 đến 31/12", "ngày 30/4 và 1/5": ngày tháng trong khoảng; phân số "từ 1/2 mức" giữ nguyên.
    text = re.sub(r'\b(từ\s+)(\d{1,2})/(\d{1,2})(?=\s+(?:đến|tới)\s+(?:ngày\b|\d{1,2}/\d{1,2}(?![\d/]|[.,]\d)))',
                  _speak_range_day, text, flags=re.IGNORECASE)
    text = re.sub(r'(\btháng\s+[^\W\d]+(?:\s+[^\W\d]+)?\s+(?:đến|tới|và|hoặc)\s+)(\d{1,2})/(\d{1,2})(?![\w/]|[.,]\d)',
                  _speak_range_day, text, flags=re.IGNORECASE)
    text = re.sub(r'\b(tháng)\s+(\d{1,2})/' + _YEAR + r'(?![\w/])', _speak_month_year, text, flags=re.IGNORECASE)
    text = re.sub(_START + r'(\d{1,4})/' + _YEAR + r'(?:/' + _AGENCY + r')?(?![\w/])',
                  lambda m: f'{_doc_prefix(m)}{read_number(int(m.group(1)))} năm {read_number(int(m.group(2)))}', text)
    text = re.sub(_START + r'(\d{1,4})[/-](?=[A-ZĐ]{2,})' + _AGENCY + r'(?![\w/])',
                  lambda m: f'{_doc_prefix(m)}{read_number(int(m.group(1)))}', text)
    text = re.sub(r'\s*,?\s*\(([^()]+)\)', _without_brackets, text)
    text = re.sub(r'(?<=[^\W\d]|%)/(tháng|năm|ngày|người|lần)\b', r' mỗi \1', text, flags=re.IGNORECASE)
    # Tổng đài 1900/1800 đọc từng chữ số, không đọc như số đếm (R1 29/11).
    text = re.sub(_START + r'(1[89]00)\s?(\d{4})(?![\w/:-]|[.,]\d)',
                  lambda m: ', '.join(' '.join(DIGITS[int(d)] for d in group) for group in m.groups()), text)
    if round_approximate:
        text = re.sub(r'\bkhoảng\s+(\d{1,3}(?:\.\d{3}){2,})(?![\w/:-]|[.,]\d)', _round_thousand, text)
    # Gemini giữ chữ số (viết số bằng chữ hay sai chính tả); các dạng không mơ hồ được đọc ở đây.
    start = r'(?<![\w.,/:-])'
    # Số thập phân viết dấu chấm kiểu Anh ("10.5%", "5.5 triệu"): 1-2 chữ số sau dấu chấm, trước % hoặc đơn vị lớn.
    # "5.000" (nhóm nghìn) và "khoản 5.2" (đã đọc "chấm" ở trên) không khớp.
    text = re.sub(start + r'(\d+)\.(\d{1,2})(?=\s?%|\s+(?:triệu|tỷ|nghìn)\b)', r'\1,\2', text)
    text = re.sub(start + r'(\d+(?:,\d+)?)\s+%', r'\1%', text)
    text = re.sub(start + r'(\d+),(\d+)%',
                  lambda m: f'{read_number(int(m.group(1)))} phẩy {_read_fraction(m.group(2))} phần trăm', text)
    text = re.sub(start + r'(\d+)%', lambda m: f'{read_number(int(m.group(1)))} phần trăm', text)
    text = re.sub(start + r'\d{1,3}(?:\.\d{3})+(?![\w/:-]|[.,]\d)',
                  _grouped_number, text)
    text = re.sub(start + _YEAR + r'\s?[-–]\s?' + _YEAR + r'(?![\w/:-]|[.,]\d)',
                  lambda m: f'{read_number(int(m.group(1)))} đến {read_number(int(m.group(2)))}', text)
    # Khoảng số "15-20 năm" đọc "mười lăm đến hai mươi"; số 4 chữ số trở lên (điện thoại) giữ nguyên.
    text = re.sub(start + r'(\d{1,3})\s?[-–]\s?(\d{1,3})(?![\w/:-]|[.,]\d)',
                  lambda m: f'{read_number(int(m.group(1)))} đến {read_number(int(m.group(2)))}', text)
    text = re.sub(start + r'(\d+),(\d{1,3})(?![\w/:-]|[.,]\d)',
                  lambda m: f'{read_number(int(m.group(1)))} phẩy {_read_fraction(m.group(2))}', text)
    # Số đếm viết kèm số 0 ("05 ngày", "từ 05 đến 14"); số điện thoại dài hơn không khớp.
    text = re.sub(start + r'0\d{1,2}(?![\w/:-]|[.,]\d)', lambda m: read_number(int(m.group())), text)
    text = re.sub(r'/1\s+(tháng|năm|ngày|người|lần)\b', r' mỗi \1', text, flags=re.IGNORECASE)
    # Ký hiệu trong công thức tính ("80% × 50% = 40%") đọc thành lời.
    text = re.sub(r'(?<=[\w%])\s*×\s*(?=\w)', ' nhân ', text)
    text = re.sub(r'(?<=[\w%])\s+=\s+(?=\w)', ' bằng ', text)
    text = re.sub(r'(?<=[\w%])\s+\+\s+(?=\w)', ' cộng ', text)
    # Chỉ số nguyên độc lập; giữ nguyên ngày, số thập phân, khoảng và mã văn bản.
    pattern = r'(?<![\w.,/:-])\d+(?![\w/:-]|\.\d|,\d)'
    def expand(match):
        value = match.group()
        if len(value) > 12 or (len(value) > 1 and value.startswith('0')):
            return value
        return read_number(int(value))
    return speak_letters(re.sub(pattern, expand, text))
