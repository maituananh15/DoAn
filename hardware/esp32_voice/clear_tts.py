#!/usr/bin/env python3
"""XTTS adapter: kiểm tra audio trước khi trả HTTP thành công."""
from pathlib import Path
import sys
import json
import logging
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import numpy as np
from speech_text import normalize_speech
from voice_eq import dehiss


def validate_audio(wav, text):
    wav = np.asarray(wav, dtype=np.float32).reshape(-1)
    duration = len(wav)/24000
    words = len(text.split())
    if (not np.isfinite(wav).all() or not len(wav)
            or duration > max(4, words*.65+1.5)
            or duration < max(.25, words*.075)
            or float(np.sqrt(np.mean(wav*wav))) < .001):
        raise ValueError(f'Audio bất thường: {duration:.1f}s/{words} từ')
    return wav


def configure_inference(inference):
    def clearer(*args, **kwargs):
        text = normalize_speech(kwargs.get('text', '').strip(), round_approximate=True)
        if text and not text.endswith(('.', '!', '?', ';', ',', ':')):
            text += '.'
        kwargs.update(text=text, speed=1., repetition_penalty=10., top_k=10, top_p=.5,
                      length_penalty=1.)
        for temperature in (.75, .65):
            kwargs['temperature'] = temperature
            result = inference(*args, **kwargs)
            try:
                validate_audio(result['wav'], text)
                # Giảm tiếng xì cao tần (giọng mẫu nhiều hơi gió); dải giọng nói giữ nguyên.
                result['wav'] = dehiss(result['wav'], 24000)
                return result
            except ValueError:
                logging.warning('XTTS bỏ audio lỗi, temperature=%s', temperature)
        raise ValueError('XTTS không tạo được audio hợp lệ sau hai lần')
    return clearer


def make_handler(backend, voice_sha256=None):
    inference = configure_inference(backend.XTTS_MODEL.inference)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/health':
                self.send_error(404); return
            payload = json.dumps({'voice': 'Giọng nữ mới', 'voice_sha256': voice_sha256,
                                  'sample_rate': 24000}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 8192:
                    self.send_error(400); return
                text = json.loads(self.rfile.read(length)).get('text','').strip()
                if not text or len(text)>1000:
                    self.send_error(400); return
                with backend.torch.inference_mode():
                    result = inference(text=text, language='vi',
                        gpt_cond_latent=backend.gpt_cond_latent,
                        speaker_embedding=backend.speaker_embedding)
                pcm = (np.clip(result['wav'], -1, 1)*32767).astype('<i2').tobytes()
            except Exception:
                logging.exception('TTS không hoàn tất')
                self.send_error(502, 'TTS generation failed'); return
            self.send_response(200)
            self.send_header('Content-Type','application/octet-stream')
            self.send_header('Content-Length',str(len(pcm)))
            self.end_headers()
            try: self.wfile.write(pcm)
            except (BrokenPipeError, ConnectionResetError): pass
        def log_message(self, *args): pass
    return Handler


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'tts_system'))
    voice_sha256 = hashlib.sha256(Path('model/voice_main.pth').read_bytes()).hexdigest()
    import server as backend
    HTTPServer(('127.0.0.1',backend.TTS_PORT),make_handler(backend,voice_sha256)).serve_forever()

if __name__ == '__main__': main()
