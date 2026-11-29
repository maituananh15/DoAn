"""Trợ cấp hưu trí xã hội tính sẵn theo Điều 21 Luật BHXH 2024 và Điều 3 Nghị định 176/2025."""
import unittest

from social_pension_fact import social_pension_fact


class SocialPensionFactTests(unittest.TestCase):
    def test_75_and_over_gets_500k(self):
        fact = social_pension_fact('bà ngoại tôi 76 tuổi không có lương hưu thì nhà nước có trợ cấp gì không')
        self.assertIn('được hưởng trợ cấp hưu trí xã hội', fact)
        self.assertIn('500.000 đồng/tháng', fact)
        # Điểm b khoản 1 Điều 2 NĐ 176/2025 và điểm a khoản 1 Điều 4: vế "đang hưởng thấp hơn" và nơi nộp.
        self.assertIn('đang hưởng nhưng thấp hơn mức trợ cấp hưu trí xã hội', fact)
        self.assertIn('Chủ tịch Ủy ban nhân dân cấp xã nơi cư trú', fact)

    def test_70_to_74_needs_poor_household(self):
        fact = social_pension_fact('mẹ tôi 71 tuổi, nhà thuộc hộ cận nghèo, không có lương hưu, có được trợ cấp hưu trí xã hội không')
        self.assertIn('được hưởng trợ cấp hưu trí xã hội', fact)
        self.assertIn('từ đủ 70 tuổi đến dưới 75 tuổi thuộc hộ nghèo, hộ cận nghèo', fact)
        fact = social_pension_fact('bố tôi 72 tuổi không có lương hưu có được trợ cấp hưu trí xã hội không')
        self.assertIn('chỉ được hưởng nếu thuộc hộ nghèo hoặc hộ cận nghèo', fact)

    def test_under_70_not_yet(self):
        fact = social_pension_fact('ông tôi 65 tuổi không có lương hưu thì có trợ cấp hưu trí xã hội không')
        self.assertIn('chưa đủ tuổi hưởng trợ cấp hưu trí xã hội', fact)

    def test_review_cases(self):
        self.assertIn('công dân Việt Nam', social_pension_fact('bà tôi 76 tuổi không có lương hưu có được trợ cấp hưu trí xã hội không'))
        fact = social_pension_fact('Mẹ tôi 72 tuổi, không thuộc hộ nghèo hay cận nghèo, không có lương hưu, có được trợ cấp hưu trí xã hội không?')
        self.assertIn('chỉ được hưởng nếu thuộc hộ nghèo hoặc hộ cận nghèo', fact)
        # Hai tuổi khác nhau trong câu: không đoán người được hỏi.
        self.assertIsNone(social_pension_fact('Tôi 40 tuổi hỏi cho mẹ 76 tuổi không có lương hưu, mẹ có được trợ cấp hưu trí xã hội không?'))

    def test_foreign_citizen_not_assumed_vietnamese(self):
        self.assertIsNone(social_pension_fact('Ông tôi là công dân Mỹ, 76 tuổi, không có lương hưu, đang cư trú tại Việt Nam, có được trợ cấp hưu trí xã hội không?'))

    def test_conclusion_states_monthly_amount(self):
        # RT011 (28/11): số tiền chỉ nằm giữa câu quy định thì Gemini bỏ; câu "Như vậy" phải có mức hưởng.
        for text in ('bà ngoại tôi 76 tuổi không có lương hưu thì nhà nước có trợ cấp gì không',
                     'mẹ tôi 71 tuổi, nhà thuộc hộ cận nghèo, không có lương hưu, có được trợ cấp hưu trí xã hội không'):
            conclusion = social_pension_fact(text).split('Như vậy, ', 1)[1]
            self.assertIn('500.000 đồng/tháng', conclusion, text)

    def test_no_fact_for_other_questions(self):
        for text in ('Tôi nữ 56 tuổi đóng 16 năm có được lương hưu không?', 'Trợ cấp hưu trí xã hội là gì',
                     'Năm 2026 tuổi nghỉ hưu của nam là bao nhiêu',
                     'Tôi 62 tuổi đóng bảo hiểm 12 năm không được lương hưu thì làm sao',
                     # T031: "trước 75 tuổi" là mốc luật, không phải tuổi người hỏi.
                     'Công dân thuộc hộ nghèo hoặc cận nghèo có thể hưởng trợ cấp hưu trí xã hội từ độ tuổi nào trước 75 tuổi?'):
            self.assertIsNone(social_pension_fact(text), text)


if __name__ == '__main__':
    unittest.main()
