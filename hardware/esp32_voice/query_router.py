"""Expand everyday insurance terms and classify questions without an LLM."""
import re

from intents import DOMAIN
from persona import normalized
from question_text import is_follow_up, is_personal_case

# Câu ngắn không nêu chủ đề bảo hiểm nào ("cụ thể là bao nhiêu năm") chỉ hiểu được nhờ câu trước.
ELLIPTICAL_MAX_WORDS = 8
# Câu nhiều ý (từ 2 dấu hỏi, hoặc kể chuyện dài) cần viết lại thành nhiều truy vấn.
MULTI_PART_WORDS = 35

GLOSSARY = {
    'rút bảo hiểm': 'hưởng bảo hiểm xã hội một lần',
    'rút bhxh': 'hưởng bảo hiểm xã hội một lần',
    'rút 1 lần': 'hưởng bảo hiểm xã hội một lần',
    'rút một lần': 'hưởng bảo hiểm xã hội một lần',
    'rút sổ': 'hưởng bảo hiểm xã hội một lần',
    'nghỉ đẻ': 'chế độ thai sản',
    'nghỉ sinh': 'chế độ thai sản khi sinh con',
    'đi đẻ': 'chế độ thai sản',
    'công ty': 'người sử dụng lao động',
    'doanh nghiệp': 'người sử dụng lao động',
    'sếp': 'người sử dụng lao động',
    'nhân viên': 'người lao động',
    'làm thêm hai nơi': 'giao kết hợp đồng lao động với nhiều người sử dụng lao động',
    'làm hai nơi': 'giao kết hợp đồng lao động với nhiều người sử dụng lao động',
    'làm việc hai nơi': 'giao kết hợp đồng lao động với nhiều người sử dụng lao động',
    'làm ở hai nơi': 'giao kết hợp đồng lao động với nhiều người sử dụng lao động',
    'làm việc ở hai nơi': 'giao kết hợp đồng lao động với nhiều người sử dụng lao động',
    # Cụm từ nguyên văn QĐ 366/QĐ-BHXH Điều 4 (Mẫu TK3-TS).
    'chuyển địa bàn': 'tờ khai đơn vị đăng ký, điều chỉnh thông tin tham gia bảo hiểm xã hội',
    'đổi địa chỉ': 'tờ khai đơn vị đăng ký, điều chỉnh thông tin tham gia bảo hiểm xã hội',
    'nghỉ không lương': 'nghỉ việc không hưởng tiền lương',
    'bị đuổi việc': 'chấm dứt hợp đồng lao động',
    'mất việc': 'trợ cấp thất nghiệp',
    'thất nghiệp': 'bảo hiểm thất nghiệp',
    # Lãnh/ăn/nhận thất nghiệp = mức và thời gian hưởng trợ cấp (Điều 39 Luật 74/2025), không phải mức đóng.
    'lãnh thất nghiệp': 'hưởng trợ cấp thất nghiệp',
    'ăn thất nghiệp': 'hưởng trợ cấp thất nghiệp',
    'nhận thất nghiệp': 'hưởng trợ cấp thất nghiệp',
    'lấy thất nghiệp': 'hưởng trợ cấp thất nghiệp',
    'hưởng thất nghiệp': 'hưởng trợ cấp thất nghiệp',
    'về hưu': 'hưởng lương hưu',
    # Hỏi "đóng bao lâu thì được lương hưu" = điều kiện hưởng (Điều 64 Luật 41/2024).
    'được hưởng lương hưu': 'điều kiện hưởng lương hưu',
    'được nhận lương hưu': 'điều kiện hưởng lương hưu',
    'được lương hưu': 'điều kiện hưởng lương hưu',
    'nghỉ hưu sớm': 'nghỉ hưu ở tuổi thấp hơn',
    'bị ốm': 'chế độ ốm đau',
    'con ốm': 'chế độ ốm đau khi con ốm',
    'tai nạn khi đi làm': 'tai nạn lao động trên tuyến đường đi và về',
    'người chết': 'chế độ tử tuất',
    'tiền ma chay': 'trợ cấp mai táng',
    'tiền mai táng': 'trợ cấp mai táng',
    'thẻ bảo hiểm': 'thẻ bảo hiểm y tế',
    'khám trái tuyến': 'khám bệnh chữa bệnh không đúng cơ sở đăng ký ban đầu',
    'chuyển viện': 'chuyển cơ sở khám bệnh chữa bệnh',
    'sổ bảo hiểm': 'sổ bảo hiểm xã hội',
    'hai sổ': 'gộp sổ bảo hiểm xã hội',
    'chốt sổ': 'xác nhận thời gian đóng bảo hiểm xã hội',
    # Công ty không chốt sổ: khoản 3 Điều 48 Bộ luật Lao động (trách nhiệm khi chấm dứt hợp đồng).
    'chưa chốt sổ': 'người sử dụng lao động hoàn thành thủ tục xác nhận thời gian đóng bảo hiểm xã hội khi chấm dứt hợp đồng lao động',
    'không chốt sổ': 'người sử dụng lao động hoàn thành thủ tục xác nhận thời gian đóng bảo hiểm xã hội khi chấm dứt hợp đồng lao động',
    'tiền thai sản': 'trợ cấp thai sản, mức hưởng chế độ thai sản',
    'dưới 6 tuổi': 'trẻ em dưới 6 tuổi, nhóm do ngân sách nhà nước đóng bảo hiểm y tế',
    'báo ở đâu': 'khiếu nại, tố cáo về bảo hiểm xã hội',
    'kiện ở đâu': 'khiếu nại, tố cáo về bảo hiểm xã hội',
    'khiếu nại ở đâu': 'khiếu nại, tố cáo về bảo hiểm xã hội',
    'phản ánh ở đâu': 'khiếu nại, tố cáo về bảo hiểm xã hội',
    'lương tối thiểu': 'lương tối thiểu vùng',
    # Người dân hay gọi lương hợp đồng là "lương cơ bản"; cũng có người hiểu là lương cơ sở.
    'lương cơ bản': 'tiền lương làm căn cứ đóng bảo hiểm xã hội',
    'thử việc': 'hợp đồng thử việc',
    'bìa xanh': 'sổ bảo hiểm xã hội',
    'tờ rời': 'tờ rời sổ bảo hiểm xã hội',
    'cắt bảo hiểm': 'báo giảm',
    'lãnh': 'nhận',
}
MONEY = re.compile(r'\d[\d.,]*\s*(?:triệu|nghìn|ngàn|đồng)\b', re.I)
SITUATION = re.compile(r'\b(công ty|doanh nghiệp|đơn vị|tôi|mình|em|chồng tôi|vợ tôi)\b.*\b(có phải|có được|phải làm gì|làm thủ tục gì|thì sao|như thế nào|thế nào)\b', re.I)
_TERMS = re.compile(r'(?<!\w)(?:' + '|'.join(
    re.escape(key) for key in sorted(GLOSSARY, key=len, reverse=True)
) + r')(?!\w)', re.I)


def glossary_suffix(text: str) -> str:
    """' (thuật ngữ luật; ...)' cho các từ đời thường trong câu, '' nếu không có."""
    terms = list(dict.fromkeys(GLOSSARY[match.group().lower()]
                              for match in _TERMS.finditer(text)))
    return ' (' + '; '.join(terms) + ')' if terms else ''


def expand_terms(text: str) -> str:
    return text + glossary_suffix(text)


def names_topic(text: str) -> bool:
    """Câu có nêu chủ đề bảo hiểm (thai sản, lương hưu, thất nghiệp...)."""
    words = normalized(text)
    return any(key in words for key in DOMAIN)


def is_elliptical(text: str) -> bool:
    words = normalized(text)
    return len(words.split()) <= ELLIPTICAL_MAX_WORDS and not names_topic(text)


def classify(text: str, has_history: bool) -> str:
    if has_history and (is_follow_up(text) or is_elliptical(text)):
        return 'follow_up'
    # Suy luận = áp quy định vào hoàn cảnh riêng, hoặc phải tính tiền. Năm/số năm/số hiệu văn bản trong câu
    # tra cứu thì không (B6: 20/45 câu tra cứu bị xếp suy luận, chậm gấp 2–3 lần mà không đúng hơn).
    if text.count('?') >= 2 or len(text.split()) > MULTI_PART_WORDS:
        return 'reasoning'
    if is_personal_case(text) or SITUATION.search(text) or MONEY.search(text):
        return 'reasoning'
    return 'lookup'
