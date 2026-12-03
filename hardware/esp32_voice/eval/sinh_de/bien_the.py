"""Biến thể câu hỏi tiếng Việt, giữ nguyên mọi token số của tình huống."""

import re
import unicodedata
from random import Random
from typing import Callable


_SO = re.compile(r"\d+(?:[.,/:+\-]\d+)*")
_TU = re.compile(r"[^\W\d_]+", re.UNICODE)
_VIET_TAT = (
    ("bảo hiểm thất nghiệp", ("bhtn", "thất nghiệp")),
    ("bảo hiểm xã hội", ("bhxh", "BHXH", "bảo hiểm")),
    ("bảo hiểm y tế", ("bhyt",)),
    ("công ty", ("cty", "cơng ty")),
    ("bao nhiêu", ("bn", "bnhiu")),
    ("không", ("k", "ko", "hông")),
    ("được", ("đc", "dc")),
    ("chưa", ("chx", "chưa")),
    ("tháng", ("th",)),
    ("triệu", ("tr", "củ")),
    ("vậy", ("v", "z")),
    ("với", ("vs",)),
    ("gì", ("j",)),
)
_MAU_VIET_TAT = tuple(
    (re.compile(r"(?<!\w)" + re.escape(cum) + r"(?!\w)", re.IGNORECASE), values)
    for cum, values in _VIET_TAT
)
_NAM_SAU_SO = re.compile(r"(?<=\d)[ \t]+năm\b", re.IGNORECASE)
_LOI_TU = {
    "sinh": "xinh", "số": "xố", "sau": "xau", "sao": "xao",
    "xin": "sin", "xong": "song", "xã": "sã", "xét": "sét",
    "cho": "tro", "chưa": "trưa", "chồng": "trồng", "chế": "trế",
    "trợ": "chợ", "trước": "chước", "trong": "chong", "trả": "chả",
    "làm": "nàm", "lương": "nương", "lần": "nần", "lấy": "nấy",
    "năm": "lăm", "nộp": "lộp", "này": "lày", "nếu": "lếu",
}

# Lời chào và lời nhờ không bổ sung dữ kiện có thể đổi đáp án oracle.
_DAU_CAU = (
    "", "chào em", "chào bạn", "xin chào", "dạ", "cho {xung_ho} hỏi",
    "cho {xung_ho} hỏi chút", "cho {xung_ho} hỏi với",
    "cho {xung_ho} hỏi một chút", "{xung_ho} hỏi chút nhé",
    "{xung_ho} muốn hỏi", "{xung_ho} muốn hỏi chút",
    "{xung_ho} có thắc mắc", "{xung_ho} đang thắc mắc",
    "{xung_ho} chưa rõ", "{xung_ho} chưa hiểu lắm",
    "{xung_ho} cần hỏi thêm", "{xung_ho} nhờ tư vấn",
    "{xung_ho} nhờ giải đáp", "{xung_ho} xin hỏi",
    "{xung_ho} xin hỏi thêm", "{xung_ho} hỏi nhờ chút",
    "{xung_ho} đang băn khoăn", "{xung_ho} muốn hiểu rõ",
    "{xung_ho} chưa nắm rõ", "{xung_ho} cần giải thích",
    "{xung_ho} nhờ bạn giải thích", "{xung_ho} hỏi để biết",
    "{xung_ho} hỏi cho rõ", "{xung_ho} cần tư vấn chút",
    "mình hỏi tí", "mình hỏi chút", "bạn ơi", "em ơi",
    "xin phép hỏi", "xin hỏi một chút", "có ai biết không",
    "mong được tư vấn", "thật sự chưa rõ", "bực quá",
)
_CUOI_CAU = (
    "", "ạ", "với ạ", "nhé", "với nhé", "giúp {xung_ho} với",
    "giúp {xung_ho} nhé", "nhờ bạn giải thích", "nhờ bạn tư vấn",
    "mong bạn giải đáp", "mong được giải thích rõ", "cho {xung_ho} biết với",
    "giải thích giúp {xung_ho}", "tư vấn giúp {xung_ho}", "cảm ơn bạn",
    "cảm ơn em", "{xung_ho} cảm ơn", "nhờ bạn nói rõ hơn",
    "nhờ giải đáp giúp", "nhờ giải thích thêm", "nhờ hướng dẫn giúp",
    "mong được giải đáp", "mong được tư vấn thêm", "xin cảm ơn",
    "cảm ơn nhiều", "{xung_ho} chưa rõ lắm", "{xung_ho} chưa hiểu rõ",
    "{xung_ho} muốn biết cụ thể", "{xung_ho} đang băn khoăn",
    "bạn giải thích giúp nhé", "bạn tư vấn giúp nhé", "giúp {xung_ho} hiểu với",
    "nói rõ giúp {xung_ho} nhé", "nhờ bạn giải đáp giúp", "nhờ tư vấn thêm ạ",
    "mong bạn nói rõ", "{xung_ho} cần biết cho rõ", "nhờ giải thích dễ hiểu",
    "giúp {xung_ho} một chút nhé", "{xung_ho} cảm ơn nhiều",
)


def bo_dau(text: str) -> str:
    """Bỏ dấu tiếng Việt, kể cả chữ đ không có dạng tách dấu Unicode."""
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(
        char for char in unicodedata.normalize("NFD", text)
        if unicodedata.category(char) != "Mn"
    )


def _giu_so(text: str, transform: Callable[[str], str]) -> str:
    pieces = []
    start = 0
    for match in _SO.finditer(text):
        pieces.append(transform(text[start:match.start()]))
        pieces.append(match.group())
        start = match.end()
    pieces.append(transform(text[start:]))
    return "".join(pieces)


def viet_tat(text: str, rng: Random) -> str:
    """Thay một số cách viết phổ biến; 'năm' chỉ viết tắt sau chữ số."""
    def thay(chuoi: str) -> str:
        for pattern, choices in _MAU_VIET_TAT:
            chuoi = pattern.sub(
                lambda m: rng.choice(choices) if rng.random() < 0.55 else m.group(),
                chuoi,
            )
        return chuoi

    result = _giu_so(text, thay)
    return _NAM_SAU_SO.sub(
        lambda m: "n" if rng.random() < 0.55 else m.group(), result
    )


def sai_chinh_ta(text: str, rng: Random, p: float = 0.05) -> str:
    """Gây lỗi ở từng từ với xác suất p; không đụng tới token số."""
    if not 0 <= p <= 1:
        raise ValueError("p phải nằm trong khoảng từ 0 đến 1")

    def loi(match: re.Match[str]) -> str:
        word = match.group()
        if rng.random() >= p:
            return word
        choices = []
        plain = bo_dau(word)
        if plain != word:
            choices.append(plain)
        confused = _LOI_TU.get(word.lower())
        if confused:
            if word.isupper():
                confused = confused.upper()
            elif word[0].isupper():
                confused = confused.capitalize()
            choices.append(confused)
        index = rng.randrange(len(word))
        choices.append(word[:index] + word[index] + word[index:])
        return rng.choice(choices)

    return _giu_so(text, lambda chunk: _TU.sub(loi, chunk))


def chao_hoi(text: str, rng: Random, xung_ho: str) -> str:
    """Thêm lời mở đầu hoặc lời nhờ, không tạo thông tin tình huống mới."""
    xung_ho = xung_ho or "mình"
    prefix = rng.choice(_DAU_CAU).format(xung_ho=xung_ho)
    suffix = rng.choice(_CUOI_CAU).format(xung_ho=xung_ho)
    if not prefix and not suffix:
        suffix = "với ạ"
    result = text.strip()
    if prefix:
        result = prefix + ", " + result
    if suffix:
        if result.endswith(("?", "!", ".")):
            result += " " + suffix
        else:
            result += ", " + suffix
    return result


def bien_the(text: str, rng: Random, xung_ho: str) -> tuple[str, list[str]]:
    """Trả câu hỏi và chỉ những phép biến đổi thực sự làm thay đổi câu."""
    if rng.random() < 0.25:
        return text, []
    result = text
    kinds = []
    operations = (
        ("chao_hoi", 0.85, lambda value: chao_hoi(value, rng, xung_ho)),
        ("viet_tat", 0.55, lambda value: viet_tat(value, rng)),
        ("sai_chinh_ta", 0.22, lambda value: sai_chinh_ta(value, rng)),
        ("khong_dau", 0.28, bo_dau),
    )
    for kind, probability, operation in operations:
        if rng.random() < probability:
            changed = operation(result)
            if changed != result:
                result = changed
                kinds.append(kind)
    return result, kinds
