#!/usr/bin/env python3
"""Generate Emily wake phrases using the installed KWS vocabulary."""
import argparse
from pathlib import Path

import sentencepiece

from wake_word import MODEL_NAME


def build_keywords(model_dir: Path) -> str:
    processor = sentencepiece.SentencePieceProcessor(
        model_file=str(model_dir / 'bpe.model'))
    tokens = {line.split()[0]
              for line in (model_dir / 'tokens.txt').read_text(encoding='utf-8').splitlines()
              if line.strip()}
    lines = []
    for phrase, label in (('HI EMILY', 'HI_EMILY'), ('HEY EMILY', 'HEY_EMILY')):
        pieces = processor.encode(phrase, out_type=str)
        missing = set(pieces) - tokens
        if missing:
            raise ValueError('Thi\u1ebfu token trong tokens.txt: ' + ', '.join(sorted(missing)))
        lines.append(' '.join(pieces) + ' @' + label)
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description='Tao tu khoa Hi Emily cho KWS.')
    parser.add_argument('model_dir', nargs='?', type=Path,
                        default=Path(__file__).resolve().parent / 'models' / MODEL_NAME)
    args = parser.parse_args()
    keywords = build_keywords(args.model_dir)
    (args.model_dir / 'emily-keywords.txt').write_text(keywords, encoding='utf-8')


if __name__ == '__main__':
    main()
