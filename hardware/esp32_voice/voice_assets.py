"""Chọn đúng bộ giọng nữ mới; thiếu tài nguyên phải dừng."""
from pathlib import Path


def select_assets(model_dir):
    root = Path(model_dir)
    for name in ('config.json', 'model.pth', 'vocab_xtts.json', 'voice_main.pth'):
        if not (root / name).is_file():
            raise FileNotFoundError(f'Thiếu tài nguyên giọng nữ mới: {name}')
    return root / 'vocab_xtts.json', root / 'voice_main.pth'


if __name__ == '__main__':
    import sys
    for asset in select_assets(sys.argv[1]):
        print(asset)
