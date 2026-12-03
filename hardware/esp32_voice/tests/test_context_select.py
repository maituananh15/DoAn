import sys
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_select import diversify, named_sources


TT88 = 'Th\u00f4ng-t\u01b0-88-2025-TT-BCA.docx'
LAW41 = 'Lu\u1eadt-41-2024-QH15.docx'


class ContextSelectTests(unittest.TestCase):
    def chunks(self, sources, processed=False):
        chunks = [SimpleNamespace(source_file=source, chunk_id=i)
                  for i, source in enumerate(sources)]
        if processed:
            return [SimpleNamespace(original=chunk) for chunk in chunks]
        return chunks

    def test_caps_two_chunks_per_source(self):
        for processed in (False, True):
            with self.subTest(processed=processed):
                chunks = self.chunks([TT88] * 6 + [LAW41] * 2, processed)
                self.assertEqual(diversify(chunks, 4, ''),
                                 chunks[:2] + chunks[6:])
                self.assertEqual(len(chunks), 8)

    def test_fills_up_when_not_enough_sources(self):
        chunks = self.chunks([TT88] * 5)
        self.assertEqual(diversify(chunks, 3, ''), chunks[:3])
        self.assertEqual(diversify(chunks, 8, ''), chunks)
        self.assertEqual(diversify(chunks, 0, ''), [])
        self.assertEqual(diversify([], 3, ''), [])
        mixed = self.chunks([TT88] * 4 + [LAW41])
        self.assertEqual(diversify(mixed, 4, ''), mixed[:3] + mixed[4:])

    def test_named_source_is_not_capped(self):
        question = 'Theo Th\u00f4ng t\u01b0 88/2025/TT-BCA th\u00ec...'
        for processed in (False, True):
            with self.subTest(processed=processed):
                chunks = self.chunks([TT88] * 4 + [LAW41], processed)
                self.assertEqual(diversify(chunks, 4, question), chunks[:4])

    def test_named_sources_matches_number_and_year(self):
        source = 'Ngh\u1ecb-\u0111\u1ecbnh-158-2025-N\u0110-CP.docx'
        question = 'Ngh\u1ecb \u0111\u1ecbnh 158/2025 quy \u0111\u1ecbnh g\u00ec'
        for form in ('NFC', 'NFD'):
            with self.subTest(form=form):
                original = unicodedata.normalize(form, source)
                self.assertEqual(
                    named_sources(unicodedata.normalize(form, question),
                                  [original, LAW41, '1158-2025.docx', '158-20250.docx']),
                    {original},
                )
        self.assertEqual(named_sources('158/2024', [source]), set())


if __name__ == '__main__':
    unittest.main()
