"""Chỉ chuyển câu trả lời hoàn tất sang bridge; không phát phần bị cắt.

Mỗi câu hỏi gọi Gemini một lần. Chỉ gọi lại một lần khi lỗi tạm thời
(429/5xx/timeout/mất kết nối) để không trả tiền cho câu trả lời bị bỏ.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import logging
import os
import time

from adaptive_prompt import FACT_CHECK, qualify_fact_prompt

LOG = logging.getLogger('astrobot.gemini')

# Gemini thường trả trong 1-2 giây, p99 8 giây (3.059 lượt ngày 29/11); lượt treo bị cắt ở 15 giây rồi gọi lại một lần,
# để robot (chờ 40 giây) còn kịp nhận câu trả lời. Hạn là cho mỗi lần đọc, không phải cả luồng.
TIMEOUT_MS = 15000
MAX_OUTPUT_TOKENS = 4096
# Cố định seed: cùng câu hỏi + cùng ngữ cảnh cho câu trả lời giống nhau hơn giữa các lần gọi (B6 dao động 5–7 điểm).
GEMINI_SEED = 20261127
THINKING_LEVEL = os.getenv('ASTROBOT_GEMINI_THINKING', 'minimal')
_thinking = ContextVar('astrobot_thinking', default=THINKING_LEVEL)
_request_deadline = ContextVar('request_deadline', default=None)
RETRY_PAUSE_S = 1.0
# Model quá tải (503 "high demand") trả lỗi ngay: được thử lần ba sau 3 giây (moi11 DG060). Lỗi khác chỉ thử lại một lần.
OVERLOAD_PAUSE_S = 3.0
_OVERLOADED = ('503', 'unavailable', 'high demand')
# Gắn vào cuối câu hỏi nên Gemini theo luật này hơn lời nhắc hệ thống: phải cùng mẫu với adaptive_prompt (28/11).
_LEGACY_VOICE = (
    'khi dùng dữ kiện đã tính sẵn thì nêu điều luật mà dữ kiện ghi, không nhắc cụm "dữ kiện tính sẵn", '
    'và câu "Như vậy," phải nêu nguyên các kết quả trong dữ kiện trả lời điều được hỏi (số tháng, số tiền, ngày, tuổi, mức hưởng). '
    'Dữ kiện tính sẵn đã xét ngày hiệu lực và hoàn cảnh người hỏi; đoạn luật trong ngữ cảnh cho kết quả khác thì theo dữ kiện. ')
VOICE_RULE = (
    '\n[Cách trả lời - bắt buộc] Mở đầu bằng căn cứ rồi nói rõ nội dung quy định: '
    '"Theo [điểm, khoản, Điều] [tên văn bản có số hiệu như trong dòng Nguồn], [nội dung quy định]." '
    'Sau đó kết luận cho người hỏi bằng câu bắt đầu "Như vậy,". '
    'Không được chỉ nêu tên văn bản mà không nói nội dung quy định; không để căn cứ xuống cuối câu trả lời. '
    # Người dùng 29/11: bỏ phần luật không liên quan, không nói điều người ta không hỏi.
    'Chỉ trả lời điều người hỏi hỏi: nêu quy định áp dụng cho trường hợp của họ với đủ con số, mốc, điều kiện của phần đó; '
    'không nêu các trường hợp không áp dụng cho họ, thủ tục, hồ sơ, hạn nộp, chế độ khác mà họ không hỏi. '
    # Hồi quy moi8 (DT007, H020): "chỉ điều được hỏi" không có nghĩa là trả lời thiếu.
    'Nhưng điều được hỏi thì phải nói đủ: hỏi có được nhận một khoản không thì nêu luôn mức được nhận; '
    'hỏi hậu quả hay "thì sao" thì nêu đủ các hậu quả luật quy định cho trường hợp đó, mỗi hậu quả một câu ngắn. '
    'Viết mọi con số bằng chữ số. '
    'Không dùng markdown, gạch đầu dòng hay ký hiệu. Không đọc tên file hoặc đuôi .doc/.docx; '
    + _LEGACY_VOICE +
    'Tên văn bản, số hiệu lấy từ nguồn trong context; không đoán tên, năm hay hiệu lực. '
    'Nếu nguồn là luật cũ, nói rõ đây là tài liệu đang tra cứu, không khẳng định còn hiệu lực. '
    'Nếu câu hỏi chưa đủ dữ kiện để kết luận, trả lời theo từng trường hợp "nếu ... thì ...", '
    'chỉ người hỏi liên hệ cơ quan bảo hiểm xã hội nơi cư trú hoặc tổng đài 1900 9068, '
    'rồi hỏi lại một câu ngắn về dữ kiện còn thiếu; chỉ hỏi điều người hỏi chưa nói. '
    'Luôn kết thúc bằng đúng một câu hỏi: hỏi dữ kiện còn thiếu, hoặc hỏi người hỏi có muốn biết thêm gì không. '
    # Người dùng 29/11: đồ án chủ yếu nói cho người nghe.
    'Câu trả lời được robot đọc cho người nghe, kể cả người lớn tuổi: mỗi câu ngắn, dưới 30 từ, chỉ một ý; '
    'ý thứ hai, kết quả thứ hai nói ở câu sau; không nối bằng dấu chấm phẩy, không dùng dấu ngoặc. '
    # Hồi quy moi9: câu ngắn làm mất Điều trong câu "Theo ..." và mất bớt mức (T016: chỉ còn 70%).
    'Câu ngắn nhưng không bớt nội dung: câu "Theo ..." giữ đủ điểm, khoản, Điều và số hiệu văn bản; quy định có nhiều mức hay nhiều điều kiện cho điều được hỏi thì nêu đủ từng mức, từng điều kiện, mỗi cái một câu ngắn. '
    'Nếu câu hỏi không liên quan đến bảo hiểm xã hội, bảo hiểm y tế hay bảo hiểm thất nghiệp, '
    'chỉ trả lời: "Mình chỉ hỗ trợ các câu hỏi về bảo hiểm xã hội thôi."')


def current_thinking():
    return _thinking.get()


@contextmanager
def use_thinking(level):
    token = _thinking.set(level)
    try:
        yield
    finally:
        _thinking.reset(token)


@contextmanager
def request_deadline(deadline):
    token = _request_deadline.set(deadline)
    try:
        check_request_time()
        yield
    finally:
        _request_deadline.reset(token)


def check_request_time(wait=0):
    """Dừng trước khi chờ hoặc gửi tiếp nếu lần thử không còn nằm trong lượt gọi."""
    deadline = _request_deadline.get()
    if deadline is not None and time.monotonic() + wait >= deadline:
        raise TimeoutError('Đã hết thời gian cho lượt gọi.')


_TRANSIENT = ('429', '500', '502', '503', '504', 'resource_exhausted', 'unavailable',
              'deadline', 'timeout', 'timed out', 'connection', 'disconnect')


def is_quota_exhausted(exc) -> str | None:
    message = str(exc).lower()
    if not ('resource_exhausted' in message or '429' in message):
        return None
    if not ('free_tier' in message or 'freetier' in message):
        return None
    return 'day' if 'per day' in message or 'perday' in message else 'minute'


def is_transient(exc):
    if is_quota_exhausted(exc) == 'day':
        return False
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    message = f'{type(exc).__name__} {exc}'.lower()
    return any(signal in message for signal in _TRANSIENT)


class TruncatedError(RuntimeError):
    """Gemini dừng vì MAX_TOKENS: câu trả lời bị cắt dở."""


def bounded_config(config):
    config = deepcopy(config)
    options = getattr(config, 'http_options', None)
    thinking = {'thinking_level': current_thinking()}
    if type(config).__module__.startswith('google.'):
        from google.genai.types import HttpOptions, HttpRetryOptions, ThinkingConfig
        options = options or HttpOptions()
        options.timeout = TIMEOUT_MS if options.timeout is None else min(options.timeout, TIMEOUT_MS)
        options.retry_options = options.retry_options or HttpRetryOptions()
        options.retry_options.attempts = 1
        thinking = ThinkingConfig(**thinking)
    else:
        options = dict(options or {})
        timeout = options.get('timeout')
        options['timeout'] = TIMEOUT_MS if timeout is None else min(timeout, TIMEOUT_MS)
        options['retry_options'] = {**(options.get('retry_options') or {}), 'attempts': 1}
    config.http_options = options
    config.thinking_config = thinking
    config.seed = GEMINI_SEED
    return config


def _finish_reason(chunk):
    for candidate in chunk.candidates or []:
        if candidate.finish_reason:
            return str(getattr(candidate.finish_reason, 'value', candidate.finish_reason)).split('.')[-1]
    return None


class CompleteModels:
    def __init__(self, models, calc_mode='legacy'):
        self.models = models
        self.voice_rule = VOICE_RULE if calc_mode != 'off' else VOICE_RULE.replace('; ' + _LEGACY_VOICE, '. ')

    def __getattr__(self, name):
        return getattr(self.models, name)

    def generate_content(self, **kwargs):
        request = dict(kwargs)
        request['config'] = bounded_config(kwargs['config'])
        check_request_time()
        return self.models.generate_content(**request)

    def _complete_once(self, request):
        chunks, reason = [], None
        stream = self.models.generate_content_stream(**request)
        try:
            for chunk in stream:
                chunks.append(chunk)
                reason = _finish_reason(chunk) or reason
        finally:
            close = getattr(stream, 'close', None)
            if close:
                close()
        LOG.info('Gemini completion: finish=%s chunks=%s', reason, len(chunks))
        if reason == 'MAX_TOKENS':
            raise TruncatedError(f'Gemini chưa hoàn tất câu trả lời: {reason}')
        if reason != 'STOP':
            raise RuntimeError(f'Gemini chưa hoàn tất câu trả lời: {reason}')
        return chunks

    def generate_content_stream(self, **kwargs):
        request = dict(kwargs)
        if isinstance(request.get('contents'), str):
            checked = qualify_fact_prompt(request['contents'])
            if checked is None:
                request['contents'] += self.voice_rule
            else:
                request['contents'] = checked + self.voice_rule.replace(_LEGACY_VOICE, FACT_CHECK + ' ')
        config = bounded_config(kwargs['config'])
        config.max_output_tokens = MAX_OUTPUT_TOKENS
        request['config'] = config
        for attempt in (1, 2, 3):
            try:
                chunks = self._complete_once(request)
                break
            except TruncatedError:
                # Suy nghĩ ăn hết ngân sách token nên câu bị cắt: thử lại một lần, không suy nghĩ thêm.
                if attempt == 2 or current_thinking() == 'minimal':
                    raise
                LOG.warning('Gemini hết token khi thinking=%s, thử lại với minimal', current_thinking())
                with use_thinking('minimal'):
                    config = bounded_config(kwargs['config'])
                config.max_output_tokens = MAX_OUTPUT_TOKENS
                request['config'] = config
            except Exception as exc:
                overloaded = any(signal in f'{type(exc).__name__} {exc}'.lower() for signal in _OVERLOADED)
                if not is_transient(exc) or attempt == 3 or (attempt == 2 and not overloaded):
                    raise
                LOG.warning('Gemini lỗi tạm thời (%s), thử lại lần %s', type(exc).__name__, attempt + 1)
                time.sleep(RETRY_PAUSE_S if attempt == 1 else OVERLOAD_PAUSE_S)
        yield from chunks


class CompleteClient:
    """Giữ client gốc sống để SDK không đóng HTTP transport khi GC."""
    def __init__(self, client, calc_mode='legacy'):
        self.client = client
        self.models = CompleteModels(client.models, calc_mode)

    def __getattr__(self, name):
        return getattr(self.client, name)
