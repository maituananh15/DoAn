"""Đối chiếu từng ô ở biên bộ trích bằng các câu hỏi công khai."""
import unittest
from contextlib import nullcontext
from datetime import date

from adaptive_rag import AdaptiveRAG
from legal_calc.extract import extract_turn
from tests.test_legal_calc_extract import FakeGemini
from tests.test_legal_calc_flow import extraction

TODAY = date(2026, 12, 10)


def proposal(op, target, *facts):
    return dict(extraction(*facts, op=op), dang_ket_qua='ho_so', muc_tieu=target)


class PublicCases(unittest.TestCase):
    def extract(self, question, payload, previous=None):
        return extract_turn(question, FakeGemini(payload), history=[], today=TODAY, previous=previous)

    def test_unemployment_total_does_not_turn_a_single_wage_into_an_average(self):
        q = ('Tôi đóng bảo hiểm thất nghiệp 48 tháng, lương đóng 10 triệu, nghỉ việc thì được hưởng trợ cấp '
             'thất nghiệp bao nhiêu tiền mỗi tháng và bao lâu?')
        out = self.extract(q, proposal('unemployment', 'amount',
                                       ('total_months', 48, '48 tháng'), ('avg_last_six', 10000000, 'lương đóng 10 triệu')))
        self.assertEqual(out.status, 'need_input')
        self.assertTrue(out.question)
        self.assertIn('bình quân', out.question.casefold())
        self.assertNotIn('total_months', out.state.du_kien)
        self.assertNotIn('avg_last_six', out.state.du_kien)
        self.assertCountEqual(out.rejected_fields, ('total_months', 'avg_last_six'))

    def test_maternity_count_does_not_become_calendar(self):
        q = 'Vợ tôi sinh con, tôi đóng BHXH đủ 6 tháng, lương đóng 8 triệu thì tôi được nghỉ mấy ngày và nhận bao nhiêu tiền?'
        out = self.extract(q, proposal('maternity', 'estimate', ('role', 'father', 'Vợ tôi'),
                                       ('event', 'birth', 'Vợ tôi sinh con'), ('contribution_months', 6, 'đủ 6 tháng')))
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien.get('role'), 'father')
        self.assertNotIn('contribution_months', out.state.du_kien)
        self.assertEqual(out.rejected_fields, ('contribution_months',))
        self.assertNotEqual(out.state.missing_key, 'contribution_months')

    def test_bad_fields_do_not_discard_valid_evidence(self):
        q = 'Tôi đã đóng BHTN 24 tháng. Bình quân lương 6 tháng cuối của tôi là 10 triệu. Tôi được hưởng bao nhiêu tiền?'
        out = self.extract(q, proposal('unemployment', 'amount', ('total_months', 24, 'đóng BHTN 24 tháng'),
                                       ('avg_last_six', '10000000', '10 triệu')))
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien.get('avg_last_six'), 10000000)
        self.assertEqual(out.state.evidence['avg_last_six'].quote, '10 triệu')
        self.assertNotIn('unapplied_months', out.state.du_kien)

    def test_balance_of_pension_is_not_boolean(self):
        q = ('Mẹ tôi là công dân Việt Nam 72 tuổi thuộc hộ cận nghèo, không có lương hưu hay trợ cấp BHXH hằng tháng. '
             'Bà cần làm gì để được hưởng trợ cấp hưu trí xã hội?')
        out = self.extract(q, proposal('social_pension', 'eligibility',
                                       ('pension_or_monthly_bhxh', False, 'không có lương hưu'),
                                       ('age_on_event', 72, '72 tuổi')) | {'chu_the': 'mother'})
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien.get('age_on_event'), 72)
        self.assertNotIn('pension_or_monthly_bhxh', out.state.du_kien)

    def test_invalid_number_does_not_replace_confirmed_sex(self):
        out = self.extract('Tôi là nữ. Giám định 105%. Lương hưu bao nhiêu phần trăm?',
                           proposal('pension', 'rate', ('sex', 'female', 'nữ'), ('impairment_pct', 105, '105%')))
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien.get('sex'), 'female')
        self.assertNotIn('impairment_pct', out.state.du_kien)

    def test_invalid_json_in_one_fact_does_not_invalidate_neighbours(self):
        q = 'Tôi là nữ, đóng bảo hiểm xã hội 25 năm thì lương hưu được mấy phần trăm?'
        wire = proposal('pension', 'rate', ('sex', 'female', 'nữ'), ('total_months', 300, '25 năm'))
        wire['du_kien'][1]['gia_tri_json'] = '[300'
        out = self.extract(q, wire)
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien.get('sex'), 'female')
        self.assertNotIn('total_months', out.state.du_kien)

    def test_bad_extra_fact_preserves_a_complete_result_and_queries(self):
        wire = proposal('retirement_age', 'schedule', ('sex', 'female', 'nữ'), ('as_of', '2026', '2026'),
                        ('total_months', 300, '25 năm'))
        out = self.extract('Tuổi nghỉ hưu của nữ năm 2026 là bao nhiêu?', wire)
        self.assertEqual(out.status, 'ok')
        self.assertEqual(out.rejected_fields, ('total_months',))
        self.assertEqual(out.result.value('age_months'), 684)
        self.assertEqual(out.queries, tuple(wire['truy_van']))

    def test_duplicate_and_malformed_facts_keep_independent_evidence(self):
        q = 'Tôi là nữ, đã đóng BHXH 25 năm. Tỷ lệ lương hưu là bao nhiêu?'
        for bad in ({'ten': 'total_months', 'gia_tri_json': '240', 'trich_dan': '25 năm'},
                    {'ten': 'total_months', 'trich_dan': '25 năm'}):
            with self.subTest(bad=bad):
                wire = proposal('pension', 'rate', ('sex', 'female', 'nữ'), ('total_months', 300, '25 năm'))
                wire['du_kien'].append(bad)
                out = self.extract(q, wire)
                self.assertEqual(out.status, 'need_input')
                self.assertEqual(out.state.du_kien, {'sex': 'female'})
                self.assertEqual(out.rejected_fields, ('total_months',))

    def test_invalid_correction_cannot_reuse_or_erase_an_unrelated_salary(self):
        q = 'Bình quân lương 6 tháng cuối của tôi là 10 triệu. Tôi hưởng thất nghiệp bao nhiêu tiền?'
        first = self.extract(q, proposal('unemployment', 'amount', ('avg_last_six', 10000000, '10 triệu')))
        for correction, quote, keep in [('Tôi đính chính mức lương bình quân là 9 triệu.', '9 triệu', False),
                                        ('Mã hồ sơ của tôi là 734805.', '734805', True)]:
            with self.subTest(correction=correction):
                out = self.extract(correction, proposal('unemployment', 'amount',
                                   ('avg_last_six', False, quote)), previous=first.state)
                self.assertEqual(out.status, 'need_input')
                self.assertEqual('avg_last_six' in out.state.du_kien, keep)
                self.assertEqual('avg_last_six' in out.state.evidence, keep)
                self.assertEqual(out.rejected_fields, ('avg_last_six',))
        self.assertEqual(first.state.du_kien['avg_last_six'], 10000000)

    def test_calendar_count_requires_its_window_and_averages_require_their_period(self):
        for op, target, key, value, question, quote in (
            ('maternity', 'eligibility', 'eligible_bb_months_12', 6,
             'Tôi đóng BHXH đủ 6 tháng, tôi được hưởng thai sản chưa?', '6 tháng'),
            ('unemployment', 'duration', 'unapplied_months', 48,
             'Tôi đóng bảo hiểm thất nghiệp 48 tháng, tôi được hưởng bao lâu?', '48 tháng'),
            ('maternity', 'estimate', 'avg_insured_wage', 8000000,
             'Lương đóng của tôi là 8 triệu. Tôi nghỉ khi vợ sinh được bao nhiêu tiền?', '8 triệu'),
        ):
            with self.subTest(key=key):
                out = self.extract(question, proposal(op, target, (key, value, quote)))
                self.assertNotIn(key, out.state.du_kien)
                self.assertIn(key, out.rejected_fields)

    def test_out_of_range_window_and_unknown_contract_are_not_profile_facts(self):
        cases = [
            ('maternity', 'eligibility', 'eligible_bb_months_12', 13,
             'Trong 12 tháng trước sinh tôi đóng 13 tháng.', '13 tháng'),
            ('unemployment', 'eligibility', 'contract_kind', 'fiction',
             'Hợp đồng được mô tả là fiction.', 'fiction'),
        ]
        for op, target, key, value, question, quote in cases:
            with self.subTest(key=key):
                out = self.extract(question, proposal(op, target, (key, value, quote)))
                self.assertEqual(out.status, 'need_input')
                self.assertNotIn(key, out.state.du_kien)
                self.assertIn(key, out.rejected_fields)

    def test_correction_of_a_label_cannot_leave_the_old_sex_in_use(self):
        first = self.extract('Tôi là nữ, tỷ lệ lương hưu của tôi bao nhiêu?',
                             proposal('pension', 'rate', ('sex', 'female', 'nữ')))
        for text, keep in [('Tôi đính chính, tôi là nam.', False), ('Tôi đính chính, con tôi là nam.', True)]:
            with self.subTest(text=text):
                out = self.extract(text, proposal('pension', 'rate', ('sex', 1, 'nam')), previous=first.state)
                self.assertEqual('sex' in out.state.du_kien, keep)
                self.assertEqual('sex' in out.state.evidence, keep)

    def test_father_count_does_not_establish_current_compulsory_coverage(self):
        text = ('Vợ tôi sinh con ngày 10/7/2026. Tôi đã đóng BHXH bắt buộc tổng cộng 6 tháng. '
                'Tôi được nhận bao nhiêu tiền mỗi ngày?')
        wire = proposal('maternity', 'daily', ('event', 'birth', 'Vợ tôi sinh con'),
                        ('role', 'father', 'Vợ tôi'), ('event_date', '2026-07-10', '10/7/2026'),
                        ('scheme', 'compulsory', 'bắt buộc'), ('total_bb', 6, '6 tháng'),
                        ('contribution_months', 6, '6 tháng'))
        out = self.extract(text, wire)
        self.assertEqual(out.state.du_kien['total_bb'], 6)
        self.assertNotIn('current_bb', out.state.du_kien)
        self.assertEqual(out.state.missing_key, 'current_bb')
        self.assertIn('khi vợ sinh', out.question)

    def test_unqualified_contributions_and_one_salary_do_not_establish_a_wage_history(self):
        q = 'Vợ tôi sinh con, tôi đóng BHXH đủ 6 tháng, lương đóng 8 triệu thì tôi được nghỉ mấy ngày và nhận bao nhiêu tiền?'
        out = self.extract(q, proposal('maternity', 'estimate', ('total_bb', 6, 'đủ 6 tháng'),
                           ('insured_wages', [8000000], 'lương đóng 8 triệu')))
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.du_kien, {})
        self.assertCountEqual(out.rejected_fields, ('total_bb', 'insured_wages'))
        text = 'Tôi mới đóng BHXH bắt buộc được 1 tháng. Lương đóng tháng đó của tôi là 8 triệu.'
        out = self.extract(text, proposal('maternity', 'daily', ('total_bb', 1, '1 tháng'),
                           ('insured_wages', [8000000], '8 triệu')))
        self.assertEqual(out.state.du_kien, {'total_bb': 1, 'insured_wages': (8000000,)})

    def test_verified_average_resolves_request_for_individual_unemployment_wages(self):
        first = self.extract('Lương đóng 10 triệu, khi nghỉ việc tôi được bao nhiêu tiền?',
                             proposal('unemployment', 'amount', ('paid_wages', [10000000] * 6, '10 triệu')))
        self.assertEqual(first.state.missing_key, 'paid_wages')
        self.assertIn('bình quân', first.question.casefold())
        second = self.extract('Bình quân sáu tháng cuối của tôi là 9 triệu.',
                              proposal('unemployment', 'amount', ('avg_last_six', 9000000, '9 triệu')),
                              previous=first.state)
        self.assertEqual(second.state.du_kien['avg_last_six'], 9000000)
        self.assertNotIn('paid_wages', second.state.unconfirmed)

    def test_invalid_reference_date_cannot_be_replaced_by_today(self):
        out = self.extract('Tuổi nghỉ hưu của nữ kỳ này là bao nhiêu?',
                           proposal('retirement_age', 'schedule', ('sex', 'female', 'nữ'),
                                    ('as_of', {}, 'kỳ này')))
        self.assertEqual(out.status, 'need_input')
        self.assertEqual(out.state.missing_key, 'as_of')

    def test_selected_transition_requires_the_start_of_voluntary_coverage(self):
        question = ('Tôi là nữ, tham gia BHXH tự nguyện từ năm 2009. '
                    'Tôi chọn diện chuyển tiếp, tuổi nghỉ hưu năm 2030 là bao nhiêu?')
        base = [('sex', 'female', 'nữ'), ('as_of', '2030', '2030')]
        for extra in ([], [('voluntary_start', {}, '2009')], [('voluntary_start', 2009, '2009')],
                      [('elect_normal', None, 'chọn diện chuyển tiếp')],
                      [('elect_normal', False, 'chọn diện chuyển tiếp')]):
            with self.subTest(extra=extra):
                out = self.extract(question, proposal('retirement_age', 'schedule', *base, *extra))
                self.assertEqual(out.status, 'need_input')
                self.assertIn(out.state.missing_key, ('voluntary_start', 'voluntary_months'))
                self.assertEqual(out.state.du_kien['sex'], 'female')
        regular = self.extract('Tôi là nữ, tôi chọn lộ trình chung cho năm 2030.',
                               proposal('retirement_age', 'schedule', *base, ('voluntary_start', {}, '2009'),
                                        ('elect_normal', True, 'chọn lộ trình chung')))
        self.assertEqual(regular.status, 'ok')
        self.assertIn('voluntary_start', regular.rejected_fields)

    def test_stale_quote_cannot_override_a_correction_about_the_same_person(self):
        first = self.extract('Tôi là nữ. Tôi hỏi tuổi nghỉ hưu năm 2026 hay 2027?',
                             proposal('retirement_age', 'schedule', ('sex', 'female', 'nữ')))
        for correction, keep in [('Tôi đính chính, tôi là nam.', False),
                                 ('Tôi đính chính, con tôi là nam.', True)]:
            with self.subTest(correction=correction):
                out = self.extract(correction + ' Tôi muốn tra tuổi năm 2026.',
                                   proposal('retirement_age', 'schedule', ('sex', False, 'nữ'),
                                            ('as_of', '2026', '2026')), first.state)
                self.assertEqual(out.state.du_kien.get('sex'), 'female' if keep else None)
                self.assertEqual('sex' in out.state.evidence, keep)

    def test_maternity_count_requires_actual_payment_by_the_claimant_in_the_birth_window(self):
        for sentence in ('tôi nghỉ không lương 8 tháng và không đóng BHXH bắt buộc các tháng đó',
                         'tôi không đóng BHXH bắt buộc 8 tháng',
                         'tôi ngừng đóng BHXH bắt buộc 8 tháng',
                         'tôi đã đóng viện phí 8 tháng tại đơn vị tham gia BHXH bắt buộc',
                         'chồng tôi đã đóng BHXH bắt buộc 8 tháng'):
            with self.subTest(sentence=sentence):
                text = 'Trong 12 tháng trước sinh, ' + sentence + '.'
                out = self.extract(text, proposal('maternity', 'eligibility',
                                                  ('eligible_bb_months_12', '8', '8 tháng')))
                self.assertNotIn('eligible_bb_months_12', out.state.du_kien)

    def test_birth_window_can_reuse_the_same_mothers_compulsory_scheme(self):
        for declaration, keep in [('Tôi chỉ tham gia BHXH bắt buộc.', True),
                                  ('Chồng tôi tham gia BHXH bắt buộc.', False),
                                  ('Tôi tham gia BHXH bắt buộc và tự nguyện.', False),
                                  ('Tôi cũng đóng tự nguyện. Tôi tham gia BHXH bắt buộc.', False),
                                  ('Tôi chưa tham gia BHXH bắt buộc.', False)]:
            with self.subTest(declaration=declaration):
                text = declaration + ' Trong 12 tháng trước sinh, tôi đã đóng được 8 tháng.'
                out = self.extract(text, proposal('maternity', 'eligibility',
                                                  ('eligible_bb_months_12', 8, '8 tháng')))
                self.assertEqual(out.state.du_kien.get('eligible_bb_months_12'), 8 if keep else None)

    def test_each_calendar_month_must_belong_to_a_contribution_statement(self):
        for statement, keep in [('Tôi đi khám thai tháng 01/2026 và tháng 02/2026', False),
                                ('Tôi không đóng BHXH tháng 01/2026 và tháng 02/2026', False),
                                ('Tôi đóng BHXH tháng 01/2026 và đi khám thai tháng 02/2026', False),
                                ('Tôi đóng BHXH các tháng 01/2026 và 02/2026', True)]:
            with self.subTest(statement=statement):
                wire = proposal('maternity', 'eligibility',
                                ('contribution_months', ['2026-01', '2026-02'], statement))
                out = self.extract(statement + '.', wire)
                self.assertEqual('contribution_months' in out.state.du_kien, keep)

    def test_monthly_expenses_cannot_be_used_as_contribution_wages(self):
        for label, keep in [('Viện phí', False), ('Lương thực lĩnh', False), ('Lương đóng', True)]:
            with self.subTest(label=label):
                text = f'Tôi mới đóng BHXH bắt buộc được 1 tháng. {label} tháng đó là 12 triệu.'
                out = self.extract(text, proposal('maternity', 'daily',
                                                  ('insured_wages', ['12000000'], '12 triệu')))
                self.assertEqual('insured_wages' in out.state.du_kien, keep)

    def test_unemployment_average_requires_the_last_paid_wage_period(self):
        for period, keep in [('3 tháng đã đóng gần nhất', False), ('6 tháng đầu tiên', False),
                             ('6 tháng đã đóng gần nhất', True)]:
            with self.subTest(period=period):
                text = f'Bình quân lương đóng BHTN của riêng {period} trước khi nghỉ là 9 triệu.'
                out = self.extract(text, proposal('unemployment', 'amount', ('avg_last_six', '9000000', '9 triệu')))
                self.assertEqual(out.state.du_kien.get('avg_last_six'), 9_000_000 if keep else None)
        text = 'Bình quân lương đóng BHTN của 6 tháng gần nhất sau khi nghỉ việc là 9 triệu.'
        out = self.extract(text, proposal('unemployment', 'amount', ('avg_last_six', 9000000, '9 triệu')))
        self.assertNotIn('avg_last_six', out.state.du_kien)

    def test_paid_count_matches_the_contract_window_ending_at_termination(self):
        for kind, label, window, event, keep in [
            ('regular', 'hợp đồng dài hạn', 48, 'nghỉ việc', False),
            ('regular', 'hợp đồng dài hạn', 24, 'sinh con', False),
            ('regular', 'hợp đồng dài hạn', 24, 'nghỉ thai sản', False),
            ('regular', 'hợp đồng dài hạn', 24, 'nghỉ việc', True),
            ('short', 'hợp đồng ngắn hạn', 24, 'nghỉ việc', False),
            ('short', 'hợp đồng ngắn hạn', 36, 'nghỉ việc', True),
        ]:
            with self.subTest(kind=kind, window=window, event=event):
                text = f'Tôi có {label}. Trong {window} tháng trước khi {event}, tôi đóng BHTN 15 tháng.'
                wire = proposal('unemployment', 'duration', ('recent_window_paid', '15', '15 tháng'),
                                ('contract_kind', kind, label))
                out = self.extract(text, wire)
                self.assertEqual(out.state.du_kien.get('recent_window_paid'), 15 if keep else None)

    def test_correcting_the_contract_reopens_a_count_for_the_previous_window(self):
        first = self.extract('Tôi có hợp đồng ngắn hạn. Trong 36 tháng trước khi nghỉ, tôi đóng BHTN 15 tháng.',
                             proposal('unemployment', 'duration', ('contract_kind', 'short', 'hợp đồng ngắn hạn'),
                                      ('recent_window_paid', 15, '15 tháng')))
        self.assertEqual(first.state.du_kien['recent_window_paid'], 15)
        second = self.extract('Tôi đính chính, tôi có hợp đồng dài hạn.',
                              proposal('unemployment', 'duration', ('contract_kind', 'regular', 'hợp đồng dài hạn')),
                              first.state)
        self.assertNotIn('recent_window_paid', second.state.du_kien)
        self.assertEqual(second.state.du_kien['contract_kind'], 'regular')

    def test_pending_claim_uses_the_qualifying_window_of_the_applicable_law(self):
        text = ('Tôi có hợp đồng dài hạn. Tôi nghỉ việc ngày 10/12/2025, nộp hồ sơ ngày 15/12/2025. '
                'Hồ sơ của tôi còn chờ quyết định khi luật mới có hiệu lực. '
                'Trong 24 tháng trước khi nghỉ việc, tôi đã đóng BHTN 15 tháng.')
        wire = proposal('unemployment', 'duration', ('end_on', '2025-12-10', '10/12/2025'),
                        ('filing_on', '2025-12-15', '15/12/2025'), ('contract_kind', 'regular', 'hợp đồng dài hạn'),
                        ('pending_at_transition', True, 'chờ quyết định khi luật mới có hiệu lực'),
                        ('recent_window_paid', 15, '15 tháng'))
        out = self.extract(text, wire)
        self.assertIs(out.state.du_kien['pending_at_transition'], True)
        self.assertEqual(out.state.du_kien.get('recent_window_paid'), 15)
        self.assertNotEqual(out.state.missing_key, 'recent_window_paid')

    def test_old_filing_rechecks_the_paid_window_after_the_decision_status_is_known(self):
        for months in (24, 48):
            with self.subTest(months=months):
                text = ('Tôi có hợp đồng dài hạn. Tôi nghỉ việc ngày 10/12/2025, nộp hồ sơ ngày 15/12/2025. '
                        f'Trong {months} tháng trước khi nghỉ việc, tôi đã đóng BHTN 15 tháng.')
                wire = proposal('unemployment', 'duration', ('end_on', '2025-12-10', '10/12/2025'),
                                ('filing_on', '2025-12-15', '15/12/2025'),
                                ('contract_kind', 'regular', 'hợp đồng dài hạn'), ('recent_window_paid', 15, '15 tháng'))
                first = self.extract(text, wire)
                self.assertEqual(first.state.missing_key, 'pending_at_transition')
                pending = self.extract('Có.', proposal('unemployment', 'duration',
                                                       ('pending_at_transition', True, 'Có')), first.state)
                self.assertEqual(pending.state.du_kien.get('recent_window_paid'), 15 if months == 24 else None)
                self.assertEqual(pending.state.missing_key == 'recent_window_paid', months != 24)
                resolved = self.extract('Không.', proposal('unemployment', 'duration',
                                                           ('pending_at_transition', False, 'Không')), first.state)
                self.assertEqual(resolved.status, 'no_authority')

    def test_preserved_balance_must_belong_to_the_quoted_contribution_period(self):
        text = ('Đợt cũ tôi đóng BHTN 48 tháng không được bảo lưu vì đã hưởng hết. '
                'Đợt mới tôi bảo lưu 18 tháng chưa hưởng.')
        for count, keep in [(48, False), (18, True)]:
            with self.subTest(count=count):
                out = self.extract(text, proposal('unemployment', 'duration',
                                                  ('unapplied_months', str(count), f'{count} tháng')))
                self.assertEqual(out.state.du_kien.get('unapplied_months'), count if keep else None)
        for text in ('Tôi không còn được bảo lưu 48 tháng đóng BHTN.',
                     'Tôi chưa từng được bảo lưu 48 tháng đóng BHTN.',
                     'Tôi đóng BHTN 48 tháng, trong đó bảo lưu 18 tháng.',
                     'Tôi đóng BHTN 48 tháng trong đó chỉ bảo lưu 18 tháng.'):
            with self.subTest(text=text):
                wire = proposal('unemployment', 'duration', ('unapplied_months', 48, '48 tháng'))
                self.assertNotIn('unapplied_months', self.extract(text, wire).state.du_kien)

    def test_window_given_before_contract_can_be_verified_when_contract_is_known(self):
        first = self.extract('Trong 36 tháng trước khi nghỉ, tôi đã đóng BHTN 15 tháng.',
                             proposal('unemployment', 'duration', ('recent_window_paid', 15, '15 tháng')))
        self.assertEqual(first.status, 'need_input')
        second = self.extract('Tôi có hợp đồng ngắn hạn.',
                              proposal('unemployment', 'duration', ('contract_kind', 'short', 'hợp đồng ngắn hạn')),
                              first.state)
        self.assertEqual(second.state.du_kien.get('recent_window_paid'), 15)

    def test_follow_up_count_uses_the_window_in_the_pending_question(self):
        first = self.extract('Tôi có hợp đồng dài hạn. Trong 48 tháng trước khi nghỉ, tôi đóng BHTN 15 tháng.',
                             proposal('unemployment', 'duration', ('contract_kind', 'regular', 'hợp đồng dài hạn'),
                                      ('recent_window_paid', 15, '15 tháng')))
        self.assertEqual(first.state.missing_key, 'recent_window_paid')
        self.assertIn('24 tháng trước khi nghỉ', first.question)
        for reply in ('14', '14 tháng'):
            with self.subTest(reply=reply):
                second = self.extract(reply, proposal('unemployment', 'duration', ('recent_window_paid', 14, reply)),
                                      first.state)
                self.assertEqual(second.state.du_kien.get('recent_window_paid'), 14)

    def test_direct_answer_with_a_calendar_list_needs_the_pending_contribution_question(self):
        first = self.extract('Tôi đang cố nhớ lịch đóng.', proposal('maternity', 'eligibility',
                             ('contribution_months', ['2026-01', '2026-02'], 'lịch đóng')))
        self.assertEqual(first.state.missing_key, 'contribution_months')
        reply = 'Tháng 01/2026 và tháng 02/2026.'
        wire = proposal('maternity', 'eligibility', ('contribution_months', ['2026-01', '2026-02'], reply))
        self.assertEqual(self.extract(reply, wire, first.state).state.du_kien.get('contribution_months'),
                         (date(2026, 1, 1), date(2026, 2, 1)))
        self.assertNotIn('contribution_months', self.extract(reply, wire).state.du_kien)

    def test_short_monthly_amount_answers_only_the_pending_wage_question(self):
        first = self.extract('Lương đóng của tôi là 10 triệu. Tôi hưởng trợ cấp thất nghiệp bao nhiêu?',
                             proposal('unemployment', 'amount', ('avg_last_six', 10000000, '10 triệu')))
        self.assertEqual(first.state.missing_key, 'avg_last_six')
        for reply, pending, keep in [('9 triệu đồng mỗi tháng.', first.state, True),
                                     ('9 triệu đồng/tháng.', first.state, True),
                                     ('9 triệu đồng mỗi năm.', first.state, False),
                                     ('9 triệu đồng/tháng.', None, False)]:
            with self.subTest(reply=reply, pending=bool(pending)):
                out = self.extract(reply, proposal('unemployment', 'amount', ('avg_last_six', 9000000, '9 triệu')),
                                   pending)
                self.assertEqual(out.state.du_kien.get('avg_last_six'), 9_000_000 if keep else None)

    def test_both_wire_formats_describe_the_type_for_each_calculator(self):
        for planned in (True, False):
            with self.subTest(planned=planned):
                wire = proposal('none', 'quy_dinh') if planned else {'bai_toan': 'none', 'chu_the': 'self', 'du_kien': []}
                client = FakeGemini(wire)
                out = extract_turn('Hồ sơ gồm những gì?', client, history=[] if planned else None, today=TODAY)
                self.assertEqual(out.status, 'none')
                request = client.calls[0]
                lines = request['system_instruction'].splitlines()
                maternity = next(line for line in lines if line.startswith('maternity — '))
                unemployment = next(line for line in lines if line.startswith('unemployment — '))
                self.assertIn('contribution_months:[date', maternity)
                self.assertIn('total_bb:integer', maternity)
                self.assertIn('role:mother|father', maternity)
                self.assertIn('avg_last_six:number', unemployment)
                self.assertNotIn('total_months:', unemployment)
                wire_facts = request['schema']['properties']['du_kien']
                self.assertEqual(wire_facts['type'], 'array')
                props = wire_facts['items']['properties']
                self.assertNotIn('enum', props['ten'])
                self.assertEqual(set(props), {'ten', 'gia_tri_json', 'trich_dan'})

    def test_one_private_safe_log_for_api_fallback(self):
        class FixedLegacy(AdaptiveRAG):
            def _legacy_answer(self, question, session, history):
                return 'Ứng viên cho hồ sơ 591237.', question

        engine = FixedLegacy(None, None, None, None, None, lambda _: nullcontext(),
                             llm=FakeGemini(TimeoutError()), calc_mode='on', today=lambda: TODAY)
        with self.assertLogs('astrobot.adaptive', level='INFO') as logs:
            answer = engine.answer('Hồ sơ 591237 tính tiền thế nào?')
        self.assertEqual(answer, 'Ứng viên cho hồ sơ 591237.')
        lines = [s for s in logs.output if 'calc_choice' in s]
        self.assertEqual(len(lines), 1)
        self.assertIn('extract_error', lines[0])
        self.assertIn('legacy', lines[0])
        self.assertNotIn('591237', '\n'.join(logs.output))


if __name__ == '__main__':
    unittest.main()
