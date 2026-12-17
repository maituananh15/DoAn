"""Hồi quy R3 qua bộ trích, hồ sơ nhiều lượt và các hàm tính đang dùng."""
from datetime import date
from unittest import TestCase

from legal_calc import maternity
from money import salary_vnd
from tests.test_legal_calc_extract import fact, payload, turn


def extract(text, op, facts, *, person='self', previous=None):
    values = {key: fact(value, quote) for key, (value, quote) in facts.items()}
    return turn(text, payload(op, values, person), previous)


class EvidenceTests(TestCase):
    def test_r3_09_no_jump_over_an_inexact_duration(self):
        from paid_time import paid_months
        self.assertIsNone(paid_months('Đóng BHXH dưới 15 năm được hưởng tối đa bao nhiêu ngày một năm?'))
        self.assertIsNone(paid_months('Tôi đóng hơn 5 năm và làm việc tại đây 3 tháng.'))

    def test_r3_06_ungrouped_remainder_and_short_quote(self):
        text = 'Lương đóng 5 triệu 200000 đồng.'
        self.assertEqual(salary_vnd(text), 5_200_000)
        self.assertNotIn('insured_wage', extract(text, 'contributions', {
            'insured_wage': (5_000_000, '5 triệu')}).state.du_kien)

    def test_r3_09_events_and_comparison_on_the_live_deadline_path(self):
        from unemployment_fact import _deadline
        for text in ('Tôi thôi việc sau ngày 1/8/2026.', 'Tôi nghỉ việc, đã nộp hồ sơ ngày 1/8/2026.'):
            with self.subTest(text=text):
                self.assertIsNone(_deadline(text, None))

    def test_r3_10_compact_number_needs_a_calendar_reference(self):
        text = 'Mã hồ sơ là 20082026.'
        r = extract(text, 'social_pension', {'as_of': ('2026-08-20', '20082026')})
        self.assertNotIn('as_of', r.state.du_kien)

    def test_r3_11_both_ends_of_a_date_range_are_bounds(self):
        text = 'Tôi nghỉ việc trong khoảng từ ngày 01/08/2026 đến ngày 03/08/2026.'
        for quote, value in [('01/08/2026', '2026-08-01'), ('03/08/2026', '2026-08-03')]:
            with self.subTest(quote=quote):
                r = extract(text, 'unemployment', {'end_on': (value, quote)})
                self.assertNotIn('end_on', r.state.du_kien)

    def test_r3_12_postposed_salary_can_be_assigned_to_its_owner(self):
        text = 'Lương đóng 8 triệu là của vợ tôi.'
        result = extract(text, 'contributions', {'insured_wage': (8_000_000, '8 triệu')}, person='wife')
        self.assertEqual(result.state.du_kien['insured_wage'], 8_000_000)
        text = 'Lương đóng 8 triệu là của vợ tôi, còn của tôi chỉ 5 triệu.'
        r = extract(text, 'contributions', {'insured_wage': (5_000_000, '5 triệu')})
        self.assertEqual(r.state.du_kien['insured_wage'], 5_000_000)

    def test_r3_13_positive_negative_and_shortened_card_assertions(self):
        for wording, quote, value, confirmed in [
            ('Thẻ BHYT chưa hết hạn.', 'hết hạn', True, True),
            ('Thẻ BHYT không còn hiệu lực.', 'còn hiệu lực', True, False),
            ('Thẻ BHYT đã hết hiệu lực.', 'hết hiệu lực', False, True),
            ('Tôi không biết thẻ BHYT còn hiệu lực.', 'còn hiệu lực', True, False),
            ('Hợp đồng còn hiệu lực.', 'còn hiệu lực', True, False),
        ]:
            with self.subTest(text=wording):
                r = extract(wording, 'health_coverage', {'active_card': (value, quote)})
                self.assertEqual('active_card' in r.state.du_kien, confirmed)

    def test_r3_14_independent_losses_can_have_equal_gestational_ages(self):
        parts = ['Thai đầu mất trong tử cung ở 23 tuần', 'thai sau mất khi chuyển dạ ở 23 tuần']
        text = ', '.join(parts)
        rows = [dict(kind=kind, weeks=23, trich_dan=quote) for kind, quote in zip(('in_utero', 'in_labor'), parts)]
        r = extract(text, 'maternity', {'fetal_losses': (rows, text)})
        self.assertEqual([loss.kind for loss in r.state.du_kien['fetal_losses']], ['in_utero', 'in_labor'])

    def test_r3_16_new_birth_without_repeated_date_and_refinement_of_same_date(self):
        first = extract('Tôi sinh mổ tháng 8/2024.', 'maternity',
                        {'surgery': (True, 'sinh mổ'), 'event_date': ('2024-08', '8/2024')})
        second = extract('Tôi sinh ngày 1/8/2024.', 'maternity',
                         {'event_date': ('2024-08-01', '1/8/2024')}, previous=first.state)
        self.assertIs(second.state.du_kien.get('surgery'), True)
        later = extract('Sang lần sinh khác, tôi sinh thường.', 'maternity', {}, previous=second.state)
        self.assertNotIn('surgery', later.state.du_kien)
        self.assertNotIn('event_date', later.state.du_kien)

    def test_r3_18_unknown_or_partial_denial_is_not_an_empty_history(self):
        for text in ('Tôi chưa rõ có thai chết hay không.', 'Không có thai chết trong tử cung.',
                     'Không có thai chết trong tử cung nhưng một thai mất khi chuyển dạ.'):
            with self.subTest(text=text):
                r = extract(text, 'maternity', {'fetal_losses': ([], text)})
                self.assertNotIn('fetal_losses', r.state.du_kien)
        text = 'Tôi chưa biết có đúng là không có thai chết hay không.'
        r = extract(text, 'maternity', {'fetal_losses': ([], 'không có thai chết')})
        self.assertNotIn('fetal_losses', r.state.du_kien)
        text = 'Em có thai mất trong tử cung ở 23 tuần.'
        r = extract(text, 'maternity', {
            'fetal_losses': ([{'kind': 'in_labor', 'weeks': 23}], text)})
        self.assertNotIn('fetal_losses', r.state.du_kien)

    def test_r3_21_ordinal_and_number_of_babies_in_one_sentence(self):
        text = 'Em vừa sinh con thứ ba, lần này chỉ có một bé.'
        r = extract(text, 'maternity', {'children_this_birth': (1, 'một bé')})
        self.assertEqual(r.state.du_kien['children_this_birth'], 1)

    def test_r3_22_region_in_roman_numerals_digits_or_words(self):
        for text in ('vùng III', 'vùng 3', 'khu vực ba'):
            with self.subTest(text=text):
                r = extract(text, 'contributions', {'region': ('III', text)})
                self.assertEqual(r.state.du_kien['region'], 'III')
        r = extract('Công ty tôi không ở vùng III.', 'contributions', {'region': ('III', 'vùng III')})
        self.assertNotIn('region', r.state.du_kien)

    def test_r3_23_no_kind_borrowed_from_another_calculator_or_nested_type(self):
        for op, bad in [('contributions', 'child'), ('sickness', 'household')]:
            r = extract('Tính cho tôi theo diện này.', op, {'kind': (bad, 'diện này')})
            self.assertEqual(r.status, 'need_input')
            self.assertEqual(r.rejected_fields, ('kind',))
            self.assertNotIn('kind', r.state.du_kien)
        text = 'Thai mất trong tử cung lúc 23 tuần.'
        r = extract(text, 'maternity', {'fetal_losses': ([{'kind': 'payroll', 'weeks': 23}], text)})
        self.assertEqual(r.status, 'need_input')
        self.assertEqual(r.rejected_fields, ('fetal_losses',))
        self.assertNotIn('fetal_losses', r.state.du_kien)

    def test_r3_06_compound_amount(self):
        text = 'Lương đóng 5 triệu 200.000 đồng.'
        result = extract(text, 'contributions', {'insured_wage': (5_000_000, '5 triệu')})
        self.assertEqual((salary_vnd(text), result.state.du_kien.get('insured_wage')), (5_200_000, None))

    def test_r3_07_range_has_no_exact_salary(self):
        text = 'Lương đóng của em dao động 5 triệu - 7 triệu.'
        result = extract(text, 'contributions', {'insured_wage': (5_000_000, '5 triệu')})
        self.assertEqual((salary_vnd(text), result.state.du_kien.get('insured_wage')), (None, None))

    def test_r3_08_spoken_thousands_keep_the_unit(self):
        text = 'Lương đóng sáu trăm nghìn.'
        result = extract(text, 'contributions', {'insured_wage': (600_000, 'sáu trăm nghìn')})
        self.assertEqual((salary_vnd(text), result.state.du_kien.get('insured_wage')), (600_000, 600_000))

    def test_r3_09_bind_number_to_the_fact_named_in_the_quote(self):
        cases = [
            ('contributions', 'insured_wage', 8_000_000, '8 triệu',
             'Mức lương đóng của tôi 5 triệu, tiền thuê nhà 8 triệu.'),
            ('pension', 'total_months', 12, '12 tháng',
             'Tôi ký hợp đồng 12 tháng, đã đóng BHXH được 3 tháng.'),
            ('unemployment', 'end_on', '2026-08-20', '20/8/2026',
             'Tôi nộp hồ sơ ngày 20/8/2026. Xin tính hạn nộp thất nghiệp.'),
        ]
        accepted = []
        for op, key, value, quote, text in cases:
            facts = {key: (value, quote)}
            if op == 'unemployment':
                facts['mode'] = ('deadline', 'hạn nộp')
            r = extract(text, op, facts)
            if r.state and key in r.state.du_kien:
                accepted.append((key, r.status))
        self.assertEqual(accepted, [])

    def test_r3_10_amount_is_not_a_compact_date(self):
        r = extract('Tôi nhận 20082026 đồng tiền lương. Hạn nộp thất nghiệp là khi nào?',
                    'unemployment', {'mode': ('deadline', 'Hạn nộp'), 'end_on': ('2026-08-20', '20082026')})
        self.assertNotIn('end_on', r.state.du_kien)

    def test_r3_11_date_bound_is_not_event_date(self):
        r = extract('Tôi nghỉ việc trước ngày 01/08/2026. Hạn nộp thất nghiệp?',
                    'unemployment', {'mode': ('deadline', 'Hạn nộp'), 'end_on': ('2026-08-01', '01/08/2026')})
        self.assertNotIn('end_on', r.state.du_kien)

    def test_r3_12_postposed_owner_is_respected(self):
        r = extract('Lương đóng 8 triệu là của vợ tôi, còn của tôi chỉ 5 triệu.',
                    'contributions', {'insured_wage': (8_000_000, '8 triệu')}, person='self')
        self.assertNotIn('insured_wage', r.state.du_kien)

    def test_r3_13_boolean_requires_its_polarity(self):
        r = extract('Ngày 1/7/2026 thẻ BHYT đã hết hiệu lực, mã nhóm của tôi là 3.k. Mức hưởng theo nhóm thế nào?',
                    'health_coverage', {'mode': ('group', 'Mức hưởng theo nhóm'), 'visit_on': ('2026-07-01', '1/7/2026'),
                                        'active_card': (True, 'thẻ BHYT đã hết hiệu lực'), 'groups': (['3.k'], '3.k')})
        self.assertIsNot(r.state.du_kien.get('active_card'), True)

    def test_r3_14_one_fetus_cannot_be_counted_twice(self):
        text = 'Tôi mất một thai trong tử cung lúc 23 tuần.'
        rows = [{'kind': 'in_utero', 'weeks': 23, 'trich_dan': quote} for quote in (
            'mất một thai trong tử cung lúc 23 tuần', 'thai trong tử cung lúc 23 tuần')]
        r = extract(text, 'maternity', {'fetal_losses': (rows, text)})
        self.assertLessEqual(len(r.state.du_kien.get('fetal_losses', ())), 1)

    def test_r3_15_unrelated_response_keeps_confirmed_fact(self):
        first = extract('Tôi đã đóng 18 tháng.', 'pension', {'total_months': (18, '18 tháng')})
        self.assertEqual(first.state.du_kien['total_months'], 18)
        self.assertIsNotNone(first.question)
        second = extract('Tôi là nam.', 'pension', {'sex': ('male', 'nam'), 'total_months': (99, 'nam')},
                         previous=first.state)
        self.assertEqual(second.state.du_kien.get('total_months'), 18)
        third = extract('Tôi xin đính chính thời gian đóng, chỉ 6 tháng.', 'pension', {}, previous=second.state)
        self.assertNotIn('total_months', third.state.du_kien)
        self.assertIn('total_months', third.state.unconfirmed)
        unrelated = extract('Vợ tôi đóng được 5 năm.', 'pension', {'total_months': (60, '5 năm')},
                            previous=first.state)
        self.assertEqual(unrelated.state.du_kien.get('total_months'), 18)

    def test_r3_16_new_event_resets_event_specific_history(self):
        first = extract('Lần trước tôi sinh mổ ngày 1/8/2024.', 'maternity',
                        {'surgery': (True, 'sinh mổ'), 'event_date': ('2024-08-01', '1/8/2024')})
        self.assertIs(first.state.du_kien['surgery'], True)
        self.assertIsNotNone(first.question)
        second = extract('Lần sinh này tôi sinh thường ngày 02/11/2026.', 'maternity',
                         {'event_date': ('2026-11-02', '02/11/2026')}, previous=first.state)
        self.assertIsNot(second.state.du_kien.get('surgery'), True)

    def test_r3_17_keep_calculator_out_of_scope_route(self):
        direct = maternity.calculate(maternity.MaternityInput(event='adoption', event_date=date(2026, 12, 1)))
        self.assertEqual(direct.status.value, 'out_of_scope')
        r = extract('Tôi nhận con nuôi ngày 1/12/2026, được bao nhiêu tiền thai sản?', 'maternity',
                    {'event_date': ('2026-12-01', '1/12/2026'), 'event': ('adoption', 'nhận con nuôi')})
        self.assertEqual(r.status, direct.status.value)

    def test_r3_18_empty_list_with_explicit_evidence(self):
        r = extract('Lần sinh này không có thai chết trong tử cung hoặc khi chuyển dạ.', 'maternity',
                    {'fetal_losses': ([], 'không có thai chết trong tử cung hoặc khi chuyển dạ')})
        self.assertEqual((r.state.du_kien.get('fetal_losses'), r.state.unconfirmed), ((), ()))

    def test_r3_21_ordinal_is_not_birth_multiplicity(self):
        r = extract('Tôi vừa sinh con thứ ba, lần này chỉ có một bé.', 'maternity',
                    {'children_this_birth': (3, 'thứ ba')})
        self.assertNotEqual(r.state.du_kien.get('children_this_birth'), 3)

    def test_r3_22_named_region_must_match_enum(self):
        r = extract('Công ty của tôi ở vùng III.', 'contributions', {'region': ('II', 'vùng III')})
        self.assertNotEqual(r.state.du_kien.get('region'), 'II')

    def test_r3_23_unknown_category_is_never_confirmed(self):
        r = extract('Tôi muốn tính đóng bảo hiểm theo bảng lương.', 'contributions',
                    {'kind': ('not_a_kind', 'theo bảng lương')})
        self.assertFalse(r.state and 'kind' in r.state.du_kien)

    def test_r3_24_ambiguous_negative_reply_is_not_an_age(self):
        first = extract('Mình là công dân Việt Nam, hỏi trợ cấp xã hội năm 2026.', 'social_pension',
                        {'as_of': ('2026', 'năm 2026'), 'vn_citizen': (True, 'công dân Việt Nam')})
        self.assertEqual(first.state.missing_key, 'age_on_event')
        second = extract('không ạ', 'social_pension', {'age_on_event': (0, 'không')}, previous=first.state)
        self.assertNotIn('age_on_event', second.state.du_kien)
