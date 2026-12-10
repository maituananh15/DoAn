"""Dữ kiện của từng bộ tính phải thuộc đúng người, sự kiện và đại lượng."""
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from answer_flow import QuestionLog
from tests.test_legal_calc_extract import COMPLETE_CASES, fact, payload, turn
from tests.test_legal_calc_field_validation import proposal
from tests.test_legal_calc_r5 import engine_for


# Mỗi hồ sơ có một đại lượng thứ hai cùng kiểu và đơn vị với ô được hỏi.
OTHER_FACT = {
    'retirement_age': ('as_of', '2028', 'năm 2028', 'Tôi đổi việc vào năm 2028.'),
    'pension': ('compulsory_months', 216, '18 năm', 'Tôi đóng phí bảo hiểm nhân thọ 18 năm.'),
    'pension_shortfall': ('pay_month', '2024-03-04', '4/3/2024', 'Tôi chuyển nhà ngày 4/3/2024.'),
    'lump_sum': ('decision_on', '2024-03-04', '4/3/2024', 'Tôi mua xe ngày 4/3/2024.'),
    'contributions': ('chosen_income', 3000000, '3 triệu', 'Tôi chọn mua bảo hiểm ô tô giá 3 triệu.'),
    'unemployment': ('end_on', '2024-03-04', '4/3/2024', 'Tôi thanh toán tiền thuê nhà ngày 4/3/2024.'),
    'health_coverage': ('visit_on', '2024-03-04', '4/3/2024', 'Tôi nhận bằng lái ngày 4/3/2024.'),
    'sickness': ('child_age_months', 12, '1 tuổi', 'Bé còn lại 1 tuổi đang khỏe.'),
    'maternity': ('children_this_birth', 3, 'sinh ba', 'Trước đây tôi đã sinh ba lần.'),
    'recovery': ('used_recovery_days', 8, '8 ngày', 'Tôi đi công tác 8 ngày.'),
    'survivor': ('death_on', '2024-03-04', '4/3/2024', 'Gia đình chuyển nhà ngày 4/3/2024.'),
    'social_pension': ('pension_or_monthly_bhxh', 200000, '200 nghìn đồng', 'Lệ phí là 200 nghìn đồng.'),
    'occupational_injury': ('impairment_pct', 8, '8%', 'Tiền tạm ứng bằng 8% lương.'),
}


class FactBindingTests(unittest.TestCase):
    def test_household_share_uses_the_members_spoken_ordinal(self):
        for ordinal, rank, share in [('thứ nhất', 1, 100), ('thứ nhì', 2, 70)]:
            with self.subTest(ordinal=ordinal):
                text = (f'Tôi ở căn hộ thứ 3. Tôi là người {ordinal} tham gia BHYT hộ gia đình. '
                        'Các thành viên cùng tham gia trong năm tài chính. Tháng 8/2026 mức đóng của tôi '
                        'bằng bao nhiêu phần trăm mức của người đầu tiên?')
                engine = engine_for('contributions', 'household_share', [
                    ('kind', 'household', 'hộ gia đình'), ('period', '2026-08', 'Tháng 8/2026'),
                    ('household_rank', rank, ordinal), ('joint_fiscal_year', True, 'cùng tham gia trong năm tài chính'),
                ], legacy='Cần xác nhận thứ tự tham gia.')
                answer = engine.answer(text)
                self.assertEqual(engine.calc_choice[0], 'calculator', answer)
                self.assertIn(f'{share}%', answer.replace(' %', '%'))

    def test_scalar_anchor_belongs_to_its_own_number_in_a_clause(self):
        cases = [
            ('occupational_injury', 'impairment_pct', 'Mức suy giảm là 12% kèm khoản tạm ứng 40% lương.',
             (12, '12%'), (40, '40%')),
            ('occupational_injury', 'impairment_pct', 'Khoản tạm ứng 40% tính trên mức suy giảm 12%.',
             (12, '12%'), (40, '40%')),
            ('social_pension', 'pension_or_monthly_bhxh', 'Tôi nhận lương hưu 4 triệu đồng kèm lệ phí 0 đồng.',
             (4000000, '4 triệu đồng'), (0, '0 đồng')),
            ('retirement_age', 'as_of', 'Tôi đổi việc năm 2026 trước khi tra tuổi nghỉ hưu năm 2030.',
             ('2030', 'năm 2030'), ('2026', 'năm 2026')),
        ]
        for op, key, text, correct, unrelated in cases:
            for item, keep in [(correct, True), (unrelated, False)]:
                with self.subTest(text=text, quote=item[1]):
                    result = turn(text, payload(op, {key: fact(*item)}))
                    self.assertEqual(key in result.state.du_kien, keep)

    def test_negated_predicate_cannot_confirm_an_amount_or_assessment(self):
        for op, key, value, quote, text in [
            ('social_pension', 'pension_or_monthly_bhxh', 4000000, '4 triệu đồng',
             'Tôi chưa từng nhận lương hưu 4 triệu đồng.'),
            ('occupational_injury', 'impairment_pct', 12, '12%',
             'Tôi chưa từng được giám định suy giảm 12%.'),
        ]:
            with self.subTest(key=key):
                result = turn(text, payload(op, {key: fact(value, quote)}))
                self.assertIn(key, result.rejected_fields)

    def test_another_scheme_event_or_period_cannot_supply_a_missing_fact(self):
        for op, key, value, quote, text in [
            ('pension', 'total_months', 192, '16 năm', 'Tôi đã đóng BHTN được 16 năm.'),
            ('unemployment', 'unapplied_months', 216, '18 năm', 'Tôi còn bảo lưu 18 năm BHXH tự nguyện.'),
            ('contributions', 'household_rank', 3, 'thứ 3', 'Tôi là người thứ 3 xếp hàng mua vé. Tôi tham gia BHYT.'),
            ('social_pension', 'pension_or_monthly_bhxh', 4000000, '4 triệu đồng',
             'Trước đây tôi từng hưởng lương hưu 4 triệu đồng.'),
            ('occupational_injury', 'impairment_pct', 12, '12%', 'Tôi được tạm ứng 12% trước khi giám định mức suy giảm.'),
            ('retirement_age', 'as_of', '2026', 'năm 2026', 'Tôi đổi việc năm 2026 trước khi nghỉ hưu.'),
        ]:
            with self.subTest(key=key):
                result = turn(text, payload(op, {key: fact(value, quote)}))
                self.assertIn(key, result.rejected_fields)

    def test_short_year_cannot_answer_a_different_pending_field(self):
        first = turn('Tôi muốn tra tuổi nghỉ hưu năm 2026.', payload('retirement_age', {
            'as_of': fact('2026', 'năm 2026'),
        }))
        self.assertEqual(first.state.missing_key, 'sex')
        later = turn('2030.', payload('retirement_age', {'as_of': fact('2030', '2030')}), first.state)
        self.assertEqual(later.state.du_kien['as_of'], first.state.du_kien['as_of'])

    def test_each_calculator_keeps_the_grounded_result_with_a_competing_number(self):
        self.assertEqual(set(OTHER_FACT), set(COMPLETE_CASES))
        for op, (question, facts, outputs) in COMPLETE_CASES.items():
            key, value, quote, detail = OTHER_FACT[op]
            person = 'deceased' if op == 'survivor' else 'self'
            question += ' ' + detail
            grounded = {name: fact(*item) for name, item in facts.items()}
            with self.subTest(calculator=op, evidence='confirmed'):
                result = turn(question, payload(op, grounded, person))
                self.assertEqual(result.status, 'ok', result.question)
                self.assertTrue(set(outputs) <= {v.key for v in result.result.values})
            with self.subTest(calculator=op, evidence='unrelated'):
                result = turn(question, payload(op, {**grounded, key: fact(value, quote)}, person))
                self.assertNotIn(key, result.state.du_kien)
                self.assertIn(key, result.rejected_fields)
                self.assertEqual(result.status, 'need_input')

    def test_only_the_ordered_suffix_of_the_contribution_wages_can_be_used(self):
        text = ('Từ tháng 12/2025 đến tháng 6/2026, lương đóng BHTN lần lượt là '
                '3 triệu, 4 triệu, 5 triệu, 6 triệu, 7 triệu, 8 triệu và 9 triệu.')
        for values, quote, accepted in [
            ([3, 4, 5, 6, 7, 8], '3 triệu, 4 triệu, 5 triệu, 6 triệu, 7 triệu, 8 triệu', False),
            ([9, 8, 7, 6, 5, 4], text, False),
            ([4, 5, 6, 7, 8, 9], '4 triệu, 5 triệu, 6 triệu, 7 triệu, 8 triệu và 9 triệu', True),
        ]:
            with self.subTest(values=values):
                wages = [n * 1000000 for n in values]
                out = turn(text, payload('unemployment', {'paid_wages': fact(wages, quote)}))
                self.assertEqual(out.state.du_kien.get('paid_wages'), tuple(wages) if accepted else None)

    def test_net_balance_and_previously_withdrawn_months_are_not_subtracted_twice(self):
        text = ('Tôi còn bảo lưu 168 tháng BHXH bắt buộc sau khi đã trừ 24 tháng từng rút một lần. '
                'Hiện tôi còn thiếu bao nhiêu tháng?')
        out = turn(text, payload('pension_shortfall', {
            'regime': fact('compulsory', 'bắt buộc'), 'total_months': fact(168, '168 tháng'),
            'withdrawn_compulsory': fact(24, '24 tháng'),
        }))
        self.assertFalse(out.state.du_kien.get('withdrawn_compulsory'))

    def test_latest_wages_follow_the_stated_dates_and_direction(self):
        values = [n * 1000000 for n in range(4, 10)]
        series = '3 triệu, 4 triệu, 5 triệu, 6 triệu, 7 triệu, 8 triệu và 9 triệu'
        for period, keep in [('từ tháng 12/2025 đến tháng 06/2026', True),
                             ('từ tháng 06/2026 về tháng 12/2025', False),
                             ('từ mới nhất đến cũ nhất', False)]:
            with self.subTest(period=period):
                text = f'Lương đóng BHTN {period} lần lượt là {series}.'
                out = turn(text, payload('unemployment', {'paid_wages': fact(values, series.split(', ', 1)[1])}))
                self.assertEqual(out.state.du_kien.get('paid_wages'), tuple(values) if keep else None)

    def test_payment_lists_cannot_omit_an_adjacent_month_or_the_latest_wage(self):
        text = ('Tôi đóng BHXH các tháng 05/2026, 06/2026 và 07/2026. '
                'Lương đóng tương ứng là 4 triệu; 5 triệu; 6 triệu.')
        for key, proposed, quote, expected in [
            ('contribution_months', ['2026-06', '2026-07'], '06/2026 và 07/2026', None),
            ('contribution_months', ['2026-05', '2026-06'], '05/2026, 06/2026', None),
            ('contribution_months', ['2026-05', '2026-06', '2026-07'], '05/2026, 06/2026 và 07/2026',
             (date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1))),
            ('insured_wages', [4000000, 5000000], '4 triệu; 5 triệu', None),
            ('insured_wages', [4000000, 5000000, 6000000], '4 triệu; 5 triệu; 6 triệu', (4000000, 5000000, 6000000)),
        ]:
            with self.subTest(key=key, quote=quote):
                out = turn(text, payload('maternity', {key: fact(proposed, quote)}))
                self.assertEqual(out.state.du_kien.get(key), expected)

    def test_wage_series_must_reach_the_last_declared_contribution_month(self):
        series = '3 triệu, 4 triệu, 5 triệu, 6 triệu, 7 triệu và 8 triệu'
        amounts = [n * 1000000 for n in range(3, 9)]
        for month, extra, keep in [
            ('06', '', True),
            ('07', '', False),
            ('07', ' Tháng 07/2026 tôi có lương đóng BHTN 9 triệu.', False),
        ]:
            text = (f'Tháng đóng cuối là {month}/2026. Từ tháng 01/2026 đến tháng 06/2026, '
                    f'lương đóng BHTN của tôi lần lượt là {series}.{extra}')
            with self.subTest(month=month, extra=extra):
                out = turn(text, payload('unemployment', {
                    'paid_wages': fact(amounts, series),
                    'last_contrib_month': fact('2026-' + month, 'Tháng đóng cuối là ' + month + '/2026'),
                }))
                self.assertEqual('paid_wages' in out.state.du_kien, keep)

    def test_dated_wages_must_stay_in_chronological_order(self):
        text = ('Tháng 06/2026 lương đóng BHTN là 8 triệu; tháng 05/2026 lương đóng BHTN là 7 triệu; '
                'tháng 04/2026 lương đóng BHTN là 6 triệu.')
        out = turn(text, payload('unemployment', {'paid_wages': fact([8000000, 7000000, 6000000], text)}))
        self.assertIn('paid_wages', out.rejected_fields)

    def test_identical_wages_still_have_distinct_positions_in_the_latest_window(self):
        series = '5 triệu, 5 triệu, 5 triệu, 5 triệu, 5 triệu, 5 triệu và 5 triệu'
        text = f'Lương đóng BHTN từ tháng 12/2025 đến tháng 06/2026 lần lượt là {series}.'
        wages = [5000000] * 6
        out = turn(text, payload('unemployment', {'paid_wages': fact(wages, series)}))
        self.assertEqual(out.state.du_kien.get('paid_wages'), tuple(wages))

    def test_settlement_reason_requires_an_affirmed_move_abroad(self):
        for text, keep in [('Tôi chuyển vào Huế để định cư.', False),
                           ('Tôi chưa từng ra nước ngoài để định cư.', False),
                           ('Tôi chỉ dự định ra nước ngoài để định cư.', False),
                           ('Mẹ tôi đã ra nước ngoài để định cư. Tôi vẫn ở Huế.', False),
                           ('Tôi ra nước ngoài để định cư.', True)]:
            with self.subTest(text=text):
                out = turn(text, payload('lump_sum', {'claim_reason': fact('emigration', text)}))
                self.assertEqual(out.state.du_kien.get('claim_reason'), 'emigration' if keep else None)

    def test_unconfirmed_calendar_cannot_disable_the_monthly_wage_ceiling(self):
        q = ('Vợ tôi sinh con ngày 10/9/2026. Tôi đang đóng BHXH bắt buộc. Tôi mới đóng bắt buộc '
             'được 1 tháng. Tôi đóng BHXH tháng 08/2026. Lương đóng tháng đó là 60 triệu đồng. '
             'Tôi được nhận bao nhiêu tiền thai sản mỗi ngày?')
        for calendar in [{}, {'contribution_months': fact(None, 'tháng 08/2026')},
                         {'contribution_months': fact(1, 'tháng 08/2026')}]:
            with self.subTest(calendar=calendar):
                out = turn(q, payload('maternity', {
                    'role': fact('father', 'Vợ tôi'), 'event_date': fact('2026-09-10', '10/9/2026'),
                    'total_bb': fact(1, '1 tháng'), 'insured_wages': fact([60000000], '60 triệu đồng'), **calendar,
                }))
                self.assertIn('contribution_months', out.state.unconfirmed)

    def test_ordinals_and_fractions_of_a_day_do_not_accept_headcounts(self):
        for op, key, value, quote, text, keep in [
            ('contributions', 'hire_month_number', 2, '2 người', 'Đợt tuyển dụng có 2 người.', False),
            ('contributions', 'hire_month_number', 2, 'thứ hai', 'Đây là tháng thứ hai kể từ khi tuyển dụng.', True),
            ('survivor', 'pension_month_index', 3, 'thứ ba', 'Đây là tháng hưởng lương hưu thứ ba.', True),
            ('sickness', 'overlap_fractions', [1], '1 người', 'Có 1 người nghỉ trùng ngày.', False),
            ('sickness', 'overlap_fractions', [0.5], 'nửa ngày', 'Tôi nghỉ trùng nửa ngày.', True),
            ('maternity', 'visits_used', 2, '2 người', 'Đợt khám thai có 2 người.', False),
            ('maternity', 'visits_used', 2, '2 lượt', 'Tôi đã khám thai 2 lượt.', True),
            ('maternity', 'prior_children', 2, '2 lần', 'Trước đây tôi đi viện 2 lần.', False),
        ]:
            with self.subTest(key=key, quote=quote):
                out = turn(text, payload(op, {key: fact(value, quote)}))
                self.assertEqual(key in out.state.du_kien, keep)

    def test_question_log_filters_identifiers_in_both_text_fields(self):
        question = 'Mã hồ sơ của tôi là HS-TA-5187. Tôi đổi nơi nhận tiền được không?'
        answer = 'Bạn có thể tra cứu HS-TA-5187.'
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'questions.jsonl'
            QuestionLog(path).append({'question': question, 'answer': answer})
            saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertNotIn('HS-TA-5187', saved['question'])
        self.assertNotIn('HS-TA-5187', saved['answer'])
        self.assertIn('đổi nơi nhận tiền', saved['question'])

    def test_retry_preserves_a_pending_year_only_for_the_same_clarification(self):
        for retry, later, pending in [
            ('Tôi muốn tra cho năm 2030.', 'Bạn nhắc lại năm muốn tra được không?', True),
            ('Tôi muốn hỏi về viện phí.', 'Bạn đi khám tại bệnh viện nào?', False),
            ('Tôi muốn tra cho bố tôi năm 2030.', 'Bạn nhắc lại năm muốn tra được không?', False),
        ]:
            with self.subTest(retry=retry):
                engine = engine_for('retirement_age', 'schedule', [('sex', 'female', 'nữ')],
                                    legacy='Cần chọn năm muốn tra.')
                engine.answer('Tôi là nữ, đang cân nhắc năm 2026 và năm 2030. Tuổi nghỉ hưu của tôi là bao nhiêu?')
                self.assertTrue(engine.memory.calc_pending('robot'))
                engine.llm.reply = TimeoutError()
                with patch.object(engine, '_legacy_answer', return_value=(later, retry)):
                    self.assertEqual(engine.answer(retry), later)
                self.assertEqual(engine.memory.calc_pending('robot'), pending)
                if pending:
                    engine.llm.reply = proposal('retirement_age', 'schedule', ('as_of', '2030', '2030'))
                    with patch.object(engine, '_legacy_answer', return_value=('Cần thêm thông tin.', '2030.')):
                        self.assertIn('58 tuổi 4 tháng', engine.answer('2030.'))

    def test_timeout_cannot_revive_a_profile_that_expired_during_the_turn(self):
        engine = engine_for('retirement_age', 'schedule', [('sex', 'female', 'nữ')], legacy='Cần chọn năm muốn tra.')
        now = 0
        engine.memory.clock = lambda: now
        engine.answer('Tôi là nữ, đang cân nhắc năm 2026 và năm 2030. Tuổi nghỉ hưu của tôi là bao nhiêu?')
        self.assertTrue(engine.memory.calc_pending('robot'))
        engine.llm.reply = TimeoutError()

        def late_reply(question, session, history):
            nonlocal now
            now += engine.memory.window_s + 1
            return 'Bạn nhắc lại năm muốn tra được không?', question

        with patch.object(engine, '_legacy_answer', side_effect=late_reply):
            engine.answer('Tôi muốn tra cho năm 2030.')
        self.assertFalse(engine.memory.calc_pending('robot'))
