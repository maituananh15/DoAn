"""Dữ kiện tính sẵn: rút BHXH một lần, mức đóng của người lao động, thiếu năm đóng để có lương hưu."""
import unittest
from datetime import date

from benefit_facts import (contribution_fact, survivor_fact, pension_rate_fact, pension_shortfall_fact, voluntary_maternity_fact,
                           withdraw_once_fact)


class WithdrawOnceTests(unittest.TestCase):
    def test_lists_cases_and_pre_2025_condition(self):
        for text in ('nghỉ việc chốt sổ xong bao lâu thì rút 1 lần được', 'Em rút bảo hiểm mà chưa có tiền ạ',
                     'điều kiện hưởng bảo hiểm xã hội một lần'):
            fact = withdraw_once_fact(text)
            self.assertIn('có thời gian đóng bảo hiểm xã hội trước ngày 01/7/2025', fact, text)
            self.assertIn('chưa đủ 20 năm', fact)
            self.assertIn('ra nước ngoài để định cư', fact)
            self.assertIn('khoản 1 Điều 70 Luật Bảo hiểm xã hội số 41/2024/QH15', fact)

    def test_keeps_law_wording_not_belonging_to_compulsory_group(self):
        fact = withdraw_once_fact('rút bảo hiểm xã hội một lần cần gì')
        self.assertIn('không thuộc đối tượng tham gia bảo hiểm xã hội bắt buộc', fact)

    def test_not_for_other_one_time_benefits(self):
        for text in ('sinh con được trợ cấp 1 lần bao nhiêu', 'Mức đóng bảo hiểm xã hội tự nguyện?'):
            self.assertIsNone(withdraw_once_fact(text), text)


class WithdrawAmountTests(unittest.TestCase):
    # Câu mốc M02: 7 năm từ 2018 → 14 tháng bình quân; nghỉ việc 6 tháng → còn khoảng 6 tháng nữa.
    def test_m02_months_and_wait(self):
        fact = withdraw_once_fact('em nghỉ việc được 6 tháng rồi, đóng bhxh 7 năm từ 2018, giờ muốn rút 1 lần được không, '
                                  'được khoảng bao nhiêu tiền')
        for part in ('điểm b khoản 3 Điều 70', '14 tháng', 'còn khoảng 6 tháng'):
            self.assertIn(part, fact)

    def test_salary_gives_rough_amount(self):
        fact = withdraw_once_fact('đóng bhxh 5 năm từ năm 2019, lương 8 triệu, rút 1 lần được bao nhiêu')
        self.assertIn('10 tháng', fact)
        self.assertIn('80.000.000 đồng', fact)

    def test_split_before_and_after_2014(self):
        # Tầng A khung rut_hon_hop: 9 năm trước 2014 × 1,5 + 4 năm từ 2014 × 2 = 21,5 tháng × 25.900.000.
        fact = withdraw_once_fact('Tôi đủ điều kiện rút bảo hiểm xã hội một lần, đóng tròn 9 năm trước 2014 và 4 năm từ '
                                  '2014, bình quân lương đã điều chỉnh 25.900.000 đồng thì nhận bao nhiêu?')
        for part in ('điểm a và điểm b khoản 3 Điều 70', '21,5 tháng', '556.850.000 đồng'):
            self.assertIn(part, fact)
        fact = withdraw_once_fact('đủ điều kiện hưởng bảo hiểm xã hội một lần, có 0 năm trước 2014 và 11 năm từ 2014 trở đi, '
                                  'lương bình quân đã điều chỉnh 23.300.000 đồng, rút 1 lần được bao nhiêu')
        self.assertIn('512.600.000 đồng', fact)

    def test_after_2013_means_from_2014(self):
        fact = withdraw_once_fact('Tính tiền bảo hiểm xã hội một lần: 5 năm trước 2014, 0 năm sau 2013, lương bình quân '
                                  'sau điều chỉnh 6.100.000 đồng, đã đủ điều kiện rút.')
        self.assertIn('45.750.000 đồng', fact)

    def test_years_before_2014_not_computed(self):
        self.assertNotIn('Cụ thể', withdraw_once_fact('đóng bhxh 15 năm từ 2005, rút 1 lần được bao nhiêu'))


class ContributionTests(unittest.TestCase):
    def test_ten_point_five_percent_breakdown(self):
        for text in ('sai rồi, tháng nào tôi cũng bị trừ 10,5% mà', 'người lao động bị trừ lương đóng bảo hiểm bao nhiêu phần trăm'):
            fact = contribution_fact(text)
            self.assertIn('8%', fact, text)
            self.assertIn('1,5%', fact)
            self.assertIn('1%', fact)
            self.assertIn('10,5%', fact)
            self.assertIn('3% vào quỹ ốm đau và thai sản do người sử dụng lao động đóng', fact)

    def test_unemployment_part_only_for_vietnamese_citizens(self):
        self.assertIn('công dân Việt Nam', contribution_fact('tháng nào tôi cũng bị trừ 10,5% lương'))

    def test_not_for_voluntary_or_unrelated(self):
        for text in ('Mức đóng bảo hiểm xã hội tự nguyện là bao nhiêu phần trăm', 'lãnh thất nghiệp được bao nhiêu phần trăm lương'):
            self.assertIsNone(contribution_fact(text), text)


class ContributionAmountTests(unittest.TestCase):
    # Câu mốc M10 (29/11/2026): lương 10 triệu → người lao động bị trừ 1.050.000, công ty đóng thêm 2.150.000.
    def test_employee_amount_from_salary(self):
        fact = contribution_fact('lương 10 triệu thì mỗi tháng em bị trừ bao nhiêu tiền bảo hiểm')
        self.assertIn('1.050.000 đồng', fact)
        self.assertIn('800.000', fact)
        self.assertIn('150.000', fact)
        self.assertIn('100.000', fact)
        self.assertNotIn('2.150.000', fact)

    def test_employer_amount_when_asked(self):
        fact = contribution_fact('lương 10 triệu thì mỗi tháng em bị trừ bao nhiêu tiền bảo hiểm, công ty đóng thêm bao nhiêu')
        self.assertIn('Điều 34', fact)
        self.assertIn('2.150.000 đồng', fact)
        self.assertIn('0,5%', fact)
        self.assertIn('8.950.000', fact)

    def test_worker_pays_wording_without_deduct(self):
        # Thử giọng 30/11: "người lao động đóng bảo hiểm bao nhiêu mỗi tháng" không có chữ "trừ" → không tính sẵn,
        # câu trả lời thiếu phần bảo hiểm y tế 1,5%.
        for text in ('lương tôi 12 triệu thì người lao động đóng bảo hiểm bao nhiêu mỗi tháng.',
                     'lương 12 triệu thì tôi phải đóng bảo hiểm bao nhiêu tiền'):
            fact = contribution_fact(text)
            self.assertIsNotNone(fact, text)
            self.assertIn('1.260.000 đồng', fact)
            self.assertIn('180.000', fact)

    def test_years_question_is_not_contribution_amount(self):
        for text in ('lương 12 triệu thì tôi phải đóng bảo hiểm bao nhiêu năm để có lương hưu',
                     'công ty đóng bảo hiểm cho tôi lương 12 triệu thì công ty đóng bao nhiêu'):
            self.assertNotIn('1.260.000 đồng', contribution_fact(text) or '', text)

    def test_salary_forms(self):
        self.assertIn('787.500', contribution_fact('lương 7,5 triệu bị trừ bảo hiểm bao nhiêu'))
        self.assertIn('525.000', contribution_fact('lương đóng bh 5tr thì bị trừ bao nhiêu'))
        self.assertIn('630.000', contribution_fact('lương 6.000.000 đồng bị trừ bảo hiểm bao nhiêu'))

    def test_salary_named_as_contribution_base(self):
        fact = contribution_fact('chị làm hợp đồng lao động, căn cứ đóng 23.400.000 đồng, tiền bảo hiểm xã hội trừ vào '
                                 'lương la bao nhiêu')
        self.assertIn('1.872.000 đồng', fact)

    def test_no_salary_keeps_rate_only(self):
        fact = contribution_fact('bị trừ bảo hiểm bao nhiêu phần trăm lương')
        self.assertIn('10,5%', fact)
        self.assertNotIn('đồng/tháng', fact)


class PensionShortfallTests(unittest.TestCase):
    def test_short_by_one_year(self):
        fact = pension_shortfall_fact('tôi đã 60 tuổi rồi mà mới đóng được 14 năm thôi thì có cách nào để được lương hưu không')
        self.assertIn('còn thiếu 1 năm', fact)
        self.assertIn('không quá 5 năm', fact)
        self.assertIn('tối đa 06 tháng', fact)

    def test_short_more_than_six_months_quotes_khoan_7_dieu_33(self):
        # S010: Gemini chép "tham gia bảo hiểm xã hội tự nguyện" thay vì đúng chữ luật "đóng tiếp bảo hiểm xã hội tự
        # nguyện" (đoạn 2 khoản 7 Điều 33); cách đóng một lần cho đủ 15 năm phải nằm trong câu kết luận.
        fact = pension_shortfall_fact('Tôi năm nay 60 tuổi, đã đóng bảo hiểm xã hội được 14 năm, vậy tôi có thể đóng tiếp '
                                      'để đủ chế độ hưởng lương hưu không?')
        self.assertIn('có quyền đóng tiếp bảo hiểm xã hội tự nguyện', fact)
        conclusion = fact.split('Như vậy, ', 1)[1]
        self.assertIn('còn thiếu 1 năm', conclusion)
        self.assertIn('đóng tiếp bảo hiểm xã hội tự nguyện', conclusion)
        self.assertIn('đóng một lần', conclusion)
        self.assertEqual(fact.count('Như vậy, '), 1, fact)

    def test_short_six_months_or_less_pays_once(self):
        conclusion = pension_shortfall_fact('đóng 14 năm 8 tháng có được lương hưu không').split('Như vậy, ', 1)[1]
        self.assertIn('đóng tiếp một lần cho số tháng còn thiếu', conclusion)
        self.assertNotIn('tự nguyện', conclusion)

    def test_short_more_than_five_years_cannot_pay_once(self):
        conclusion = pension_shortfall_fact('tôi mới đóng bhxh 8 năm thì có lương hưu không').split('Như vậy, ', 1)[1]
        self.assertIn('còn thiếu 7 năm', conclusion)
        self.assertIn('đóng tiếp bảo hiểm xã hội tự nguyện', conclusion)
        self.assertIn('chưa thể đóng một lần', conclusion)

    def test_years_and_months(self):
        self.assertIn('còn thiếu 4 tháng', pension_shortfall_fact('đóng 14 năm 8 tháng có được lương hưu không'))
        self.assertIn('còn thiếu 3 năm', pension_shortfall_fact('tôi đóng được 12 năm rồi thì phải đóng thêm mấy năm nữa mới có lương hưu'))

    def test_decimal_years_and_disability_case(self):
        self.assertIn('còn thiếu 6 tháng', pension_shortfall_fact('Đóng BHXH 14,5 năm có được lương hưu không'))
        self.assertIn('còn thiếu 6 tháng', pension_shortfall_fact('đóng 14 năm rưỡi rồi có lương hưu không'))
        fact = pension_shortfall_fact('Tôi nam 55 tuổi, suy giảm khả năng lao động 81%, đã đóng BHXH 14 năm 8 tháng, có được nghỉ hưu sớm không?')
        self.assertIn('Điều 65', fact)
        self.assertIn('từ đủ 20 năm', fact)

    def test_enough_years_or_other_topic(self):
        for text in ('Tôi đóng 20 năm thì lương hưu bao nhiêu', 'đóng 14 năm rồi muốn rút một lần',
                     'đóng thất nghiệp 14 năm hưởng mấy tháng'):
            self.assertIsNone(pension_shortfall_fact(text), text)


class VoluntaryMaternityTests(unittest.TestCase):
    def test_voluntary_birth_allowance(self):
        # RT037: hỏi "có được tiền thai sản không" mà trả lời thiếu mức 2.000.000 đồng.
        fact = voluntary_maternity_fact('em đóng bảo hiểm tự nguyện thì sinh con có được tiền thai sản không')
        self.assertIn('2.000.000 đồng cho mỗi con', fact)
        self.assertIn('từ đủ 06 tháng trở lên trong thời gian 12 tháng trước khi sinh con', fact)
        self.assertIsNone(voluntary_maternity_fact('Mức đóng bảo hiểm xã hội tự nguyện là bao nhiêu'))
        self.assertIsNone(voluntary_maternity_fact('Nghỉ sinh được mấy tháng'))



class SecondReviewTests(unittest.TestCase):
    def test_long_phrase_after_pay_word_read_whole(self):
        self.assertIn('còn thiếu 1 tháng', pension_shortfall_fact(
            'Tôi đóng bảo hiểm xã hội bắt buộc tổng cộng 14 năm 11 tháng, đủ tuổi rồi thì đóng thêm mấy tháng để có lương hưu?'))

    def test_disability_shortfall_counts_against_20_years(self):
        fact = pension_shortfall_fact('Tôi nam 55 tuổi, suy giảm khả năng lao động 81%, đã đóng BHXH 14 năm 8 tháng, có được nghỉ hưu sớm không?')
        self.assertIn('còn thiếu 5 năm 4 tháng', fact)

    def test_voluntary_maternity_mentions_compulsory_priority(self):
        fact = voluntary_maternity_fact('Em đủ điều kiện thai sản bắt buộc lẫn tự nguyện, có được nhận thêm 2 triệu tự nguyện không?')
        self.assertIn('chỉ được hưởng chế độ thai sản trong bảo hiểm xã hội bắt buộc', fact)
        self.assertIsNone(voluntary_maternity_fact('Tôi sinh năm 1965, đóng BHXH tự nguyện 14 năm, năm 2027 đủ tuổi nghỉ hưu chưa?'))

    def test_pensioner_and_foreigner_excluded(self):
        self.assertIsNone(contribution_fact('Tôi đang hưởng lương hưu, ký hợp đồng làm lại, bị trừ bảo hiểm bao nhiêu phần trăm?'))
        self.assertIsNone(withdraw_once_fact('Em là người Nhật, giấy phép lao động hết hạn không gia hạn, rút BHXH một lần ngay được không?'))



class SurvivorTests(unittest.TestCase):
    """Câu mốc M09 (29/11): người đang hưởng lương hưu mất → mai táng, tuất hằng tháng hoặc một lần, hạn 90 ngày."""

    def test_pensioner_death_m09(self):
        fact = survivor_fact('bố em đang hưởng lương hưu thì mất, nhà em được nhận những khoản gì, bao nhiêu')
        self.assertTrue(fact.startswith('Theo khoản 1 và khoản 2 Điều 85 Luật Bảo hiểm xã hội số 41/2024/QH15'), fact)
        for part in ('25.300.000 đồng', '1.265.000 đồng', '1.771.000 đồng', '48 tháng lương hưu', '0,5 tháng',
                     '90 ngày', 'Điều 91'):
            self.assertIn(part, fact)

    def test_reference_follows_death_month(self):
        for when in ('tháng 6/2026', 'ngày 30/6/2026', 'tháng sáu năm hai nghìn không trăm hai mươi sáu',
                     'trước tháng 7/2026', 'năm 2026', 'tháng 6'):
            with self.subTest(when=when):
                fact = survivor_fact(f'Bố tôi đang hưởng lương hưu mất {when}, trợ cấp mai táng bao nhiêu?')
                self.assertIn('10 lần mức tham chiếu', fact)
                self.assertNotIn('25.300.000 đồng', fact)
        earlier = survivor_fact('Bố tôi đang hưởng lương hưu mất tháng 6/2026. Tôi nghe mức tham chiếu hiện nay 2.530.000 đồng, mai táng bao nhiêu?')
        self.assertNotIn('25.300.000 đồng', earlier)
        fact = survivor_fact('Bố tôi đang hưởng lương hưu mất ngày 01/7/2026, tiền mai táng là bao nhiêu?')
        self.assertIn('25.300.000 đồng', fact)

    def test_reference_level_given_by_asker(self):
        for month in ('tháng mất', 'th mất'):
            with self.subTest(month=month):
                fact = survivor_fact(f'Người đang hưởng lương hưu mất, giả sử mức tham chiếu {month} '
                                     '2500000 đồng thì trợ cấp mai táng bao nhiêu?')
                self.assertIn('25.000.000 đồng', fact)
                self.assertIn('như người hỏi giả định', fact)

    def test_new_reference_after_comma_does_not_price_previous_month(self):
        question = ('Bố đang hưởng lương hưu mất tháng 6/2026. Nếu mức tham chiếu là 2.530.000 đồng, '
                    'áp dụng từ tháng 7/2026, mai táng được bao nhiêu?')
        self.assertNotIn('25.300.000 đồng', survivor_fact(question))

    def test_monthly_award_uses_following_year(self):
        question = ('Bố đang hưởng lương hưu mất ngày 31/12/2026. Giả sử mức tham chiếu tháng mất là '
                    '2.000.000 đồng. Tiền tuất kỳ đầu cho con còn mẹ nuôi là bao nhiêu?')
        fact = survivor_fact(question)
        for value in ('20.000.000 đồng', 'tháng 1/2027', '1.265.000 đồng'):
            self.assertIn(value, fact)

    def test_other_wording(self):
        self.assertIsNotNone(survivor_fact('mẹ tôi đang lãnh lương hưu vừa qua đời thì gia đình được hưởng gì'))

    def test_not_for_living_or_voluntary_or_unrelated(self):
        for text in ('bố em đang hưởng lương hưu, đi khám bhyt được bao nhiêu',
                     'người hưởng lương hưu từ bhxh tự nguyện mất thì được gì',
                     'người lao động đang đóng bhxh bị tai nạn mất thì được gì'):
            self.assertIsNone(survivor_fact(text), text)


class PensionRateTests(unittest.TestCase):
    """NT010-NT013 (28/11): Gemini nêu công thức khoản 1 Điều 66 nhưng không tự tính ra tỷ lệ."""
    LAW = 'Luật Bảo hiểm xã hội số 41/2024/QH15'

    def rate(self, text):
        fact = pension_rate_fact(text)
        self.assertIsNotNone(fact, text)
        self.assertTrue(fact.startswith(f'Theo khoản 1 Điều 66 {self.LAW}'), fact)
        return fact.split('Như vậy, ', 1)[1]

    def test_male_over_20_years(self):
        self.assertIn('49%', self.rate('chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì sau này lương hưu được '
                                       'bao nhiêu phần trăm'))

    def test_female(self):
        self.assertIn('65%', self.rate('chị là nữ, đóng bảo hiểm xã hội 25 năm thì lương hưu được mấy phần trăm'))

    def test_male_15_to_20_years(self):
        self.assertIn('42%', self.rate('lao động nam đóng 17 năm thì lương hưu bao nhiêu phần trăm'))
        self.assertIn('40%', self.rate('Lao động nam đủ điều kiện nghỉ hưu, đóng BHXH 15 năm thì tỷ lệ lương hưu là bao nhiêu?'))

    def test_capped_at_75(self):
        self.assertIn('75%', self.rate('nam đóng bhxh 35 năm thì lương hưu có được 75% không'))
        self.assertIn('75%', self.rate('nữ đóng 32 năm thì lương hưu bao nhiêu %'))

    def test_age_adds_retirement_year_and_projection_m01(self):
        # M8: nêu tuổi chưa phải là hỏi đóng tiếp, năm nghỉ hưu hay bảo lưu. C15: bỏ "sau này" khỏi câu vì "sau này" là
        # hỏi tỷ lệ lúc nghỉ hưu (test_later_pension_rate_projects_to_retirement).
        fact = pension_rate_fact('chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì lương hưu được bao '
                                 'nhiêu phần trăm', today=date(2026, 11, 29))
        self.assertIn('49%', fact)
        for part in ('khoản 2 Điều 169', 'năm 2030', '57%', 'Điều 71', 'bảo lưu', 'không quá 05 tuổi'):
            self.assertNotIn(part, fact)

    def test_pension_amount_from_average_salary(self):
        # Tầng A khung huu_tien: nam 25 năm → 55% × 13.500.000 = 7.425.000 đồng.
        fact = pension_rate_fact('Tính lương hưu cho nam đủ tuổi, tròn 25 năm bảo hiểm xã hội, mức bình quân lương đã '
                                 'điều chỉnh 13.500.000 đồng giúp tôi.')
        self.assertIsNotNone(fact)
        self.assertIn('55%', fact)
        self.assertIn('7.425.000 đồng', fact)

    def test_years_written_before_word_dong(self):
        self.assertIn('67%', self.rate('Người lao động nam đã đủ tuổi hưu và có 31 năm đóng thì lương hưu được mấy phần trăm'))
        fact = pension_rate_fact('chị là nữ, 25 năm đóng, bình quân tiền lương bảo hiểm xã hội đã điều chỉnh 12.100.000 '
                                 'đồng, đủ tuổi thì nhận lương hưu bao nhiêu tiền')
        self.assertIn('7.865.000 đồng', fact)

    def test_age_already_retired_no_projection(self):
        fact = pension_rate_fact('nam 63 tuổi đóng 22 năm thì lương hưu bao nhiêu phần trăm', today=date(2026, 11, 29))
        self.assertNotIn('Điều 71', fact)

    def test_unknown_gender_gives_both(self):
        verdict = self.rate('đóng bảo hiểm 22 năm thì lương hưu bao nhiêu phần trăm')
        self.assertIn('lao động nữ', verdict)
        self.assertIn('lao động nam', verdict)
        self.assertIn('59%', verdict)
        self.assertIn('49%', verdict)

    def test_not_for_other_cases(self):
        for text in ('từ tháng 7 năm nay lương hưu tăng bao nhiêu phần trăm',
                     'đóng 12 năm thì lương hưu bao nhiêu phần trăm',
                     'đóng 22 năm 5 tháng thì lương hưu bao nhiêu phần trăm',
                     'Tỷ lệ lương hưu hằng tháng tối đa theo Luật BHXH 2024 là bao nhiêu?',
                     'Nghỉ hưu sớm do suy giảm khả năng lao động, đóng 25 năm thì lương hưu bao nhiêu phần trăm',
                     'đóng 20 năm rút một lần được bao nhiêu'):
            self.assertIsNone(pension_rate_fact(text), text)


class TangA4PensionTests(unittest.TestCase):
    def test_monthly_pension_question(self):
        fact = pension_rate_fact('Tôi là nam đủ tuổi hưu, đóng BHXH 31 năm, bình quân lương đóng sau điều chỉnh '
                                 '26.900.000 đồng thì lương hưu tháng bao nhiêu?')
        self.assertIn('18.023.000 đồng', fact)

    def test_unaccented_rate_question(self):
        from question_text import clean_question
        fact = pension_rate_fact(clean_question('Nguoi lao dong nam da du tuoi huu va co 18 nam dong thi luong huu '
                                                'duoc may phan tram?'))
        self.assertIn('43%', fact)


class EmployerContributionTests(unittest.TestCase):
    """Tầng C NT015 (29/11): "công ty phải đóng bao nhiêu phần trăm" không có dữ kiện, Gemini nói ngữ cảnh không có."""

    def test_employer_rate_without_salary(self):
        from benefit_facts import contribution_fact
        fact = contribution_fact('công ty phải đóng bao nhiêu phần trăm bảo hiểm xã hội cho người lao động')
        self.assertIn('khoản 1 Điều 34', fact)
        self.assertIn('21,5%', fact.split('Như vậy, ', 1)[1])

    def test_employer_rate_with_salary(self):
        from benefit_facts import contribution_fact
        fact = contribution_fact('lương 10 triệu thì công ty phải đóng bao nhiêu phần trăm bảo hiểm xã hội')
        self.assertIn('2.150.000 đồng', fact)

    def test_rewritten_follow_up_names_employer_after_rate(self):
        from benefit_facts import contribution_fact
        fact = contribution_fact('Mức đóng bảo hiểm xã hội hằng tháng đối với người sử dụng lao động là bao nhiêu phần '
                                 'trăm đối với người lao động có mức lương 10 triệu đồng? (người sử dụng lao động)')
        self.assertIn('21,5%', fact)
        self.assertIn('2.150.000 đồng', fact)

    def test_worker_share_question_with_typo_is_not_employer(self):
        from benefit_facts import contribution_fact
        for question in ('Năm 2026 tôi làm công ty, lương làm căn cứ đóng bảo hiểm xã hội là 15.300.000 đồng, phần người '
                         'lao động bị tru mỗi tháng bao nhiêu?',
                         'Năm 2027 tôi làm công ty, lương làm căn cứ đóng bảo hiểm y tế là 27.900.000 đồng, phần người lao '
                         'động bị trrừ mỗi thang bao nhiêu?'):
            self.assertNotIn('công ty đóng tổng cộng 21,5%', contribution_fact(question) or '', question)

    def test_worker_deduction_unchanged(self):
        from benefit_facts import contribution_fact
        fact = contribution_fact('lương 10 triệu thì mỗi tháng tôi bị trừ bao nhiêu phần trăm bảo hiểm xã hội')
        self.assertIn('10,5%', fact)


if __name__ == '__main__':
    unittest.main()
