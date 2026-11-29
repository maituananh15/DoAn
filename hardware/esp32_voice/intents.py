"""Tầng 1: câu xã giao/ngoài phạm vi trả lời ngay, không tìm luật, không gọi Gemini."""
import re
from itertools import count
from guidance import BENEFIT_WORDS
from persona import introduction, normalized

DOMAIN = ('bao hiem', 'bhxh', 'bhyt', 'bhtn', 'luong', 'huu tri', 'nghi huu', 'thai san',
          'om dau', 'tu tuat', 'that nghiep', 'tro cap', 'vssid', 'nghi viec', 'sinh con',
          'tai nan', 'nghe nghiep', 'muc dong', 'muc huong', 'lao dong', 'so bao', 'mat viec',
          'sa thai', 'thoi viec')
THANKS = ('cam on', 'thank')
BYE = ('tam biet', 'bye', 'hen gap lai')
# Câu chỉ gồm lời cảm ơn/tạm biệt và các từ đệm này mới là xã giao; còn chữ khác là đang hỏi tiếp.
FILLERS = {'a', 'nhe', 'nha', 'ok', 'vang', 'da', 'roi', 'ban', 'em', 'emily', 'nhieu', 'you', 'thanks',
           'xin', 'rat', 'lam', 'qua', 'chi', 'anh', 'co', 'toi', 'minh', 'chao', 'ha', 'nhieu'}
CAPABILITY = ('lam duoc gi', 'giup duoc gi', 'ho tro gi', 'biet gi', 'biet lam gi', 'lam nhung gi',
              'giup gi', 'lam gi duoc')
HOTLINE = ('tong dai', 'hotline', 'so dien thoai bao hiem', 'so dien thoai bhxh')
# Câu xưng hô với Emily mới là hỏi Emily làm được gì ("Nhà nước hỗ trợ gì" là câu chính sách).
ADDRESS = {'ban', 'em', 'emily'}
HOTLINE_MAX_WORDS = 12
# Câu xin số tổng đài kèm lời chào, lời nhờ ("em đang thắc mắc, em cần số điện thoại BHXH, nhờ hướng dẫn giúp"):
# nhận tới 25 từ khi câu hỏi đúng con số (tầng A 29/11).
HOTLINE_ASK = re.compile(r'\bso (?:tong dai|hotline|dien thoai)\b|\b(?:tong dai|hotline)\b.{0,30}\b(?:so may|so nao|'
                         r'la gi|la so|bao nhieu)\b')
HOTLINE_ASK_MAX_WORDS = 25
# Hỏi số của một cơ quan, địa phương cụ thể thì đi tra cứu, không trả số tổng đài chung (M6 lỗi 15).
# Không dùng danh sách từ cho phép: lời đệm "vậy", "chút", "chưa rõ" làm 1.812 câu tổng đài chung bị sót (A13).
LOCAL_AGENCY = re.compile(r'\b(?:huyen|quan|tinh|thanh pho|tp|thi xa|thi tran|phuong|khu vuc|chi nhanh|co so|'
                          r'dia phuong|ha noi|hcm|ho chi minh|sai gon|da nang|hai phong|can tho)\b')
AGENCY_NAME = re.compile(r'(?:BHXH|bảo hiểm xã hội)\s+(?:của\s+|tại\s+|ở\s+)?(\w+)', re.I)


def _local_agency(text, words):
    """Câu nêu địa phương ("huyện Hoài Đức", "BHXH Hà Nam") hay cơ quan cụ thể sau chữ BHXH."""
    if LOCAL_AGENCY.search(words):
        return True
    return any(match.group(1)[0].isupper() and normalized(match.group(1)) not in ('viet', 'vn')
               for match in AGENCY_NAME.finditer(text))
HOTLINE_REPLY = 'Tổng đài chăm sóc khách hàng của BHXH Việt Nam là 1900 9068.'
CAPABILITY_REPLY = ('Emily trả lời các câu hỏi về chính sách bảo hiểm xã hội, bảo hiểm y tế và bảo hiểm '
                    'thất nghiệp theo văn bản pháp luật hiện hành: điều kiện, mức đóng, mức hưởng, thủ tục. '
                    'Emily không xem được hồ sơ hay quá trình đóng của riêng bạn; việc đó bạn tra trên '
                    'ứng dụng VssID hoặc gọi tổng đài 1900 9068.')
OFF_TOPIC = ('thoi tiet', 'bong da', 'bai hat', 'hat cho', 'nau an', 'mon an', 'ke chuyen',
             'chuyen cuoi', 'gia vang', 'chung khoan', 'xo so', 'phim', 'tro choi', 'mua sam',
             # Tầng A 29/11: "kể truyện cổ tích về gia đình" không phải câu hỏi bảo hiểm hộ gia đình.
             'ke truyen', 'co tich', 'truyen cuoi', 'lam tho', 'tho tinh', 'nghe tho', 'viet tho', 'doc tho')
REPLIES = {
    'thanks': ['Không có gì ạ. Bạn cần hỏi thêm cứ gọi mình nhé!',
               'Không có gì đâu. Mình luôn sẵn sàng hỗ trợ bạn.',
               'Không có gì ạ. Chúc bạn một ngày tốt lành!'],
    'bye': ['Tạm biệt bạn. Khi cần hỏi về bảo hiểm xã hội, cứ gọi Emily nhé!',
            'Tạm biệt và hẹn gặp lại bạn nhé!'],
    'off_topic': ['Mình chỉ hỗ trợ các câu hỏi về bảo hiểm xã hội thôi. Bạn cần hỏi gì về bảo hiểm cứ nói nhé.',
                  'Câu này nằm ngoài phạm vi của mình. Mình có thể giúp bạn về bảo hiểm xã hội, bảo hiểm y tế và thất nghiệp.'],
}
_turns = {name: count() for name in REPLIES}


def _reply(name):
    options = REPLIES[name]
    return options[next(_turns[name]) % len(options)]


def _only_courtesy(words, phrases):
    if not any(key in words for key in phrases):
        return False
    rest = re.sub('|'.join(r'\b' + key + r'\w*' for key in phrases), ' ', words)
    return all(word in FILLERS for word in rest.split())


def match_intent(text):
    """Trả câu trả lời có sẵn, hoặc None nếu cần tìm luật."""
    greeting = introduction(text)
    if greeting:
        return greeting
    words = normalized(text)
    # Hỏi số tổng đài; câu dài có nêu chế độ ("gọi tổng đài không được, nộp hồ sơ thai sản ở đâu") là câu chính sách.
    count = len(words.split())
    if (any(key in words for key in HOTLINE) and not any(key in words for key in BENEFIT_WORDS)
            and not _local_agency(text, words)
            and (count <= HOTLINE_MAX_WORDS or (count <= HOTLINE_ASK_MAX_WORDS and HOTLINE_ASK.search(words)))):
        return HOTLINE_REPLY
    if any(key in words for key in DOMAIN):
        return None
    # So cả cụm từ: "chưa biết? giúp em" không phải "biết gì" (tầng A 29/11).
    if any(f' {key} ' in f' {words} ' for key in CAPABILITY) and ADDRESS & set(words.split()):
        return CAPABILITY_REPLY
    if _only_courtesy(words, THANKS):
        return _reply('thanks')
    if _only_courtesy(words, BYE):
        return _reply('bye')
    if any(key in words for key in OFF_TOPIC):
        return _reply('off_topic')
    return None
