"""Số tháng và mức hưởng trợ cấp thất nghiệp tính sẵn theo Điều 39 Luật Việc làm 74/2025."""
import unittest
from datetime import date

from paid_time import paid_months
from unemployment_fact import benefit_months, unemployment_fact


class UnemploymentFactTests(unittest.TestCase):
    def test_benefit_months(self):
        # Đủ 12–36 tháng: 3 tháng; mỗi 12 tháng thêm: 1 tháng; tối đa 12 tháng.
        for paid, months in ((11, 0), (12, 3), (24, 3), (36, 3), (47, 3), (48, 4), (60, 5), (144, 12), (300, 12)):
            self.assertEqual(benefit_months(paid), months, paid)

    def test_fact_from_years_or_months(self):
        self.assertIn('được hưởng 5 tháng', unemployment_fact('Tôi đóng thất nghiệp được 5 năm thì được hưởng mấy tháng'))
        self.assertIn('được hưởng 3 tháng', unemployment_fact(
            'Tôi đóng bảo hiểm thất nghiệp 24 tháng, vừa nghỉ việc. Tôi được hưởng mấy tháng?'))
        self.assertIn('chưa đủ 12 tháng', unemployment_fact('đóng bảo hiểm thất nghiệp 8 tháng có được hưởng không'))

    def test_dates_and_other_durations_not_taken_as_paid_time(self):
        fact = unemployment_fact('Em nghỉ việc tháng 6 năm 2025, đóng thất nghiệp được 2 năm thì hưởng mấy tháng')
        self.assertIn('đóng bảo hiểm thất nghiệp 24 tháng', fact)
        fact = unemployment_fact('nghỉ việc 2 tháng rồi, trước đó đóng bảo hiểm thất nghiệp 50 tháng thì hưởng mấy tháng')
        self.assertIn('được hưởng 4 tháng', fact)

    def test_thresholds_and_contract_length_not_taken_as_paid_time(self):
        # Tầng A 29/11: "hợp đồng từ 12 tháng trở lên" là loại hợp đồng, không phải đã đóng 12 tháng.
        fact = unemployment_fact('Điều kiện về số tháng đóng bhtn năm 2027 cho hợp đồng từ 12 tháng trở lên là gì?')
        self.assertTrue(fact is None or 'được hưởng 3 tháng' not in fact, fact)
        self.assertIsNone(paid_months('phải đóng từ đủ 12 tháng trở lên mới được hưởng à'))
        self.assertEqual(paid_months('em đóng đủ 12 tháng rồi'), 12)

    def test_filing_deadline_from_quit_date(self):
        from datetime import date
        today = date(2026, 11, 28)
        fact = unemployment_fact('Tôi nghỉ việc ngày 30/4 mà hơn 1 tháng sau công ty mới đưa quyết định thôi việc thì '
                                 'có còn kịp làm thất nghiệp không', today)
        self.assertIn('đến hết ngày 30/7', fact)
        self.assertIn('ngày chấm dứt hợp đồng lao động, không phải ngày nhận quyết định', fact)
        fact = unemployment_fact('em nghỉ việc 28/02/2026 thì hạn nộp hồ sơ thất nghiệp đến khi nào', today)
        self.assertIn('đến hết ngày 28/5/2026', fact)
        self.assertIn('đã qua', fact)
        fact = unemployment_fact('em nghỉ việc 30/11/2026 thì hạn nộp thất nghiệp', today)
        self.assertIn('đến hết ngày 28/2/2027', fact)
        self.assertNotIn('đã qua', fact)

    def test_review_cases(self):
        from datetime import date
        today = date(2026, 11, 28)
        # Kết luận có điều kiện (Điều 38): đơn phương nghỉ trái luật thì không được hưởng.
        self.assertIn('nếu đủ điều kiện hưởng tại Điều 38',
                      unemployment_fact('đóng bảo hiểm thất nghiệp 24 tháng thì được hưởng mấy tháng'))
        # Năm lẻ: 4,5 năm = 54 tháng -> 4 tháng; "3 năm rưỡi" = 42 tháng -> 3 tháng.
        self.assertIn('đóng bảo hiểm thất nghiệp 54 tháng', unemployment_fact('đóng BHTN 4,5 năm thì hưởng mấy tháng thất nghiệp'))
        self.assertIn('đóng bảo hiểm thất nghiệp 42 tháng', unemployment_fact('đóng thất nghiệp 3 năm rưỡi hưởng mấy tháng'))
        # Nghỉ thai sản, nghỉ phép không phải chấm dứt hợp đồng.
        self.assertIsNone(unemployment_fact('Tôi nghỉ thai sản từ ngày 1/8/2026, có được hưởng trợ cấp thất nghiệp không?', today))
        # RT003: "nghỉ việc 2 tháng" không phải thời gian đóng, kể cả khi truy vấn có thêm thuật ngữ chứa chữ "đóng".
        from query_router import expand_terms
        self.assertIsNone(unemployment_fact(expand_terms(
            'Tôi nghỉ việc 2 tháng rồi mà cty cũ chưa chốt sổ, không có tờ rời để làm thất nghiệp thì phải làm sao'), today))

    def test_mixed_schemes_bind_duration_to_bhtn(self):
        for text in ('đóng BHXH 20 năm, đóng BHTN 24 tháng',
                     'đóng 24 tháng BHTN và 20 năm BHXH',
                     'đóng BHXH 20 năm và BHTN 24 tháng'):
            with self.subTest(text=text):
                fact = unemployment_fact(text + ' thì hưởng thất nghiệp mấy tháng?')
                self.assertIn('đóng bảo hiểm thất nghiệp 24 tháng thì được hưởng 3 tháng', fact)
        for text in ('Tôi đã hưởng bảo hiểm thất nghiệp 6 tháng, trước đó đóng BHXH 20 năm.',
                     'Tôi đóng BHTN 24 tháng, đã hưởng bảo hiểm thất nghiệp 3 tháng.'):
            with self.subTest(text=text):
                result = unemployment_fact(text) or ''
                self.assertNotIn('đóng bảo hiểm thất nghiệp 6 tháng', result)
                if '24 tháng' in text:
                    self.assertIn('đóng bảo hiểm thất nghiệp 24 tháng', result)
        fact = unemployment_fact('Tôi đóng BHXH 20 năm, muốn hỏi thời gian hưởng trợ cấp thất nghiệp?') or ''
        self.assertNotIn('đóng bảo hiểm thất nghiệp 240 tháng', fact)

    def test_amount_needs_last_payment_period_and_region_for_cap(self):
        question = 'Bình quân lương đóng BHTN 100 triệu, trợ cấp thất nghiệp mỗi tháng bao nhiêu? '
        for extra in ('', 'Tôi ở vùng I.', 'Tháng cuối đóng là 6/2026.'):
            with self.subTest(extra=extra):
                fact = unemployment_fact(question + extra)
                self.assertIn('trước khi áp trần', fact)
                self.assertNotIn('mức hưởng mỗi tháng là 60.000.000 đồng', fact)
        for extra in ('Tháng cuối đóng BHTN là 6/2026, hiện cư trú ở vùng IV.',
                      'Tháng cuối đóng BHTN là 6/2025 ở vùng IV.',
                      'Tháng cuối đóng BHTN là 6/2026 ở vùng IV hoặc vùng I.'):
            with self.subTest(extra=extra):
                self.assertNotIn('18.500.000 đồng', unemployment_fact(question + extra))
        fact = unemployment_fact(question + 'Tháng cuối đóng BHTN là 6/2026 ở vùng IV.')
        self.assertIn('18.500.000 đồng', fact)
        self.assertIn('293/2025', fact)
        single_wage = unemployment_fact('Lương hiện tại 10 triệu, hỏi trợ cấp thất nghiệp. Tháng cuối đóng là 6/2026 ở vùng I.')
        self.assertIn('nếu 10.000.000 đồng là bình quân lương', single_wage.lower())

    def test_only_completed_unemployment_periods_count(self):
        for text in ('Tôi đóng BHTN chưa được 24 tháng.',
                     'Tôi đóng BHXH 20 năm, còn thiếu 24 tháng BHTN.',
                     'Tôi đóng BHXH 20 năm, cần đóng BHTN 24 tháng mới đủ điều kiện à?'):
            with self.subTest(text=text):
                fact = unemployment_fact(text + ' Thời gian hưởng thất nghiệp là bao lâu?') or ''
                self.assertNotIn('đóng bảo hiểm thất nghiệp 24 tháng thì được hưởng', fact)
        fact = unemployment_fact('Tôi đã đóng BHTN 48 tháng, dự kiến đóng BHTN thêm 24 tháng. '
                                 'Bây giờ được hưởng thất nghiệp mấy tháng?')
        self.assertIn('đóng bảo hiểm thất nghiệp 48 tháng thì được hưởng 4 tháng', fact)

    def test_successive_period_keeps_scheme_when_not_repeated(self):
        question = ('Tôi đã đóng BHTN 24 tháng ở công ty A, sau đó đóng thêm 24 tháng ở công ty B. '
                    'Tôi chưa từng hưởng trợ cấp thất nghiệp. Thời gian hưởng là bao lâu?')
        self.assertIn('48 tháng thì được hưởng 4 tháng', unemployment_fact(question))

    def test_unclear_overlap_requires_total(self):
        fact = unemployment_fact('Tôi đóng BHTN 24 tháng ở công ty A và đóng BHTN 24 tháng ở B. '
                                 'Được hưởng bao lâu?')
        self.assertIn('xác nhận', fact)
        self.assertNotIn('tháng thì được hưởng', fact)

    def test_previous_award_with_explicit_unused_total(self):
        question = ('Tôi đã đóng BHTN 60 tháng và đã hưởng 3 tháng trợ cấp thất nghiệp. '
                    'Tổng thời gian đóng BHTN chưa hưởng tính cả bảo lưu là 24 tháng. Lần này được mấy tháng?')
        self.assertIn('24 tháng thì được hưởng 3 tháng', unemployment_fact(question))

    def test_last_contribution_region_precedes_numeric_month(self):
        question = 'Bình quân lương đóng BHTN 100 triệu. Tháng cuối tôi đóng BHTN ở vùng IV là 6/2026.'
        self.assertIn('Trần trợ cấp là', unemployment_fact(question))

    def test_monthly_cap(self):
        fact = unemployment_fact('trợ cấp thất nghiệp tối đa được bao nhiêu tiền 1 tháng')
        self.assertIn('tối đa không quá 05 lần mức lương tối thiểu vùng', fact)
        # T041 hỏi thời gian hưởng tối đa, không hỏi tiền.
        self.assertIsNone(unemployment_fact('Thời gian hưởng trợ cấp thất nghiệp tối đa trong một lần hưởng là bao nhiêu tháng?'))

    def test_fact_with_salary(self):
        fact = unemployment_fact('lương đóng bảo hiểm 6 tháng cuối của em là 8 triệu thì thất nghiệp mỗi tháng được bao nhiêu tiền')
        self.assertIn('4.800.000 đồng', fact)
        self.assertIn('05 lần mức lương tối thiểu', fact)

    def test_no_fact_for_other_questions(self):
        for text in ('Mức đóng bảo hiểm xã hội tự nguyện?', 'Tôi đóng bảo hiểm xã hội 20 năm thì lương hưu bao nhiêu',
                     'Hồ sơ hưởng trợ cấp thất nghiệp gồm những gì'):
            self.assertIsNone(unemployment_fact(text), text)


class TangA4Tests(unittest.TestCase):
    """Tầng A 29/11: lương viết đủ số, "6 thang cuoi" không dấu không phải thời gian đóng."""

    def test_amount_from_full_number(self):
        from question_text import clean_question
        text = clean_question('Nam 2027, du dieu kien huong that nghiep, binh quan luong dong 6 thang cuoi 7.500.000 '
                              'dong, gia su chua cham tran thi nhan bao nhieu moi thang?')
        fact = unemployment_fact(text, date(2026, 11, 29))
        self.assertIn('4.500.000 đồng', fact)
        self.assertNotIn('chưa đủ 12 tháng', fact)

    def test_contribution_question_is_not_benefit_amount(self):
        for question in ('anh làm hợp đồng lao động năm 2026, căn cứ đóng 29.200.000 đồng, tiền bảo hiểm thất nghiệp trừ '
                         'vào lương của tôi là bao nhiêu?',
                         'Lương đóng bảo hiểm 23.500.000 đồng năm 2027, chỉ tính phần bảo hiểm thất nghiệp người lao động '
                         'phải đóng thì bao nhiêu tiền?'):
            self.assertNotIn('mức hưởng mỗi tháng là', unemployment_fact(question, date(2026, 11, 29)) or '', question)

    def test_unaccented_contribution_question(self):
        from question_text import clean_question
        for question in ('chi lam hop dong lao dong nam 2027, can cu dong 20.300.000 dong, tien bao hiem that nghiep tru '
                         'vao luong cua toi la bao nhieu?',
                         'Luong dong bao hiem 28.500.000 dong nam 2027, chi tinh phan bao hiem that nghiep nguoi lao dong '
                         'phai dong thi bao nhieu tien?'):
            text = clean_question(question, date(2026, 11, 29))
            self.assertNotIn('mức hưởng mỗi tháng là', unemployment_fact(text, date(2026, 11, 29)) or '', text)

    def test_contract_length_is_not_paid_time(self):
        from question_text import clean_question
        text = clean_question('Dieu kien ve so thang dong bao hiem that nghiep nam 2026 cho hop dong tu 12 thang tro '
                              'len la gi?')
        fact = unemployment_fact(text, date(2026, 11, 29)) or ''
        self.assertNotIn('đóng bảo hiểm thất nghiệp 12 tháng thì', fact)


class NextStepTests(unittest.TestCase):
    """Tầng C (MOC06, NT005, NT020): thiếu nơi nộp, hạn nộp, ngày bắt đầu hưởng."""

    def test_benefit_answer_has_filing_and_start_day(self):
        fact = unemployment_fact('đóng bảo hiểm thất nghiệp 5 năm, lương đóng 6 tháng cuối 10 triệu thì được hưởng trợ cấp '
                                 'thất nghiệp mấy tháng, mỗi tháng bao nhiêu', date(2026, 11, 29))
        for part in ('điểm c khoản 1 Điều 38', '03 tháng', 'khoản 3 Điều 39', 'ngày làm việc thứ 11', 'Điều 40',
                     'tổ chức dịch vụ việc làm công'):
            self.assertIn(part, fact)

    def test_not_enough_months_has_no_next_steps(self):
        fact = unemployment_fact('đóng bảo hiểm thất nghiệp 6 tháng thì có được hưởng thất nghiệp không', date(2026, 11, 29))
        self.assertNotIn('ngày làm việc thứ 11', fact)


class PaidTimeR3Tests(unittest.TestCase):
    def test_r3_01_salary_window_is_not_time_paid(self):
        text = 'Bình quân lương đóng bảo hiểm thất nghiệp của 6 tháng gần đây là bao nhiêu?'
        personal_claim = 'đóng bảo hiểm thất nghiệp 6 tháng' in (unemployment_fact(text) or '')
        self.assertEqual((paid_months(text), personal_claim), (None, False))

    def test_r3_03_comma_before_explicit_total(self):
        self.assertEqual(paid_months('Tôi đã đóng BHTN, tổng cộng 18 tháng.'), 18)

    def test_r3_04_expanding_bhxh_preserves_explicit_duration(self):
        self.assertEqual(paid_months('Tôi đóng BHXH bắt buộc ở hai công ty tổng cộng 20 năm.'), 240)

    def test_r3_05_nam_as_year_then_nam_as_five(self):
        self.assertEqual(paid_months('Tôi đã đóng 1 năm năm tháng.'), 17)


if __name__ == '__main__':
    unittest.main()
