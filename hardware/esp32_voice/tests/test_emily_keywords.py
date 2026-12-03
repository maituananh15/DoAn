import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wake_word import MODEL_NAME

MODEL_DIR = Path(__file__).resolve().parents[1] / 'models' / MODEL_NAME


@unittest.skipUnless(MODEL_DIR.is_dir(), 'Thi\u1ebfu th\u01b0 m\u1ee5c model KWS')
class EmilyKeywordTests(unittest.TestCase):
    def test_build_keywords(self):
        import sentencepiece
        from make_emily_keywords import build_keywords
        text = build_keywords(MODEL_DIR)
        lines = text.splitlines()
        self.assertEqual(len(lines), 2)
        tokens = {line.split()[0]
                  for line in (MODEL_DIR / 'tokens.txt').read_text().splitlines()}
        processor = sentencepiece.SentencePieceProcessor(
            model_file=str(MODEL_DIR / 'bpe.model'))
        for line, phrase, tag in zip(
                lines, ('HI EMILY', 'HEY EMILY'), ('@HI_EMILY', '@HEY_EMILY')):
            pieces = line.split()
            self.assertEqual(pieces[-1], tag)
            self.assertTrue(pieces[:-1])
            self.assertTrue(set(pieces[:-1]) <= tokens)
            self.assertEqual(processor.decode(pieces[:-1]), phrase)

    def test_missing_token_is_rejected(self):
        from make_emily_keywords import build_keywords
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(MODEL_DIR / 'bpe.model', root / 'bpe.model')
            (root / 'tokens.txt').write_text('<blk> 0\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                build_keywords(root)


if __name__ == '__main__':
    unittest.main()
