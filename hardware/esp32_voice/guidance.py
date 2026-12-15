"""Câu Emily không tự trả lời được (app, tài khoản, hồ sơ riêng): chỉ đúng nơi hỗ trợ."""
import re

from persona import normalized
from question_text import asks_quantity, needs_reasoning
from spoken_quantities import money_mentions, normalize

# Không có "tài khoản": "nhận tiền qua tài khoản ngân hàng" là câu chính sách.
# Gồm các cách gõ sai tên VssID gặp trên cổng hỏi đáp BHXH.
APP_WORDS = ('vssid', 'vsside', 'vissd', 'vss', 'vss id', 'app', 'aap', 'ung dung', 'phan mem', 'mat khau',
             'dang nhap', 'otp', 'email')
# Câu có nêu chế độ thì vẫn là câu hỏi chính sách ("VssID có hiện thời gian hưởng thai sản không").
BENEFIT_WORDS = ('thai san', 'om dau', 'huu', 'that nghiep', 'tu tuat', 'mai tang', 'tro cap',
                 'muc dong', 'muc huong', 'dieu kien', 'tai nan', 'mot lan', '1 lan', 'sinh con')
PROGRESS_WORDS = ('chua nhan', 'chua ve', 'chua co tien', 'chua thay', 'tien chua', 'chua lay',
                  'chua duoc giai quyet', 'ma ho so', 'so so', 'qua trinh dong', 'qua trinh tham gia',
                  'lich su dong', 'ho so cua toi', 'chot day du', 'da duoc chot')
# "mất 2 năm bảo hiểm", "mất hết quá trình": dữ liệu đóng của riêng người hỏi.
LOST_RECORD = re.compile(r'\bmat (?:het |\d+ )?(?:nam|thang|qua trinh)\b')
# Hồi quy moi8 (GQ083, GQ087): hồ sơ của riêng người hỏi bị trả lại, thẻ chưa cập nhật sau khi đóng.
OWN_FILE = re.compile(r'\bho so (?:\w+ ){0,3}cua (?:toi|tui|em|minh|anh|chi)\b|\b(?:bi tra (?:lai|ve)|chua cap nhat)\b')
APP_REPLY = ('Emily không xem được tài khoản và dữ liệu cá nhân của bạn. Bạn kiểm tra trên ứng dụng '
             'VssID hoặc gọi tổng đài BHXH 1900 9068 để được hỗ trợ.')
# "kiểm tra công ty có đóng bảo hiểm cho tôi không" (NT021, 28/11): người hỏi tự tra được trên VssID.
CHECK_EMPLOYER = re.compile(r'\b(?:kiem tra|tra cuu|biet|xem)\b.{0,30}\b(?:cong ty|cty|don vi)\b.{0,15}'
                            r'\b(?:co dong|da dong|dong du|dong cho)\b')
CHECK_NOTE = ('Để biết công ty có đóng đủ cho bạn không, bạn tra cứu quá trình đóng trên ứng dụng VssID '
              'hoặc gọi tổng đài BHXH 1900 9068.')
# C15 M6-15: hỏi số điện thoại, địa chỉ cơ quan BHXH địa phương — Emily không có danh bạ từng nơi.
CONTACT = re.compile(r'\b(?:so dien thoai|sdt|hotline|duong day nong|dia chi)\b.{0,30}\b(?:bhxh|bao hiem xa hoi)\b')
CONTACT_NOTE = ('Emily chưa có số điện thoại của từng cơ quan bảo hiểm xã hội địa phương. Bạn gọi tổng đài 1900 9068 '
                'để được hỗ trợ và hỏi nơi liên hệ gần bạn.')
PERSONAL_NOTE = ('Để biết tình trạng hồ sơ của riêng bạn, bạn liên hệ cơ quan BHXH nơi nộp hồ sơ '
                 'hoặc gọi 1900 9068.')
# Phép tính trong lời đáp do mô hình làm và có lúc sai: người nghe cần đối chiếu trước khi làm hồ sơ.
AMOUNT_NOTE = 'Số tiền này chỉ để tham khảo, bạn nhớ đối chiếu với cơ quan bảo hiểm xã hội.'


def _has(words, keys):
    padded = f' {words} '
    return any(f' {key} ' in padded for key in keys)


def app_reply(text: str) -> str | None:
    words = normalized(text)
    if _has(words, APP_WORDS) and not _has(words, BENEFIT_WORDS):
        return APP_REPLY
    return None


def personal_note(text: str) -> str | None:
    words = normalized(text)
    if _has(words, PROGRESS_WORDS) or LOST_RECORD.search(words) or OWN_FILE.search(words):
        return PERSONAL_NOTE
    if CONTACT.search(words):
        return CONTACT_NOTE
    return CHECK_NOTE if CHECK_EMPLOYER.search(words) else None


def has_app_words(text: str) -> bool:
    return _has(normalized(text), APP_WORDS)


def amount_note(question: str, answer: str, follow_up: bool = False) -> str | None:
    """Lời nhắc khi người hỏi nêu dữ kiện để tính và lời đáp có số tiền người hỏi không nêu."""
    # Năm ban hành hay năm đang hỏi ("năm 2026") không phải dữ kiện để tính.
    given_facts = re.sub(r'\b(?:19|20)\d{2}\b', '', question)
    if not (needs_reasoning(given_facts) or re.search(r'\d+\s*ngày', given_facts, re.I)
            or (follow_up and asks_quantity(question))):
        return None
    given = {mention.value for mention in money_mentions(normalize(question))}
    stated = {mention.value for mention in money_mentions(normalize(answer))}
    return AMOUNT_NOTE if stated - given else None
