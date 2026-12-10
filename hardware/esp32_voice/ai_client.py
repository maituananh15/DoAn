"""HTTP client for the local speech and AI service."""
import io
import threading
import time
from contextlib import contextmanager
import wave

import requests


UNAVAILABLE_MESSAGE = 'D\u1ecbch v\u1ee5 AI ch\u01b0a ph\u1ea3n h\u1ed3i.'


class AIUnavailable(RuntimeError):
    pass


def _error_message(response):
    if response is not None:
        try:
            data = response.json()
        except ValueError:
            pass
        else:
            message = data.get('error') if isinstance(data, dict) else None
            if isinstance(message, str) and message.strip():
                return message
    return UNAVAILABLE_MESSAGE


def _input_wav(pcm):
    if not pcm or len(pcm) % 2:
        raise ValueError('PCM ph\u1ea3i kh\u00e1c r\u1ed7ng v\u00e0 g\u1ed3m c\u00e1c m\u1eabu 16-bit \u0111\u1ea7y \u0111\u1ee7.')
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(pcm)
    return out.getvalue()


def _output_pcm(data):
    try:
        with wave.open(io.BytesIO(data), 'rb') as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(),
                    audio.getcomptype()) != (1, 2, 24000, 'NONE'):
                raise ValueError('C\u1ea7n WAV mono, PCM 16-bit, 24 kHz.')
            frames = audio.getnframes()
            # Read one extra frame to catch an incomplete final 16-bit sample.
            pcm = audio.readframes(frames + 1)
            if not frames or len(pcm) != frames * 2:
                raise ValueError('WAV tr\u1ed1ng ho\u1eb7c thi\u1ebfu d\u1eef li\u1ec7u.')
            return pcm
    except (wave.Error, EOFError, RuntimeError) as exc:
        raise ValueError('File WAV kh\u00f4ng h\u1ee3p l\u1ec7.') from exc


class AIClient:
    def __init__(self, base='http://127.0.0.1:8877', session=None, retry_delay=0.5, clock=time.monotonic):
        self.base = base.rstrip('/')
        self.session = session if session is not None else requests.Session()
        self.retry_delay = retry_delay
        self.clock = clock
        # Hạn chót riêng cho từng luồng: lượt trả lời của robot chỉ chờ HTTP trong phần thời gian còn lại.
        self._deadline = threading.local()

    @contextmanager
    def until(self, seconds):
        """Mọi lần gọi trong khối này kết thúc trước ``seconds`` giây kể từ bây giờ."""
        previous = getattr(self._deadline, 'at', None)
        previous_ns = getattr(self._deadline, 'wall_ns', None)
        self._deadline.at = self.clock() + seconds
        self._deadline.wall_ns = time.time_ns() + int(seconds * 1_000_000_000)
        try:
            yield
        finally:
            self._deadline.at = previous
            self._deadline.wall_ns = previous_ns

    def _bounded(self, timeout):
        at = getattr(self._deadline, 'at', None)
        if at is None:
            return timeout
        remaining = at - self.clock()
        if remaining <= 0:
            raise AIUnavailable('AI chưa trả lời kịp trong thời gian cho phép.')
        connect, read = timeout
        return (min(connect, remaining), min(read, remaining))

    def _request(self, method, path, timeout, **kwargs):
        for attempt in range(3):
            timeout = self._bounded(timeout)
            try:
                response = self.session.request(
                    method, self.base + path, timeout=timeout, **kwargs)
            except requests.RequestException as exc:
                raise AIUnavailable(_error_message(exc.response)) from exc
            if response.status_code == 429:
                message = _error_message(response)
                response.close()
                if attempt == 2:
                    raise AIUnavailable(message)
                time.sleep(self.retry_delay)
                continue
            if response.status_code >= 400:
                message = _error_message(response)
                response.close()
                if response.status_code >= 500:
                    raise AIUnavailable(message)
                raise ValueError(message)
            return response

    def confirm_wake(self, pcm16k: bytes) -> bool:
        response = self._request(
            'POST', '/api/wake', (5, 30), data=_input_wav(pcm16k),
            headers={'Content-Type': 'audio/wav'},
        )
        return bool(response.json()['detected'])

    def transcribe(self, pcm16k: bytes) -> dict:
        response = self._request(
            'POST', '/api/transcribe', (5, 30), data=_input_wav(pcm16k),
            headers={'Content-Type': 'audio/wav'},
        )
        return response.json()

    def chat(self, text: str) -> dict:
        payload = {'text': text}
        deadline = getattr(self._deadline, 'wall_ns', None)
        if deadline is not None:
            payload['turn_deadline_ns'] = deadline
        return self._request('POST', '/api/chat', (5, 160), json=payload).json()

    def tts(self, text: str) -> bytes:
        response = self._request('POST', '/api/tts', (5, 70), json={'text': text})
        return _output_pcm(response.content)

    def filler(self) -> bytes | None:
        response = self._request('GET', '/api/filler', (2, 5))
        if response.status_code == 204:
            return None
        return _output_pcm(response.content)
