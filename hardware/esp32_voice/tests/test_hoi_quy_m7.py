"""Hồi quy M7: câu tái hiện lỗi 5, 8–11, 15 trong báo cáo M6."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bhyt_facts import bhyt_multi_group_fact, bhyt_rate_fact, bhyt_self_referral_fact
from intents import match_intent
from question_text import clean_question
from sickness_facts import sickness_rate_fact


class M7RegressionTests(unittest.TestCase):
    def test_m7_05_long_sickness_uses_reduced_rate_before_amount(self):
        question = ('Tôi đóng BHXH 10 năm, đã hết hạn hưởng thông thường, bệnh dài ngày nên nghỉ ốm thêm '
                    '6 ngày làm việc, lương đóng 8 triệu, mỗi ngày được bao nhiêu tiền?')
        for years, daily, total, rate in ((10, '166.667', '1.000.000', '50%'),
                                         (15, '183.333', '1.100.000', '55%'),
                                         (30, '216.667', '1.300.000', '65%')):
            with self.subTest(years=years):
                fact = sickness_rate_fact(clean_question(question.replace('10 năm', f'{years} năm')))
                self.assertIn(f'mỗi ngày nghỉ được {daily} đồng', fact)
                self.assertIn(f'được {total} đồng', fact)
                self.assertIn(f'áp dụng mức {rate}', fact)
                self.assertNotIn('còn trong hạn hưởng của năm, được', fact)

    def test_m7_05_long_sickness_unknown_paid_time_does_not_assume_75(self):
        fact = sickness_rate_fact(clean_question('Tôi đã hết hạn hưởng thông thường, bệnh dài ngày nên nghỉ ốm '
                                                'thêm 6 ngày làm việc, lương đóng 8 triệu, mỗi ngày được bao nhiêu tiền?'))
        self.assertNotIn('250.000 đồng', fact)
        self.assertIn('chưa đủ thông tin', fact)

    def test_m7_11_voluntary_only_has_no_sickness_amount(self):
        fact = sickness_rate_fact(clean_question('Tôi chỉ đóng BHXH tự nguyện, nghỉ ốm 5 ngày, lương 8 triệu, '
                                                'được bao nhiêu tiền?'))
        self.assertIsNotNone(fact)
        self.assertIn('khoản 3 Điều 4 Luật', fact)
        self.assertIn('không có chế độ ốm đau', fact)
        self.assertNotIn('1.250.000 đồng', fact)
        self.assertNotIn('mỗi ngày nghỉ được', fact)

    def test_m7_11_negated_heavy_work_uses_normal_limit(self):
        fact = sickness_rate_fact(clean_question('Đóng 10 năm, không làm nghề nặng nhọc, nghỉ ốm 5 ngày, '
                                                'lương 8 triệu được bao nhiêu tiền, tối đa bao nhiêu ngày một năm?'))
        specific = fact.split('Cụ thể, ', 1)[1]
        self.assertIn('tối đa 30 ngày', specific)
        self.assertNotIn('tối đa 40 ngày', specific)

    def test_m7_08_child_age_in_months(self):
        # M6 nêu câu rút gọn; giữ nguyên phần tái hiện "Con tôi 80 tháng tuổi, tự khám ngoại trú bệnh viện tỉnh".
        for age, rate in ((71, '50%'), (72, '40%'), (80, '40%'), (180, '40%')):
            with self.subTest(age=age):
                fact = bhyt_self_referral_fact(clean_question(f'Con tôi {age} tháng tuổi, tự khám ngoại trú bệnh viện '
                                                              'tỉnh, BHYT được trả bao nhiêu?'))
                self.assertIn(f'quỹ trả {rate}', fact)
                if age >= 72:
                    self.assertNotIn('điểm h khoản 3 Điều 12', fact)

    def test_m7_08_martyr_relative_is_100_percent_group(self):
        question = 'Tôi là thân nhân liệt sĩ, tự khám ngoại trú bệnh viện tỉnh, BHYT được trả bao nhiêu?'
        for who in ('thân nhân liệt sĩ', 'thân nhân của liệt sĩ'):
            with self.subTest(who=who):
                fact = bhyt_self_referral_fact(clean_question(question.replace('thân nhân liệt sĩ', who)))
                self.assertIn('quỹ trả 50%', fact)
                self.assertIn('điểm i khoản 3 Điều 12', fact)
                self.assertIn('điểm a khoản 1 Điều 22', fact)
                self.assertNotIn('điểm k khoản 3 Điều 12', fact)

    def test_m7_09_foreign_student_short_contract_is_not_company_group(self):
        question = ('Em là sinh viên người nước ngoài, có hợp đồng lao động 2 tháng, BHYT đóng ở trường hay công ty?')
        fact = bhyt_multi_group_fact(clean_question(question))
        self.assertIsNotNone(fact)
        self.assertIn('điểm c khoản 1 Điều 12', fact)
        self.assertIn('từ đủ 12 tháng', fact)
        self.assertIn('chưa đủ', fact)
        self.assertNotIn('tại nơi làm việc (theo công ty)', fact)

    def test_m7_09_foreign_student_contract_boundary(self):
        for duration in ('12 tháng', '1 năm'):
            with self.subTest(duration=duration):
                fact = bhyt_multi_group_fact(clean_question(f'Em là sinh viên người nước ngoài, có hợp đồng lao động '
                                                            f'{duration}, BHYT đóng ở trường hay công ty?'))
                self.assertIn('điểm c khoản 1 Điều 12', fact)
                self.assertIn('trừ trường hợp', fact)
                self.assertNotIn('từ đủ 01 tháng', fact)

    def test_m7_10_negated_route_goes_to_self_referral(self):
        question = ('Tôi hưởng lương hưu, đi khám BHYT ngoại trú ở bệnh viện tuyến tỉnh, '
                    'không đi đúng tuyến thì được trả bao nhiêu?')
        for route in ('không đi đúng tuyến', 'không đúng tuyến', 'không có giấy chuyển'):
            with self.subTest(route=route):
                text = clean_question(question.replace('không đi đúng tuyến', route))
                self.assertIsNone(bhyt_rate_fact(text))
                fact = bhyt_self_referral_fact(text)
                self.assertIsNotNone(fact)
                self.assertIn('quỹ trả 47,5%', fact)

    def test_m7_15_specific_agency_phone_does_not_return_national_hotline(self):
        question = 'Em cần số điện thoại BHXH huyện Hoài Đức để hỏi hồ sơ, nhờ hướng dẫn giúp em với'
        for text in (question, 'Số điện thoại BHXH Hà Nội là gì?', 'Cho xin hotline BHXH quận Cầu Giấy',
                     'Số tổng đài BHXH thành phố Hồ Chí Minh?', 'Số điện thoại BHXH của tỉnh Nam Định?',
                     'Số điện thoại BHXH Hà Nam là gì?'):
            with self.subTest(text=text):
                self.assertIsNone(match_intent(clean_question(text)))


if __name__ == '__main__':
    unittest.main()
