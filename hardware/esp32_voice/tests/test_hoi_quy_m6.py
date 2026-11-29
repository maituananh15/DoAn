"""Lỗi dữ kiện phát hiện khi rà soát M6 (29/11/2026): mỗi test là một câu tái hiện lỗi."""
import unittest

from datetime import date

from benefit_facts import disability_pension_fact, pension_rate_fact, pension_shortfall_fact, survivor_fact, withdraw_once_fact
from maternity_facts import father_leave_fact, mother_leave_fact
from paid_time import paid_months
from intents import HOTLINE_REPLY, match_intent
from question_text import clean_question
from sickness_facts import sickness_rate_fact


class DecimalYearsOfInsuranceTests(unittest.TestCase):
    """Lỗi 2: "14,5 năm BHXH" bị đọc thành 5 năm."""

    def test_decimal_years_without_word_pay(self):
        self.assertEqual(paid_months('Tôi đã có 14,5 năm BHXH, muốn hưởng lương hưu thì còn thiếu bao lâu?'), 174)

    def test_shortfall_uses_whole_decimal(self):
        fact = pension_shortfall_fact('Tôi đã có 14,5 năm BHXH, muốn hưởng lương hưu thì còn thiếu bao lâu?')
        self.assertIn('còn thiếu 6 tháng', fact)

    def test_half_year_word(self):
        self.assertEqual(paid_months('có 14 năm rưỡi bảo hiểm xã hội rồi'), 174)


class MultipleBirthTests(unittest.TestCase):
    """Lỗi 1: sinh ba bị tính như một con (khoản 1 Điều 139 BLLĐ, khoản 4 Điều 58 Luật BHXH)."""

    def test_triplets_add_one_month_and_allowance_per_child(self):
        fact = mother_leave_fact('Em sinh con lần đầu, sinh ba ngày 1/11/2026, bình quân lương đóng 9 triệu, nghỉ thai sản '
                                 'bao lâu và được bao nhiêu tiền?')
        self.assertIn('8 tháng', fact)
        self.assertIn('87.180.000 đồng', fact)

    def test_twins_seven_months(self):
        fact = mother_leave_fact('Em sinh đôi ngày 5/8/2026, lương đóng 10 triệu, nghỉ thai sản bao lâu, được bao nhiêu tiền?')
        self.assertIn('7 tháng', fact)
        self.assertIn('80.120.000 đồng', fact)


class BeforePopulationLawTests(unittest.TestCase):
    """Lỗi 7: sinh trước 01/7/2026 phải áp quy định và mức tham chiếu cũ."""

    def test_father_second_child_before_july_gets_five_days(self):
        fact = father_leave_fact('Vợ tôi sinh thường con thứ hai ngày 30/6/2026, lương tôi đóng 8 triệu, tôi được nghỉ mấy '
                                 'ngày, được bao nhiêu tiền?')
        self.assertIn('05 ngày làm việc', fact.split('Như vậy,')[1])
        self.assertIn('1.666.667 đồng', fact)
        self.assertNotIn('3.333.333', fact)

    def test_mother_before_july_uses_old_reference(self):
        fact = mother_leave_fact('Em sinh con ngày 1/6/2026, lương đóng 9 triệu, nghỉ thai sản bao lâu, được bao nhiêu tiền?')
        self.assertIn('2.340.000 đồng', fact)
        self.assertIn('58.680.000 đồng', fact)
        self.assertNotIn('59.060.000', fact)


class WithdrawOddMonthsTests(unittest.TestCase):
    """Lỗi 3: "1,5 năm trước 2014" bị đọc thành 5 năm; tháng lẻ chuyển sang giai đoạn từ 2014 (khoản 3 Điều 70)."""

    def test_odd_months_moved_after_2014(self):
        fact = withdraw_once_fact('Tôi đóng BHXH 1,5 năm đóng trước 2014 và 2 năm sau 2014, bình quân lương 8 triệu, rút '
                                  'BHXH một lần bao nhiêu tiền?')
        self.assertIn('52.000.000 đồng', fact)
        self.assertNotIn('92.000.000', fact)
        self.assertIn('tháng lẻ', fact)


class SettleAbroadTests(unittest.TestCase):
    """Lỗi 12: ra nước ngoài định cư (điểm b khoản 1 Điều 70) không phải chờ 12 tháng."""

    def test_no_waiting_when_settling_abroad(self):
        fact = withdraw_once_fact('Tôi đóng BHXH 10 năm từ 2015, nghỉ việc 2 tháng và ra nước ngoài định cư, rút BHXH một '
                                  'lần được chưa?')
        self.assertNotIn('còn khoảng 10 tháng', fact)
        self.assertIn('không phải chờ đủ 12 tháng', fact)


class ShortDisabilityTests(unittest.TestCase):
    """Lỗi 6: "suy giảm 61%" là nghỉ hưu do suy giảm khả năng lao động, không dùng tỷ lệ thông thường."""

    def test_short_disability_wording_skips_normal_rate(self):
        self.assertIsNone(pension_rate_fact('Tôi là nữ đúng 55 tuổi năm 2026, đóng BHXH 25 năm, suy giảm 61%, bình quân '
                                            'lương 10 triệu, nghỉ hưu trước tuổi được bao nhiêu phần trăm?',
                                            today=date(2026, 11, 29)))


class SurvivorExclusionTests(unittest.TestCase):
    """Lỗi 13: vợ đang hưởng lương hưu từ mức tham chiếu trở lên không hưởng tuất hằng tháng (khoản 3 Điều 86)."""

    def test_widow_on_pension_excluded(self):
        fact = survivor_fact('Chồng tôi đang hưởng lương hưu vừa mất; tôi 70 tuổi đang hưởng lương hưu 6 triệu, có được '
                             'tuất hằng tháng không?')
        self.assertIn('khoản 3 Điều 86', fact)
        self.assertIn('không thuộc diện hưởng tuất hằng tháng', fact)

    def test_exclusion_rule_always_stated(self):
        fact = survivor_fact('Bố tôi đang hưởng lương hưu vừa mất, gia đình được hưởng những gì?')
        self.assertIn('khoản 3 Điều 86', fact)
        self.assertNotIn('không thuộc diện hưởng tuất hằng tháng', fact)


class GreetingGenderTests(unittest.TestCase):
    """Lỗi 14: "Chào anh" là gọi người nghe, không phải giới tính người hỏi; dẫn đúng điểm b khoản 1 Điều 64."""

    def test_greeting_does_not_set_gender(self):
        fact = pension_rate_fact('Chào anh, tôi đóng BHXH 20 năm, bình quân lương 10 triệu, lương hưu bao nhiêu phần trăm?',
                                 today=date(2026, 11, 29))
        self.assertIn('lao động nữ có tỷ lệ lương hưu 55%', fact)
        self.assertIn('lao động nam 45%', fact)

    def test_hazardous_work_cites_article_64(self):
        fact = pension_rate_fact('Tôi là nam 50 tuổi năm 2026, đóng BHXH 20 năm, làm nghề nặng nhọc, '
                                 'tỷ lệ lương hưu bao nhiêu, nghỉ hưu năm nào?',
                                 today=date(2026, 11, 29))
        self.assertIn('điểm b khoản 1 Điều 64', fact)


class UnaccentedMeaningTests(unittest.TestCase):
    """Lỗi 4: sửa câu không dấu làm đổi nghĩa ("vô sinh", "trốn đóng", "đi thi")."""

    def test_infertility_treatment(self):
        cleaned = clean_question('Em dieu tri vo sinh co duoc huong BHXH khong?')
        self.assertIn('điều trị vô sinh', cleaned)
        self.assertNotIn('vợ sinh', cleaned)

    def test_evading_contribution(self):
        self.assertIn('trốn đóng', clean_question('Cong ty tron dong BHXH thi em phai lam gi?'))

    def test_accented_question_keeps_single_words(self):
        self.assertEqual(clean_question('Em đi thi có BHXH?'), 'Em đi thi có bảo hiểm xã hội?')

    def test_wife_birth_still_fixed(self):
        self.assertIn('vợ sinh', clean_question('vo sinh thuong thi chong duoc nghi may ngay'))


class GeneralHotlineTests(unittest.TestCase):
    """Tầng A13: lỗi 15 sửa bằng danh sách từ cho phép làm 1.812 câu xin số tổng đài chung bị sót."""

    def test_general_hotline_with_fillers(self):
        for text in ('Tong dai BHXH so may vay?', 'Tổng đài BHXH số mấy vậy?',
                     'mình muốn hỏi chút, mình cần số điện thoại BHXH. mình chưa hiểu rõ',
                     'cho anh hỏi với, Tổng đài BHXH số mấy v? ạ',
                     'em cần hỏi thêm, Tổng đài BHXH số mấy vậy? em chưa rõ lắm',
                     'anh xin hoi them, Tong dai BHXH so may vay? mong ban giai dap',
                     'Số tổng đài BHXH Việt Nam là gì?'):
            with self.subTest(text=text):
                self.assertEqual(match_intent(clean_question(text)), HOTLINE_REPLY)


class DisabilityWordingTests(unittest.TestCase):
    """C6 (29/11): "suy giảm 61%" không có chữ "khả năng lao động" nên tìm luật ra Điều 64 thay vì Điều 65."""

    def test_short_disability_expanded(self):
        self.assertIn('suy giảm khả năng lao động 61%', clean_question('đóng BHXH 25 năm, suy giảm 61%, nghỉ hưu trước tuổi'))

    def test_full_wording_unchanged(self):
        text = 'bị suy giảm khả năng lao động 81% thì sao'
        self.assertEqual(clean_question(text), text)


class DisabilityPensionTests(unittest.TestCase):
    """C7 (29/11): nghỉ hưu khi suy giảm (Điều 65, khoản 3 Điều 66); tìm luật lấy nhầm Điều 219 Bộ luật Lao động cũ."""
    TODAY = date(2026, 11, 29)

    def test_reduction_two_percent_per_early_year(self):
        fact = disability_pension_fact('Tôi là nữ đúng 55 tuổi năm 2026, đóng bảo hiểm xã hội 25 năm, suy giảm khả năng lao '
                                       'động 61%, bình quân lương 10 triệu, nghỉ hưu trước tuổi được bao nhiêu phần trăm?',
                                       self.TODAY)
        self.assertIn('Điều 65', fact)
        self.assertIn('khoản 3 Điều 66', fact)
        self.assertIn('61%', fact.split('Cụ thể,')[1])
        self.assertIn('6.100.000 đồng', fact)

    def test_too_early_for_61_percent(self):
        fact = disability_pension_fact('Tôi là nam 50 tuổi năm 2026, đóng BHXH 22 năm, suy giảm khả năng lao động 70%, '
                                       'nghỉ hưu được bao nhiêu phần trăm?', self.TODAY)
        self.assertIn('chưa đủ điều kiện', fact.split('Cụ thể,')[1])

    def test_half_year_remainder_one_percent(self):
        fact = disability_pension_fact('Tôi là nam 59 tuổi năm 2026, đóng BHXH 30 năm, suy giảm khả năng lao động 85%, '
                                       'lương hưu bao nhiêu phần trăm?', self.TODAY)
        # Tuổi nghỉ hưu nam năm 2026 là 61 tuổi 6 tháng: sớm 2 năm 6 tháng → giảm 5%; 30 năm → 65% - 5% = 60%.
        self.assertIn('60%', fact.split('Cụ thể,')[1])

    def test_not_for_short_contribution(self):
        self.assertIsNone(disability_pension_fact('nữ 55 tuổi, đóng bảo hiểm xã hội 14 năm, suy giảm khả năng lao động 61%, '
                                                  'lương hưu bao nhiêu phần trăm', self.TODAY))


class MoneyFirstTests(unittest.TestCase):
    """C6-C8 (29/11): số tiền nằm cuối câu, sau phép tính, thì Gemini bỏ (M6-05, M6-06, M6-07a, M6-14).

    Câu "Cụ thể," phải nêu số tiền người hỏi cần trước, phép tính sau."""
    TODAY = date(2026, 11, 29)

    def _specific(self, fact):
        self.assertIn('Cụ thể,', fact)
        return fact.split('Cụ thể,')[1]

    def assertBefore(self, text, first, second):
        self.assertIn(first, text)
        self.assertIn(second, text)
        self.assertLess(text.index(first), text.index(second))

    def test_father_total_first(self):
        specific = self._specific(father_leave_fact(
            'Vợ tôi sinh thường con thứ hai ngày 30/6/2026, lương tôi đóng 8 triệu, tôi được nghỉ mấy ngày, được bao '
            'nhiêu tiền?'))
        self.assertBefore(specific, '1.666.667 đồng', '8.000.000 đồng')

    def test_long_sickness_total_first(self):
        specific = self._specific(sickness_rate_fact(
            'Tôi đóng bảo hiểm xã hội 10 năm, đã hết hạn hưởng thông thường, bệnh dài ngày nên nghỉ ốm thêm 6 ngày làm '
            'việc, lương đóng 8 triệu, mỗi ngày được bao nhiêu tiền?'))
        self.assertBefore(specific, '1.000.000 đồng', '166.667 đồng')

    def test_disability_conclusion_has_rate_and_amount(self):
        # C10 M6-06: hỏi "bao nhiêu phần trăm" thì Gemini viết lại câu "Cụ thể" quanh tỷ lệ và bỏ số tiền; câu
        # "Như vậy" thì Gemini giữ nguyên, nên kết quả phải nằm ở câu đó.
        fact = disability_pension_fact(
            'Tôi là nữ đúng 55 tuổi năm 2026, đóng bảo hiểm xã hội 25 năm, suy giảm khả năng lao động 61%, bình quân '
            'lương 10 triệu, nghỉ hưu trước tuổi được bao nhiêu phần trăm?', self.TODAY)
        conclusion = fact.split('Như vậy,')[1].split('Cụ thể,')[0]
        self.assertIn('61%', conclusion)
        self.assertIn('6.100.000 đồng', conclusion)

    def test_pension_amount_for_both_sexes(self):
        specific = self._specific(pension_rate_fact(
            'Chào anh, tôi đóng bảo hiểm xã hội 20 năm, bình quân lương 10 triệu, lương hưu bao nhiêu phần trăm?',
            today=self.TODAY))
        self.assertIn('5.500.000 đồng', specific)
        self.assertIn('4.500.000 đồng', specific)

    def test_pension_amount_first(self):
        specific = self._specific(pension_rate_fact(
            'Tôi là nữ, đóng bảo hiểm xã hội 20 năm, bình quân lương 10 triệu, lương hưu bao nhiêu phần trăm?',
            today=self.TODAY))
        self.assertBefore(specific, '5.500.000 đồng', '10.000.000 đồng')


if __name__ == '__main__':
    unittest.main()
