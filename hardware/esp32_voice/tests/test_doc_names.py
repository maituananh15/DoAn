import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from doc_names import document_name, name_sources


class DocumentNameTests(unittest.TestCase):
    def test_laws_have_title_number_and_year(self):
        self.assertEqual(document_name('Luật-41-2024-QH15.docx'), 'Luật Bảo hiểm xã hội số 41/2024/QH15')
        self.assertEqual(document_name('Bộ-luật-45-2019-QH14.docx'), 'Bộ luật Lao động số 45/2019/QH14')
        self.assertEqual(document_name('Luật-74-2025-QH15.docx'), 'Luật Việc làm số 74/2025/QH15')
        self.assertEqual(document_name('Luật-113-2025-QH15.docx'), 'Luật Dân số số 113/2025/QH15')
        self.assertEqual(document_name('Luật-84-2015-QH13.doc'), 'Luật An toàn, vệ sinh lao động số 84/2015/QH13')
        # Hồi quy moi9: lời nhắc cấm dấu ngoặc nên Gemini bỏ cả phần "(Văn bản hợp nhất số ...)", mất số hiệu.
        # Tên phải không có ngoặc và giống tên dữ kiện bảo hiểm y tế dùng.
        from bhyt_facts import LAW
        self.assertEqual(document_name('Văn-bản-hợp-nhất-40-VBHN-VPQH.docx'), LAW)
        self.assertNotIn('(', LAW)

    def test_other_documents_built_from_file_name(self):
        self.assertEqual(document_name('Nghị-định-159-2025-NĐ-CP.docx'), 'Nghị định số 159/2025/NĐ-CP')
        self.assertEqual(document_name('Nghị-định-164-2025-NĐ-CP-.docx'), 'Nghị định số 164/2025/NĐ-CP')
        self.assertEqual(document_name('Thông-tư-12-2025-TT-BNV.docx'), 'Thông tư số 12/2025/TT-BNV')
        self.assertEqual(document_name('Quyết-định-2222-QĐ-BHXH.docx'), 'Quyết định số 2222/QĐ-BHXH')
        self.assertEqual(document_name('Công-văn-890-BHXH-QLT.pdf'), 'Công văn số 890/BHXH-QLT')
        self.assertEqual(document_name('Nghị-quyết-78-2025-UBTVQH15.docx'), 'Nghị quyết số 78/2025/UBTVQH15')
        self.assertEqual(document_name('Thông-tư-liên-tịch-11-2014-TTLT-BQP-BNV-BLĐTBXH-BTC.doc'),
                         'Thông tư liên tịch số 11/2014/TTLT-BQP-BNV-BLĐTBXH-BTC')
        self.assertEqual(document_name('Nội-dung-hợp-nhất-Thông-tư-15-2016-TT-BYT.docx'),
                         'Thông tư số 15/2016/TT-BYT (nội dung hợp nhất)')

    def test_unknown_file_name_is_kept_without_extension(self):
        self.assertEqual(document_name('tai-lieu-khac.docx'), 'tai-lieu-khac')

    def test_context_headers_use_document_names(self):
        context = ('Nguồn: Luật-41-2024-QH15.docx | Chương I | Điều 2. Đối tượng\nNội dung A\n\n'
                   '── Nguồn: Nghị-định-159-2025-NĐ-CP.docx | Chưa xác định | Điều 5 ──\nNội dung B')
        named = name_sources(context)
        self.assertIn('Nguồn: Luật Bảo hiểm xã hội số 41/2024/QH15 | Chương I | Điều 2. Đối tượng', named)
        self.assertIn('Nguồn: Nghị định số 159/2025/NĐ-CP | Chưa xác định | Điều 5', named)
        self.assertNotIn('.docx', named)
        self.assertIn('Nội dung A', named)


if __name__ == '__main__':
    unittest.main()
