"""Dữ kiện tính sẵn viết theo đúng mẫu câu trả lời: "Theo [điều khoản] [văn bản có số hiệu], [quy định]. Như vậy, ...".

Thử 28/11: dữ kiện ghi "Tính theo Điều 39 ...: ..." hoặc để điều khoản trong ngoặc thì Gemini chép theo, đưa kết luận
lên trước và chỉ ghi "Căn cứ theo Luật ..." mà không nói điều khoản nào quy định gì.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benefit_facts import contribution_fact, pension_shortfall_fact, voluntary_maternity_fact, withdraw_once_fact
from eval_rag import cites_law
from retirement_age import retirement_fact
from social_pension_fact import social_pension_fact
from unemployment_fact import unemployment_fact

TODAY = date(2026, 11, 28)
COMPUTED = [
    retirement_fact('năm 2027 tôi nam 60 tuổi thì nghỉ hưu được chưa', TODAY),
    pension_shortfall_fact('tôi đóng bhxh 12 năm, muốn nghỉ hưu thì sao'),
    pension_shortfall_fact('Tôi nam 55 tuổi, suy giảm khả năng lao động 81%, đã đóng BHXH 14 năm 8 tháng, nghỉ hưu được không?'),
    social_pension_fact('mẹ tôi 71 tuổi, nhà thuộc hộ cận nghèo, không có lương hưu, có được trợ cấp hưu trí xã hội không'),
    social_pension_fact('bà tôi 76 tuổi không có lương hưu có được trợ cấp hưu trí xã hội không'),
    unemployment_fact('đóng bhtn 4 năm thì được hưởng thất nghiệp mấy tháng', TODAY),
    unemployment_fact('lương 8 triệu thì hưởng thất nghiệp bao nhiêu tiền', TODAY),
    unemployment_fact('tôi nghỉ việc ngày 30/4 thì nộp hồ sơ thất nghiệp đến khi nào', TODAY),
    contribution_fact('tháng nào tôi cũng bị trừ 10,5% lương'),
]
RULES = [
    withdraw_once_fact('rút bảo hiểm xã hội một lần cần gì'),
    voluntary_maternity_fact('em đóng bảo hiểm tự nguyện thì sinh con có được tiền thai sản không'),
    retirement_fact('Tuổi nghỉ hưu năm 2026 là bao nhiêu?', TODAY),
]


class FactStyleTests(unittest.TestCase):
    def test_every_fact_starts_with_numbered_law_then_content(self):
        for fact in COMPUTED + RULES:
            self.assertIsNotNone(fact)
            self.assertTrue(fact.startswith('Theo '), fact)
            self.assertTrue(cites_law(fact), fact)
            self.assertNotIn('Tính theo', fact)

    def test_computed_result_follows_with_nhu_vay(self):
        for fact in COMPUTED:
            self.assertIn('Như vậy, ', fact)


if __name__ == '__main__':
    unittest.main()
