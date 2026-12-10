#!/usr/bin/env python3
"""Bàn thử ASR/RAG/TTS trên localhost, không cần ESP32 và không lưu lời nói."""
import argparse
from collections import OrderedDict
import hashlib
import io
import json
import logging
import re
import secrets
import socket
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import numpy as np
import requests
from asr import recognize
from asr_fix import fix_terms, spoken_numbers
from backend_guard import DATABASE_DOWN_MESSAGE
from voice_assets import select_assets
from voice_bridge import speech_chunks, tts_text
from persona import NAME, introduction, is_wake_phrase

ROOT = Path(__file__).resolve().parent
MAX_BODY = 1_000_000
AUDIO_CACHE_SIZE = 300
# Câu đệm chỉ phát khi AI chậm; tạo sẵn một lần để phát ngay.
FILLERS = ('Để mình tra cứu nhé.', 'Bạn chờ mình một chút nhé.', 'Mình đang tìm trong văn bản luật.')
# XTTS hay đọc thêm một đuôi vô nghĩa sau câu ngắn (đo 29/11: 20/30 lần với câu 4-11 từ,
# 0/15 lần với đoạn 24-27 từ). Câu hỏi lại cuối câu trả lời thường ngắn, nên đoạn ngắn
# được ASR nghe lại; nghe thừa từ 2 từ trở lên thì cắt ở khoảng lặng trước đuôi.
# Không cắt theo mốc thời gian từng từ của Whisper: mốc chữ cuối hay sớm, từng cắt mất chữ.
# Tổng thời gian tạo một câu (kể cả tạo lại): dưới hạn 70 giây của gateway.
SPEAK_BUDGET_S = 30
TTS_MIN_LEFT_S = 8
LISTEN_BACK_MAX_WORDS = 16
TAIL_WORDS = 2
TTS_ATTEMPTS = 3
SPEECH_RATE_S = (.6, .2)       # thời lượng câu sạch ≈ 0,6 giây + 0,2 giây mỗi tiếng
TAIL_PAUSE_S = .07             # khoảng lặng ngắn nhất ngăn câu với đuôi thừa


class BackendError(RuntimeError):
    pass


def decode_wav(data):
    try:
        with wave.open(io.BytesIO(data), 'rb') as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (1, 2, 16000, 'NONE'):
                raise ValueError('Cần WAV mono, PCM 16-bit, 16 kHz.')
            frames = audio.getnframes()
            if not 0 < frames <= 16000 * 30:
                raise ValueError('Đoạn thu phải dài hơn 0 và không quá 30 giây.')
            pcm = audio.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError('File âm thanh bị thiếu dữ liệu.')
            return pcm
    except (wave.Error, EOFError) as exc:
        raise ValueError('File WAV không hợp lệ.') from exc


def pcm_wav(pcm):
    if not pcm or len(pcm) % 2 or len(pcm) > 24000 * 2 * 120:
        raise ValueError('TTS trả âm thanh trống hoặc sai định dạng.')
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(24000)
        audio.writeframes(pcm)
    return out.getvalue()


class PCAI:
    def __init__(self, model, voice_hash, rag_url='http://127.0.0.1:4040/api/chat', tts_url='http://127.0.0.1:3636'):
        self.model, self.voice_hash = model, voice_hash
        self.rag_url, self.tts_url = rag_url, tts_url
        self.rag_timeout = 60
        # Mỗi lần gọi "Hi Emily" là một cuộc trò chuyện mới: câu trước của người khác không lẫn vào.
        self.session = secrets.token_hex(8)
        self._fillers, self._filler_turn = [], 0
        self._audio_cache, self._cache_lock = OrderedDict(), threading.Lock()

    def prepare_fillers(self):
        for text in FILLERS:
            try:
                self._fillers.append(self.speak(text))
            except Exception as exc:
                logging.warning('Chưa tạo được câu đệm: %s', type(exc).__name__)

    def filler(self):
        if not self._fillers:
            return None
        audio = self._fillers[self._filler_turn % len(self._fillers)]
        self._filler_turn += 1
        return audio

    def check_voice(self):
        response = requests.get(self.tts_url + '/health', timeout=(2, 3))
        response.raise_for_status()
        if response.json().get('voice_sha256') != self.voice_hash:
            raise ValueError('TTS chưa nạp đúng giọng nữ mới. Hãy khởi động lại run_tts.sh.')

    def status(self):
        result = {'name': NAME, 'wake_phrase': 'Hi Emily', 'voice': 'Giọng nữ mới', 'asr': 'PhoWhisper-medium',
                  'asr_device': getattr(self, 'asr_device', 'unknown'), 'tts_ready': False, 'rag_ready': False}
        try:
            self.check_voice(); result['tts_ready'] = True
        except (requests.RequestException, ValueError): pass
        from urllib.parse import urlparse
        parsed = urlparse(self.rag_url)
        try:
            with socket.create_connection((parsed.hostname, parsed.port or 80), timeout=2):
                result['rag_ready'] = True
        except OSError: pass
        return result

    def transcribe(self, data):
        result = recognize(self.model, decode_wav(data))
        return {'text': spoken_numbers(fix_terms(result.text)), 'needs_repeat': result.needs_repeat,
                'avg_logprob': result.avg_logprob, 'no_speech_prob': result.no_speech_prob}

    def chat(self, text, *, turn_deadline_ns=None):
        intro = introduction(text)
        if intro:
            return {'answer': intro, 'chunks': speech_chunks(intro), 'sources': [], 'question': text}
        payload = {'text': text, 'session': f'robot-{self.session}'}
        if turn_deadline_ns is not None:
            payload['turn_deadline_ns'] = turn_deadline_ns
        response = requests.post(self.rag_url, json=payload, timeout=(5, self.rag_timeout))
        if response.status_code >= 500:
            try: error = response.json().get('error', '')
            except ValueError: error = ''
            if error == DATABASE_DOWN_MESSAGE:
                raise BackendError(DATABASE_DOWN_MESSAGE)
        response.raise_for_status()
        data = response.json()
        answer = data.get('answer')
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError('AI chưa trả nội dung câu trả lời.')
        if answer.strip().startswith('Xin lỗi, hệ thống đang gặp sự cố khi tạo câu trả lời.'):
            raise BackendError('AI chưa tạo được câu trả lời do lỗi hoặc timeout. Hãy thử lại; đây chưa phải kết quả tư vấn.')
        chunks = speech_chunks(answer, exact_amounts=data.get('exact_amounts') is True)
        return {'answer': answer, 'chunks': chunks, 'sources': data.get('sources', []),
                'question': text}

    def wake(self, data):
        result = self.transcribe(data)
        detected = not result['needs_repeat'] and is_wake_phrase(result['text'])
        if detected:
            self.session = secrets.token_hex(8)
        # Nhật ký cục bộ để biết robot không đáp vì không nghe ra "Hi Emily" hay vì lý do khác.
        print(f'Xác nhận đánh thức: {"có" if detected else "không"} — nghe được: {result["text"]!r}', flush=True)
        return {'detected': detected, 'text': result['text']}

    def speak(self, text):
        # Câu lặp lại (kho đã duyệt, câu đệm, câu xã giao) dùng lại âm thanh đã tạo.
        cached = self._audio_cache.get(text)
        if cached is not None:
            self._audio_cache.move_to_end(text)
            return cached
        self.check_voice()
        pcm = clean = None
        started = time.monotonic()
        for attempt in range(TTS_ATTEMPTS):
            left = SPEAK_BUDGET_S - (time.monotonic() - started)
            # Gateway chỉ chờ 70 giây: hết hạn thì trả bản đang có, không tạo thêm.
            if attempt and (left <= 0 or pcm is not None and left < TTS_MIN_LEFT_S):
                break
            try:
                pcm = self._synthesize(text, max(TTS_MIN_LEFT_S, left))
            except requests.HTTPError as exc:
                # TTS trả 502 khi bộ lọc của nó bỏ cả hai bản tạo; tạo lại thường được. Lỗi 4xx thì không.
                status = getattr(exc.response, 'status_code', 500)
                if status < 500 or (attempt == TTS_ATTEMPTS - 1 and pcm is None):
                    raise
                continue
            pcm, clean = self._without_tail(text, pcm)
            if clean:
                break
            logging.warning('TTS đọc thừa đuôi không cắt được, tạo lại')
        if pcm is None:
            raise requests.HTTPError('TTS chưa tạo được âm thanh trong thời hạn.')
        audio = pcm_wav(pcm)
        if clean:
            # Không giữ bản còn đuôi thừa: lần sau tạo lại có thể sạch.
            with self._cache_lock:
                self._audio_cache[text] = audio
                while len(self._audio_cache) > AUDIO_CACHE_SIZE:
                    self._audio_cache.popitem(last=False)
        return audio

    def _synthesize(self, text, read_timeout=60):
        response = requests.post(self.tts_url, json={'text': text}, timeout=(5, read_timeout))
        response.raise_for_status()
        if response.headers.get('Content-Type', '').split(';')[0] != 'application/octet-stream':
            raise ValueError('TTS trả sai định dạng âm thanh.')
        return response.content

    def _heard(self, samples):
        pcm16 = np.interp(np.arange(0, len(samples), 1.5), np.arange(len(samples)),
                          samples).astype('<i2').tobytes()
        return re.findall(r'\w+', recognize(self.model, pcm16).text.lower())

    def _without_tail(self, text, pcm24):
        """Trả (âm thanh, sạch). Đoạn dài không nghe lại; lỗi ASR thì giữ nguyên âm."""
        expected = re.findall(r'\w+', tts_text(text).lower())
        if len(expected) > LISTEN_BACK_MAX_WORDS:
            return pcm24, True
        try:
            samples = np.frombuffer(pcm24, dtype='<i2').astype(np.float32)
            if len(self._heard(samples)) - len(expected) < TAIL_WORDS:
                return pcm24, True
            # Đuôi thừa bắt đầu sau một khoảng lặng ở cuối câu thật.
            earliest = .7 * (SPEECH_RATE_S[0] + SPEECH_RATE_S[1] * len(expected))
            cut = next((start for start, end in _pauses(samples)
                        if start >= earliest and end < len(samples) / 24000 - .05), None)
            if cut is None:
                return pcm24, False
            trimmed = samples[:int((cut + .08) * 24000)].copy()
            fade = min(len(trimmed), 480)
            trimmed[-fade:] *= np.linspace(1, 0, fade)
            heard = self._heard(trimmed)
            if len(heard) - len(expected) >= TAIL_WORDS or heard[-1:] != expected[-1:]:
                return pcm24, False
            gap = np.zeros(int(.12 * 24000), dtype=np.float32)
            return np.concatenate([trimmed, gap]).astype('<i2').tobytes(), True
        except Exception as exc:
            # Nghe lại chỉ để lọc đuôi thừa; lỗi ASR không được chặn câu trả lời.
            logging.warning('Không nghe lại được TTS: %s', type(exc).__name__)
            return pcm24, True


def _pauses(samples, rate=24000, frame=240):
    """Các khoảng (bắt đầu, kết thúc) giây có mức âm dưới 4% mức lớn nhất."""
    count = len(samples) // frame
    if not count:
        return []
    level = np.sqrt(np.mean(samples[:count * frame].reshape(count, frame) ** 2, axis=1))
    quiet = level < level.max() * .04
    found, start = [], None
    for index, is_quiet in enumerate(list(quiet) + [False]):
        if is_quiet and start is None:
            start = index
        elif not is_quiet and start is not None:
            if (index - start) * frame / rate >= TAIL_PAUSE_S:
                found.append((start * frame / rate, index * frame / rate))
            start = None
    return found

def make_server(service, port=8877):
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            host = self.headers.get('Host', '')
            return host in hosts and self.headers.get('Origin', 'http://' + host) == 'http://' + host

        def _send_pending(self, pending):
            code, data, *rest = pending
            content_type = rest[0] if rest else 'application/json'
            headers = rest[1] if len(rest) > 1 else {}
            self.reply(code, data, content_type, **headers)

        def reply(self, code, data, content_type='application/json', **headers):
            if content_type == 'application/json':
                data = json.dumps(data, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for key, value in headers.items(): self.send_header(key, str(value))
            self.end_headers()
            try: self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError): pass

        def do_GET(self):
            if not self.allowed():
                self.reply(403, {'error': 'Chỉ dùng trang thử trên máy này.'}); return
            if self.path == '/api/health':
                self.reply(200, service.status()); return
            if self.path == '/api/filler':
                audio = service.filler()
                if audio is None: self.reply(204, b'', 'audio/wav')
                else: self.reply(200, audio, 'audio/wav')
                return
            name = {'/': 'index.html', '/app.js': 'app.js', '/styles.css': 'styles.css',
                    '/face.js': 'face.js', '/voice_mode.js': 'voice_mode.js',
                    '/emily-face.svg': 'emily-face.svg'}.get(self.path)
            if name is None:
                self.reply(404, {'error': 'Không tìm thấy.'}); return
            kind = 'text/javascript; charset=utf-8' if name.endswith('.js') else ('image/svg+xml' if name.endswith('.svg') else ('text/css; charset=utf-8' if name.endswith('.css') else 'text/html; charset=utf-8'))
            self.reply(200, (ROOT / 'pc_ai_ui' / name).read_bytes(), kind)

        def do_POST(self):
            if not self.allowed():
                self.reply(403, {'error': 'Không chấp nhận yêu cầu từ trang khác.'}); return
            if self.path not in ('/api/transcribe', '/api/chat', '/api/tts', '/api/wake'):
                self.reply(404, {'error': 'Không tìm thấy.'}); return
            lock = self.server.locks[self.path]
            if not lock.acquire(blocking=False):
                self.reply(429, {'error': 'AI đang xử lý lượt trước. Hãy đợi rồi thử lại.'}); return
            started = time.monotonic()
            # Phản hồi gửi sau khi nhả khoá: client hỏi tiếp ngay sau câu lỗi không bị 429 oan.
            pending = (500, {'error': 'Xử lý chưa hoàn tất. Hãy thử lại hoặc xem log dịch vụ.'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    raise ValueError('Dữ liệu gửi quá lớn hoặc trống.')
                self.connection.settimeout(10)
                raw = self.rfile.read(length)
                if len(raw) != length: raise ValueError('Dữ liệu gửi chưa đủ.')
                if self.path == '/api/wake':
                    result = service.wake(raw)
                elif self.path == '/api/transcribe':
                    result = service.transcribe(raw)
                else:
                    data = json.loads(raw)
                    text = data.get('text') if isinstance(data, dict) else None
                    limit = 1200 if self.path == '/api/chat' else 1000
                    if not isinstance(text, str) or not text.strip() or len(text) > limit:
                        raise ValueError(f'Hãy nhập nội dung từ 1 đến {limit} ký tự.')
                    if self.path == '/api/tts':
                        audio = service.speak(text.strip())
                        pending = (200, audio, 'audio/wav', {'X-Elapsed-Seconds': f'{time.monotonic()-started:.3f}'})
                        return
                    if 'turn_deadline_ns' in data:
                        if type(data['turn_deadline_ns']) is not int:
                            raise ValueError('Hạn chót của lượt không hợp lệ.')
                        result = service.chat(text.strip(), turn_deadline_ns=data['turn_deadline_ns'])
                    else:
                        result = service.chat(text.strip())
                result['elapsed_seconds'] = round(time.monotonic() - started, 3)
                pending = (200, result)
            except requests.RequestException:
                pending = (502, {'error': 'Dịch vụ AI/giọng nói chưa phản hồi. Có thể thử lại; câu trả lời đã hiện vẫn được giữ.'})
            except BackendError as exc:
                pending = (502, {'error': str(exc)})
            except (ValueError, UnicodeError) as exc:
                pending = (400, {'error': str(exc)})
            except Exception as exc:
                logging.error('PC test failed: %s', type(exc).__name__)
            finally:
                lock.release()
                self._send_pending(pending)

        def log_message(self, *args): pass

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.service = service
    # Đánh thức và chép lời dùng cùng bộ nhận dạng. Hai lượt chat có thể cùng chờ RAG.
    asr_lock = threading.Lock()
    server.locks = {'/api/wake': asr_lock, '/api/transcribe': asr_lock,
                    '/api/chat': threading.BoundedSemaphore(2), '/api/tts': threading.Lock()}
    return server


def main():
    parser = argparse.ArgumentParser(description='Thử AI nghe/nói trên PC bằng giọng nữ mới')
    parser.add_argument('--port', type=int, default=8877)
    parser.add_argument('--asr-device', choices=('auto', 'cpu', 'cuda'), default='auto')
    args = parser.parse_args()
    _, voice = select_assets(ROOT.parents[1] / 'tts_system' / 'model')
    from faster_whisper import WhisperModel
    device = args.asr_device
    if device == 'auto':
        import ctranslate2
        try: device = 'cuda' if ctranslate2.get_cuda_device_count() else 'cpu'
        except RuntimeError: device = 'cpu'
    print(f'Đang nạp PhoWhisper-medium ({device})...', flush=True)
    model = WhisperModel(str(ROOT / 'models/phowhisper-medium-ct2'), device=device,
                         compute_type='int8_float16' if device == 'cuda' else 'int8', cpu_threads=4)
    service = PCAI(model, hashlib.sha256(voice.read_bytes()).hexdigest())
    service.asr_device = device
    if device == 'cpu': service.rag_timeout = 150
    threading.Thread(target=service.prepare_fillers, name='emily-fillers', daemon=True).start()
    server = make_server(service, port=args.port)
    print(f'Emily tại http://127.0.0.1:{server.server_port} — giọng nữ mới, mic chỉ thu khi bật.', flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == '__main__': main()
