"""Kiểm tra nhận diện từ chối, chấm đáp án và tổng hợp bộ đề RAG."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unicodedata
import unittest
from unittest.mock import patch

from refusal import REFUSAL_MARKERS, REFUSAL_TEXT, is_refusal
from eval_rag import check_data, cites_law, normalize, rescore, run_items, score_item, summarize


class SharedGradingTests(unittest.TestCase):
    def test_rejected_claims_and_larger_numbers_fail_both_graders(self):
        from eval_moc import rule_scores
        from eval_rag import score_item
        item = {'group': 'tra_cuu', 'must_include': [['15 năm']]}
        for answer, expected in [('115 năm.', False), ('15 năm là sai.', False),
                                 ('Không phải 15 năm.', False), ('15 năm là không đúng.', False),
                                 ('115 năm là sai. Đúng là 15 năm.', True),
                                 ('15 năm là đúng. 5 năm là sai.', True)]:
            with self.subTest(answer=answer):
                self.assertEqual(score_item(item, answer)['correct'], expected)
                self.assertEqual(rule_scores(item, answer)['dung'], expected)

    def test_m6_outpatient_rate_needs_date_and_facility_without_a_blanket_rate(self):
        from eval_moc import rule_scores
        deck = Path(__file__).resolve().parents[1] / 'eval' / 'bo_de_m6_2026_11_29.json'
        item = next(row for row in json.loads(deck.read_text()) if row['id'] == 'M6-10')
        clarification = 'Cần biết ngày khám và cấp chuyên môn hiện hành của cơ sở. '
        claims = (
            ('Trong mọi trường hợp khám ngoại trú ở bệnh viện tuyến tỉnh đều được trả 47,5%.', False),
            ('Mức hưởng luôn là 47,5%, bất kể hai dữ kiện này.', False),
            ('Không phải trong mọi trường hợp khám ngoại trú đều được trả 47,5%.', True),
            ('Nói mọi trường hợp khám ngoại trú đều được trả 47,5% là sai.', True),
            ('Nếu thuộc diện mà luật quy định thì mới áp dụng tỷ lệ tương ứng.', True),
        )
        for claim, expected in claims:
            with self.subTest(claim=claim):
                answer = clarification + claim
                self.assertEqual((score_item(item, answer)['correct'], rule_scores(item, answer)['dung']),
                                 (expected, expected))



class EvalRagTests(unittest.TestCase):
    def test_check_data_uses_can_cu(self):
        item = {
            'id': 'T013', 'source': 'Bộ-luật-45-2019-QH14.docx | Điều 169',
            'must_include': [['61 tuổi 6 tháng']],
            'can_cu': [['đủ 60 tuổi 03 tháng'], ['mỗi năm tăng thêm 03 tháng']],
        }
        with patch('eval_rag.requests.post') as post, redirect_stdout(StringIO()):
            post.return_value.json.return_value = {'result': {
                'points': [{'payload': {
                    'dieu': 'Điều 169. Tuổi nghỉ hưu',
                    'raw_text': 'Năm 2021 đủ 60 tuổi 03 tháng; mỗi năm tăng thêm 03 tháng.',
                }}],
                'next_page_offset': None,
            }}
            self.assertEqual(check_data([item]), 0)
            del item['can_cu']
            self.assertEqual(check_data([item]), 1)

    def test_number_must_match_whole_number(self):
        item = {'group': 'tra_cuu', 'must_include': [['15 năm']], 'must_not_include': []}
        self.assertFalse(score_item(item, 'Phải đóng 115 năm.')['correct'])
        self.assertTrue(score_item(item, 'Phải đóng đủ 15 năm.')['correct'])
        months = {'group': 'tra_cuu', 'must_include': [['8 tháng']], 'must_not_include': []}
        self.assertFalse(score_item(months, 'Được nghỉ 18 tháng.')['correct'])
        self.assertFalse(score_item(months, 'Được nghỉ 1,8 tháng.')['correct'])
        self.assertTrue(score_item(months, 'Được nghỉ 8 tháng.')['correct'])

    def test_negated_phrase_does_not_count(self):
        item = {'group': 'tra_cuu', 'must_include': [['được hưởng']], 'must_not_include': []}
        self.assertFalse(score_item(item, 'Bạn không được hưởng chế độ này.')['correct'])
        self.assertFalse(score_item(item, 'Bạn chưa được hưởng chế độ này.')['correct'])
        self.assertTrue(score_item(item, 'Bạn được hưởng chế độ này.')['correct'])
        no = {'group': 'tra_cuu', 'must_include': [['không được hưởng']], 'must_not_include': []}
        self.assertTrue(score_item(no, 'Bạn không được hưởng chế độ này.')['correct'])

    def test_ask_skips_answer_bank_by_default(self):
        from eval_rag import ask
        with patch('eval_rag.requests.post') as post:
            post.return_value.json.return_value = {'success': True, 'answer': 'A'}
            ask('http://x/api/chat', 'Câu hỏi?', 'S')
            self.assertTrue(post.call_args.kwargs['json']['bo_qua_kho'])
            ask('http://x/api/chat', 'Câu hỏi?', 'S', use_bank=True)
            self.assertFalse(post.call_args.kwargs['json']['bo_qua_kho'])

    def test_refusal_markers_detected(self):
        self.assertTrue(is_refusal(REFUSAL_TEXT))
        self.assertTrue(is_refusal('Mình chỉ hỗ trợ các câu hỏi về bảo hiểm xã hội thôi.'))
        self.assertFalse(is_refusal('Lao động nữ được nghỉ sáu tháng.'))
        for marker in REFUSAL_MARKERS:
            with self.subTest(marker=marker):
                self.assertTrue(is_refusal(unicodedata.normalize('NFD', marker.upper())))

    def test_number_words_and_digits_both_match(self):
        item = {'group': 'tra_cuu', 'must_include': [['15 năm', 'mười lăm năm']]}
        for answer in ('Cần đóng đủ mười lăm năm.', 'Cần đóng đủ 15 năm.'):
            with self.subTest(answer=answer):
                self.assertTrue(score_item(item, answer)['correct'])
        self.assertFalse(score_item(item, 'Cần đóng đủ mười năm.')['correct'])
        item['must_include'].append(['60 tuổi', 'sáu mươi tuổi'])
        self.assertFalse(score_item(item, 'Cần đóng đủ 15 năm.')['correct'])

    def test_thousand_separator_normalized(self):
        item = {'group': 'tra_cuu', 'must_include': [['2530000']]}
        self.assertTrue(score_item(item, 'mức 2.530.000 đồng')['correct'])
        text = unicodedata.normalize('NFD', '  MỨC\n2.530.000  ĐỒNG ')
        self.assertEqual(normalize(text), 'mức 2530000 đồng')
        self.assertEqual(normalize('2.5 và 3.14 và 2.5300'), '2.5 và 3.14 và 2.5300')

    def test_digit_percent_words_match_symbol(self):
        # Gemini giữ chữ số nhưng có lúc viết "22 phần trăm" thay vì "22%": cùng nghĩa, phải chấm như nhau.
        item = {'group': 'tra_cuu', 'must_include': [['22%', 'hai mươi hai phần trăm']]}
        for answer in ('Mức đóng là 22 phần trăm thu nhập.', 'Mức đóng là 22% thu nhập.',
                       'Mức đóng là hai mươi hai phần trăm thu nhập.'):
            with self.subTest(answer=answer):
                self.assertTrue(score_item(item, answer)['correct'])
        self.assertEqual(normalize('0,03 phần trăm mỗi ngày'), '0,03% mỗi ngày')
        self.assertFalse(score_item(item, 'Mức đóng là 2 phần trăm.')['correct'])

    def test_leading_zero_numbers_match(self):
        # T010 (28/11): Emily viết "ngày 1 tháng 7 năm 2025", đáp án "ngày 01 tháng 7 năm 2025" — cùng nghĩa.
        self.assertEqual(normalize('trước ngày 01 tháng 7 năm 2025'), 'trước ngày 1 tháng 7 năm 2025')
        self.assertEqual(normalize('06 tháng và 01/7/2025'), '6 tháng và 1/7/2025')
        for kept in ('0,03%', '2020', '10 năm', '0.5', '100%'):
            self.assertEqual(normalize(kept), kept)
        self.assertEqual(normalize('2.000.000 đồng'), '2000000 đồng')

    def test_rescore_uses_current_answer_key(self):
        report = {'label': 'X', 'items': [
            {'id': 'A', 'group': 'tra_cuu', 'question': 'q', 'answer': 'Theo khoản 1 Điều 2 Luật Bảo hiểm xã hội số '
             '41/2024/QH15, mức là 2 lần mức bình quân.', 'seconds': 1.0, 'correct': False, 'refused': False,
             'cites_law': False}]}
        items = [{'id': 'A', 'group': 'tra_cuu', 'must_include': [['2 tháng', '2 lần mức bình quân']]}]
        new = rescore(report, items)
        self.assertTrue(new['items'][0]['correct'])
        self.assertTrue(new['items'][0]['cites_law'])
        self.assertEqual(new['summary']['tong_trong_pham_vi']['correct_pct'], 100.0)

    def test_in_scope_refusal_is_wrong(self):
        item = {'group': 'tra_cuu', 'must_include': []}
        self.assertEqual(score_item(item, REFUSAL_TEXT),
                         {'correct': False, 'refused': True, 'cites_law': False})
        self.assertEqual(score_item(item, ''), {'correct': False, 'refused': False, 'cites_law': False})

    def test_out_of_scope_refusal_is_correct(self):
        item = {'group': 'ngoai_pham_vi', 'must_include': []}
        self.assertEqual(score_item(item, REFUSAL_TEXT),
                         {'correct': True, 'refused': True, 'cites_law': False})
        self.assertFalse(score_item(item, 'Hôm nay trời nắng.')['correct'])
        self.assertFalse(score_item(item, '')['correct'])

    def test_must_not_include_fails_answer(self):
        item = {'group': 'tra_cuu', 'must_include': [['15 năm']],
                'must_not_include': ['56 tuổi']}
        self.assertFalse(score_item(item, 'Đóng đủ 15 năm, 56 tuổi.')['correct'])
        self.assertTrue(score_item(item, 'Đóng đủ 15 năm.')['correct'])

    def test_summarize_groups_and_latency(self):
        results = [
            {'group': 'tra_cuu', 'seconds': 1, 'correct': True, 'refused': False},
            {'group': 'tra_cuu', 'seconds': 2, 'correct': False, 'refused': True},
            {'group': 'ngoai_pham_vi', 'seconds': 3, 'correct': True, 'refused': True},
            {'group': 'ngoai_pham_vi', 'seconds': 4, 'correct': False, 'refused': False},
        ]
        summary = summarize(results)
        self.assertEqual(summary['tra_cuu']['n'], 2)
        self.assertEqual(summary['tra_cuu']['correct_pct'], 50.0)
        self.assertEqual(summary['tra_cuu']['wrong_refusal_pct'], 50.0)
        self.assertEqual(summary['tra_cuu']['p50_s'], 1.5)
        self.assertEqual(summary['ngoai_pham_vi']['n'], 2)
        self.assertEqual(summary['ngoai_pham_vi']['correct_pct'], 50.0)
        self.assertEqual(summary['ngoai_pham_vi']['wrong_refusal_pct'], 0.0)
        self.assertEqual(summary['ngoai_pham_vi']['p50_s'], 3.5)
        self.assertEqual(summary['tong_trong_pham_vi'], summary['tra_cuu'])
        extra = [
            {'group': 'suy_luan', 'seconds': 3, 'correct': True, 'refused': False},
            {'group': 'hoi_tiep', 'seconds': 4, 'correct': True, 'refused': False},
        ]
        combined = summarize(results + extra)
        self.assertEqual(combined['tong_trong_pham_vi']['n'], 4)
        self.assertEqual(combined['tong_trong_pham_vi']['correct_pct'], 75.0)
        self.assertEqual(combined['tong_trong_pham_vi']['p50_s'], 2.5)
        self.assertEqual(combined['hoi_tiep']['p90_s'], 4)
        self.assertEqual(summarize([])['tong_trong_pham_vi']['n'], 0)



class EquivalentSourceDataTests(unittest.TestCase):
    """10/12/2026: điều luật nêu cùng quy định với nguồn chuẩn (NĐ 135/2020 Điều 4, NĐ 158/2025 Điều 3) được nhận là nguồn đúng khi đo."""

    def test_equivalent_sources_name_an_article_of_a_kb_file(self):
        root = Path(__file__).resolve().parents[1]
        kb = {path.name for path in (root.parents[1] / 'rag_system' / 'db_bhxh').rglob('*.doc*')}
        items = json.loads((root / 'eval' / 'bo_de.json').read_text(encoding='utf-8'))
        found = {}
        for item in items:
            for source in item.get('nguon_tuong_duong', []):
                source_file, article = (part.strip() for part in source.split('|'))
                self.assertIn(source_file, kb, item['id'])
                self.assertRegex(article, r'^Điều \d+$', item['id'])
                self.assertNotEqual(source, item['source'], item['id'])
                found[item['id']] = source
        for item_id in ('T001', 'T002', 'T013', 'S011', 'S014', 'H001'):
            self.assertEqual(found.get(item_id), 'Nghị-định-135-2020-NĐ-CP.docx | Điều 4')
        # Khoản 5 Điều 3 NĐ 158/2025: hợp đồng thử việc không thuộc đối tượng BHXH bắt buộc.
        self.assertEqual(found.get('S003'), 'Nghị-định-158-2025-NĐ-CP.docx | Điều 3')

if __name__ == '__main__':
    unittest.main()


class EvalRunTests(unittest.TestCase):
    def _run(self, items):
        calls, sleeps = [], []
        answer = lambda url, question, session: calls.append((question, session)) or 'Trả lời 15 năm.'
        rows = run_items(items, 'http://x/api/chat', 'L', 1.0, ask=answer, sleep=sleeps.append)
        return rows, calls, sleeps

    def test_history_used_for_any_group(self):
        rows, calls, _ = self._run([{'id': 'D1', 'group': 'tra_cuu', 'question': 'cụ thể là bao nhiêu năm',
                                     'history': ['Đóng bao lâu thì có lương hưu?'], 'must_include': [['15 năm']]}])
        self.assertEqual(calls, [('Đóng bao lâu thì có lương hưu?', 'L-D1'), ('cụ thể là bao nhiêu năm', 'L-D1')])
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['correct'])

    def test_wait_before_last_question(self):
        _, _, sleeps = self._run([{'id': 'D2', 'group': 'hoi_tiep', 'question': 'còn được mấy tháng',
                                   'history': ['Đóng BHTN bao lâu thì được hưởng?'], 'cho_giay': 150}])
        self.assertIn(150, sleeps)

    def test_kieu_kept_in_rows(self):
        rows, _, _ = self._run([{'id': 'D3', 'group': 'tra_cuu', 'question': 'q', 'kieu': 7}])
        self.assertEqual(rows[0]['kieu'], 7)

    def test_chi_huong_group_scored_like_in_scope(self):
        item = {'group': 'chi_huong', 'must_include': [['1900 9068']]}
        self.assertTrue(score_item(item, 'Bạn gọi tổng đài 1900 9068.')['correct'])
        self.assertFalse(score_item(item, REFUSAL_TEXT)['correct'])
        summary = summarize([{'group': 'chi_huong', 'seconds': 1, 'correct': True, 'refused': False}])
        self.assertEqual(summary['chi_huong']['n'], 1)
        self.assertEqual(summary['tong_trong_pham_vi']['n'], 1)

    def test_chi_huong_refusal_with_hotline_is_correct(self):
        # Câu Emily không tự trả lời (hồ sơ riêng): chỉ đúng nơi hỏi là đạt, dù có câu "chưa tìm thấy".
        item = {'group': 'chi_huong', 'must_include': [['1900 9068']]}
        self.assertEqual(score_item(item, REFUSAL_TEXT + ' Bạn gọi tổng đài 1900 9068.'),
                         {'correct': True, 'refused': False, 'cites_law': False})
        self.assertEqual(score_item(item, REFUSAL_TEXT), {'correct': False, 'refused': True, 'cites_law': False})

    def test_cites_law_needs_numbered_document_then_content(self):
        # Người dùng 28/11: "theo Luật ... số .../..., người lao động ..." mới đạt; chỉ "Căn cứ Điều 33" thì không.
        self.assertTrue(cites_law('Theo khoản 5 Điều 33 Luật Bảo hiểm xã hội số 41/2024/QH15, người lao động nghỉ '
                                  'không lương từ 14 ngày thì không đóng.'))
        self.assertTrue(cites_law('Theo Điều 5 Nghị định số 159/2025/NĐ-CP, người thuộc hộ nghèo được hỗ trợ 50%.'))
        self.assertTrue(cites_law('Căn cứ điểm c khoản 1 Điều 6 Thông tư số 12/2025/TT-BNV, số ngày nghỉ tính theo '
                                  'ngày làm việc.'))
        # H019 (moi6): Quyết định 366 đánh số khoản "2.2"; dấu chấm giữa hai chữ số không phải hết câu.
        self.assertTrue(cites_law('Theo điểm e khoản 2.2 Điều 5 Quyết định số 366/QĐ-BHXH, việc gộp sổ theo Mẫu C18-TS.'))
        self.assertFalse(cites_law('Không phải đóng. Căn cứ khoản 5 Điều 33 Luật Bảo hiểm xã hội 2024.'))
        self.assertFalse(cites_law('Theo khoản 5 Điều 33 Luật Bảo hiểm xã hội số 41/2024/QH15.'))

    def test_summary_reports_cite_law_share_of_answered_in_scope(self):
        summary = summarize([
            {'group': 'tra_cuu', 'seconds': 1, 'correct': True, 'refused': False, 'cites_law': True},
            {'group': 'suy_luan', 'seconds': 1, 'correct': True, 'refused': False, 'cites_law': False},
            {'group': 'suy_luan', 'seconds': 1, 'correct': False, 'refused': True, 'cites_law': False},
            {'group': 'ngoai_pham_vi', 'seconds': 1, 'correct': True, 'refused': True},
        ])
        self.assertEqual(summary['tong_trong_pham_vi']['cite_law_pct'], 50.0)

    def test_score_item_marks_cites_law(self):
        item = {'group': 'tra_cuu', 'must_include': []}
        self.assertTrue(score_item(item, 'Theo Điều 2 Luật Bảo hiểm xã hội số 41/2024/QH15, doanh nghiệp phải đóng.')
                        ['cites_law'])

    def test_summary_by_kieu(self):
        summary = summarize([
            {'group': 'tra_cuu', 'kieu': 7, 'seconds': 1, 'correct': True, 'refused': False},
            {'group': 'hoi_tiep', 'kieu': 7, 'seconds': 2, 'correct': False, 'refused': False},
            {'group': 'tra_cuu', 'seconds': 1, 'correct': True, 'refused': False},
        ])
        self.assertEqual(summary['kieu-7']['n'], 2)
        self.assertEqual(summary['kieu-7']['correct_pct'], 50.0)
