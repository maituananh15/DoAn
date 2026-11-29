#!/usr/bin/env python3
"""Tải model công khai vào thư mục bị Git ignore; tạo từ khóa tên riêng."""
import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import sentencepiece as spm
from wake_word import MODEL_NAME

ROOT = Path(__file__).resolve().parent
URL = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/{MODEL_NAME}.tar.bz2'
# Digest của bản tải đã kiểm tra trong lần triển khai; chống archive bị đổi ngoài ý muốn.
SHA256 = 'f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a'


def main():
    models = ROOT/'models'
    models.mkdir(exist_ok=True)
    target = models/MODEL_NAME
    if not (target/'bpe.model').is_file():
        print('Đang tải model dò từ gọi (~17 MB)...', flush=True)
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp)/'model.tar.bz2'
            urllib.request.urlretrieve(URL, archive)
            if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
                raise RuntimeError('Digest model không khớp; chưa giải nén')
            with tarfile.open(archive) as tar:
                tar.extractall(temp, filter='data')
            shutil.move(str(Path(temp)/MODEL_NAME), target)
    processor = spm.SentencePieceProcessor(model_file=str(target/'bpe.model'))
    known = {line.rsplit(' ', 1)[0] for line in (target/'tokens.txt').read_text().splitlines()}
    lines = []
    # Từ gọi ngắn do người dùng yêu cầu đổi sau thử nghiệm tên riêng.
    for phrase in ['HEY ROBOT']:
        pieces = processor.encode(phrase, out_type=str)
        if not pieces or any(piece not in known for piece in pieces):
            raise ValueError('Không mã hóa được Hey Robot bằng model hiện tại')
        lines.append(' '.join(pieces) + ' @HEY_ROBOT')
    (target/'astrobot-keywords.txt').write_text('\n'.join(lines)+'\n')
    print('Đã chuẩn bị keyword Hey Robot. Cần thử giọng thật để chỉnh độ nhạy.')


if __name__ == '__main__':
    main()
