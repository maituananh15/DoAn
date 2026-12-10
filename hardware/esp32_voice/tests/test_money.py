"""Đọc lương trong câu hỏi đời thường (money.py, tầng A 29/11/2026)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from money import salary_vnd, vnd


class SalaryTests(unittest.TestCase):
    def test_common_forms(self):
        self.assertEqual(salary_vnd('lương 10 triệu'), 10_000_000)
        self.assertEqual(salary_vnd('lương đóng bh 5tr'), 5_000_000)
        self.assertEqual(salary_vnd('lương 6.000.000đ'), 6_000_000)
        self.assertIsNone(salary_vnd('đóng 20 năm thì lương hưu bao nhiêu'))

    def test_skips_numbers_that_are_not_money(self):
        self.assertEqual(salary_vnd('lương đóng bảo hiểm 6 tháng cuối của em là 8 triệu thì được bao nhiêu'), 8_000_000)
        self.assertEqual(salary_vnd('Tính lương hưu cho nam đủ tuổi, tròn 25 năm bảo hiểm xã hội, mức bình quân lương đã '
                                    'điều chỉnh 13.500.000 đồng'), 13_500_000)

    def test_half_accented_base_word(self):
        self.assertEqual(salary_vnd('anh làm hợp đồng lao động năm 2027, căn cu đóng 10.000.000 đồng, tiền bảo hiểm y tế '
                                    'trừ vào lương của tôi là bao nhiêu'), 10_000_000)
        self.assertEqual(salary_vnd('can cứ đóng 29.300.000 đồng'), 29_300_000)

    def test_stops_at_sentence_end(self):
        self.assertIsNone(salary_vnd('lương hưu bao nhiêu? Tôi có 3 triệu tiết kiệm'))

    def test_vnd(self):
        self.assertEqual(vnd(2333333.33), '2.333.333 đồng')

    def test_r3_02_headcount_is_not_a_salary(self):
        self.assertIsNone(salary_vnd('Tôi chưa biết lương đóng, công ty có 1.200 người.'))


if __name__ == '__main__':
    unittest.main()
