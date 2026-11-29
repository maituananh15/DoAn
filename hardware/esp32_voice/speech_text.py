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
    if digits.startswith('0'):
        return ' '.join(DIGITS[int(d)] for d in digits)
    return read_number(int(digits))


MONTHS = {4: 'tư'}
_START = r'(?<![\w.,/:-])'
_YEAR = r'((?:19|20)\d{2})'
_AGENCY = r'[A-ZĐ][A-ZĐa-z0-9]*(?:-[A-ZĐ][A-ZĐa-z0-9]*)*'


def _month(n):
    return MONTHS.get(n, read_number(n))


def _speak_date(match):
    day, month, year = (int(g) for g in match.groups())
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return match.group()
    spoken = f'{read_number(day)} tháng {_month(month)} năm {read_number(year)}'
    before = match.string[:match.start()]
    return spoken if re.search(r'ngày\s*$', before, re.IGNORECASE) else f'ngày {spoken}'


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


def normalize_speech(text):
    text = split_citation_lead(text)
    # Nghỉ ngắn giữa số khoản/điều và nhãn dẫn chiếu kế tiếp.
    text = re.sub(r'\b((?:khoản|điều|mục|chương)\s+\d+)\s+(?=(?:khoản|điều|luật)\b)',
                  r'\1, ', text, flags=re.IGNORECASE)
    # Đọc cho người nghe (29/11/2026): ngày, số hiệu văn bản, ngoặc, số tiền "khoảng".
    text = re.sub(_START + r'(\d{1,2})/(\d{1,2})/' + _YEAR + r'(?![\w/])', _speak_date, text)
    text = re.sub(r'\b(tháng)\s+(\d{1,2})/' + _YEAR + r'(?![\w/])', _speak_month_year, text, flags=re.IGNORECASE)
    text = re.sub(_START + r'(\d{1,4})/' + _YEAR + r'(?:/' + _AGENCY + r')?(?![\w/])',
                  lambda m: f'{_doc_prefix(m)}{read_number(int(m.group(1)))} năm {read_number(int(m.group(2)))}', text)
    text = re.sub(_START + r'(\d{1,4})/(?=[A-ZĐ]{2,})' + _AGENCY + r'(?![\w/])',
                  lambda m: read_number(int(m.group(1))), text)
    text = re.sub(r'\s*,?\s*\(([^()]+)\)', _without_brackets, text)
    text = re.sub(r'(?<=[^\W\d]|%)/(tháng|năm|ngày|người|lần)\b', r' mỗi \1', text, flags=re.IGNORECASE)
    # Tổng đài 1900/1800 đọc từng chữ số, không đọc như số đếm (R1 29/11).
    text = re.sub(_START + r'(1[89]00)\s?(\d{4})(?![\w/:-]|[.,]\d)',
                  lambda m: ', '.join(' '.join(DIGITS[int(d)] for d in group) for group in m.groups()), text)
    text = re.sub(r'\bkhoảng\s+(\d{1,3}(?:\.\d{3}){2,})(?![\w/:-]|[.,]\d)', _round_thousand, text)
    # Gemini giữ chữ số (viết số bằng chữ hay sai chính tả); các dạng không mơ hồ được đọc ở đây.
    start = r'(?<![\w.,/:-])'
    text = re.sub(start + r'(\d+),(\d+)%',
                  lambda m: f'{read_number(int(m.group(1)))} phẩy {_read_fraction(m.group(2))} phần trăm', text)
    text = re.sub(start + r'(\d+)%', lambda m: f'{read_number(int(m.group(1)))} phần trăm', text)
    text = re.sub(start + r'\d{1,3}(?:\.\d{3})+(?![\w/:-]|[.,]\d)',
                  _grouped_number, text)
    text = re.sub(start + r'0\d{1,2}(?=\s+(?:tháng|năm|tuổi|ngày|người|lần|giờ|con)\b)',
                  lambda m: read_number(int(m.group())), text, flags=re.IGNORECASE)
    # Chỉ số nguyên độc lập; giữ nguyên ngày, số thập phân, khoảng và mã văn bản.
    pattern = r'(?<![\w.,/:-])\d+(?![\w/:-]|\.\d|,\d)'
    def expand(match):
        value = match.group()
        if len(value) > 12 or (len(value) > 1 and value.startswith('0')):
            return value
        return read_number(int(value))
    return re.sub(pattern, expand, text)
