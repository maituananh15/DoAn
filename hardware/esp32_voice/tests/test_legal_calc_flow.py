"""B6: kiểm từ cổng web/robot qua trích thật với phản hồi Gemini giả."""
import json
import unittest
from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock, patch

from adaptive_rag import AdaptiveRAG
from answer_flow import wrap_answerer
from conversation_memory import ConversationMemory
from refusal import REFUSAL_TEXT
from tests.test_adaptive_rag import FakePre, FakeRetriever, FakePost, FakeGenerator
from tests.test_legal_calc_extract import FakeGemini


YEAR = ('as_of', '2026', 'năm 2026')
SEX = ('sex', 'female', 'nữ')
QUESTION = 'Tuổi nghỉ hưu của lao động nữ năm 2026 là bao nhiêu?'


def extraction(*facts, op='retirement_age'):
    return {'bai_toan': op, 'chu_the': 'self', 'truy_van': ['Tuổi nghỉ hưu trong điều kiện bình thường'],
            'du_kien': [{'ten': key, 'gia_tri_json': json.dumps(value, ensure_ascii=False), 'trich_dan': quote}
                        for key, value, quote in facts]}


class CalcFlowTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.memory = ConversationMemory(clock=lambda: self.now)
        self.llm = FakeGemini(extraction(YEAR, SEX))
        self.gen = FakeGenerator({'level': 'low'}, ['Vợ bạn nghỉ hưu ở tuổi 99 theo Điều 999.'])
        self.engine = AdaptiveRAG(FakePre(), FakeRetriever(), FakePost(), self.gen,
                                  lambda **kw: 'văn bản tìm được', lambda level: nullcontext(),
                                  llm=self.llm, memory=self.memory, today=lambda: date(2026, 12, 10),
                                  calc_mode='on')
        self.ask = wrap_answerer(self.engine.answer, memory=self.memory)

    def test_result_with_grounded_sources_and_no_second_rewrite(self):
        answer = self.ask(QUESTION, 'a')
        self.assertIn('57 tuổi', answer)
        self.assertNotIn('99', answer)
        self.assertNotIn('Vợ bạn', answer)
        self.assertTrue(answer.startswith('Theo '))
        self.assertTrue(answer.endswith('?'))
        self.assertEqual(len(self.llm.calls), 1)
        self.assertEqual(len(self.gen.calls), 1)
        context = self.gen.calls[0][0].context_string
        self.assertIn('57 tuổi', context)
        self.assertIn('điều kiện lao động bình thường', context)
        sources = self.engine.sources()
        self.assertTrue(any('/' in s['van_ban'] and s['dieu'] and s['khoan'] for s in sources))
        self.assertFalse({'source-a', 'source-b'} & {s['van_ban'] for s in sources})

    def test_generator_may_rephrase_a_verified_step_but_cannot_change_the_age(self):
        for wording, accepted in [('Lao động nữ đủ tuổi ở ngưỡng 57 tuổi.', True),
                                  ('Lao động nữ đủ tuổi ở ngưỡng 59 tuổi.', False),
                                  ('Lao động nữ chưa đủ tuổi ở ngưỡng 57 tuổi.', False)]:
            with self.subTest(wording=wording):
                self.gen.tokens = [wording]
                answer = self.ask(QUESTION, wording)
                self.assertEqual('ở ngưỡng' in answer, accepted)
                self.assertIn('57 tuổi', answer)
                self.assertNotIn('59 tuổi', answer)
                self.assertTrue(answer.startswith('Theo '))

    def test_anchored_result_survives_empty_retrieval(self):
        self.engine.retriever = FakeRetriever(0)
        self.assertIn('57 tuổi', self.ask(QUESTION))
        self.assertTrue(self.engine.sources())

    def test_spoken_transition_age_keeps_the_applicable_regime(self):
        from types import SimpleNamespace
        from legal_calc.answer import GroundedAnswer
        from legal_calc.retirement_age import RetirementInput, calculate
        case = RetirementInput(as_of=date(2026, 12, 10), sex='female', voluntary_start=date(2005, 2, 1),
                               voluntary_months=240, elect_normal=False)
        result = calculate(case)
        state = SimpleNamespace(du_kien={'sex': 'female'}, chu_the='self')
        answer = GroundedAnswer(SimpleNamespace(result=result, state=state)).render()
        self.assertIn('theo diện chuyển tiếp', answer)
        self.assertNotIn('điều kiện lao động bình thường', answer)

    def test_rephrase_keeps_the_sources_and_does_not_recalculate(self):
        original = self.ask(QUESTION, 'a')
        sources = self.engine.sources()
        self.assertEqual(self.ask('Bạn nói lại giúp tôi', 'a'), original)
        self.assertEqual(self.engine.sources(), sources)
        self.assertEqual(len(self.llm.calls), 1)

    def test_out_of_scope_turn_without_hits_clears_pending_profile(self):
        self.llm.reply = extraction(YEAR)
        self.gen.tokens = ['Chưa đủ thông tin để xác định tuổi của bạn.']
        self.ask('Tính tuổi nghỉ hưu của tôi năm 2026.', 'a')
        self.assertTrue(self.memory.calc_pending('a'))
        self.engine.retriever = FakeRetriever(0)
        self.llm.reply = extraction(op='none')
        self.ask('Mẫu tờ khai tham gia lấy ở đâu?', 'a')
        self.assertFalse(self.memory.calc_pending('a'))

    def test_follow_up_keeps_raw_evidence_and_one_question(self):
        self.llm.reply = extraction(YEAR)
        first = 'Tính tuổi nghỉ hưu của tôi năm 2026.'
        self.gen.tokens = ['Chưa đủ thông tin để xác định tuổi của bạn.']
        answer = self.ask(first, 'a')
        self.assertEqual(answer.count('?'), 1)
        self.assertIn('nam hay nữ', answer)
        self.assertEqual(len(self.gen.calls), 1)
        self.memory.replace('a', [(first, answer)])
        self.llm.reply = extraction(SEX)
        self.assertIn('57 tuổi', self.ask('Tôi là nữ', 'a'))
        self.assertEqual(len(self.llm.calls), 2)
        self.assertEqual(len(self.gen.calls), 2)
        self.assertIn('ho_so_dang_hoi', json.loads(self.llm.calls[-1]['contents']))

    def test_other_sessions_replaced_history_and_expired_facts(self):
        self.llm.reply = extraction(YEAR)
        self.gen.tokens = ['Cần thêm thông tin.']
        for session in ('a', 'b', 'c'):
            self.ask('Tính tuổi nghỉ hưu của tôi năm 2026.', session)
            self.assertTrue(self.memory.calc_pending(session))
        self.memory.replace('a', [])
        self.llm.reply = extraction(SEX)
        for session in ('a', 'new'):
            self.ask('Tôi là nữ', session)
            self.assertNotIn('ho_so_dang_hoi', json.loads(self.llm.calls[-1]['contents']))
        self.now = 1801
        self.ask('Tôi là nữ', 'b')
        self.assertNotIn('ho_so_dang_hoi', json.loads(self.llm.calls[-1]['contents']))

    def test_plain_web_history_refreshes_on_resend_as_in_legacy(self):
        self.memory.add('web-a', 'Nội dung đã lưu', 'Lời đáp cũ')
        self.now = self.memory.window_s - 1
        self.memory.replace('web-a', [('Nội dung đã lưu', 'Lời đáp cũ')])
        self.now += 2
        self.assertEqual(self.memory.get('web-a'), [('Nội dung đã lưu', 'Lời đáp cũ')])

    def test_rag_fallback_search_preserves_personal_numbers_lost_in_rewrite(self):
        question = 'Tôi là nữ 56 tuổi, đã đóng BHXH 16 năm. Tôi đủ điều kiện nghỉ hưu chưa?'
        self.llm.reply = extraction(op='none')
        self.llm.reply['truy_van'] = ['Điều kiện hưởng lương hưu', 'Tuổi nghỉ hưu của nữ', 'Thời gian đóng']
        self.ask(question)
        queries = self.engine.last_plan.queries
        self.assertIn('56 tuổi', queries[0])
        self.assertIn('16 năm', queries[0])
        self.engine.calc_mode = 'legacy'
        self.ask(question, 'legacy')
        self.assertEqual(queries, self.engine.last_plan.queries)
        self.assertEqual(len(self.llm.calls), 1)

    def test_lump_sum_discards_unknown_reason_and_keeps_queries(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('claim_reason', 'settle_abroad', 'ra nước ngoài định cư'), op='lump_sum')
        self.llm.reply.update(muc_tieu='eligibility', truy_van=['Ra nước ngoài định cư có được nhận BHXH một lần?'])
        result = extract_turn('Tôi ra nước ngoài định cư, có thuộc diện nhận BHXH một lần?', self.llm, history=[])
        self.assertEqual(result.status, 'need_input')
        self.assertEqual(result.rejected_fields, ('claim_reason',))
        self.assertNotIn('claim_reason', result.state.du_kien)
        self.assertEqual(result.queries, tuple(self.llm.reply['truy_van']))

    def test_plain_search_keeps_the_beneficiary_when_the_rewrite_only_names_the_facility(self):
        self.llm.reply = extraction(op='none')
        self.llm.reply['truy_van'] = ['Khám ngoại trú không đúng tuyến tỉnh được thanh toán thế nào?']
        self.ask('Tôi hưởng lương hưu, đi khám ngoại trú trái tuyến tỉnh thì được thanh toán thế nào?')
        self.assertTrue(any('hưởng lương hưu' in q for q in self.engine.last_plan.queries))
        self.assertEqual(len(self.llm.calls), 1)

    def test_late_turn_cannot_overwrite_newer_state_or_web_reset(self):
        first, _, _ = self.memory.begin_calc('a')
        second, _, _ = self.memory.begin_calc('a')
        self.memory.finish_calc('a', second, 'sau', 'đáp sau', None)
        self.memory.finish_calc('a', first, 'trước', 'đáp trước', None)
        self.assertEqual(self.memory.get('a'), [('sau', 'đáp sau')])
        token, _, _ = self.memory.begin_calc('a')
        self.memory.replace('a', [])
        self.memory.finish_calc('a', token, 'trễ', 'đáp trễ', None)
        self.assertEqual(self.memory.get('a'), [])

    def test_none_or_broken_extraction_uses_same_context_as_legacy(self):
        self.gen.tokens = ['Văn bản trả lời câu hỏi.']
        self.engine.calc_mode = 'legacy'
        legacy = self.ask(QUESTION, 'legacy')
        context = self.gen.calls[-1][0].context_string
        self.assertIn('57 tuổi', context)
        self.engine.calc_mode = 'on'
        for reply in (TimeoutError(), '{', extraction(op='none')):
            with self.subTest(reply=reply):
                self.llm.reply = reply
                self.assertEqual(self.ask(QUESTION, str(reply)), legacy)
                self.assertEqual(self.gen.calls[-1][0].context_string, context)

    def test_retry_does_not_repeat_extraction(self):
        self.llm.reply = extraction(op='none')
        self.gen.tokens = [REFUSAL_TEXT]
        self.engine.post.process = Mock(wraps=self.engine.post.process)
        original = self.engine.post.process.side_effect or self.engine.post.process._mock_wraps
        def high_scores(**kw):
            result = original(**kw)
            for c in result.chunks:
                c.original.rerank_score = 1
            return result
        self.engine.post.process.side_effect = high_scores
        self.ask('Tuổi nghỉ hưu?')
        self.assertEqual(len(self.llm.calls), 1)
        self.assertEqual(len(self.gen.calls), 2)

    def test_off_does_not_insert_old_facts_or_append_results(self):
        self.engine.calc_mode = 'off'
        self.gen.tokens = ['Theo tài liệu, đây là câu trả lời.']
        with patch.object(self.engine, '_fact_slots', side_effect=AssertionError), \
                patch('adaptive_rag.pension_projection_results', side_effect=AssertionError):
            self.assertEqual(self.ask(QUESTION), self.gen.tokens[0])
        self.assertEqual(self.llm.calls, [])
        self.assertEqual(self.gen.calls[0][0].context_string, 'văn bản tìm được')

    def test_static_greeting_skips_extraction(self):
        self.ask('Xin chào Emily')
        self.assertEqual(self.llm.calls, [])
        self.assertEqual(self.gen.calls, [])

    def test_current_schedule_uses_reference_date_without_inventing_an_event(self):
        self.llm.reply = extraction(SEX)
        self.assertIn('57 tuổi', self.ask('Tuổi nghỉ hưu của lao động nữ hiện nay là bao nhiêu?', 'a'))
        self.assertNotIn('57 tuổi', self.ask('Tuổi nghỉ hưu của lao động nữ năm 2020 là bao nhiêu?', 'b'))

    def test_none_returns_to_semantic_bank_for_general_lookup(self):
        from answer_bank import Hit
        self.llm.reply = extraction(op='none')
        bank = Mock()
        bank.lookup.return_value = Hit('kho1', 'Câu đã duyệt.', .98)
        ask = wrap_answerer(self.engine.answer, bank=bank, memory=self.memory)
        self.assertEqual(ask(QUESTION, 'a'), 'Câu đã duyệt.')
        bank.lookup.assert_called_once()
        self.assertEqual(len(self.llm.calls), 1)
        self.assertEqual(self.gen.calls, [])

    def test_no_authority_never_prescribes_partial_values(self):
        self.llm.reply = extraction(('period', '2026-12', 'Tháng 12/2026'), ('kind', 'voluntary', 'tự nguyện'),
                                    ('chosen_income', 5_000_000, '5 triệu'), ('mode', 'gross', 'Mức đóng trước hỗ trợ'),
                                    op='contributions')
        self.gen.tokens = ['Quy định trong tài liệu.']
        q = 'Tháng 12/2026 tôi đóng tự nguyện theo thu nhập 5 triệu. Mức đóng trước hỗ trợ là bao nhiêu?'
        self.assertEqual(self.ask(q), self.gen.tokens[0])
        self.assertEqual(self.gen.calls[0][0].context_string, 'văn bản tìm được')
        self.assertEqual(len(self.llm.calls), 1)

    def test_rule_lookup_does_not_open_personal_filing_deadline(self):
        from legal_calc.extract import extract_turn
        reply = extraction(op='unemployment')
        reply.update(muc_tieu='quy_dinh', truy_van=['Thời hạn nộp hồ sơ hưởng trợ cấp thất nghiệp'])
        self.llm.reply = reply
        result = extract_turn('Tôi phải nộp hồ sơ trong bao lâu kể từ khi nghỉ?', self.llm, history=[])
        self.assertEqual(result.status, 'none')
        self.assertIsNone(result.state)
        self.assertEqual(result.queries, tuple(reply['truy_van']))

    def test_rule_duration_and_personal_calendar_deadline_are_different_outputs(self):
        from legal_calc.extract import extract_turn
        cases = [('quy_tac', 'Thời hạn nộp kể từ khi nghỉ là bao lâu?', 'none'),
                 ('ho_so', 'Hạn chót của hồ sơ của tôi là ngày nào?', 'need_input')]
        for use, question, status in cases:
            with self.subTest(use=use):
                self.llm.reply = extraction(op='unemployment')
                self.llm.reply.update(muc_tieu='deadline', dang_ket_qua=use)
                result = extract_turn(question, self.llm, history=[])
                self.assertEqual(result.status, status)

    def test_unlabelled_contributions_are_not_saved_as_compulsory(self):
        self.llm.reply = extraction(('compulsory_months', 174, '14,5 năm BHXH'), op='pension_shortfall')
        self.llm.reply['muc_tieu'] = 'shortfall'
        answer = self.ask('Tôi đã có 14,5 năm BHXH, muốn hưởng lương hưu thì còn thiếu bao lâu?', 'a')
        self.assertIn('6 tháng', answer)
        _, _, profile = self.memory.begin_calc('a')
        self.assertEqual(profile.du_kien['total_months'], 174)
        self.assertNotIn('compulsory_months', profile.du_kien)

    def test_current_age_does_not_establish_an_age_at_retirement(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('age_at_retirement_months', 696, '58 tuổi'), op='pension')
        self.llm.reply['muc_tieu'] = 'rate'
        for question, expected in (
            ('Tôi năm nay 58 tuổi, sau này lương hưu bao nhiêu phần trăm?', None),
            ('Khi nghỉ hưu, tôi đủ 58 tuổi. Tôi muốn tính tỷ lệ.', 696),
            ('Tôi đủ 58 tuổi khi nghỉ hưu, muốn tính tỷ lệ.', 696),
        ):
            with self.subTest(question=question):
                state = extract_turn(question, self.llm, history=[]).state
                self.assertEqual(state.du_kien.get('age_at_retirement_months'), expected)

    def test_future_pension_question_does_not_identify_a_contribution_scheme(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('compulsory_months', 264, '22 năm'), op='pension')
        self.llm.reply['muc_tieu'] = 'rate'
        for scheme, field in (('', 'total_months'), (' bắt buộc', 'compulsory_months')):
            question = f'Tôi đóng BHXH{scheme} được 22 năm thì sau này lương hưu bao nhiêu phần trăm?'
            with self.subTest(scheme=scheme):
                state = extract_turn(question, self.llm, history=[]).state
                self.assertEqual(state.du_kien.get(field), 264)
                if not scheme:
                    self.assertNotIn('compulsory_months', state.du_kien)

    def test_payment_for_one_period_does_not_establish_a_career_or_a_scheme(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('compulsory_months', 120, '10 năm'), op='pension')
        self.llm.reply['muc_tieu'] = 'rate'
        for question in ('Tôi đóng BHXH 10 năm trước 2014, hưởng lương hưu thế nào?',
                         'Sau năm 2014, tôi đóng BHXH 10 năm, lương hưu thế nào?',
                         'Sau này tôi dự định đóng BHXH 10 năm, tỷ lệ sẽ là bao nhiêu?'):
            with self.subTest(question=question):
                state = extract_turn(question, self.llm, history=[]).state
                self.assertNotIn('total_months', state.du_kien)
                self.assertNotIn('compulsory_months', state.du_kien)

    def test_wifes_birth_can_confirm_the_fathers_role_in_his_own_leave_request(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('role', 'father', 'Vợ tôi sinh'), op='maternity')
        self.llm.reply['muc_tieu'] = 'leave'
        for question, expected in (
            ('Vợ tôi sinh thường, tôi được nghỉ mấy ngày?', 'father'),
            ('Vợ tôi sinh thường, vợ tôi được nghỉ mấy ngày?', None),
        ):
            with self.subTest(question=question):
                state = extract_turn(question, self.llm, history=[]).state
                self.assertEqual(state.du_kien.get('role'), expected)

    def test_repeated_single_salary_prompts_for_the_contribution_months(self):
        self.llm.reply = extraction(('insured_wages', [8000000] * 6, 'lương đóng 8 triệu'), op='maternity')
        self.llm.reply['muc_tieu'] = 'amount'
        answer = self.ask('Em lương đóng 8 triệu, nghỉ sinh mỗi tháng được bao nhiêu?', 'default')
        self.assertIn('từng tháng', answer.casefold())
        self.assertEqual(answer.count('?'), 1)
        _, _, first = self.memory.begin_calc('default')
        self.assertNotIn('insured_wages', first.du_kien)
        self.llm.reply = extraction(('avg_insured_wage', 7500000, 'bình quân 7,5 triệu'), op='maternity')
        self.llm.reply['muc_tieu'] = 'amount'
        self.ask('Mức bình quân 7,5 triệu.', 'default')
        _, _, updated = self.memory.begin_calc('default')
        self.assertEqual(updated.du_kien.get('avg_insured_wage'), 7500000)
        self.assertNotIn('insured_wages', updated.unconfirmed)

    def test_follow_up_treats_schedule_as_requested_output_and_keeps_year(self):
        self.ask(QUESTION, 'a')
        self.llm.reply = extraction(('sex', 'male', 'nam'), ('mode', 'schedule', 'Tuổi nghỉ hưu'))
        self.llm.reply['muc_tieu'] = 'schedule'
        self.assertIn('61 tuổi 6 tháng', self.ask('Còn lao động nam thì sao?', 'a'))
        self.assertEqual(len(self.llm.calls), 2)

    def test_eligibility_clarification_gives_anchored_age_threshold(self):
        self.gen.tokens = ['Cần thêm dữ kiện.']
        self.llm.reply = extraction(('sex', 'male', 'nam'), ('as_of', '2026', 'năm 2026'),
                                    ('birth', '1965', '61 tuổi năm 2026'), ('mode', 'eligibility', 'nghỉ hưu được chưa'))
        answer = self.ask('Tôi nam 61 tuổi năm 2026 đã nghỉ hưu được chưa?', 'a')
        self.assertIn('61 tuổi 6 tháng', answer)
        self.assertIn('điều kiện lao động bình thường', answer)
        self.assertIn('sinh', answer)
        self.assertEqual(answer.count('?'), 1)
        self.assertTrue(self.engine.sources())
        self.assertEqual(len(self.gen.calls), 1)

    def test_age_at_an_unspecified_day_in_the_year_also_explains_the_threshold(self):
        self.llm.reply = extraction(('sex', 'male', 'nam'), ('age_months', 732, '61 tuổi'),
                                    ('as_of', '2026', 'năm 2026'))
        self.llm.reply['muc_tieu'] = 'eligibility'
        answer = self.ask('Tôi nam 61 tuổi năm 2026 đã nghỉ hưu được chưa?')
        self.assertIn('61 tuổi 6 tháng', answer)
        self.assertEqual(answer.count('?'), 1)
        self.assertRegex(answer, r'^Theo .*Điều 4 .*135/2020/NĐ-CP')

    def test_failed_extraction_uses_same_follow_up_rewrite_as_legacy(self):
        self.memory.add('a', 'Mức hưởng BHYT khi cấp cứu?', 'Câu trước.')
        self.llm.reply = TimeoutError()
        self.gen.tokens = ['Theo văn bản, được hưởng theo thẻ.']
        with patch('adaptive_rag.rewrite', wraps=__import__('query_rewriter').rewrite) as rewrite:
            self.ask('Còn nếu khám ở nơi khác thì sao?', 'a')
        rewrite.assert_called_once()
        self.assertIs(rewrite.call_args.args[2], self.llm)
        self.assertIn('cấp cứu', self.gen.calls[-1][0].query)

    def test_follow_up_generation_keeps_the_question_the_rewrite_omitted(self):
        self.memory.add('a', 'Có thẻ BHYT, khám đúng nơi đăng ký thì được hưởng thế nào?', 'Câu trước.')
        self.llm.reply = extraction(op='none')
        self.llm.reply['truy_van'] = ['Thủ tục khám cấp cứu khác nơi đăng ký']
        self.gen.tokens = ['Theo văn bản, được hưởng theo thẻ.']
        self.ask('Vậy nếu cấp cứu ở nơi khác thì sao?', 'a')
        prompt_question = self.gen.calls[-1][0].query
        self.assertIn('được hưởng thế nào', prompt_question)
        self.assertIn('cấp cứu ở nơi khác', prompt_question)
        self.assertTrue(any('được hưởng thế nào' in q and 'cấp cứu ở nơi khác' in q
                            for q in self.engine.last_plan.queries))

    def test_father_asking_for_his_own_leave_keeps_wifes_birth_but_not_her_wage(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('event_date', '2026-06-30', 'ngày 30/6/2026'),
                                    ('avg_insured_wage', 8000000, 'bình quân lương 8 triệu'),
                                    ('children_this_birth', 2, 'sinh đôi'), op='maternity')
        self.llm.reply.update(muc_tieu='leave', chu_the='husband')
        state = extract_turn('Vợ tôi sinh đôi ngày 30/6/2026, bình quân lương 8 triệu. Tôi được nghỉ mấy ngày?',
                             self.llm, history=[]).state
        self.assertIsNotNone(state)
        self.assertEqual(state.chu_the, 'self')
        self.assertEqual(state.du_kien.get('event_date'), date(2026, 6, 30))
        self.assertEqual(state.du_kien.get('children_this_birth'), 2)
        self.assertNotIn('avg_insured_wage', state.du_kien)

    def test_invalid_calculator_field_keeps_valid_retrieval_queries(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('kind', 'unknown', 'ốm thông thường'), op='sickness')
        self.llm.reply['truy_van'] = ['Số ngày nghỉ ốm thông thường trong năm']
        r = extract_turn('Nghỉ ốm thông thường tối đa bao lâu?', self.llm, history=[])
        self.assertEqual(r.status, 'need_input')
        self.assertEqual(r.rejected_fields, ('kind',))
        self.assertNotIn('kind', r.state.du_kien)
        self.assertEqual(r.queries, tuple(self.llm.reply['truy_van']))

    def test_current_shortfall_uses_total_even_when_the_scheme_does_not_affect_it(self):
        self.llm.reply = extraction(('total_months', 174.0, '14,5 năm BHXH'), op='pension_shortfall')
        self.llm.reply['muc_tieu'] = 'shortfall'
        answer = self.ask('Tôi đã có 14,5 năm BHXH, muốn hưởng lương hưu thì còn thiếu bao lâu?', 'a')
        self.assertIn('6 tháng', answer)
        self.assertTrue(self.engine.sources())
        self.assertNotIn('6 tháng', self.ask('Năm 2020 tôi có 14,5 năm BHXH, lúc đó còn thiếu bao lâu?', 'b'))

    def test_conditional_rate_uses_confirmed_total_without_inventing_a_scheme(self):
        self.llm.reply = extraction(('total_months', 204, 'đóng 17 năm'), ('sex', 'male', 'nam'), op='pension')
        self.llm.reply['muc_tieu'] = 'rate'
        self.assertIn('42%', self.ask('Lao động nam đóng 17 năm thì lương hưu bao nhiêu phần trăm?', 'a'))
        token, _, profile = self.memory.begin_calc('a')
        self.assertIsNone(profile)
        self.assertNotIn('regime', token.rule.du_kien)

    def test_unknown_sex_gives_two_conditional_rates_without_saving_either_sex(self):
        self.llm.reply = extraction(('total_months', 240, 'đóng BHXH 20 năm'), op='pension')
        self.llm.reply['muc_tieu'] = 'rate'
        answer = self.ask('Tôi đóng BHXH 20 năm, lương hưu là mấy phần trăm?', 'a')
        self.assertIn('nữ là 55%', answer)
        self.assertIn('nam là 45%', answer)
        self.assertRegex(answer, r'^Theo .*Điều 66.*Điều 99.*41/2024/QH15')
        self.assertEqual(answer.count('?'), 1)
        self.assertTrue(self.engine.sources())
        _, _, profile = self.memory.begin_calc('a')
        self.assertNotIn('sex', profile.du_kien)
        self.assertEqual(profile.missing_key, 'sex')

    def test_question_about_a_second_increase_keeps_after_increase_amount_out_of_june_slot(self):
        from legal_calc.extract import extract_turn
        self.llm.reply = extraction(('june_pension', 3500000, '3,5 triệu'), op='pension')
        self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu='amount', truy_van=['phần tăng thêm sau điều chỉnh'])
        r = extract_turn('Sau tăng 8% còn đúng 3,5 triệu thì được tăng thêm bao nhiêu?', self.llm, history=[])
        self.assertEqual(r.status, 'out_of_scope')
        self.assertEqual(r.queries, ('phần tăng thêm sau điều chỉnh',))
        self.assertNotIn('june_pension', r.state.du_kien)
        self.llm.reply = extraction(op='pension')
        self.llm.reply.update(muc_tieu='adjustment', dang_ket_qua='ho_so')
        r = extract_turn('Vậy nếu sau tăng còn 3,5 triệu thì được tăng thêm bao nhiêu?',
                         self.llm, history=[('Mức điều chỉnh lương hưu?', 'Lượt trước.')])
        self.assertEqual(r.status, 'out_of_scope')

    def test_rejected_average_asks_for_the_average_and_not_the_same_salary_again(self):
        self.llm.reply = extraction(('avg_insured_wage', 9000000, 'lương đóng 9 triệu'), op='maternity')
        self.llm.reply['muc_tieu'] = 'amount'
        answer = self.ask('Em sinh con, lương đóng 9 triệu, nghỉ được bao nhiêu tiền?')
        self.assertIn('bình quân', answer.casefold())

    def test_clarification_identifies_the_unconfirmed_fact(self):
        for op, target, field, value, quote, question, topic in [
            ('maternity', 'all', 'prior_children', 0, 'sinh lần đầu',
             'Em sinh lần đầu, muốn tính cả tiền và thời gian nghỉ.', 'bao nhiêu con'),
            ('pension', 'rate', 'age_qualified', True, '55 tuổi',
             'Tôi 55 tuổi, nếu nghỉ hưu sớm thì tỷ lệ hưởng là bao nhiêu?', 'tuổi nghỉ hưu'),
            ('pension', 'rate', 'early', True, 'nghỉ sớm',
             'Tôi định nghỉ sớm, muốn biết tỷ lệ hưởng lương hưu.', 'suy giảm'),
        ]:
            with self.subTest(field=field):
                self.llm.reply = extraction((field, value, quote), op=op)
                self.llm.reply['muc_tieu'] = target
                answer = self.ask(question, field)
                self.assertIn(topic, answer.casefold())
                self.assertEqual(answer.count('?'), 1)

    def test_multiple_birth_is_a_count_and_three_days_ago_is_a_duration(self):
        from legal_calc.extract import extract_turn
        for text, quote, n, expected in [
            ('Em sinh ba ngày 1/11/2026.', 'sinh ba', 3, 3),
            ('Vợ tôi sinh đôi bằng phẫu thuật.', 'sinh đôi', 2, 2),
            ('Em sinh ba ngày trước.', 'sinh ba', 3, None),
            ('Em không sinh đôi.', 'sinh đôi', 2, None),
            ('Em sinh con thứ hai.', 'con thứ hai', 2, None),
        ]:
            with self.subTest(text=text):
                self.llm.reply = extraction(('children_this_birth', n, quote), op='maternity')
                state = extract_turn(text, self.llm, history=[]).state
                self.assertEqual(state.du_kien.get('children_this_birth'), expected)

    def test_amount_after_increase_is_never_used_as_the_previous_june_pension(self):
        from legal_calc.extract import extract_turn
        for message, expected in [
            ('Sau tăng 8%, tôi đang hưởng 3.600.000 đồng/tháng.', None),
            ('Lương hưu tháng 6/2026 của tôi là 3.600.000 đồng/tháng.', 3600000),
        ]:
            with self.subTest(message=message):
                self.llm.reply = extraction(('june_pension', 3600000, '3.600.000 đồng'), op='pension')
                state = extract_turn(message, self.llm, history=[]).state
                self.assertEqual(state.du_kien.get('june_pension'), expected)
                if expected is None:
                    self.assertIn('tháng 6', state.question)

    def test_source_of_money_is_the_step_that_computed_it(self):
        from decimal import Decimal
        from types import SimpleNamespace
        from legal_calc.answer import GroundedAnswer
        from legal_calc.params import POLICY
        from legal_calc.types import CalcResult, Status, Step, Value
        on = date(2026, 12, 10)
        rounding = POLICY.resolve('round_months', on).sources
        grant = POLICY.resolve('social_grant', on)
        result = CalcResult(Status.OK, (Value('monthly_amount', Decimal(grant.value), 'đồng/tháng', 'mother', on, 'actual'),),
                            (Step('Xác định mức trợ cấp hằng tháng.', (), grant.value, ('social_grant',)),),
                            (*rounding, *grant.sources))
        grounded = GroundedAnswer(SimpleNamespace(result=result, state=SimpleNamespace(chu_the='mother', du_kien={})))
        answer = grounded.checked('Theo Điều 999, cha bạn nhận 99 đồng.')
        self.assertIn('176/2025/NĐ-CP', answer)
        self.assertIn('Như vậy,', answer)
        self.assertIn('mẹ bạn', answer)
        self.assertIn('500.000 đồng', answer)
        self.assertNotIn('Điều 999', answer)

    def test_stream_prompt_off_has_no_legacy_override(self):
        from complete_stream import CompleteModels
        self.assertNotIn('tính sẵn', CompleteModels(Mock(), 'off').voice_rule.lower())
        self.assertEqual(CompleteModels(Mock(), 'on').voice_rule, CompleteModels(Mock(), 'legacy').voice_rule)

    def test_multiple_maternity_benefits_keep_their_own_legal_basis_in_speech(self):
        from tests.test_legal_calc_extract import COMPLETE_CASES
        question, facts, _ = COMPLETE_CASES['maternity']
        self.llm.reply = extraction(*[(key, v, quote) for key, (v, quote) in facts.items()], op='maternity')
        answer = self.ask(question)
        for article, benefit in [('Điều 29', 'thời gian nghỉ sinh'), ('Điều 59', 'số tiền hưởng'),
                                 ('Điều 58', 'trợ cấp một lần khi sinh')]:
            with self.subTest(article=article):
                self.assertRegex(answer.casefold(), article.casefold() + r'[^.?]*' + benefit)
        self.assertEqual(len(self.llm.calls), 1)

    def test_recovery_limit_only_reads_the_requested_number_of_days(self):
        from tests.test_legal_calc_extract import COMPLETE_CASES
        question, facts, _ = COMPLETE_CASES['recovery']
        self.llm.reply = extraction(*[(key, v, quote) for key, (v, quote) in facts.items()], op='recovery')
        answer = self.ask(question)
        self.assertIn('thời gian nghỉ tối đa', answer.lower())
        self.assertNotIn('năm xét hưởng', answer.lower())

    def test_only_off_uses_plain_prompts(self):
        from adaptive_prompt import prompts_for_mode
        self.assertEqual(prompts_for_mode('on', 'Kiểm tra.'), prompts_for_mode('legacy', 'Kiểm tra.'))
        system, examples, suffix = prompts_for_mode('off', 'Kiểm tra.')
        text = ' '.join([system, suffix] + [row['content'] for row in examples]).lower()
        self.assertNotIn('tính sẵn', text)
        self.assertIn('số hiệu', text)
