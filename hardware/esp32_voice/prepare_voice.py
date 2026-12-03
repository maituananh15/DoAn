#!/usr/bin/env python3
"""Tạo giọng Emily từ một bản thu giọng mẫu mới.

Chạy bằng môi trường TTS:
  hardware/esp32_voice/.runtime/tts-venv/bin/python hardware/esp32_voice/prepare_voice.py ban_thu.wav --check
  hardware/esp32_voice/.runtime/tts-venv/bin/python hardware/esp32_voice/prepare_voice.py ban_thu.wav

Các bước: kiểm tra chất lượng → vá cắt đỉnh ngắn, bỏ câu cắt đỉnh dài, chuẩn hoá −3 dBFS →
tạo vector giọng XTTS → sao lưu voice_main.pth/voice_main.wav cũ (kèm thời gian) → ghi bản mới.
Sau đó khởi động lại run_tts.sh và start_pc.sh.
"""
import argparse
from datetime import datetime
from pathlib import Path
import shutil
import sys

import wave

import numpy as np

VOICE_DIR = Path(__file__).resolve().parent
ROOT = VOICE_DIR.parents[1]
MODEL_DIR = ROOT / 'tts_system' / 'model'
RUNTIME_MODEL = VOICE_DIR / '.runtime' / 'tts' / 'model'
sys.path.insert(0, str(VOICE_DIR))
from voice_reference import clean_reference, quality_report  # noqa: E402


def read_recording(path):
    """Đọc bản thu thành mono float32. Lỗi được báo bằng ValueError dễ hiểu."""
    try:
        import soundfile as sf
        audio, rate = sf.read(str(path), dtype='float32', always_2d=True)
        return audio.mean(axis=1), rate
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(_format_hint(path)) from exc
    try:
        with wave.open(str(path), 'rb') as file:
            if file.getsampwidth() != 2:
                raise ValueError(_format_hint(path))
            data = np.frombuffer(file.readframes(file.getnframes()), dtype='<i2').astype(np.float32) / 32768
            return data.reshape(-1, file.getnchannels()).mean(axis=1), file.getframerate()
    except (wave.Error, EOFError) as exc:
        raise ValueError(_format_hint(path)) from exc


def _format_hint(path):
    return (f'Không đọc được {path}. Hãy dùng file WAV (hoặc FLAC). Đổi từ m4a/mp3 sang WAV bằng:\n'
            f'  ffmpeg -i "{path}" -ac 1 -ar 24000 ban_thu.wav')


def load_xtts():
    sys.path.insert(0, str(ROOT / 'tts_system'))
    import soundfile as sf
    import torch
    import torchaudio
    from TTS.tts.configs.xtts_config import XttsConfig
    from TTS.tts.models.xtts import Xtts
    import TTS.tts.models.xtts as xtts_module

    def load_audio(path, sampling_rate):
        # torchaudio bản đang cài cần torchcodec để đọc file; soundfile cho kết quả tương đương.
        data, rate = sf.read(path, dtype='float32', always_2d=True)
        audio = torch.from_numpy(data.mean(axis=1))[None]
        if rate != sampling_rate:
            audio = torchaudio.functional.resample(audio, rate, sampling_rate)
        return audio.clamp_(-1, 1)

    xtts_module.load_audio = load_audio
    config = XttsConfig()
    config.load_json(str(RUNTIME_MODEL / 'config.json'))
    model = Xtts.init_from_config(config)
    model.load_checkpoint(config, checkpoint_path=str(RUNTIME_MODEL / 'model.pth'),
                          vocab_path=str(RUNTIME_MODEL / 'vocab_xtts.json'), use_deepspeed=False)
    model.eval()
    return model, config, torch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('recording', type=Path)
    parser.add_argument('--check', action='store_true', help='chỉ kiểm tra chất lượng, không đổi giọng')
    parser.add_argument('--force', action='store_true', help='vẫn tạo giọng dù bản thu có cảnh báo')
    args = parser.parse_args(argv)

    if not args.recording.is_file():
        print(f'Không tìm thấy file {args.recording}. Đặt bản thu vào thư mục dự án '
              f'rồi chạy lại với đúng tên file, ví dụ: prepare_voice.py ~/Downloads/giong_emily.wav --check')
        return 1
    try:
        audio, rate = read_recording(args.recording)
    except ValueError as exc:
        print(exc)
        return 1
    report = quality_report(audio, rate)
    print(f"Lời nói {report['speech_seconds']}s | đỉnh {report['peak_dbfs']} dBFS | "
          f"to hơn nền {report['snr_db']} dB | chỗ cắt đỉnh ngắn sẽ vá: {report['repaired_clips']}")
    for warning in report['warnings']:
        print('CẢNH BÁO:', warning)
    if args.check:
        return 0 if not report['warnings'] else 1
    if report['warnings'] and not args.force:
        print('Dừng lại. Thu lại theo cảnh báo, hoặc thêm --force nếu vẫn muốn dùng.')
        return 1

    cleaned, info = clean_reference(audio, rate)
    print(f"Giữ {info['kept']} câu, bỏ {info['dropped']} câu, còn {info['seconds']}s.")
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    clean_path = MODEL_DIR / f'voice_main_moi_{stamp}.wav'
    import soundfile as sf
    sf.write(str(clean_path), cleaned, rate, subtype='PCM_16')

    model, config, torch = load_xtts()
    with torch.inference_mode():
        latent, speaker = model.get_conditioning_latents(
            audio_path=str(clean_path), gpt_cond_len=config.gpt_cond_len,
            gpt_cond_chunk_len=config.gpt_cond_chunk_len, max_ref_length=config.max_ref_len,
            sound_norm_refs=config.sound_norm_refs)
    for name in ('voice_main.pth', 'voice_main.wav'):
        if (MODEL_DIR / name).exists():
            backup = MODEL_DIR / name.replace('voice_main', f'voice_main_truoc_{stamp}')
            shutil.copy2(MODEL_DIR / name, backup)
            print('Đã sao lưu', backup.name)
    torch.save({'gpt_cond_latent': latent, 'speaker_embedding': speaker}, str(MODEL_DIR / 'voice_main.pth'))
    shutil.copy2(clean_path, MODEL_DIR / 'voice_main.wav')
    print('Đã ghi giọng mới. Khởi động lại run_tts.sh rồi start_pc.sh để dùng.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
