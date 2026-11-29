"""Tầng C: chấm câu trả lời theo 7 tiêu chí câu trả lời mốc (duyệt 29/11/2026)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval_moc import DEFAULT_MOC, chon_moc, default_backends, judge, load_mocs, parse_judge, passes_moc, rule_scores, sample_items, summarize

MOC = ('Theo khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, lương hưu của lao động nam bằng 45% mức bình quân '
       'tiền lương đóng bảo hiểm xã hội khi đủ 20 năm đóng, mỗi năm đóng thêm được cộng 2%, tối đa 75%. Như vậy, với '
       '22 năm đã đóng, anh được 49%. Anh có làm nghề nặng nhọc, độc hại không?')
ITEM = {'id': 'X1', 'group': 'suy_luan', 'chu_de': 'huu_tri', 'question': 'anh 58 tuổi đóng 22 năm lương hưu bao nhiêu %',
        'phai_co': [['49%']], 'khong_duoc_co': []}


class RuleScoreTests(unittest.TestCase):
    def test_moc_answer_passes_every_rule(self):
        scores = rule_scores(ITEM, MOC)
        for key in ('dung', 'mo_dau_luat', 'nhu_vay', 'ngan', 'khong_markdown', 'hoi_lai_toi_da_1'):
            self.assertTrue(scores[key], key)

    def test_list_and_late_citation_fail(self):
        answer = '1. Được 49%.\n2. Căn cứ Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15.'
        scores = rule_scores(ITEM, answer)
        self.assertFalse(scores['mo_dau_luat'])
        self.assertFalse(scores['khong_markdown'])
        self.assertFalse(scores['nhu_vay'])

    def test_missing_number_is_wrong(self):
        self.assertFalse(rule_scores(ITEM, MOC.replace('49%', '47%'))['dung'])

    def test_bo_de_items_use_must_include(self):
        item = {'id': 'T1', 'group': 'tra_cuu', 'question': 'q', 'must_include': [['49%']], 'must_not_include': []}
        self.assertTrue(rule_scores(item, MOC)['dung'])

    def test_out_of_scope_must_refuse(self):
        item = {'id': 'N1', 'group': 'ngoai_pham_vi', 'question': 'giá vàng hôm nay'}
        self.assertTrue(rule_scores(item, 'Mình chỉ hỗ trợ các câu hỏi về bảo hiểm xã hội thôi.')['dung'])
        self.assertFalse(rule_scores(item, MOC)['dung'])

    def test_long_answer_fails_length(self):
        self.assertFalse(rule_scores(ITEM, MOC + ' Thêm.' * 140)['ngan'])


class JudgeTests(unittest.TestCase):
    def test_parse_judge_from_fenced_json(self):
        text = 'Kết quả:\n```json\n{"thang": 2, "hoan_canh": 1, "gon": 0, "sai_bia": 2, "thieu": "x"}\n```'
        self.assertEqual(parse_judge(text)['hoan_canh'], 1)
        self.assertIsNone(parse_judge('không có json'))

    def test_judge_falls_back_to_next_backend(self):
        calls = []

        def broken(prompt):
            calls.append('a')
            raise RuntimeError('429')

        def working(prompt):
            calls.append('b')
            return json.dumps({'thang': 2, 'hoan_canh': 2, 'gon': 2, 'sai_bia': 2, 'thieu': ''})

        result = judge(ITEM, MOC, backends=[('a', broken), ('b', working)])
        self.assertEqual(calls, ['a', 'b'])
        self.assertEqual(result['giam_khao'], 'b')
        self.assertEqual(result['gon'], 2)

    def test_judge_server_comes_from_environment(self):
        # Giám khảo chat kiểu OpenAI đặt qua biến môi trường; khóa Gemini chỉ thêm khi bật --gemini-judge.
        from unittest.mock import patch
        with patch.dict('os.environ', {'MOC_JUDGE_URL': 'http://127.0.0.1:9/v1/chat/completions',
                                       'MOC_JUDGE_MODEL': 'giam-khao', 'MOC_JUDGE_KEY': 'k'}):
            self.assertEqual([name for name, _ in default_backends()], ['giam-khao'])
            with patch('eval_moc._load_env', return_value={'GEMINI_API_KEY': 'a'}):
                self.assertEqual(len(default_backends(gemini=True)), 2)

    def test_gemini_judges_when_no_judge_server(self):
        from unittest.mock import patch
        with patch.dict('os.environ', {}, clear=True), \
                patch('eval_moc._load_env', return_value={'GEMINI_API_KEY': 'a', 'GEMINI_API_KEY_2': 'b'}):
            self.assertEqual([name for name, _ in default_backends()], ['gemini-khoa-2', 'gemini-khoa-1'])

    def test_judge_none_when_all_backends_fail(self):
        def broken(prompt):
            raise RuntimeError('x')
        self.assertIsNone(judge(ITEM, MOC, backends=[('a', broken)]))


class ConciseRuleTests(unittest.TestCase):
    """29/11: trả lời đúng điều được hỏi rồi kết thúc bằng một câu hỏi lại (dữ kiện thiếu hoặc muốn biết thêm)."""

    def test_ends_with_one_question(self):
        self.assertTrue(rule_scores(ITEM, MOC)['ket_cau_hoi'])
        self.assertFalse(rule_scores(ITEM, MOC.replace(' Anh có làm nghề nặng nhọc, độc hại không?', ''))['ket_cau_hoi'])
        self.assertFalse(rule_scores(ITEM, 'Bạn bao nhiêu tuổi? ' + MOC)['ket_cau_hoi'])

    def test_judge_asks_for_concise_not_follow_ups(self):
        from eval_moc import JUDGE_KEYS, JUDGE_PROMPT
        self.assertIn('gon', JUDGE_KEYS)
        self.assertNotIn('hoi_tiep', JUDGE_KEYS)
        self.assertNotIn('sẽ hỏi tiếp', JUDGE_PROMPT)

    def test_reference_answers_end_with_question(self):
        for moc in load_mocs():
            with self.subTest(moc=moc['id']):
                self.assertTrue(moc['tra_loi'].rstrip().endswith('?'))
                self.assertEqual(moc['tra_loi'].count('?'), 1)


class ChooseMocTests(unittest.TestCase):
    def test_picks_reference_of_same_topic(self):
        mocs = load_mocs()
        self.assertEqual(len(mocs), 10)
        self.assertIn('sinh mổ', chon_moc('vợ mình đẻ mổ thì chồng nghỉ mấy ngày có tiền không', mocs))
        self.assertIn('Luật Việc làm', chon_moc('nghỉ việc rồi lãnh trợ cấp thất nghiệp được mấy tháng', mocs))

    def test_falls_back_to_default(self):
        self.assertEqual(chon_moc('bất kỳ', []), DEFAULT_MOC)


class MocAndSummaryTests(unittest.TestCase):
    def test_passes_moc_needs_rules_and_judge(self):
        rules = rule_scores(ITEM, MOC)
        good = {'thang': 2, 'hoan_canh': 2, 'gon': 2, 'sai_bia': 2}
        self.assertTrue(passes_moc(ITEM, rules, good))
        # 29/11: người dùng chỉ muốn phần luật liên quan điều được hỏi; nói thêm điều không hỏi là chưa đạt.
        self.assertFalse(passes_moc(ITEM, rules, {**good, 'gon': 1}))
        self.assertFalse(passes_moc(ITEM, {**rules, 'ket_cau_hoi': False}, good))
        self.assertFalse(passes_moc(ITEM, rules, {**good, 'thang': 1}))
        self.assertFalse(passes_moc(ITEM, rules, {**good, 'sai_bia': 1}))
        self.assertFalse(passes_moc(ITEM, {**rules, 'dung': False}, good))
        # Chưa chấm được bằng mô hình thì không tính là đạt mốc.
        self.assertFalse(passes_moc(ITEM, rules, None))

    def test_sample_is_stratified_and_repeatable(self):
        items = [{'id': f'{t}{i}', 'chu_de': t, 'question': 'q'} for t in 'ab' for i in range(50)] + \
                [{'id': f'c{i}', 'chu_de': 'c', 'question': 'q'} for i in range(4)]
        first = sample_items(items, 30, seed=1)
        self.assertEqual([row['id'] for row in first], [row['id'] for row in sample_items(items, 30, seed=1)])
        topics = [row['chu_de'] for row in first]
        self.assertEqual(len(first), 30)
        self.assertEqual(topics.count('c'), 4)
        self.assertGreaterEqual(min(topics.count('a'), topics.count('b')), 12)

    def test_summary_by_topic(self):
        rows = [{'chu_de': 'a', 'dung': True, 'dat_moc': True, 'seconds': 2.0},
                {'chu_de': 'a', 'dung': False, 'dat_moc': False, 'seconds': 4.0}]
        summary = summarize(rows)
        self.assertEqual(summary['a']['n'], 2)
        self.assertEqual(summary['a']['dung_pct'], 50.0)
        self.assertEqual(summary['tong']['dat_moc_pct'], 50.0)


class ListenableRuleTests(unittest.TestCase):
    """29/11: câu trả lời được đọc cho người nghe; câu dài quá 35 từ hoặc có ngoặc là khó nghe."""

    def test_short_sentences_pass(self):
        rules = rule_scores(ITEM, 'Theo khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, nam đóng 20 năm được 45%. '
                                  'Như vậy, bạn được 49%. Bạn muốn biết thêm gì không?')
        self.assertTrue(rules['de_nghe'])
        self.assertEqual(rules['cau_dai_nhat'], 12)

    def test_long_sentence_or_brackets_fail(self):
        long = 'Như vậy, ' + ' '.join(['từ'] * 40) + '. Bạn muốn biết thêm gì không?'
        self.assertFalse(rule_scores(ITEM, long)['de_nghe'])
        self.assertFalse(rule_scores(ITEM, 'Như vậy, bạn được 49% (khi đủ tuổi). Bạn muốn biết thêm gì không?')['de_nghe'])

    def test_measured_as_spoken_with_citation_break(self):
        # Robot ngắt sau số hiệu (speech_text.split_citation_lead) nên đo theo câu khi đọc.
        answer = ('Theo điểm c khoản 2 Điều 53 Luật Bảo hiểm xã hội số 41/2024/QH15, lao động nam đang tham gia bảo '
                  'hiểm xã hội bắt buộc khi vợ sinh đôi được nghỉ 10 ngày làm việc. Bạn muốn biết thêm gì không?')
        self.assertEqual(rule_scores(ITEM, answer)['cau_dai_nhat'], 22)

    def test_summary_reports_listenable(self):
        from eval_moc import summarize
        row = {'seconds': 1, 'dung': True, 'dat_moc': True, 'de_nghe': False, 'cau_dai_nhat': 40, 'chu_de': 'x'}
        self.assertEqual(summarize([row])['tong']['de_nghe_pct'], 0.0)


if __name__ == '__main__':
    unittest.main()
