#!/usr/bin/env python3
"""Astrobot voice adapter. Không sửa/import model backend DoAn."""
import argparse
import fcntl
import logging
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path
from contextlib import contextmanager
from wifi_transport import accept_robot

import numpy as np
import requests
import serial

from display import render_pages, fits_page
from speech_timing import word_starts, scroll_cues
from protocol import Link, ProtocolError
from wake_word import MODEL_NAME, WakeWord
from asr import recognize
from speech_text import normalize_speech

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger('astrobot')
MAX_TTS_BYTES = 24000 * 2 * 120
LIFT_MIN_RMS = 80.0
MIN_CHUNK_CHARS = 30


def show(link, title, text=''):
    frame = render_pages(title, text)[0]
    link.binary('FRAME', frame)
    link.wait_for('FRAME_OK')


def ask_ai(session, url, text):
    response = session.post(url, json={'text': text, 'device_id': 'esp32-usb'}, timeout=(5, 45))
    response.raise_for_status()
    data = response.json()
    answer = data.get('answer') if isinstance(data, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('AI không trả câu trả lời hợp lệ')
    return answer.strip()


def tts_text(text):
    # XTTS đọc phần nội dung, không đọc ký hiệu Markdown.
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[*#`_]+', '', text)
    # Viết tắt đọc đầy đủ sau khi đọc số hiệu văn bản ("3668/QĐ-BHXH" là một mã).
    return normalize_speech(text.strip())


def fetch_tts(session, url, text, read_timeout=180):
    audio = bytearray()
    started = time.monotonic()
    with session.post(url, json={'text': tts_text(text)}, stream=True, timeout=(5, read_timeout)) as response:
        response.raise_for_status()
        content_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
        if content_type != 'application/octet-stream':
            raise ValueError('TTS phải trả PCM int16 mono 24 kHz, không phải WAV/JSON')
        for chunk in response.iter_content(16384):
            audio.extend(chunk)
            if len(audio) > MAX_TTS_BYTES or time.monotonic() - started > 180:
                raise ValueError('TTS vượt giới hạn 120 giây âm thanh hoặc 180 giây chờ')
    # Giữ chữ thêm 200 ms sau tiếng để dễ theo dõi và tránh nối dính hai đoạn.
    result = prepare_audio(bytes(audio))
    pause = b'\x00\x00' * 4800
    if len(result) + len(pause) > MAX_TTS_BYTES:
        raise ValueError('Audio và khoảng nghỉ vượt 120 giây')
    return result + pause


def prepare_audio(pcm):
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_TTS_BYTES:
        raise ValueError('PCM TTS trống/sai độ dài/quá dài')
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32)
    peak = float(np.max(np.abs(samples)))
    if peak > 1200:
        samples *= 1200 / peak
    # Nâng nhẹ các âm tiết nhỏ sau chuẩn hóa đỉnh. Không nâng tiếng hơi/xì (RMS thấp)
    # và không bao giờ nâng quá mức làm đỉnh vượt 1200 (trước đây bị cắt phẳng gây rè).
    positions, gains, allowed = [], [], []
    gain = 1.0
    for start in range(0, len(samples), 1920):
        block = samples[start:start + 1920]
        rms = float(np.sqrt(np.mean(block * block)))
        block_peak = float(np.max(np.abs(block))) if len(block) else 0.0
        target = min(2.5, max(1.0, 300.0 / rms)) if rms >= LIFT_MIN_RMS else 1.0
        gain += 0.5 * (target - gain)
        positions.append(start + (len(block) - 1) / 2)
        gains.append(gain)
        allowed.append(1200.0 / block_peak if block_peak > 0 else 2.5)
    # Giới hạn theo cả khối bên cạnh để phần nội suy giữa hai khối cũng không vượt đỉnh.
    gains = [min(g, *allowed[max(0, i - 1):i + 2]) for i, g in enumerate(gains)]
    samples *= np.interp(np.arange(len(samples)), positions, gains)
    np.clip(samples, -1200, 1200, out=samples)
    fade = min(240, len(samples) // 2)
    if fade:
        ramp = np.linspace(0, 1, fade)
        samples[:fade] *= ramp
        samples[-fade:] *= ramp[::-1]
    return samples.astype('<i2').tobytes()


def play_audio(link, pcm, answer='', cues=None):
    if cues is None:
        pages = render_pages('Đang phát', answer) if answer else []
        if len(pages)>1:
            raise ValueError('Cần mốc từ để cuộn đoạn nhiều trang')
        cues = [(0.,pages[0])] if pages else []
    cue = 0
    if cues:
        link.binary('FRAME', cues[0][1]); link.wait_for('FRAME_OK'); cue=1
    link.command('PLAY_BEGIN 24000'); link.wait_for('PLAY_READY')
    for pos in range(0,len(pcm),1024):
        while cue<len(cues) and pos/48000 >= cues[cue][0]:
            link.binary('FRAME',cues[cue][1]); link.wait_for('FRAME_OK'); cue+=1
        link.binary('PCM',pcm[pos:pos+1024]); link.wait_for('PCM_OK')
    link.command('PLAY_END'); link.wait_for('DONE')


def speech_chunks(text, max_chars=120):
    """Chia theo câu/mệnh đề, độc lập với kích thước OLED."""
    # Giữ các cụm thường gặp liền nhau khi phải đổi trang, không sửa lời AI.
    phrases = ('bảo hiểm xã hội', 'bảo hiểm y tế', 'bảo hiểm thất nghiệp',
               'tự nguyện', 'lao động', 'thu nhập', 'phương thức', 'mức đóng',
               'hưu trí', 'tử tuất', 'thai sản', 'nghị định', 'thông tư', 'quyết định', 'bộ luật')
    number = r'(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|lẻ|trăm|nghìn|triệu|tỷ)'
    # Số đã đọc thành chữ (vd. "năm hai nghìn không trăm mười bốn") là một khối, không cắt giữa.
    pattern = rf'(?<!\S){number}(?:\s+{number})+[,.!?;:]*(?!\S)|' + r'\b(?:' + '|'.join(re.escape(p) for p in phrases) + r')\b[,.!?;:]*|\S+'
    normalized = ' '.join(tts_text(text).split())
    words = re.findall(pattern, normalized, flags=re.IGNORECASE)
    chunks = []
    start = 0
    while start < len(words):
        end = start
        boundary = None
        clause = start
        while end < len(words):
            proposed = ' '.join(words[start:end + 1])
            if len(proposed) > max_chars :
                break
            end += 1
            word = words[end - 1]
            # Dấu phẩy sau cụm mở đầu ngắn ("Như vậy,", "Cụ thể,") không phải chỗ ngắt: giữ cụm đi cùng câu.
            short_lead = word.endswith((',', ':')) and len(' '.join(words[clause:end])) < 15
            # "Theo khoản một, Điều sáu...": dấu phẩy chỉ là chỗ nghỉ trong trích dẫn, không cắt đoạn ở đây.
            if word.endswith(',') and end < len(words) and words[end].lower() in ('điều', 'khoản', 'luật'):
                short_lead = True
            if word.endswith(('.', '!', '?', ';', ',', ':')):
                if len(proposed) >= 25 and not short_lead:
                    boundary = end
                clause = end
        if end == start:
            raise ValueError('Một từ quá dài để hiển thị và đọc cùng trang OLED')
        # Không lấy phần đầu câu tiếp theo nếu đã có chỗ nghỉ tự nhiên.
        if boundary is not None and end < len(words):
            end = boundary
        connectors = {'và', 'hoặc', 'của', 'với', 'để', 'mà', 'là', 'được',
                      'theo', 'tại', 'về', 'cho', 'như', 'các', 'những', 'từ', 'đến',
                      # Nhãn văn bản luôn đi cùng số hiệu phía sau.
                      'nghị định', 'thông tư', 'quyết định', 'bộ luật', 'điều', 'khoản', 'luật', 'số'}
        if end < len(words):
            while end - start > 1 and words[end - 1].lower() in connectors:
                end -= 1
        chunks.append(' '.join(words[start:end]))
        start = end
    if not chunks:
        raise ValueError('Câu trả lời không có nội dung đọc được')
    # Đoạn quá ngắn (vd. đuôi "lẻ mười bốn.") làm XTTS đọc lạ: ghép vào đoạn trước.
    merged = []
    for chunk in chunks:
        if merged and len(chunk) < MIN_CHUNK_CHARS:
            merged[-1] = f'{merged[-1]} {chunk}'
        elif merged and len(merged[-1]) < MIN_CHUNK_CHARS:
            merged[-1] = f'{merged[-1]} {chunk}'
        else:
            merged.append(chunk)
    return merged


def speak_answer(link, session, url, answer, model=None):
    """Tạo trước một đoạn kế tiếp trong lúc loa phát đoạn hiện tại."""
    chunks = speech_chunks(answer)
    started = time.monotonic()
    total_bytes = 0
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='astrobot-tts') as pool:
        future = pool.submit(fetch_tts, session, url, chunks[0], read_timeout=45)
        for index, text in enumerate(chunks):
            while True:
                try:
                    audio = future.result(timeout=1)
                    break
                except FutureTimeout:
                    if future.done():
                        audio = future.result()  # Lỗi trong worker phải được truyền lên.
                        break
                    # Không để firmware timeout nếu XTTS chưa xong đoạn kế tiếp.
                    link.command('PING')
                    link.wait_for('PONG')
            total_bytes += len(audio)
            if total_bytes > MAX_TTS_BYTES:
                raise ValueError('Câu trả lời vượt 120 giây âm thanh')
            if index + 1 < len(chunks):
                future = pool.submit(fetch_tts, session, url, chunks[index+1], read_timeout=45)
            if index == 0:
                LOG.info('Bắt đầu phát sau %.1fs tạo giọng', time.monotonic()-started)
            cues = None
            if model is not None:
                starts = word_starts(model, audio, text)
                cues = scroll_cues(text, starts)
            play_audio(link, audio, text, **({'cues': cues} if cues is not None else {}))
            LOG.info('Phát xong đoạn %d/%d (%.1fs âm thanh)', index + 1, len(chunks), len(audio) / 48000)


def echo_active():
    return subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'esp32-speech.service'],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def check_services(args):
    # RAG hiện không có GET /api/health. TCP probe không gọi Gemini hoặc TTS.
    import socket
    from urllib.parse import urlparse
    for label, url in [('RAG', args.rag_url), ('TTS', args.tts_url)]:
        parsed = urlparse(url)
        try:
            with socket.create_connection((parsed.hostname, parsed.port or 80), timeout=3):
                LOG.info('%s: có dịch vụ lắng nghe', label)
        except OSError as exc:
            raise RuntimeError(f'{label} chưa chạy; xem README.md') from exc


def process_question(link, pcm, model, session, args):
    show(link, 'Đang nhận dạng', 'Chờ PC xử lý...')
    started = time.monotonic()
    transcript = recognize(model, pcm)
    LOG.info('ASR %.1fs; logprob=%.2f; no_speech=%.2f',
             time.monotonic()-started, transcript.avg_logprob, transcript.no_speech_prob)
    if transcript.needs_repeat:
        show(link, 'Chưa rõ lời', 'Hãy gọi lại Hey Robot rồi nói rõ hơn.')
        time.sleep(2)
        return
    question = transcript.text
    LOG.info('Nhận dạng xong (%d ký tự)', len(question))
    if args.log_text:
        LOG.info('Câu hỏi: %s', question)
    # Hiện từng trang câu hỏi, rồi chuyển sang trạng thái suy nghĩ.
    for page in render_pages('Bạn hỏi', question):
        link.binary('FRAME', page)
        link.wait_for('FRAME_OK')
        time.sleep(1.5)
    show(link, 'Đang suy nghĩ', 'Astrobot đang tìm câu trả lời...')
    started = time.monotonic()
    # HTTP có timeout hữu hạn; vẫn phục vụ trạng thái OLED trong lúc chờ.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='astrobot-ai') as pool:
        future = pool.submit(ask_ai, session, args.rag_url, question)
        last_update = started
        while True:
            try:
                answer = future.result(timeout=1)
                break
            except FutureTimeout:
                if future.done():
                    answer = future.result()
                    break
                now = time.monotonic()
                if now-last_update >= 5:
                    elapsed = int(now-started)
                    show(link, 'Đang suy nghĩ', f'Đã chờ {elapsed} giây. Đang đợi AI trả lời...')
                    last_update = now
    LOG.info('AI trả lời sau %.1fs (%d ký tự)', time.monotonic()-started, len(answer))
    if args.log_text:
        LOG.info('Trả lời: %s', answer)
    show(link, 'Đang tạo giọng', answer)
    speak_answer(link, session, args.tts_url, answer, model=model)


@contextmanager
def robot_port(args):
    if args.wifi_listen:
        token = args.wifi_token_file.read_text().strip()
        if not re.fullmatch(r'[a-f0-9]{64}', token):
            raise ValueError('Token Wi-Fi phải là 64 ký tự hex')
        LOG.info('Đợi robot kết nối Wi-Fi trên cổng %d',args.wifi_port)
        with accept_robot(args.wifi_listen,args.wifi_port,token) as port:
            yield port
        return
    with serial.Serial(port=None,baudrate=921600,timeout=.2,write_timeout=5,exclusive=True) as port:
        port.port=args.port;port.dtr=False;port.rts=False;port.open()
        port.rts=True;time.sleep(.15);port.rts=False;time.sleep(1.5)
        port.reset_input_buffer()
        yield port


def run_connection(args, model, wake):
    with robot_port(args) as port, requests.Session() as session:
        link = Link(port)
        link.command('HELLO')
        version = link.wait_for('READY')
        if version != b'2':
            raise ProtocolError('Cần nạp Astrobot_Voice.ino (protocol 2), không phải firmware echo')
        link.pending.clear()  # Bỏ thông báo BOOT trước handshake READY 2.
        def idle():
            wake.reset()
            link.command('IDLE')
            link.wait_for('IDLE_OK')
            show(link, 'Chờ gọi', 'Hey Robot')
        idle()
        last_ping = time.monotonic()
        LOG.info('Sẵn sàng: nói Hey Robot, đợi Mời nói rồi hỏi.')
        try:
            while True:
                name, data = link.receive()
                if name == 'MIC' and wake.accept(data):
                    LOG.info('Đã nhận từ gọi')
                    link.command('LISTEN')
                    link.wait_for('ARMED')
                    show(link, 'Mời nói', 'Nói một câu, tối đa 8 giây.')
                elif name == 'LISTENING':
                    show(link, 'Đang nghe', 'Dừng khoảng 1 giây khi xong.')
                elif name == 'NO_SPEECH':
                    idle()
                elif name == 'AUDIO':
                    try:
                        process_question(link, data, model, session, args)
                    except (requests.RequestException, ValueError) as exc:
                        # Không log raw HTTP body hay câu hỏi mặc định.
                        LOG.error('Lỗi AI/TTS (%s); trở về chờ gọi', type(exc).__name__)
                        show(link, 'Chưa trả lời được', 'AI/TTS chưa phản hồi hoặc gặp lỗi. Hãy gọi lại.')
                        time.sleep(2)
                    idle()
                elif name in ('TIMEOUT', 'BOOT'):
                    raise ProtocolError('ESP32 đã khởi động lại hoặc hết thời gian chờ')
                if time.monotonic() - last_ping > 2:
                    link.command('PING')
                    last_ping = time.monotonic()
        finally:
            try:
                link.command('STOP')
            except (OSError, serial.SerialException):
                pass


def main():
    parser = argparse.ArgumentParser(description='Astrobot — mic/OLED/loa qua USB hoặc Wi-Fi LAN')
    parser.add_argument('--port', default='/dev/serial/by-id/usb-1a86_USB_Single_Serial_5C38184547-if00')
    parser.add_argument('--wifi-listen', help='IP PC để nhận ESP32 qua LAN, ví dụ 0.0.0.0')
    parser.add_argument('--wifi-port', type=int, default=8765)
    parser.add_argument('--wifi-token-file', type=Path, default=ROOT/'.runtime'/'wifi-token')
    parser.add_argument('--rag-url', default='http://127.0.0.1:4040/api/chat')
    parser.add_argument('--tts-url', default='http://127.0.0.1:3636')
    parser.add_argument('--whisper-model', default=str(ROOT/'models'/'phowhisper-small-ct2'))
    parser.add_argument('--asr-device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--asr-compute-type', choices=('int8', 'float16', 'int8_float16'), default='int8')
    parser.add_argument('--wake-model', type=Path, default=ROOT/'models'/MODEL_NAME)
    parser.add_argument('--wake-threshold', type=float, default=0.25)
    parser.add_argument('--log-text', action='store_true', help='Cho phép ghi nội dung hỏi/đáp ra terminal')
    parser.add_argument('--check', action='store_true', help='Kiểm tra model/dịch vụ, không mở kết nối robot')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', datefmt='%H:%M:%S')
    if not 0 < args.wake_threshold <= 1:
        parser.error('--wake-threshold phải trong (0, 1]')
    if args.whisper_model == str(ROOT/'models'/'phowhisper-small-ct2'):
        if not all((Path(args.whisper_model)/name).is_file() for name in ('model.bin', 'tokenizer.json', 'preprocessor_config.json')):
            parser.error('Thiếu PhoWhisper; chạy hardware/esp32_voice/prepare_asr.sh trước')
    if args.wifi_listen:
        if not 1 <= args.wifi_port <= 65535:
            parser.error('Cổng Wi-Fi không hợp lệ')
        if not args.wifi_token_file.is_file():
            parser.error('Chạy configure_wifi.py trước để tạo token')
    check_services(args)
    wake = WakeWord(args.wake_model, args.wake_threshold)
    from faster_whisper import WhisperModel
    LOG.info('Đang nạp ASR %s trên %s %s...', args.whisper_model, args.asr_device, args.asr_compute_type)
    model = WhisperModel(args.whisper_model, device=args.asr_device, compute_type=args.asr_compute_type, cpu_threads=4,
                         download_root=str(ROOT/'models'/'whisper'))
    if args.check:
        LOG.info('Đã nạp model; chưa kiểm chứng một lượt AI/TTS hoặc giọng người dùng.')
        return
    if echo_active():
        raise RuntimeError('Bản echo đang chạy. Dừng bằng: systemctl --user stop esp32-speech.service')
    runtime = ROOT/'.runtime'
    runtime.mkdir(exist_ok=True)
    with (runtime/'bridge.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('Bridge Astrobot khác đang chạy') from exc
        while True:
            try:
                if echo_active():
                    raise RuntimeError('Dịch vụ echo vừa được bật lại; dừng bridge để tránh tranh cổng')
                run_connection(args, model, wake)
            except (OSError, serial.SerialException, TimeoutError, ProtocolError) as exc:
                LOG.warning('Kết nối robot chưa sẵn sàng (%s); thử lại sau 3 giây', type(exc).__name__)
                time.sleep(3)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nĐã dừng Astrobot.')
    except (RuntimeError, FileNotFoundError) as exc:
        raise SystemExit(str(exc))
