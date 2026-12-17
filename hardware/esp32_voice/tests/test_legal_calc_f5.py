"""Công thức F5. Các kết quả mong đợi được tính tay từ ví dụ độc lập."""
import unittest
from contextlib import nullcontext
from datetime import date
from decimal import Decimal

from adaptive_rag import AdaptiveRAG
from legal_calc.extract_schema import CALCULATORS, INPUTS
from tests.test_adaptive_rag import FakeGenerator, FakePost, FakePre, FakeRetriever
from tests.test_legal_calc_extract import FakeGemini
from tests.test_legal_calc_flow import extraction


JULY = date(2026, 7, 1)


class FormulaTests(unittest.TestCase):
    def calc(self, op, **facts):
        self.assertIn(op, INPUTS, f"Chưa hỗ trợ {op}")
        self.assertFalse(facts.keys() - INPUTS[op].__dataclass_fields__.keys(),
                         f"Dữ kiện chưa được hỗ trợ cho {op}")
        return CALCULATORS[op](INPUTS[op](**facts))

    def test_father_daily_value_without_schedule_or_birth_details(self):
        # Điều 59.1–2: đã đóng đúng 2 tháng, (6 + 9) triệu / 2 / 24 = 312.500.
        result = self.calc('maternity', mode='daily', event='birth', role='father',
                           scheme='compulsory', current_bb=True, event_date=JULY,
                           total_bb=2, insured_wages=(6_000_000, 9_000_000))
        self.assertEqual(result.status, 'ok', result.reason)
        self.assertEqual(result.value('daily_amount'), 312_500)
        self.assertNotIn('amount', {v.key for v in result.values})

    def test_father_estimate_before_and_after_amendment(self):
        # Bình quân 8 triệu, con thứ hai: 8.000.000 × 5 / 24 hoặc × 10 / 24.
        facts = dict(mode='estimate', event='birth', role='father', scheme='compulsory',
                     current_bb=True, avg_insured_wage=8_000_000, prior_children=1,
                     children_this_birth=1, surgery=False, gestation_weeks=39)
        for day, days, nearest in ((date(2026, 6, 30), 5, 1_666_667), (JULY, 10, 3_333_333)):
            with self.subTest(day=day):
                r = self.calc('maternity', **facts, event_date=day)
                self.assertEqual(r.status, 'ok', r.reason)
                self.assertEqual(r.value('max_days'), days)
                self.assertEqual(round(r.value('maximum_leave_amount')), nearest)
                self.assertNotIn('amount', {v.key for v in r.values})
        r = self.calc('maternity', **(facts | {'current_bb': False}), event_date=JULY)
        self.assertEqual(r.status, 'ineligible')

    def test_mother_monthly_amount_does_not_need_number_of_children(self):
        r = self.calc('maternity', event='birth', scheme='compulsory', role='mother',
                      mode='monthly', event_date=JULY, eligible_bb_months_12=6,
                      avg_insured_wage=8_000_000)
        self.assertEqual(r.status, 'ok', r.reason)
        self.assertEqual(r.value('monthly_amount'), 8_000_000)  # 100% × 8 triệu.

    def test_mother_can_see_combined_benefit_for_triplets(self):
        # 8 × 9.000.000 + 3 × 2 × 2.530.000 = 87.180.000 cho cùng người mẹ.
        r = self.calc('maternity', event='birth', role='mother', scheme='compulsory',
                      event_date=date(2026, 11, 1), prior_children=2, children_this_birth=3,
                      mode='all', eligible_bb_months_12=6, avg_insured_wage=9_000_000)
        self.assertEqual(r.status, 'ok', r.reason)
        self.assertIn('combined_amount', {v.key for v in r.values})
        self.assertEqual((r.value('amount'), r.value('birth_grant'), r.value('combined_amount')),
                         (72_000_000, 15_180_000, 87_180_000))

    def test_multiple_birth_including_the_second_child_keeps_only_known_amounts(self):
        r = self.calc('maternity', event='birth', role='mother', scheme='compulsory',
                      event_date=JULY, prior_children=0, children_this_birth=3, mode='all',
                      eligible_bb_months_12=6, avg_insured_wage=9_000_000)
        self.assertEqual(r.status, 'no_authority')
        self.assertIn('mat_second_multiple', r.missing_params)
        self.assertEqual(r.value('birth_grant'), 15_180_000)
        self.assertNotIn('combined_amount', {v.key for v in r.values})

    def test_pension_second_increase_uses_post_increase_basis(self):
        for amount, extra, final in ((3_500_000, 300_000, 3_800_000),
                                     (3_600_000, 200_000, 3_800_000),
                                     (3_800_000, 0, 3_800_000)):
            with self.subTest(amount=amount):
                r = self.calc('pension', mode='adjustment', as_of=JULY, adjustment_group='a',
                              started_pension=date(1994, 1, 1), after_increase_pension=amount)
                self.assertEqual(r.status, 'ok', r.reason)
                self.assertEqual((r.value('additional_pension'), r.value('adjusted_pension')), (extra, final))
        r = self.calc('pension', mode='adjustment', as_of=JULY, adjustment_group='a',
                      started_pension=date(1994, 1, 1), june_pension=3_000_000,
                      after_increase_pension=3_500_000)  # 3 triệu × 1,08 = 3,24 triệu.
        self.assertEqual(r.status, 'need_input')

    def test_arrears_and_evasion_are_simple_daily_charges(self):
        for kind, article in (('late_payment', '40'), ('evasion', '41')):
            r = self.calc('contributions', kind=kind, mode='amount', period=JULY,
                          arrears_amount=10_000_000, overdue_days=20)
            self.assertEqual(r.status, 'ok', r.reason)
            self.assertEqual(r.value('surcharge'), 60_000)  # 10 triệu × 0,03% × 20.
            self.assertEqual(r.value('daily_rate'), Decimal('0.03'))
            self.assertIn((article, '1'), {(s.article, s.clause) for s in r.sources})
        r = self.calc('contributions', kind='late_payment', mode='amount', period=JULY,
                      covered_funds=('health',), arrears_amount=10_000_000, overdue_days=20)
        self.assertEqual(r.status, 'out_of_scope')

    def test_voluntary_support_duration(self):
        # 120 tháng − 114 tháng đã hưởng = còn 6 tháng.
        r = self.calc('contributions', kind='voluntary', mode='duration', period=JULY, used_support_months=114)
        self.assertEqual(r.status, 'ok', r.reason)
        self.assertEqual((r.value('support_limit_months'), r.value('support_remaining_months')), (120, 6))

    def test_statutory_limits_do_not_require_individual_claim_details(self):
        cases = (
            ('maternity', dict(event='birth', role='father', scheme='compulsory', event_date=JULY,
                               current_bb=True, mode='start_window'), 'start_window_days', 60),
            ('survivor', dict(claim='recipient_limit', regime='compulsory', death_on=JULY), 'max_recipients', 4),
            ('survivor', dict(claim='funeral_factor', regime='compulsory', death_on=JULY), 'funeral_factor', 10),
            ('unemployment', dict(mode='duration_cap', as_of=JULY), 'duration_cap', 12),
            ('unemployment', dict(mode='wage_period', as_of=JULY), 'wage_months', 6),
        )
        for op, facts, key, expected in cases:
            with self.subTest(quantity=key):
                r = self.calc(op, **facts)
                self.assertEqual(r.status, 'ok', r.reason)
                self.assertEqual(r.value(key), expected)
                self.assertTrue(any(s.value_key == key and s.param_keys for s in r.steps))

    def test_sickness_daily_rate_without_duration_of_future_leave(self):
        # Điều 45.3.c, 45.5: 8.000.000 × 50% / 24 = 166.666,67 đồng/ngày.
        facts = dict(leave_on=JULY, mode='daily', participant_group='employee', kind='long',
                     eligible_event=True, overlapping=False, listed_long_illness=True,
                     ordinary_exhausted=True, compulsory_months=120, salary_basis=8_000_000)
        r = self.calc('sickness', **facts)
        self.assertEqual(r.status, 'ok', r.reason)
        self.assertEqual(round(r.value('daily_amount')), 166_667)
        self.assertNotIn('amount', {v.key for v in r.values})

    def test_sickness_annual_limit_is_independent_of_an_actual_absence(self):
        for kind, facts, days in (
            ('self', dict(conditions='listed_hazard', compulsory_months=240), 50),
            ('self', dict(work_class='heavy', conditions='listed_hazard', compulsory_months=240), 50),
            ('child', dict(child_age_months=60), 15),
        ):
            r = self.calc('sickness', kind=kind, leave_on=JULY, mode='limit', participant_group='employee', **facts)
            self.assertEqual(r.status, 'ok', r.reason)
            self.assertEqual(r.value('annual_limit'), days)

    def test_legal_factors_in_the_units_asked_in_b6(self):
        cases = (
            ('contributions', dict(kind='household', period=JULY, mode='household_share',
                                   household_rank=5, joint_fiscal_year=True), {'household_share': 40}),
            ('contributions', dict(period=JULY, mode='base_salary'), {'base_salary': 2_530_000}),
            ('survivor', dict(claim='monthly_rates', regime='compulsory', death_on=JULY),
             {'normal_monthly_rate': 50, 'without_carer_rate': 70}),
            ('lump_sum', dict(mode='year_factors', regime='compulsory', decision_on=JULY),
             {'before_year_factor': Decimal('1.5'), 'since_year_factor': 2}),
            ('health_coverage', dict(mode='route_rate', visit_on=JULY, active_card=True, route='self',
                                     tier='basic', inpatient=True), {'route_rate': 100}),
            ('health_coverage', dict(mode='route_rate', visit_on=JULY, active_card=True, route='emergency'),
             {'route_rate': 100}),
            ('unemployment', dict(mode='filing_window', as_of=JULY), {'filing_months': 3}),
            ('unemployment', dict(mode='qualifying_period', as_of=JULY),
             {'required_months': 12, 'normal_window_months': 24, 'short_window_months': 36}),
        )
        for op, facts, values in cases:
            with self.subTest(op=op, facts=facts):
                r = self.calc(op, **facts)
                self.assertEqual(r.status, 'ok', r.reason)
                for key, expected in values.items():
                    self.assertEqual(r.value(key), expected)
                    self.assertTrue(any(s.value_key == key and s.param_keys for s in r.steps))
        r = self.calc('contributions', mode='base_salary', period=date(2026, 6, 30))
        self.assertEqual(r.status, 'no_authority')
        self.assertIn('base_before_july', r.missing_params)

    def test_confirmed_end_of_ordinary_allowance_is_checked_against_counters(self):
        facts = dict(leave_on=JULY, mode='daily', participant_group='employee', kind='long',
                     eligible_event=True, overlapping=False, listed_long_illness=True, ordinary_exhausted=True,
                     conditions='normal', compulsory_months=120, salary_basis=8_000_000)
        self.assertEqual(self.calc('sickness', **facts, year_days_used=2).status, 'need_input')
        self.assertEqual(self.calc('sickness', **(facts | {'listed_long_illness': False})).status, 'ineligible')
        self.assertEqual(self.calc('sickness', **(facts | {'mode': 'amount'})).status, 'need_input')
        self.assertEqual(self.calc('sickness', **(facts | {'ordinary_exhausted': False})).status, 'ineligible')

    def test_daily_question_covering_two_bands_returns_both_prices(self):
        # 9,6 triệu / 24 × 75% = 300.000 và × 50% = 200.000 cho hai phần của đợt.
        r = self.calc('sickness', mode='daily', leave_on=JULY, kind='self', participant_group='employee',
                      eligible_event=True, overlapping=False, compulsory_months=120, conditions='normal',
                      year_days_used=28, approved_work_days=4, listed_long_illness=True, salary_basis=9_600_000)
        self.assertEqual(r.status, 'ok', r.reason)
        self.assertTrue({'daily_amount', 'long_daily_amount'}.issubset(v.key for v in r.values))
        self.assertEqual((r.value('daily_amount'), r.value('long_daily_amount')), (300_000, 200_000))
        self.assertNotIn('amount', {v.key for v in r.values})

    def test_occupational_first_assessment(self):
        # 20%: (5 + 15 × 0,5) × 2.530.000 + (0,5 + 2 × 0,3) × 8 triệu.
        # 40%: (30% + 9 × 2%) × 2.530.000 + (0,5% + 2 × 0,3%) × 8 triệu.
        for loss, amount, unit in ((20, 40_425_000, 'đồng'), (40, 1_302_400, 'đồng/tháng')):
            r = self.calc('occupational_injury', mode='amount', as_of=JULY, impairment_pct=loss,
                          fund_years=3, insured_wage=8_000_000, first_assessment=True)
            self.assertEqual(r.status, 'ok', r.reason)
            v = next(v for v in r.values if v.key == 'injury_benefit')
            self.assertEqual((v.amount, v.unit), (amount, unit))
            kind = next(s for s in r.steps if s.value_key == 'injury_benefit_type')
            self.assertEqual({s.article for s in kind.citations}, {'9'})

    def test_employer_substitution_thresholds_need_no_wage(self):
        for pct, kind in ((5, 'một lần'), (30, 'một lần'), (31, 'hằng tháng')):
            r = self.calc('occupational_injury', as_of=JULY, mode='benefit_type', impairment_pct=pct,
                          employer_failed_to_insure=True)
            self.assertEqual(r.status, 'ok', r.reason)
            self.assertEqual(r.value('injury_benefit_type'), kind)
            self.assertEqual(r.value('payer'), 'người sử dụng lao động')
            self.assertIn(('8', '2.a' if pct <= 30 else '2.b'), {(s.article, s.clause) for s in r.sources})

    def test_first_year_injury_benefit_cites_the_statutory_wage_component(self):
        # Đóng nửa năm: 5 × 2.530.000 + 0,5 × 8.000.000 = 16.650.000 đồng.
        # Nếu suy giảm 31%: 30% × 2.530.000 + 0,5% × 8.000.000 = 799.000 đồng/tháng.
        law = 'luat/Luật-84-2015-QH13.doc'
        for loss, expected, article in ((5, 16_650_000, '48'), (31, 799_000, '49')):
            with self.subTest(impairment=loss):
                result = self.calc('occupational_injury', mode='amount', as_of=JULY, impairment_pct=loss,
                                   fund_years=Decimal('0.5'), insured_wage=8_000_000, first_assessment=True)
                self.assertEqual(result.status, 'ok', result.reason)
                self.assertEqual(result.value('injury_benefit'), expected)
                step = next(s for s in result.steps if s.value_key == 'injury_benefit')
                self.assertIn((law, article, '2.b'), {(s.path, s.article, s.clause) for s in step.citations})


class FatherRuleFlowTests(unittest.TestCase):
    def setUp(self):
        self.reply = extraction(op='maternity')
        self.reply.update(dang_ket_qua='quy_tac', muc_tieu='grant')
        self.gen = FakeGenerator({'level': 'low'}, ['Theo Điều 94, có thể nhận trợ cấp tự nguyện.'])
        self.llm = FakeGemini(self.reply)
        self.engine = AdaptiveRAG(FakePre(), FakeRetriever(), FakePost(), self.gen, lambda **kw: 'Văn bản.',
                                  lambda _: nullcontext(), llm=self.llm, calc_mode='on', today=lambda: JULY)

    def test_paid_leave_formula_on_switch_from_mother_to_father(self):
        self.engine.memory.add('v', 'Lương đóng của mẹ bình quân 9 triệu, nghỉ sinh được bao nhiêu?',
                               'Mẹ được hưởng theo lương của mẹ.')
        q = 'Thế chồng nghỉ chăm vợ đẻ thì có được tiền không?'
        ans = self.engine.answer(q, 'v')
        self.assertEqual(self.engine.calc_choice[0], 'calculator', ans)
        for term in ('bắt buộc', '24 ngày', '100%', '6 tháng', '5 ngày', '7 ngày', '10 ngày', '14 ngày'):
            self.assertIn(term, ans)
        self.assertNotRegex(ans, r'9 triệu|9\.000\.000|Điều 94')
        self.assertTrue({'Điều 53', 'Điều 59'}.issubset(s['dieu'] for s in self.engine.sources()))

    def test_explicit_other_benefit_or_historic_event_keeps_legacy(self):
        for q in ('Chồng nghỉ chăm vợ đẻ có được tiền trợ cấp một lần không?',
                  'Chồng nghỉ chăm vợ đẻ năm 2020 có được tiền không?',
                  'Chồng chỉ đóng BHXH tự nguyện nghỉ chăm vợ đẻ có được tiền không?',
                  'Vợ nghỉ chăm chồng ốm có được tiền không?',
                  'Chồng nghỉ chăm vợ đẻ có được tiền viện phí không?',
                  'Chồng nghỉ chăm vợ đẻ có được tiền bồi thường bảo hiểm tư nhân không?'):
            with self.subTest(q=q):
                self.engine.answer(q, q)
                self.assertEqual(self.engine.calc_choice[0], 'legacy')

    def test_father_followup_keeps_the_period_in_the_prior_question(self):
        self.engine.memory.add('old', 'Vợ sinh năm 2020 thì mẹ được nghỉ bao lâu?', 'Một câu trả lời cũ.')
        self.engine.answer('Thế chồng nghỉ chăm vợ đẻ có được tiền không?', 'old')
        self.assertEqual(self.engine.calc_choice[0], 'legacy')

    def test_second_increase_for_group_named_in_previous_question(self):
        self.engine.memory.add('p', 'Người nghỉ hưu trước năm 1995 thuộc khoản 2 Điều 1 Nghị định 162/2026 '
                               'có được điều chỉnh thêm nếu lương hưu thấp không?', 'Câu trả lời trước.')
        self.llm.reply = extraction(op='pension')
        self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu='adjustment')
        q = 'Vậy nếu sau tăng 8% còn đúng 3,5 triệu thì được tăng thêm bao nhiêu?'
        ans = self.engine.answer(q, 'p')
        self.assertEqual(self.engine.calc_choice[0], 'calculator', ans)
        self.assertIn('300.000 đồng', ans)
        self.assertIn('nếu thuộc diện', ans.casefold())
        self.assertIn('Điều 2', {s['dieu'] for s in self.engine.sources()})
        self.engine.memory.add('other', 'Lương hưu của tôi tăng thế nào?',
                               'Bạn thuộc khoản 2 Điều 1 Nghị định 162/2026 trước năm 1995.')
        self.engine.answer(q, 'other')
        self.assertEqual(self.engine.calc_choice[0], 'legacy')

    def test_verified_input_flows_for_arrears_and_injury(self):
        cases = (
            ('contributions', 'amount', 'Tháng 7/2026 công ty chậm đóng BHXH. Tiền gốc chậm đóng 10 triệu '
             'trong 20 ngày chậm đóng. Số tiền phải nộp thêm là bao nhiêu?',
             [('period', '2026-07', 'Tháng 7/2026'), ('kind', 'late_payment', 'chậm đóng BHXH'),
              ('arrears_amount', 10_000_000, '10 triệu'), ('overdue_days', 20, '20 ngày')],
             '60.000 đồng'),
            ('occupational_injury', 'amount', 'Tôi hưởng trợ cấp tai nạn lao động ngày 1/7/2026. '
             'Giám định lần đầu suy giảm 40%. Tôi có 3 năm đóng quỹ tai nạn lao động, '
             'lương đóng quỹ 8 triệu. Số tiền hằng tháng là bao nhiêu?',
             [('as_of', '2026-07-01', '1/7/2026'), ('first_assessment', True, 'Giám định lần đầu'),
              ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 8_000_000, '8 triệu')],
             '1.302.400 đồng/tháng'),
        )
        for op, target, q, facts, expected in cases:
            with self.subTest(op=op):
                self.llm.reply = extraction(*facts, op=op)
                self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu=target)
                answer = self.engine.answer(q, op)
                self.assertEqual(self.engine.calc_choice[0], 'calculator', answer)
                self.assertIn(expected, answer)

    def test_statutory_period_with_verified_date_goes_through_normal_entry(self):
        for q, target, expected in (
            ('Từ tháng 7/2026, thời gian hưởng trợ cấp thất nghiệp tối đa bao nhiêu tháng?', 'duration_cap', '12 tháng'),
            ('Trong tháng 7/2026, trợ cấp thất nghiệp tính theo mấy tháng lương gần nhất?', 'wage_period', '6 tháng'),
        ):
            with self.subTest(target=target):
                self.llm.reply = extraction(('as_of', '2026-07', 'tháng 7/2026'), op='unemployment')
                self.llm.reply.update(dang_ket_qua='quy_tac', muc_tieu=target)
                ans = self.engine.answer(q, target)
                self.assertEqual(self.engine.calc_choice[0], 'calculator', ans)
                self.assertIn(expected, ans)
                self.assertIn('Điều 39', {s['dieu'] for s in self.engine.sources()})

    def test_daily_long_sickness_requires_affirmative_evidence(self):
        facts = [('leave_on', '2026-07-01', '1/7/2026'), ('participant_group', 'employee', 'nhân viên'),
                 ('kind', 'long', 'bệnh dài ngày'), ('compulsory_months', 120, '10 năm'),
                 ('eligible_event', True, 'đủ điều kiện hưởng ốm đau'),
                 ('overlapping', False, 'không trùng thời gian'), ('ordinary_exhausted', True, 'hết hạn hưởng thông thường'),
                 ('listed_long_illness', True, 'thuộc danh mục bệnh dài ngày'), ('salary_basis', 8_000_000, '8 triệu')]
        q = ('Tôi là nhân viên, nghỉ từ 1/7/2026. Tôi đóng BHXH bắt buộc 10 năm, đủ điều kiện hưởng ốm đau, '
             'không trùng thời gian nghỉ khác. Tôi đã hết hạn hưởng thông thường, đang điều trị bệnh thuộc danh mục '
             'bệnh dài ngày. Lương đóng 8 triệu. Mỗi ngày được bao nhiêu tiền?')
        self.llm.reply = extraction(*facts, op='sickness')
        self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu='daily')
        ans = self.engine.answer(q, 'long')
        self.assertEqual(self.engine.calc_choice[0], 'calculator', ans)
        self.assertIn('166.667 đồng/ngày', ans)
        self.engine.answer(q.replace('đã hết', 'chưa hết'), 'other')
        self.assertNotEqual(self.engine.calc_choice[0], 'calculator')

    def test_current_general_cap_uses_today_without_assuming_a_personal_event(self):
        self.llm.reply = extraction(op='unemployment')
        self.llm.reply.update(dang_ket_qua='quy_tac', muc_tieu='duration_cap')
        ans = self.engine.answer('Trợ cấp thất nghiệp hiện nay tối đa bao nhiêu tháng?', 'now')
        self.assertEqual(self.engine.calc_choice[0], 'calculator', ans)
        self.assertIn('12 tháng', ans)
        self.engine.answer('Trợ cấp thất nghiệp hồi năm 2020 tối đa bao nhiêu tháng?', 'old')
        self.assertEqual(self.engine.calc_choice[0], 'legacy')

    def test_amount_for_one_fund_cannot_replace_a_different_obligation(self):
        facts = [('period', '2026-07', 'Tháng 7/2026'), ('kind', 'late_payment', 'chậm đóng BHYT'),
                 ('arrears_amount', 10_000_000, '10 triệu'), ('overdue_days', 20, '20 ngày')]
        self.llm.reply = extraction(*facts, op='contributions')
        self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu='amount')
        q = ('Tháng 7/2026 công ty chậm đóng BHYT. Tiền gốc chậm đóng 10 triệu trong 20 ngày chậm đóng. '
             'Số tiền phải nộp thêm là bao nhiêu?')
        self.engine.answer(q, 'health')
        self.assertEqual(self.engine.calc_choice[0], 'legacy')

    def test_fund_injury_formula_is_not_employer_compensation(self):
        facts = [('as_of', '2026-07-01', '1/7/2026'), ('first_assessment', True, 'Giám định lần đầu'),
                 ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 8_000_000, '8 triệu')]
        self.llm.reply = extraction(*facts, op='occupational_injury')
        self.llm.reply.update(dang_ket_qua='ho_so', muc_tieu='amount')
        q = ('Tôi bị tai nạn lao động ngày 1/7/2026. Giám định lần đầu suy giảm 40%. '
             'Tôi có 3 năm đóng quỹ tai nạn lao động, lương đóng quỹ 8 triệu. '
             'Công ty phải bồi thường cho tôi bao nhiêu tiền?')
        self.engine.answer(q, 'compensation')
        self.assertEqual(self.engine.calc_choice[0], 'legacy')
