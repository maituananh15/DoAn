"""Sửa vài lỗi nghe chắc chắn trước khi gửi câu hỏi cho RAG.

`asr.recognize` vẫn trả nguyên lời nhận được. Bảng này chỉ gồm lỗi đã đo (29/11):
người hỏi nói tắt "bê hát xê hát" thì ASR chép thành chuỗi chữ cái, và vài từ gần âm
của tên chế độ. Chỉ thay cụm không có nghĩa khác trong câu hỏi về bảo hiểm.
"""
import re

_B = r'(?:bê|bế|bể|bề|bé|bờ|bỉ|bay|b)'
_H = r'(?:hát|hắt|h)'
_X = r'(?:xê|xế|xề|xé|chảy|sẽ|ích|ít|x|ch|c)'
_Y = r'(?:y|i)'
_T = r'(?:tê|tế|tề|t)'
_N = r'(?:en|em|nờ|n)'
_SEP = r'[\s.]*'


def _spelled(*letters):
    return r'(?<!\w)' + _SEP.join(letters) + r'(?!\w)'


FIXES = (
    (_spelled(_B, _H, _X, _H), 'bảo hiểm xã hội'),
    (_spelled(_B, _H, _Y, _T), 'bảo hiểm y tế'),
    (_spelled(_B, _H, _T, _N), 'bảo hiểm thất nghiệp'),
    (r'(?<!\w)(?:v[\s.]*s[\s.]*s[\s.]*(?:i[\s.]*d|ai đi)|(?:vê|về|vế|vệ) ét ét ai đi)(?!\w)', 'VssID'),
    (r'(?<!\w)truyện ứng dụng(?!\w)', 'trên ứng dụng'),
    (r'(?<!\w)nghị ốm(?!\w)', 'nghỉ ốm'),
    (r'(?<!\w)(?:nhì|nghị) thai sản(?!\w)', 'nghỉ thai sản'),
    (r'(?<!\w)thai sàn(?!\w)', 'thai sản'),
    # Đo 30/11 (thử 20 câu): "rút" nghe thành "sút" trước tiền/sổ/bảo hiểm/một lần.
    (r'(?<!\w)sút(?=\s+(?:một lần|bảo hiểm|tiền|sổ)\b)', 'rút'),
    # "bao nhiêu" nghe thành "bỏ/vào nhiều" ở cuối câu hỏi hoặc trước "mỗi/một tháng".
    (r'(?<!\w)(?:bỏ|vào|bào) nhiều(?=\s*[.?!]|\s*$|\s+(?:mỗi|một)\b)', 'bao nhiêu'),
    (r'(?<!\w)trắc cứu(?!\w)', 'tra cứu'),
    (r'(?<!\w)lương hữu(?!\w)', 'lương hưu'),
    # "thay sàn" chỉ là "thai sản" khi đi tiếp như một chế độ, không phải "thay sàn nhà".
    (r'(?<!\w)thay sàn(?=\s+(?:được|bao|mấy|là|có|thì|khi|cho|của|lần|con)\b|\s*[.?!,]|\s*$)', 'thai sản'),
)


def fix_terms(text):
    for pattern, term in FIXES:
        text = re.sub(pattern, term, text, flags=re.IGNORECASE)
    return text


# Số đọc bằng chữ → chữ số. Bộ tính sẵn (tuổi, năm đóng, lương...) chỉ đọc chữ số, còn ASR chép
# "năm mươi hai tuổi", "tám triệu rưỡi". Đo 29/11: qua giọng nói mất 3/6 loại dữ kiện tính sẵn.
_DIGITS = {'không': 0, 'một': 1, 'mốt': 1, 'hai': 2, 'ba': 3, 'bốn': 4, 'tư': 4, 'năm': 5, 'lăm': 5,
           'sáu': 6, 'bảy': 7, 'tám': 8, 'chín': 9}
_SCALES = {'nghìn': 1000, 'ngàn': 1000, 'triệu': 1_000_000, 'tỷ': 1_000_000_000, 'tỉ': 1_000_000_000}
_STRUCTURE = {'mười', 'mươi', 'trăm', *_SCALES}
# Một chữ số đứng riêng chỉ là số khi đi trước đơn vị: "bốn năm", "năm tuổi"; "một lần", "con thứ hai" giữ chữ.
_UNITS = {'năm', 'tháng', 'tuổi', 'ngày', 'tuần', 'giờ', 'đồng', 'phần', *_SCALES}
_AFTER_TENS = {'lăm', 'mốt', 'tư'}
# "bảy triệu năm" chỉ là 7,5 triệu khi hết câu hoặc nói tiếp ngay; "mười triệu năm nay" thì không.
_TAIL_END = {'', 'thì', 'là', 'mà', 'được', 'đóng'}


def _parse_number(words, start):
    """Đọc cụm số từ `start`; trả (giá trị, vị trí kết thúc, viết theo triệu) hoặc None."""
    total = group = 0
    last = None
    after_tens = False
    scale = None
    structure = False
    as_million = False
    end = start
    while end < len(words):
        word = words[end]
        following = words[end + 1] if end + 1 < len(words) else ''
        previous = words[end - 1] if end > start else ''
        if (previous in _SCALES and last is None and not group and following not in _STRUCTURE
                and (word in _AFTER_TENS or word == 'lăm' or (word == 'năm' and following in _TAIL_END))):
            # "tám triệu tư", "năm triệu mốt", "bảy triệu năm": phần lẻ sau triệu, bỏ đơn vị cuối.
            last = _DIGITS[word]
        elif word in _AFTER_TENS and after_tens and last is None:
            group += _DIGITS[word]
            after_tens = False
        elif word in _DIGITS and word not in ('lăm', 'mốt') and last is None:
            if word == 'tư' and not after_tens:
                break
            if word == 'không' and following != 'trăm':
                break
            # "năm mười tám tuổi" là năm người đó 18 tuổi; chỉ "năm nay năm mười..." là năm mươi nghe nhầm.
            misheard_tens = following == 'mười' and end > 0 and words[end - 1] == 'nay'
            if word == 'năm' and not ((following in _STRUCTURE and following != 'mười') or misheard_tens
                                      or previous in ('lẻ', 'linh')
                                      or (end == start and following in _UNITS)):
                break
            if after_tens:
                group += _DIGITS[word]
                after_tens = False
            else:
                last = _DIGITS[word]
        elif word == 'mười' and last is None and group % 100 == 0:
            group += 10
            after_tens = structure = True
        elif word in ('mươi', 'mười') and last is not None:
            # "hai mười" không có trong tiếng Việt: là "mươi" bị nghe nhầm.
            group += last * 10
            last = None
            after_tens = structure = True
        elif word == 'trăm' and last is not None:
            group += last * 100
            last = None
            after_tens = False
            structure = True
        elif word in ('lẻ', 'linh') and (group or total) and following in _DIGITS:
            pass
        elif word in _SCALES and (group or last is not None):
            total += (group + (last or 0)) * _SCALES[word]
            group, last, after_tens = 0, None, False
            scale = _SCALES[word]
            structure = True
            as_million = scale == 1_000_000
        elif word == 'rưỡi' and previous in _SCALES:
            total += scale // 2
            as_million = scale == 1_000_000
        elif word == 'rưỡi' and previous == 'trăm':
            group += 50
        else:
            break
        if word not in _SCALES and word != 'rưỡi':
            as_million = False
        end += 1
    if end == start:
        return None
    trailing = group + (last or 0)
    if scale and trailing and scale >= 1_000_000 and _bare_tail(words, start, end):
        # "tám triệu năm trăm" = 8.500.000; "mười hai triệu hai" = 12,2 triệu.
        if trailing < 10:
            trailing *= scale // 10
            as_million = scale == 1_000_000
        else:
            trailing *= scale // 1000
    total += trailing
    single = end - start == 1 and not structure
    # "một năm" nghĩa là mỗi năm; "sinh ba" là sinh ba con; "con thứ hai" là thứ tự.
    if single and (end >= len(words) or words[end] not in _UNITS or words[start] == 'một'
                   or (start and words[start - 1] in ('sinh', 'thứ'))):
        return None
    return total, end, as_million


def _bare_tail(words, start, end):
    """Phần số sau "triệu" chưa có "nghìn": người nói bỏ đơn vị cuối."""
    tail = words[start:end]
    last_scale = max((i for i, w in enumerate(tail) if w in _SCALES), default=None)
    return last_scale is not None and last_scale < len(tail) - 1


def _format(value, as_million):
    if as_million and value % 100_000 == 0:
        return f'{value / 1_000_000:g}'.replace('.', ',') + ' triệu'
    if value >= 1_000_000:
        return f'{value:,}'.replace(',', '.')
    return str(value)


def spoken_numbers(text):
    tokens = text.split(' ')
    cores = [re.sub(r'[.,?!;:]+$', '', token).lower() for token in tokens]
    out, index = [], 0
    while index < len(tokens):
        # Dừng cụm số ở dấu câu: "năm mươi, hai" là hai ý.
        stop = next((i + 1 for i in range(index, len(tokens)) if cores[i] != tokens[i].lower()), len(tokens))
        # Sau cả chữ số viết sẵn, "năm" vẫn là đơn vị của số trước nó.
        year_unit = (index > 0 and cores[index] == 'năm'
                     and re.fullmatch(r'\d+(?:[,.]\d+)?', tokens[index - 1]))
        parsed = None if year_unit else _parse_number(cores[:stop], index)
        if parsed is None:
            out.append(tokens[index])
            index += 1
            continue
        value, end, as_million = parsed
        tail = tokens[end - 1][len(cores[end - 1]):]
        if cores[end - 1] in ('nghìn', 'ngàn') and value < 1_000_000:
            written = f'{value // 1000} {cores[end - 1]}'
        else:
            written = _format(value, as_million)
        out.append(written + tail)
        index = end
        # "hai năm năm tháng": đơn vị ngay sau số giữ nguyên chữ, không đọc lại thành số 5.
        if not tail and end < stop and cores[end] in _UNITS:
            out.append(tokens[end])
            index = end + 1
    return re.sub(r'(\d) phần trăm\b', r'\1%', ' '.join(out))


def spoken_integer(text):
    """Đọc trọn một số đếm khi bên gọi đã xác định ô (ngày, tháng, số con...)."""
    words = text.lower().split()
    if len(words) == 1:
        if words[0].isdecimal():
            return int(words[0])
        if words[0] in _DIGITS:
            return _DIGITS[words[0]]
    parsed = _parse_number(words + ['đồng'], 0)
    if parsed and parsed[1] == len(words):
        return parsed[0]
    return None
