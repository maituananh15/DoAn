import sys
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_select import diversify, named_sources


TT88 = 'Th\u00f4ng-t\u01b0-88-2025-TT-BCA.docx'
LAW41 = 'Lu\u1eadt-41-2024-QH15.docx'
OTHER = 'Ngh\u1ecb-\u0111\u1ecbnh-158-2025-N\u0110-CP.docx'


class ContextSelectTests(unittest.TestCase):
    def chunks(self, sources, processed=False, articles=None):
        articles = articles or [f'Điều {i + 1}. Tên' for i in range(len(sources))]
        chunks = [SimpleNamespace(source_file=source, chunk_id=i, dieu=article)
                  for i, (source, article) in enumerate(zip(sources, articles))]
        if processed:
            return [SimpleNamespace(original=chunk) for chunk in chunks]
        return chunks

    def test_caps_three_chunks_per_source(self):
        # TT 88/2025/TT-BCA (công an) không được chiếm hết ngữ cảnh câu hỏi chung.
        for processed in (False, True):
            with self.subTest(processed=processed):
                chunks = self.chunks([TT88] * 6 + [LAW41] * 2 + [OTHER], processed)
                self.assertEqual(diversify(chunks, 5, ''),
                                 chunks[:3] + chunks[6:8])

    def test_main_law_keeps_a_third_article(self):
        # T019: Điều 50 Luật 41 là đoạn thứ ba của luật này; giới hạn 2 đoạn/văn bản cũ làm mất nó.
        chunks = self.chunks([LAW41, LAW41, LAW41, TT88, OTHER],
                             articles=['Điều 94. A', 'Điều 55. B', 'Điều 50. C', 'Điều 5. D', 'Điều 1. E'])
        self.assertEqual(diversify(chunks, 4, ''), chunks[:4])

    def test_caps_two_chunks_per_article(self):
        chunks = self.chunks([LAW41] * 4 + [TT88],
                             articles=['Điều 21. A'] * 3 + ['Điều 22. B', 'Điều 5. C'])
        self.assertEqual(diversify(chunks, 4, ''), chunks[:2] + chunks[3:])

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
