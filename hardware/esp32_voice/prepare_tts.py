#!/usr/bin/env python3
"""Tách trọng số suy luận từ checkpoint XTTS cục bộ của DoAn, giữ nguyên bản gốc."""
import json
import os
from pathlib import Path
import torch

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parents[1]/'tts_system'/'model'/'model.pth'
DEST = ROOT/'.runtime'/'tts'/'inference.pth'


def main():
    stat = SOURCE.stat()
    fingerprint = {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}
    marker = DEST.with_suffix('.json')
    if DEST.is_file() and marker.is_file() and json.loads(marker.read_text()) == fingerprint:
        print('Đã có trọng số XTTS suy luận.')
        return
    DEST.parent.mkdir(parents=True, exist_ok=True)
    # Checkpoint local đã có từ dự án; mmap tránh nạp optimizer nhiều GB vào RAM.
    checkpoint = torch.load(SOURCE, map_location='cpu', mmap=True, weights_only=False)
    model = checkpoint['model']
    ignored = {'torch_mel_spectrogram_style_encoder', 'torch_mel_spectrogram_dvae', 'dvae'}
    weights = {}
    for key, value in model.items():
        key = key.removeprefix('xtts.')
        if key.split('.')[0] not in ignored:
            weights[key] = value
    if not weights or not all(isinstance(v, torch.Tensor) for v in weights.values()):
        raise ValueError('Checkpoint XTTS không có bộ trọng số tensor hợp lệ')
    temp = DEST.with_suffix('.tmp')
    torch.save({'model': weights}, temp)
    os.replace(temp, DEST)
    marker.write_text(json.dumps(fingerprint))
    print(f'Đã tạo bản suy luận {DEST.stat().st_size // (1024*1024)} MiB; bản gốc giữ nguyên.')


if __name__ == '__main__':
    main()
