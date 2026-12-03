"""M8: dữ kiện chỉ nêu trường hợp và nội dung người hỏi cần."""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benefit_facts import pension_rate_fact
from maternity_facts import father_leave_fact, mother_leave_fact
from sickness_facts import sickness_rate_fact

QUESTIONS = {
    item['id']: item['question']
    for name in ('bo_de_moc.json', 'bo_de_nguoi_thuong_2026_11_28.json', 'bo_de_m6_2026_11_29.json')
    for item in json.loads((ROOT / 'eval' / name).read_text())
}


class M8RegressionTests(unittest.TestCase):
    def assert_parts(self, fact, keep=(), omit=()):
        self.assertIsNotNone(fact)
        self.assertIn('Theo ', fact)
        self.assertIn('Như vậy, ', fact)
        for part in keep:
            self.assertIn(part, fact)
        for part in omit:
            self.assertNotIn(part, fact)

    def test_father_benchmark_keeps_days_and_money_without_extras(self):
        for code, days, amount in (('MOC04', '07', '2.333.333'), ('M6-07a', '05', '1.666.667')):
            with self.subTest(code=code):
                fact = father_leave_fact(QUESTIONS[code])
                # C15 (29/11): M6-07a sinh con thứ hai trước 01/7/2026 phải nói rõ chưa áp dụng mức 10 ngày, nếu không
                # Gemini theo đoạn Luật Dân số trong ngữ cảnh. Chỉ câu đó được nhắc "10 ngày".
                fact = fact.replace('chưa áp dụng mức 10 ngày', 'chưa áp dụng mức Luật Dân số')
                self.assert_parts(fact, (f'{days} ngày làm việc', amount, 'Cụ thể, '),
                                  ('60 ngày', 'trợ cấp một lần', '45 ngày', '10 ngày', '14 ngày'))

    def test_father_known_case_omits_other_birth_cases(self):
        self.assert_parts(father_leave_fact('Vợ sinh thường thì chồng được nghỉ mấy ngày?'),
                          ('05 ngày làm việc',), ('07 ngày', '10 ngày', '14 ngày', 'Luật Dân số'))
        self.assert_parts(father_leave_fact('Vợ sinh đôi mổ thì chồng được nghỉ mấy ngày?'),
                          ('14 ngày làm việc',), ('05 ngày', '07 ngày', '10 ngày', '03 ngày'))

    def test_father_unknown_case_keeps_options(self):
        self.assert_parts(father_leave_fact('Vợ sinh con thì chồng được nghỉ mấy ngày?'),
                          ('05 ngày', '07 ngày', '10 ngày', '14 ngày'), ('60 ngày', '45 ngày'))

    def test_father_start_deadline_returns_only_when_asked(self):
        for ask in ('phải bắt đầu nghỉ trong thời hạn nào', 'khi nào phải nghỉ', 'lúc nào phải nghỉ',
                    'phải nghỉ trong bao lâu sau sinh'):
            with self.subTest(ask=ask):
                self.assert_parts(father_leave_fact(f'Vợ sinh thường thì chồng được nghỉ mấy ngày, {ask}?'),
                                  ('05 ngày làm việc', '60 ngày', 'khoản 3 Điều 53'),
                                  ('trợ cấp một lần', '45 ngày'))

    def test_father_once_allowance_returns_only_when_asked(self):
        for ask in ('trợ cấp một lần', 'tiền sinh con', 'tổng tiền', 'những khoản', 'được nhận những gì'):
            with self.subTest(ask=ask):
                self.assert_parts(father_leave_fact(f'Vợ sinh mổ thì chồng được nghỉ mấy ngày, {ask} thế nào?'),
                                  ('02 lần mức tham chiếu', 'Điều 58'), ('60 ngày', '45 ngày'))

    def test_father_filing_returns_without_requiring_salary(self):
        for ask in ('hồ sơ', 'thủ tục', 'nộp ở đâu', 'giấy tờ'):
            with self.subTest(ask=ask):
                self.assert_parts(father_leave_fact(f'Vợ sinh mổ thì chồng nghỉ mấy ngày, cần {ask}?'),
                                  ('45 ngày', 'Điều 62'), ('60 ngày', 'trợ cấp một lần'))

    def test_father_filing_deadline_is_not_leave_start_deadline(self):
        self.assert_parts(father_leave_fact('Vợ sinh mổ thì chồng nghỉ mấy ngày, hồ sơ nộp trong thời hạn nào?'),
                          ('07 ngày làm việc', '45 ngày'), ('60 ngày',))

    def test_total_leave_days_does_not_mean_total_money(self):
        for ask in ('tất cả mấy ngày', 'tổng cộng bao nhiêu ngày'):
            with self.subTest(ask=ask):
                self.assert_parts(father_leave_fact(f'Vợ sinh thường thì chồng được nghỉ {ask}?'),
                                  ('05 ngày làm việc',), ('trợ cấp một lần', 'Điều 58'))
        self.assert_parts(mother_leave_fact('Sinh con đầu lương 9 triệu được nghỉ tổng cộng bao nhiêu tháng?'),
                          ('06 tháng',), ('trợ cấp một lần', '59.060.000'))

    def test_mother_benchmark_keeps_amounts_without_unasked_leave_or_filing(self):
        for code, months, amount in (('MOC03', '06', '59.060.000'), ('M6-01', '8', '87.180.000'),
                                     ('M6-07b', '06', '58.680.000')):
            with self.subTest(code=code):
                self.assert_parts(mother_leave_fact(QUESTIONS[code]),
                                  (f'{months} tháng', amount, 'Cụ thể, '),
                                  ('07 tháng', 'trước khi sinh không quá 02 tháng', '45 ngày', 'Điều 62'))

    def test_mother_second_child_and_prenatal_leave_return_when_mentioned(self):
        self.assert_parts(mother_leave_fact('Sinh con thứ hai thì được nghỉ thai sản mấy tháng?'),
                          ('07 tháng', '113/2025/QH15'), ('trước khi sinh không quá 02 tháng',))
        self.assert_parts(mother_leave_fact('Sinh con đầu được nghỉ thai sản mấy tháng, nghỉ trước sinh bao lâu?'),
                          ('06 tháng', 'trước khi sinh không quá 02 tháng'), ('07 tháng',))

    def test_mother_only_monthly_amount_does_not_add_once_allowance(self):
        for ask in ('tiền mỗi tháng bao nhiêu', 'mỗi tháng được bao nhiêu tiền', 'được bao nhiêu tiền mỗi tháng'):
            with self.subTest(ask=ask):
                self.assert_parts(mother_leave_fact(f'Sinh con đầu, lương đóng 9 triệu, nghỉ thai sản mấy tháng, {ask}?'),
                                  ('9.000.000 đồng', '54.000.000 đồng'), ('trợ cấp một lần', '59.060.000', '45 ngày'))

    def test_mother_filing_returns_when_asked(self):
        self.assert_parts(mother_leave_fact('Sinh con đầu được nghỉ thai sản mấy tháng, hồ sơ nộp ở đâu?'),
                          ('06 tháng', '45 ngày', 'Điều 62'), ('07 tháng',))

    def test_mother_second_child_only_cites_applicable_duration(self):
        self.assert_parts(mother_leave_fact('Sinh con thứ hai ngày 30/6/2026 được nghỉ thai sản mấy tháng?'),
                          ('06 tháng',), ('07 tháng', 'Luật Dân số'))
        self.assert_parts(mother_leave_fact('Sinh con thứ hai ngày 1/7/2026 được nghỉ thai sản mấy tháng?'),
                          ('07 tháng',), ('06 tháng',))

    def test_mother_once_allowance_does_not_require_salary(self):
        self.assert_parts(mother_leave_fact('Sinh con đầu được nghỉ mấy tháng, trợ cấp một lần là bao nhiêu?'),
                          ('06 tháng', '02 lần mức tham chiếu', 'Điều 58'), ('45 ngày',))

    def test_sickness_money_benchmark_omits_year_limits_and_filing(self):
        self.assert_parts(sickness_rate_fact(QUESTIONS['MOC05']),
                          ('75%', '218.750 đồng', '1.093.750 đồng', 'Cụ thể, '),
                          ('30 ngày', '40 ngày', '60 ngày', '70 ngày', '45 ngày', 'Điều 43', 'Điều 48',
                           '65%', '55%', '50%', 'chăm con'))

    def test_sickness_duration_benchmark_selects_known_year_band(self):
        self.assert_parts(sickness_rate_fact(QUESTIONS['M6-11b']),
                          ('tối đa 30 ngày', 'điểm a khoản 1 Điều 43'),
                          ('40 ngày', '50 ngày', '60 ngày', '70 ngày', '45 ngày', '75%'))
        self.assert_parts(sickness_rate_fact(QUESTIONS['NT009']),
                          ('40 ngày', '50 ngày'), ('30 ngày', '60 ngày', '70 ngày', '45 ngày'))

    def test_sickness_heavy_work_selects_own_limit(self):
        self.assert_parts(sickness_rate_fact('Đóng BHXH 20 năm, làm nghề nặng nhọc, nghỉ ốm tối đa bao nhiêu ngày?'),
                          ('tối đa 50 ngày', 'điểm b'), ('30 ngày', '40 ngày', '60 ngày', '70 ngày'))

    def test_sickness_unknown_years_and_work_keeps_limits(self):
        self.assert_parts(sickness_rate_fact('Nghỉ ốm tối đa bao nhiêu ngày một năm?'),
                          ('30 ngày', '40 ngày', '60 ngày', '40, 50, 70'), ('45 ngày',))

    def test_sickness_filing_returns_when_asked(self):
        self.assert_parts(sickness_rate_fact('Nghỉ ốm 5 ngày lương 7 triệu được bao nhiêu tiền, hồ sơ nộp ở đâu?'),
                          ('1.093.750 đồng', '45 ngày', 'Điều 48'), ('30 ngày', '60 ngày'))

    def test_maximum_sickness_money_does_not_mean_annual_days(self):
        self.assert_parts(sickness_rate_fact('Tôi đóng BHXH 10 năm, nghỉ ốm 5 ngày, lương 8 triệu, '
                                             'được hưởng tối đa bao nhiêu tiền?'),
                          ('1.250.000 đồng', '75%'), ('30 ngày', '40 ngày', 'Điều 43'))

    def test_exhausted_long_sickness_does_not_repeat_ordinary_day_limits(self):
        fact = sickness_rate_fact('Tôi đóng BHXH 10 năm, mắc bệnh dài ngày đã hết thời hạn hưởng thông thường, '
                                  'được nghỉ ốm tối đa bao nhiêu ngày?')
        # Không chọn hạn ốm thông thường cho người đã hết hạn; trả về RAG khi chỉ hỏi thời gian bệnh dài ngày.
        self.assertIsNone(fact)

    def test_negated_hazardous_work_does_not_add_early_retirement(self):
        self.assert_parts(pension_rate_fact('Tôi là nam 58 tuổi, đóng BHXH 22 năm, không làm nghề nặng nhọc, '
                                             'tỷ lệ lương hưu bao nhiêu nếu đóng tiếp?', today=date(2026, 11, 29)),
                          ('49%', '57%'), ('05 tuổi', 'điểm b khoản 1 Điều 64'))

    def test_sickness_extended_rate_only_lists_applicable_band(self):
        for years, rate, daily, total in ((10, '50%', '166.667', '1.000.000'),
                                          (15, '55%', '183.333', '1.100.000'),
                                          (30, '65%', '216.667', '1.300.000')):
            with self.subTest(years=years):
                self.assert_parts(sickness_rate_fact(f'Đóng BHXH {years} năm, bệnh dài ngày đã hết hạn hưởng '
                                                     'thông thường, nghỉ ốm thêm 6 ngày, lương 8 triệu, '
                                                     'mỗi ngày được bao nhiêu tiền?'),
                                  (rate, daily, total), tuple(x for x in ('75%', '65%', '55%', '50%') if x != rate))

    def test_pension_benchmarks_keep_rates_and_amounts_without_extras(self):
        for code, keep, omit in (
                ('NT011', ('65%',), ('lao động nam', '20 năm đóng', '40%')),
                ('NT013', ('75%',), ('lao động nữ', '15 năm đóng', '40%')),
                ('M6-14', ('55%', '45%', '5.500.000 đồng', '4.500.000 đồng'), ())):
            with self.subTest(code=code):
                self.assert_parts(pension_rate_fact(QUESTIONS[code], today=date(2026, 11, 29)), keep,
                                  omit + ('nếu tiếp tục đóng thêm',))

    def test_pension_age_alone_does_not_add_projection(self):
        # C15 (29/11): MOC01 có "sau này" là hỏi tỷ lệ lúc nghỉ hưu nên được dự tính; nêu tuổi mà không hỏi thì không.
        self.assert_parts(pension_rate_fact('anh năm nay 58 tuổi, đóng bhxh được 22 năm thì lương hưu được bao nhiêu '
                                            'phần trăm', today=date(2026, 11, 29)),
                          ('49%',), ('nếu tiếp tục đóng thêm', 'năm 2030', 'Điều 71', '05 tuổi'))

    def test_pension_projection_returns_when_asked(self):
        for ask in ('nếu đóng thêm', 'nếu đóng tiếp', 'nghỉ hưu năm nào'):
            with self.subTest(ask=ask):
                self.assert_parts(pension_rate_fact(f'Tôi là nam 58 tuổi, đóng BHXH 22 năm, tỷ lệ lương hưu '
                                                     f'bao nhiêu, {ask}?', today=date(2026, 11, 29)),
                                  ('49%', '57%', 'năm 2030', 'nếu tiếp tục đóng thêm'))

    def test_pension_projection_omits_unasked_hazardous_work_and_preservation(self):
        self.assert_parts(pension_rate_fact('Tôi là nam 58 tuổi, đóng BHXH 22 năm, tỷ lệ lương hưu bao nhiêu '
                                             'nếu đóng tiếp?', today=date(2026, 11, 29)),
                          ('49%', '57%'), ('05 tuổi', 'Điều 71', 'bảo lưu'))


if __name__ == '__main__':
    unittest.main()
