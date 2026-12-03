"""Hồi quy moi7 (29/11/2026): câu không có dữ kiện tính sẵn phụ thuộc may rủi tìm luật; mỗi test là câu bị sai."""
import unittest

from maternity_facts import father_leave_fact, maternity_eligibility_fact, mother_leave_fact
from participant_facts import employer_any_size_fact, unpaid_manager_rate_fact
from question_text import clean_question


class MaternityEligibilityTests(unittest.TestCase):
    """GQ022, GQ043, T019: điều kiện 06 tháng trong 12 tháng trước sinh (khoản 2 Điều 50)."""

    def test_months_needed(self):
        for question in ('Muốn hưởng thai sản khi sinh con bình thường thì phải đóng bhxh bắt buộc đủ mấy tháng trước sinh?',
                         'Lao động nữ sinh con bình thường phải đóng BHXH bao nhiêu tháng trong thời gian trước sinh để '
                         'hưởng thai sản?'):
            with self.subTest(question=question):
                fact = maternity_eligibility_fact(clean_question(question))
                self.assertIn('khoản 2 Điều 50', fact)
                self.assertIn('từ đủ 06 tháng trở lên trong thời gian 12 tháng liền kề trước khi sinh con', fact)
                self.assertIn('khoản 3 Điều 50', fact)

    def test_no_month_in_last_year_not_eligible(self):
        fact = maternity_eligibility_fact(clean_question(
            'Em đóng bhxh nhiều năm nhưng 12 tháng trước sinh không đóng tháng nào, không thuộc diện điều trị vô sinh; có '
            'đủ điều kiện thai sản không?'))
        self.assertIn('chưa đủ điều kiện', fact.split('Như vậy,')[1])

    def test_amount_question_not_eligibility(self):
        question = clean_question('Em sinh con ngày 5/8/2026, lương đóng 10 triệu, nghỉ thai sản bao lâu, được bao nhiêu tiền?')
        self.assertIsNone(maternity_eligibility_fact(question))
        self.assertIsNotNone(mother_leave_fact(question))

    def test_stated_eligibility_asks_money(self):
        # Tầng A19: người hỏi nói "đã đủ điều kiện" rồi hỏi tiền (khung thai_tien_thang, 1.041 câu bắt nhầm).
        for question in ('cho tôi hỏi một chút, Sinh con đã đủ điều kiện nhận thai sản, bình quân 6 th tiền lương BHXH '
                         '26.800.000 đồng, trợ cấp th tính thế nào? tôi cần biết cho rõ',
                         'tôi đủ điều kiện hưởng thai sản khi sinh coon, lương bình quân đóng BHXH 6 tháng gần nhất '
                         '11.600.000 đồng thì trợ cấp mỗi tháng bao nhiêu?',
                         'tôi chưa nắm rõ, tôi đủ điều kiện hưởng thai sản khii sinh con, luong bình quân đóng BHXH 6 '
                         'tháng gần nhất 29.400.000 đồng thì trrợ cấp mỗi thh bn? mong bạn giải đáp'):
            with self.subTest(question=question):
                self.assertIsNone(maternity_eligibility_fact(clean_question(question)))

    def test_father_question_not_mother_condition(self):
        self.assertIsNone(maternity_eligibility_fact(clean_question(
            'Vợ tôi sắp sinh, tôi phải đóng bhxh mấy tháng thì được nghỉ thai sản?')))


class VoluntarySicknessTests(unittest.TestCase):
    """C14 M6-11a: câu viết lại "Người tham gia bảo hiểm xã hội tự nguyện" không có chữ "chỉ"."""

    def test_voluntary_participant_without_only(self):
        from sickness_facts import sickness_rate_fact
        fact = sickness_rate_fact('Người tham gia bảo hiểm xã hội tự nguyện nghỉ ốm đau 5 ngày với thu nhập làm căn cứ '
                                  'đóng bảo hiểm 8 triệu đồng được hưởng trợ cấp ốm đau bao nhiêu tiền?')
        self.assertIn('không có chế độ ốm đau', fact)
        self.assertNotIn('1.250.000', fact)

    def test_compulsory_then_voluntary_still_computes(self):
        from sickness_facts import sickness_rate_fact
        fact = sickness_rate_fact('Tôi đang đóng bảo hiểm xã hội bắt buộc ở công ty, trước đây có đóng tự nguyện, nghỉ ốm 5 '
                                  'ngày, lương 8 triệu được bao nhiêu tiền?')
        self.assertIn('1.250.000', fact)


class ForgotHealthCardTests(unittest.TestCase):
    """C14 NT016: quên thẻ BHYT thì dùng căn cước, VNeID (khoản 1 Điều 37 NĐ 188/2025); Gemini dẫn điều về ứng dụng lỗi."""

    def test_forgot_card(self):
        from bhyt_facts import bhyt_forgot_card_fact
        for question in ('đi khám bảo hiểm y tế mà quên mang thẻ thì có được không',
                         'không mang thẻ bhyt đi khám được không'):
            with self.subTest(question=question):
                fact = bhyt_forgot_card_fact(clean_question(question))
                self.assertIn('khoản 1 Điều 37 Nghị định số 188/2025/NĐ-CP', fact)
                self.assertIn('căn cước', fact.split('Như vậy,')[1])

    def test_card_price_question_not_matched(self):
        from bhyt_facts import bhyt_forgot_card_fact
        self.assertIsNone(bhyt_forgot_card_fact(clean_question('mua thẻ bhyt hộ gia đình bao nhiêu tiền')))


class M8ReviewTests(unittest.TestCase):
    """Tầng A24 sau khi rút gọn dữ kiện (M8): câu tầng A bắt được."""

    def test_child_sickness_days_not_own_sickness(self):
        from sickness_facts import sickness_rate_fact
        self.assertIsNone(sickness_rate_fact(clean_question(
            'Con của mình 2 tuổi bị ốm, mình đóng BHXH bắt buộc thì thời gian nghỉ chăm bé tối đa trong năm là bao nhiêu '
            'ngày?')))

    def test_how_many_days_is_days_question(self):
        from sickness_facts import sickness_rate_fact
        for question, days in (('minh can giai thich, minh dong BHXH 5 nam, lam viec trong dieu kien binh thuong, che do '
                                'om dau trong nam duoc bao nhieu ngay, khong hoi benh dai ngay? cho minh biet voi', '30 ngày'),
                               ('em chua hieu lam, em dong BHXH 24 nam, lam viec nghe nang nhoc thuoc danh muc, che do om '
                                'dau trong nam duoc bao nhieu ngay, khong hoi benh dai ngay? mong ban noi ro', '50 ngày')):
            with self.subTest(question=question):
                fact = sickness_rate_fact(clean_question(question))
                self.assertIn(days, fact.split('Như vậy,')[1])

    def test_second_child_with_typo(self):
        fact = mother_leave_fact(clean_question(
            'em can hoi them, Lao dong nu du dieu kienn BHXH sinh con thuu 2, moot be ngay 05/08/2026, bat dau nghi cung '
            'ngay thi thoi gian nghi sinh la bao nhieu thang? nhe'))
        self.assertIn('07 tháng', fact.split('Như vậy,')[1])


class FatherHolidayTests(unittest.TestCase):
    """GQ062: 05 ngày làm việc của người chồng không tính ngày lễ, tết (khoản 9 Điều 53 chỉ áp dụng khoản 1, 4–7)."""

    def test_holiday_not_counted(self):
        fact = father_leave_fact(clean_question(
            'Vợ sinh thường một con đầu lòng, chồng đang đóng bhxh được nghỉ 5 ngày thì có tính cả ngày tết không?'))
        self.assertIn('khoản 9 Điều 53', fact)
        self.assertIn('không tính ngày nghỉ lễ, tết, ngày nghỉ hằng tuần', fact.split('Như vậy,')[1])

    def test_no_holiday_note_when_not_asked(self):
        fact = father_leave_fact(clean_question('Vợ tôi sinh thường, tôi được nghỉ mấy ngày?'))
        self.assertNotIn('khoản 9 Điều 53', fact)


class UnpaidManagerRateTests(unittest.TestCase):
    """GQ026: giám đốc không hưởng lương đóng 3% và 22% (điểm n khoản 1 Điều 2, điểm a khoản 4 Điều 33)."""

    def test_unpaid_director_rates(self):
        fact = unpaid_manager_rate_fact(clean_question(
            'Giám đốc không hưởng lương thuộc diện bhxh bắt buộc thì tự đóng vào những quỹ nào, tỷ lệ bao nhiêu?'))
        self.assertIn('điểm a khoản 4 Điều 33', fact)
        self.assertIn('3%', fact)
        self.assertIn('22%', fact)

    def test_paid_director_not_matched(self):
        self.assertIsNone(unpaid_manager_rate_fact(clean_question('Giám đốc hưởng lương 30 triệu thì đóng bhxh bao nhiêu %?')))


class EmployerAnySizeTests(unittest.TestCase):
    """S006: luật không đặt ngưỡng số lao động (khoản 3 Điều 2)."""

    def test_no_minimum_headcount(self):
        for question in ('Doanh nghiệp có bao nhiêu người lao động trở lên thì phải đăng ký đóng bảo hiểm xã hội?',
                         'Cty chỉ có 2 nhân viên thì có phải đóng bhxh không?'):
            with self.subTest(question=question):
                fact = employer_any_size_fact(clean_question(question))
                self.assertIn('khoản 3 Điều 2', fact)
                self.assertIn('không đặt ngưỡng số lao động', fact)

    def test_unrelated_count_question(self):
        self.assertIsNone(employer_any_size_fact(clean_question('Công ty nợ bhxh của bao nhiêu người thì bị phạt?')))


class EvasionTests(unittest.TestCase):
    """Hồi quy moi8 DT057, H020: trốn đóng (điểm đ khoản 1 Điều 39, khoản 1-3 Điều 41, khoản 2 Điều 131)."""

    def test_worker_whose_salary_was_deducted(self):
        from participant_facts import evasion_fact
        from eval_moc import longest_sentence
        fact = evasion_fact(clean_question('công ty trừ tiền bảo hiểm trong lương mà không đóng cho tôi, tức quá, giờ tôi '
                                           'phải làm gì'))
        self.assertIn('điểm đ khoản 1 Điều 39', fact)
        self.assertIn('truy cứu trách nhiệm hình sự', fact)
        self.assertIn('khoản 2 Điều 131', fact)
        self.assertIn('tố cáo', fact.split('Như vậy,')[1])
        self.assertLessEqual(longest_sentence(fact), 35)

    def test_worker_asks_what_to_do(self):
        from participant_facts import evasion_fact
        fact = evasion_fact(clean_question('Cong ty tron dong BHXH thi em phai lam gi?'))
        conclusion = fact.split('Như vậy,')[1]
        self.assertIn('tố cáo', conclusion)
        self.assertNotIn('trừ tiền', conclusion)

    def test_what_happens_when_evading(self):
        from participant_facts import evasion_fact
        fact = evasion_fact(clean_question('Còn trường hợp trốn đóng bảo hiểm xã hội thì sao?'))
        conclusion = fact.split('Như vậy,')[1]
        self.assertIn('0,03%', conclusion)
        self.assertIn('truy cứu trách nhiệm hình sự', conclusion)
        self.assertNotIn('Điều 131', fact)

    def test_not_matched(self):
        from participant_facts import evasion_fact
        for question in ('Trốn đóng bảo hiểm xã hội là gì?',
                         'Công ty không đóng bảo hiểm cho tôi thì tôi có được hưởng thai sản không?',
                         'Làm sao kiểm tra công ty có đóng bảo hiểm cho tôi không?',
                         'Công ty chậm đóng bảo hiểm xã hội thì bị xử lý thế nào?'):
            with self.subTest(question=question):
                self.assertIsNone(evasion_fact(clean_question(question)))


class C15MocTests(unittest.TestCase):
    """C15 (29/11): MOC01, M6-07a, M6-15."""

    def test_later_pension_rate_projects_to_retirement(self):
        from datetime import date
        from benefit_facts import pension_rate_fact
        fact = pension_rate_fact(clean_question('chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì sau này lương hưu '
                                                'được bao nhiêu phần trăm'), date(2026, 11, 29))
        conclusion = fact.split('Như vậy,')[1]
        # C16b: 57% đứng ở câu "Cụ thể" xa câu "Như vậy" nên Gemini chỉ giữ một trong hai; cả hai phải ở phần kết luận.
        self.assertIn('49%', conclusion)
        self.assertIn('57%', conclusion)
        self.assertIn('năm 2030', conclusion)
        self.assertLess(conclusion.index('49%'), conclusion.index('57%'))
        self.assertIn('khoản 2 Điều 169', fact.split('Như vậy,')[0])
        self.assertNotIn('10 triệu', fact)

    def test_rate_now_without_later_has_no_projection(self):
        from datetime import date
        from benefit_facts import pension_rate_fact
        fact = pension_rate_fact(clean_question('anh 58 tuổi, đóng bhxh 22 năm thì lương hưu được bao nhiêu phần trăm'),
                                 date(2026, 11, 29))
        self.assertNotIn('57%', fact)

    def test_second_child_before_population_law_says_ten_days_not_yet(self):
        fact = father_leave_fact(clean_question('Vợ tôi sinh thường con thứ hai ngày 30/6/2026, lương tôi đóng 8 triệu, tôi '
                                                'được nghỉ mấy ngày, được bao nhiêu tiền?'))
        conclusion = fact.split('Như vậy,')[1]
        self.assertIn('05 ngày làm việc', conclusion)
        self.assertIn('chưa áp dụng mức 10 ngày', conclusion)
        self.assertIn('1.666.667', conclusion)

    def test_local_office_phone_gets_hotline(self):
        from guidance import personal_note
        note = personal_note('Em cần số điện thoại BHXH huyện Hoài Đức để hỏi hồ sơ, nhờ hướng dẫn giúp em với')
        self.assertIn('1900 9068', note)
        self.assertIsNone(personal_note('Số điện thoại có phải ghi trong tờ khai đăng ký bảo hiểm xã hội không?'))


if __name__ == '__main__':
    unittest.main()


class C17MocTests(unittest.TestCase):
    """C17 (29/11): người dùng chốt MOC01 phải nói cả tỷ lệ hiện tại (49%) và tỷ lệ khi đóng tiếp tới tuổi nghỉ hưu
    (57%). Ba lần đổi chỗ câu trong dữ kiện (C15, C16b, C16c), Gemini lúc giữ 49%, lúc giữ 57%; code bổ sung câu thiếu."""

    QUESTION = 'chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì sau này lương hưu được bao nhiêu phần trăm'

    def _results(self, question):
        from datetime import date
        from benefit_facts import pension_projection_results
        return pension_projection_results(clean_question(question), date(2026, 11, 29))

    def test_both_rates_are_required(self):
        results = self._results(self.QUESTION)
        self.assertEqual([rate for rate, _ in results], ['49%', '57%'])
        self.assertIn('22 năm', results[0][1])
        self.assertIn('năm 2030', results[1][1])
        self.assertIn('26 năm', results[1][1])
        for _, sentence in results:
            self.assertNotIn('(', sentence)
            self.assertLessEqual(len(sentence.split()), 30)

    def test_no_projection_no_requirement(self):
        self.assertEqual(self._results('anh 58 tuổi, đóng bhxh 22 năm thì lương hưu được bao nhiêu phần trăm'), [])

    def test_sex_unknown_no_requirement(self):
        self.assertEqual(self._results('58 tuổi, đóng bhxh 22 năm thì sau này lương hưu được bao nhiêu phần trăm'), [])
