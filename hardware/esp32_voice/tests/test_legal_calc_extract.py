"""B5: chạy từ nguyên văn qua một phản hồi Gemini giả đến hồ sơ và bộ tính."""
import json
import unittest
from dataclasses import fields
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from legal_calc.dates import DateRange
from money import salary_vnd
from paid_time import paid_months
from question_text import clean_question
from unemployment_fact import _deadline


class NumberRegressionTests(unittest.TestCase):
    def test_salary_amounts(self):
        for text, expected in (
            ('lương đóng -5 triệu', None), ('lương đóng âm năm triệu', None),
            ('lương đóng năm triệu rưỡi', 5_500_000), ('lương 6tr2', 6_200_000),
            ('lương thực lĩnh 10 triệu, lương đóng 5 củ', 5_000_000),
            ('mức đóng 0,5 triệu', 500_000), ('lương 999.999.999.999 đồng', None),
        ):
            with self.subTest(text=text):
                self.assertEqual(salary_vnd(text), expected)

    def test_contribution_duration(self):
        for text, expected in (
            ('tôi đóng -20 năm', None), ('tôi đóng âm hai mươi năm', None),
            ('tôi chưa đóng BHXH 20 năm', None), ('không đóng đủ 20 năm bảo hiểm xã hội', None),
            ('tôi đóng chưa đủ 20 năm', None), ('tôi đóng mười lăm năm ba tháng', 183),
            ('tôi đóng một trăm tám mươi tháng', 180), ('tôi đóng 0,1 năm', None),
            ('đóng bảo hiểm xã hội 37 nam, ốm thông thường thì một năm nghỉ tối đa mấy ngày?', None),
        ):
            with self.subTest(text=text):
                self.assertEqual(paid_months(text), expected)

    def test_preserve_periods_and_validate_calendar(self):
        text = 'đóng 1,5 năm trước 2014 và 0,5 năm sau 2014'
        self.assertEqual(clean_question(text, today=date(2026, 12, 10)), text)
        for text in ('31022026', '31.02.2026'):
            self.assertIn(text, clean_question('nghỉ việc ' + text))
        self.assertIsNone(_deadline('nghỉ việc 31/2/2026', date(2026, 12, 10)))
        self.assertIn('29/5/2024', _deadline('nghỉ việc 29/2/2024', None))


def fact(value, quote):
    return {'gia_tri': value, 'trich_dan': quote}


def payload(op, facts, person='self'):
    return {'bai_toan': op, 'du_kien': facts, 'chu_the': person}


class FakeGemini:
    def __init__(self, reply, finish='STOP'):
        self.reply = reply
        self.finish = finish
        self.calls = []

    def generate_structured(self, **request):
        self.calls.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        content = self.reply if isinstance(self.reply, str) else json.dumps(self.reply, ensure_ascii=False)
        return SimpleNamespace(text=content, candidates=[SimpleNamespace(finish_reason=self.finish)])


# Lời người dùng và giá trị mà ASR cho phép xác nhận. Số tiền là VND, thời gian đóng là tháng.
UTTERANCES = [
    ('contributions', 'insured_wage', 'Chị ơi, lương đóng của em năm triệu rưỡi.', 'năm triệu rưỡi', 5_500_000),
    ('contributions', 'insured_wage', 'Công ty đóng cho em theo mức 5 củ thôi.', '5 củ', 5_000_000),
    ('contributions', 'insured_wage', 'Lương 6tr2 thì mình đóng bao nhiêu?', '6tr2', 6_200_000),
    ('contributions', 'insured_wage', 'Lương đóng của em 5.200.000 mỗi tháng.', '5.200.000', 5_200_000),
    ('pension', 'adjusted_average', 'Bình quân đã chỉnh của tôi là 8.450.000 đồng.', '8.450.000 đồng', 8_450_000),
    ('unemployment', 'avg_last_six', 'Sáu tháng cuối lương bình quân bảy phẩy năm triệu.', 'bảy phẩy năm triệu', 7_500_000),
    ('contributions', 'chosen_income', 'Tôi chọn thu nhập ba triệu sáu trăm nghìn.', 'ba triệu sáu trăm nghìn', 3_600_000),
    ('sickness', 'salary_basis', 'Bê hát xê hát đóng theo lương chín triệu.', 'chín triệu', 9_000_000),
    ('maternity', 'avg_insured_wage', 'Hồi nghỉ thai sàn lương bình quân của em là 7,25 triệu.', '7,25 triệu', 7_250_000),
    ('survivor', 'pension_vnd', 'Lương hưu hiện hưởng bốn triệu tám.', 'bốn triệu tám', 4_800_000),
    ('health_coverage', 'eligible_cost', 'Chi phí đúng phạm vi có hai trăm nghìn đồng thôi.', 'hai trăm nghìn đồng', 200_000),
    ('lump_sum', 'state_support', 'Nhà nước hỗ trợ em 0,5 triệu.', '0,5 triệu', 500_000),
    ('pension_shortfall', 'chosen_income', 'Tui chọn đóng bù trên thu nhập 5tr.', '5tr', 5_000_000),
    ('pension', 'compulsory_months', 'Em đóng bắt buộc mười lăm năm ba tháng rồi.', 'mười lăm năm ba tháng', 183),
    ('pension', 'total_months', 'Tôi đóng được một trăm tám mươi tháng.', 'một trăm tám mươi tháng', 180),
    ('pension', 'voluntary_months', 'Tự nguyện được hai năm năm tháng ạ.', 'hai năm năm tháng', 29),
    ('pension_shortfall', 'total_months', 'Đóng mười bốn năm rưỡi, còn thiếu bao lâu?', 'mười bốn năm rưỡi', 174),
    ('lump_sum', 'months_pre2014', 'Trước 2014 em đã đóng 1,5 năm.', '1,5 năm', 18),
    ('lump_sum', 'months_since2014', 'Còn sau 2014 nữa thì được 0,5 năm.', '0,5 năm', 6),
    ('unemployment', 'unapplied_months', 'Bê hát tê en còn bảo lưu ba mươi sáu tháng.', 'ba mươi sáu tháng', 36),
    ('sickness', 'compulsory_months', 'Em nghị ốm, đã đóng bắt buộc hai mười năm.', 'hai mười năm', 240),
    ('pension', 'overlap_months', 'Trùng nhau đúng một tháng chị ơi.', 'một tháng', 1),
    ('pension_shortfall', 'used_support_months', 'Em được hỗ trợ mười một tháng rồi.', 'mười một tháng', 11),
    ('sickness', 'child_age_months', 'Con nhà em được mười tám tháng tuổi rồi.', 'mười tám tháng tuổi', 18),
    ('retirement_age', 'age_months', 'Hiện tôi năm mươi chín tuổi sáu tháng.', 'năm mươi chín tuổi sáu tháng', 714),
    ('social_pension', 'age_on_event', 'Tôi bảy mươi ba tuổi, có được hưởng chưa?', 'bảy mươi ba tuổi', 73),
    ('health_coverage', 'age_years', 'Cháu mới năm tuổi ạ.', 'năm tuổi', 5),
    ('maternity', 'gestation_weeks', 'Lúc sinh em được ba mươi tư tuần.', 'ba mươi tư tuần', 34),
    ('sickness', 'approved_work_days', 'Bệnh viện cho nghỉ hai ngày rưỡi.', 'hai ngày rưỡi', 2.5),
    ('recovery', 'used_recovery_days', 'Năm nay em đã nghỉ dưỡng sức ba ngày.', 'ba ngày', 3),
    ('recovery', 'actual_days', 'Em thực nghỉ 5 ngày liên tiếp.', '5 ngày', 5),
    ('maternity', 'prior_children', 'Trước lần sinh này em đã có hai con.', 'hai con', 2),
    ('maternity', 'children_this_birth', 'Em vừa sinh đôi, hai bé đều khoẻ.', 'hai bé', 2),
    ('contributions', 'household_rank', 'Em mua thẻ người thứ tư trong nhà.', 'thứ tư', 4),
    ('pension', 'impairment_pct', 'Giám định ra sáu mươi mốt phần trăm.', 'sáu mươi mốt phần trăm', 61),
    ('health_coverage', 'rating', 'Bệnh viện này được xếp năm mươi tám điểm.', 'năm mươi tám điểm', 58),
    ('retirement_age', 'birth', 'Em sinh ngày mùng năm tháng ba năm một nghìn chín trăm bảy mươi.', 'ngày mùng năm tháng ba năm một nghìn chín trăm bảy mươi', '1970-03-05'),
    ('retirement_age', 'birth', 'Tôi sinh tháng tư năm một nghìn chín trăm sáu mươi chín.', 'tháng tư năm một nghìn chín trăm sáu mươi chín', '1969-04'),
    ('retirement_age', 'birth', 'Hồ sơ của tôi chỉ ghi sinh năm 1968.', 'năm 1968', '1968'),
    ('maternity', 'event_date', 'Em sinh bé hôm 29/02/2024 ạ.', '29/02/2024', '2024-02-29'),
    ('unemployment', 'end_on', 'Tôi nghĩ việc ngày 30.06.2026.', '30.06.2026', '2026-06-30'),
    ('contributions', 'period', 'Em hỏi mức đóng tháng 7/2026 nhé.', 'tháng 7/2026', '2026-07'),
    ('survivor', 'death_on', 'Ngày mất ghi là ngày 2 tháng 9 năm 2026.', 'ngày 2 tháng 9 năm 2026', '2026-09-02'),
    ('health_coverage', 'visit_on', 'Đi khám hôm nay đó chị.', 'hôm nay', '2026-12-10'),
    ('retirement_age', 'sex', 'Em là nữ, bao giờ nghỉ hưu?', 'nữ', 'female'),
    ('maternity', 'surgery', 'Em sinh thường, không sinh mổ.', 'không sinh mổ', False),
    ('pension', 'regime', 'Em chỉ đóng bảo hiễm xã hội tự nguyện.', 'tự nguyện', 'voluntary'),
]


# Câu hỏi đủ dữ kiện. Khóa kết quả phân biệt phép tính mà người dùng yêu cầu.
COMPLETE_CASES = {
    'occupational_injury': (
        'Tôi bị tai nạn lao động, xét chế độ ngày 1/7/2026. Giám định suy giảm 31%. Tôi được chi trả theo chế độ nào?',
        {'as_of': ('2026-07-01', '1/7/2026'), 'impairment_pct': (31, '31%')}, ('injury_benefit_type',)),
    'retirement_age': (
        'Nữ nghỉ hưu năm 2026 lúc bao nhiêu tuổi?',
        {'sex': ('female', 'Nữ'), 'as_of': ('2026', 'năm 2026')}, ('age_months',)),
    'pension': (
        'Tôi là nữ, đóng bắt buộc 20 năm, nghỉ hưu ngày 1/12/2026. Tỷ lệ lương hưu là bao nhiêu?',
        {'sex': ('female', 'nữ'), 'regime': ('compulsory', 'bắt buộc'), 'compulsory_months': (240, '20 năm'),
         'retire_on': ('2026-12-01', '1/12/2026'), 'mode': ('rate', 'Tỷ lệ lương hưu')}, ('rate',)),
    'pension_shortfall': (
        'Đến ngày 1/12/2026 em đóng bắt buộc được 14 năm rưỡi, còn thiếu bao nhiêu tháng?',
        {'pay_month': ('2026-12-01', '1/12/2026'), 'regime': ('compulsory', 'bắt buộc'),
         'compulsory_months': (174, '14 năm rưỡi')}, ('missing_months',)),
    'lump_sum': (
        'Ngày 10/12/2026 tôi đề nghị hưởng BHXH một lần vì định cư ở nước ngoài. '
        'Tôi đã ngừng đóng bắt buộc, còn bảo lưu 5 năm. Tôi có đủ điều kiện không?',
        {'decision_on': ('2026-12-10', '10/12/2026'), 'requested': (True, 'đề nghị hưởng BHXH một lần'),
         'claim_reason': ('emigration', 'định cư ở nước ngoài'), 'stopped': (True, 'đã ngừng đóng'),
         'regime': ('compulsory', 'bắt buộc'), 'total_months': (60, '5 năm'),
         'mode': ('eligibility', 'đủ điều kiện')}, ('eligible',)),
    'contributions': (
        'Tháng 12/2026 tôi đóng tự nguyện theo thu nhập 5 triệu. Tỷ lệ đóng là bao nhiêu?',
        {'period': ('2026-12', 'Tháng 12/2026'), 'kind': ('voluntary', 'tự nguyện'),
         'chosen_income': (5_000_000, '5 triệu'), 'mode': ('rate', 'Tỷ lệ đóng')}, ('voluntary_rate',)),
    'unemployment': (
        'Em nghỉ việc ngày 31/8/2026. Hạn nộp hồ sơ thất nghiệp là ngày nào?',
        {'end_on': ('2026-08-31', '31/8/2026'), 'mode': ('deadline', 'Hạn nộp hồ sơ')}, ('nominal_deadline',)),
    'health_coverage': (
        'Ngày 1/7/2026 thẻ BHYT còn hiệu lực, mã nhóm trên hồ sơ là 3.k. Mức hưởng theo nhóm thế nào?',
        {'visit_on': ('2026-07-01', '1/7/2026'), 'active_card': (True, 'thẻ BHYT còn hiệu lực'),
         'groups': (['3.k'], '3.k'), 'mode': ('group', 'Mức hưởng theo nhóm')}, ('group_rate',)),
    'sickness': (
        'Tôi là người lao động, ngày 2/11/2026 nghỉ chăm con 2 tuổi, đã được xác nhận nghỉ hưởng ốm đau, '
        'không trùng chế độ khác. Tôi được nghỉ tối đa bao nhiêu ngày?',
        {'participant_group': ('employee', 'người lao động'), 'leave_on': ('2026-11-02', '2/11/2026'),
         'kind': ('child', 'nghỉ chăm con'), 'child_age_months': (24, '2 tuổi'),
         'eligible_event': (True, 'đã được xác nhận nghỉ hưởng ốm đau'), 'overlapping': (False, 'không trùng chế độ khác'),
         'mode': ('limit', 'nghỉ tối đa')}, ('annual_limit',)),
    'maternity': (
        'Em là mẹ, sinh 1 con ngày 10/7/2026, trước đó có 1 con. Em đang đóng bắt buộc, tổng cộng 24 tháng, '
        'trong 12 tháng trước sinh đóng 6 tháng. Lương bình quân 7,2 triệu. '
        'Tính cả tiền nghỉ và trợ cấp một lần giúp em.',
        {'role': ('mother', 'Em là mẹ'), 'event': ('birth', 'sinh 1 con'), 'event_date': ('2026-07-10', '10/7/2026'),
         'children_this_birth': (1, 'sinh 1 con'), 'prior_children': (1, 'trước đó có 1 con'),
         'scheme': ('compulsory', 'bắt buộc'), 'current_bb': (True, 'đang đóng bắt buộc'),
         'total_bb': (24, '24 tháng'), 'eligible_bb_months_12': (6, 'đóng 6 tháng'),
         'avg_insured_wage': (7_200_000, '7,2 triệu'), 'mode': ('all', 'cả tiền nghỉ và trợ cấp một lần')},
        ('amount', 'birth_grant')),
    'recovery': (
        'Em đóng bắt buộc. Đợt nghỉ ốm do phẫu thuật kết thúc ngày 1/11/2026. Em dưỡng sức từ ngày 3/11/2026, '
        'sức khỏe chưa phục hồi và không nghỉ chế độ khác. Năm nay đã nghỉ ốm 30 ngày, dưỡng sức 0 ngày. '
        'Em được dưỡng sức tối đa mấy ngày?',
        {'compulsory': (True, 'đóng bắt buộc'), 'after': ('sickness', 'Đợt nghỉ ốm'),
         'last_episode_kind': ('surgery', 'phẫu thuật'), 'eligible_event': ('sickness', 'Đợt nghỉ ốm'),
         'last_leave_end': ('2026-11-01', '1/11/2026'), 'recovery_start': ('2026-11-03', '3/11/2026'),
         'still_unwell': (True, 'sức khỏe chưa phục hồi'), 'other_leave': (False, 'không nghỉ chế độ khác'),
         'sickness_days_in_year': (30, '30 ngày'), 'used_recovery_days': (0, '0 ngày')}, ('max_days',)),
    'survivor': (
        'Người mất từng đóng bắt buộc và đang hưởng lương hưu, mất ngày 12/10/2026. '
        'Chị Hoa lo mai táng, trợ cấp mai táng là bao nhiêu?',
        {'regime': ('compulsory', 'bắt buộc'), 'deceased_status': ('pension', 'đang hưởng lương hưu'),
         'death_on': ('2026-10-12', '12/10/2026'), 'organizer': ('Chị Hoa', 'Chị Hoa'),
         'claim': ('funeral', 'trợ cấp mai táng')}, ('funeral_grant',)),
    'social_pension': (
        'Ngày 1/12/2026 tôi 76 tuổi, là công dân Việt Nam, đã nộp văn bản đề nghị. '
        'Lương hưu của tôi là 0 đồng. Tôi đủ điều kiện trợ cấp hưu trí xã hội chưa?',
        {'as_of': ('2026-12-01', '1/12/2026'), 'age_on_event': (76, '76 tuổi'),
         'vn_citizen': (True, 'công dân Việt Nam'), 'filing_state': ('filed', 'đã nộp văn bản đề nghị'),
         'pension_or_monthly_bhxh': (0, '0 đồng'), 'mode': ('eligibility', 'đủ điều kiện')}, ('personal_eligibility',)),
}


def turn(text, reply, previous=None, finish='STOP'):
    from legal_calc.extract import extract_turn
    client = FakeGemini(reply, finish)
    result = extract_turn(text, client, previous=previous, today=date(2026, 12, 10))
    assert len(client.calls) == 1
    return result


class ExtractTests(unittest.TestCase):
    def test_complete_transcript_for_each_calculator(self):
        from legal_calc.extract_schema import CALCULATORS
        self.assertEqual(set(COMPLETE_CASES), set(CALCULATORS))
        for op, (text, facts, outputs) in COMPLETE_CASES.items():
            with self.subTest(op=op):
                person = 'deceased' if op == 'survivor' else 'self'
                reply = payload(op, {k: fact(v, quote) for k, (v, quote) in facts.items()}, person)
                r = turn(text, reply)
                self.assertEqual(r.status, 'ok', r.question)
                self.assertEqual(set(r.state.du_kien), set(facts))
                self.assertTrue(set(outputs).issubset({v.key for v in r.result.values}))
                self.assertTrue(r.result.sources)

    def test_missing_policy_parameter_is_propagated(self):
        text = 'Tháng 12/2026 tôi đóng tự nguyện theo thu nhập 5 triệu. Mức đóng trước hỗ trợ là bao nhiêu?'
        r = turn(text, payload('contributions', {
            'period': fact('2026-12', 'Tháng 12/2026'), 'kind': fact('voluntary', 'tự nguyện'),
            'chosen_income': fact(5_000_000, '5 triệu'), 'mode': fact('gross', 'Mức đóng trước hỗ trợ')}))
        self.assertEqual(r.status, 'no_authority')
        self.assertIn('rural_poverty_2026', r.result.missing_params)
        self.assertNotIn('gross_premium', {v.key for v in r.result.values})

    def test_every_input_field_and_calculator(self):
        from legal_calc.extract_schema import CALCULATORS, INPUTS, EXTRACTION_SCHEMA, FACT_FIELDS
        self.assertEqual(len(CALCULATORS), 13)
        props = EXTRACTION_SCHEMA['properties']
        self.assertCountEqual(props['bai_toan']['enum'], ['none', *CALCULATORS])
        for name, calculate in CALCULATORS.items():
            with self.subTest(name=name):
                expected = {f.name for f in fields(INPUTS[name]) if f.name != 'person'}
                self.assertEqual(set(FACT_FIELDS[name]), expected)
                r = turn('Tôi muốn tính cho mình', payload(name, {}))
                self.assertEqual(r.result, calculate(INPUTS[name]()))
                self.assertEqual(r.question, r.result.missing_slots[0].question)
        self.assertEqual(props['du_kien']['type'], 'array')

    def test_spoken_inputs_land_in_real_typed_profile(self):
        for op, key, text, quote, value in UTTERANCES:
            with self.subTest(text=text):
                r = turn(text, payload(op, {key: fact(value, quote)}))
                confirmed = r.state.du_kien[key]
                if isinstance(confirmed, date):
                    self.assertEqual(confirmed.isoformat(), value)
                elif isinstance(confirmed, DateRange):
                    expected = list(map(int, value.split('-')))
                    self.assertEqual(confirmed, DateRange.month(*expected) if len(expected) == 2 else DateRange.year(*expected))
                else:
                    self.assertEqual(confirmed, value)
                self.assertNotEqual(r.status, 'extract_error')

    def test_only_complete_strict_responses(self):
        good = payload('pension', {})
        for reply, finish in [
            ('{"bai_toan":', 'STOP'), ('{} trailing', 'STOP'), (good, 'MAX_TOKENS'),
            (good, None), (good, 'SAFETY'), (TimeoutError(), 'STOP'),
            ({'du_kien': {}}, 'STOP'), (payload('unknown', {}), 'STOP'),
            (payload('none', {'sex': fact('male', 'nam')}), 'STOP'),
            ('{"bai_toan":"none","du_kien":{},"chu_the":"self","chu_the":"wife"}', 'STOP'),
        ]:
            with self.subTest(reply=reply, finish=finish):
                r = turn('Tôi có 105%, nam', reply, finish=finish)
                self.assertEqual(r.status, 'extract_error')
                self.assertIsNone(r.result)

    def test_unsubstantiated_number_is_removed_and_asked_even_if_optional(self):
        for op, key, text, quote, value in [
            ('pension', 'adjusted_average', 'Lương năm triệu rưỡi', 'năm triệu rưỡi', 5_000_000),
            ('pension', 'adjusted_average', 'Lương năm triệu rưỡi', 'năm triệu', 5_000_000),
            ('pension', 'compulsory_months', 'Tôi chưa đủ 20 năm', '20 năm', 240),
            ('pension', 'compulsory_months', 'Tôi đóng âm hai mươi năm', 'hai mươi năm', 240),
            ('pension', 'total_months', 'Tôi đóng 12 tháng', '120 tháng', 120),
            ('pension', 'adjusted_average', 'Lương đóng âm 5 triệu', '5 triệu', 5_000_000),
            ('retirement_age', 'birth', 'Sinh năm 1970.', 'năm 1970', '1970-01-01'),
            ('retirement_age', 'birth', 'Tôi sinh 31/02/1970', '31/02/1970', '1970-02-28'),
            ('maternity', 'eligible_bb_months_12', 'Tôi đã nghỉ 6 ngày.', '6 ngày', 6),
            ('pension', 'adjusted_average', 'Lương thực lĩnh 9 triệu, đóng trên 6 triệu.', '9 triệu', 9_000_000),
            ('sickness', 'approved_work_days', 'Tôi nghỉ khoảng 5 ngày.', '5 ngày', 5),
            ('pension', 'total_months', 'Người ta bảo phải đóng 20 năm.', '20 năm', 240),
            ('pension', 'total_months', 'Tôi đóng 16 năm rồi, hỏi 20 năm có được chưa?', '20 năm', 240),
            ('retirement_age', 'age_months', 'Tôi đóng BHXH 20 năm.', '20 năm', 240),
            ('pension', 'total_months', 'Tôi đóng tối thiểu 20 năm.', '20 năm', 240),
            ('contributions', 'insured_wage', 'Lương đóng 5 triệu 200 nghìn đồng.', '5 triệu', 5_000_000),
            ('contributions', 'insured_wage', 'Công ty em có 5.000 người.', '5.000', 5_000),
            ('retirement_age', 'birth', 'Tôi hỏi bảng có 1970 hồ sơ.', '1970', '1970'),
        ]:
            with self.subTest(text=text, value=value):
                r = turn(text, payload(op, {key: fact(value, quote)}))
                self.assertEqual(r.result.status, 'need_input')
                self.assertNotIn(key, r.state.du_kien)
                self.assertEqual(r.result.missing_slots[0].key, key)
                self.assertTrue(r.question.endswith('?'))

    def test_merge_correction_and_reset_at_subject_or_topic_change(self):
        first = turn('Tính tuổi nghỉ hưu năm 2026', payload('retirement_age', {'as_of': fact('2026', 'năm 2026')}))
        self.assertEqual(first.result.missing_slots[0].key, 'sex')
        second = turn('Tôi là nữ', payload('retirement_age', {'sex': fact('female', 'nữ')}), first.state)
        self.assertEqual(second.result.status, 'ok')
        self.assertEqual(second.result.values[0].person, 'self')
        self.assertNotIn('sex', first.state.du_kien)
        other = turn('Còn vợ tôi thì sao?', payload('retirement_age', {}, 'wife'), first.state)
        self.assertNotIn('as_of', other.state.du_kien)
        topic = turn('Hỏi trợ cấp xã hội cho tôi', payload('social_pension', {}), first.state)
        self.assertFalse(topic.state.du_kien)
        self.assertIsNone(turn('Hồ sơ nộp ở đâu?', payload('none', {}), first.state).state)
        self.assertEqual(turn('Tôi là nữ', TimeoutError(), first.state).state, first.state)

    def test_never_assign_salary_from_second_person_to_first(self):
        text = 'Lương đóng của tôi 5 triệu, còn vợ tôi 8 triệu.'
        r = turn(text, payload('contributions', {'insured_wage': fact(8_000_000, '8 triệu')}))
        self.assertNotIn('insured_wage', r.state.du_kien)

    def test_pending_number_is_replaced_only_by_confirmed_correction(self):
        first = turn('Tôi đã đóng 18 tháng', payload('pension', {'total_months': fact(18, '18 tháng')}))
        wrong = turn('Không, chỉ 6 tháng', payload('pension', {'total_months': fact(60, '6 tháng')}), first.state)
        self.assertNotIn('total_months', wrong.state.du_kien)
        self.assertEqual(first.state.du_kien['total_months'], 18)
        omitted = turn('Đúng người rồi', payload('pension', {}), wrong.state)
        self.assertEqual(omitted.result.missing_slots[0].key, 'total_months')
        final = turn('Sáu tháng ạ', payload('pension', {'total_months': fact(6, 'Sáu tháng')}), omitted.state)
        self.assertEqual(final.state.du_kien['total_months'], 6)
        self.assertEqual(final.state.evidence['total_months'].quote, 'Sáu tháng')
        self.assertEqual(final.state.unconfirmed, ())

    def test_dates_amounts_and_lists_preserve_multiplicity(self):
        from legal_calc.maternity import FetalLoss
        rows = [
            ('unemployment', 'paid_wages', 'Ba lần lương lần lượt 5 triệu, 6tr2 và 5 củ.', [5_000_000, 6_200_000, 5_000_000], (5_000_000, 6_200_000, 5_000_000)),
            ('maternity', 'fetal_losses', 'Thai mất trong tử cung lúc 23 tuần.', [{'kind': 'in_utero', 'weeks': 23}], (FetalLoss('in_utero', 23),)),
            ('maternity', 'contribution_months', 'Em đóng tháng 1/2026 và tháng 2/2026.', ['2026-01', '2026-02'], (date(2026, 1, 1), date(2026, 2, 1))),
            ('sickness', 'approved_work_days', 'Em nghỉ 2,25 ngày.', 2.25, Decimal('2.25')),
        ]
        for op, key, text, wire, typed in rows:
            with self.subTest(key=key):
                r = turn(text, payload(op, {key: fact(wire, text)}))
                self.assertEqual(r.state.du_kien[key], typed)
        for key, value, text in [
            ('paid_wages', [5_000_000, 5_000_000], 'Lương được 5 triệu.'),
            ('filing_on', '2026-02', 'Tôi nộp tháng 2/2026.'),
        ]:
            with self.subTest(key=key):
                r = turn(text, payload('unemployment', {key: fact(value, text)}))
                self.assertNotIn(key, r.state.du_kien)

    def test_period_and_scheme_cannot_be_borrowed_from_another_fact(self):
        for key, text, quote, number in [
            ('compulsory_months', 'Tôi đóng tự nguyện 15 năm, bắt buộc 2 năm.', '15 năm', 180),
            ('months_pre2014', 'Sau 2014 tôi đóng 6 năm.', '6 năm', 72),
            ('total_months', 'Con tôi 15 tháng tuổi.', '15 tháng tuổi', 15),
        ]:
            op = 'lump_sum' if '2014' in key else 'pension'
            with self.subTest(text=text):
                result = turn(text, payload(op, {key: fact(number, quote)}))
                self.assertNotIn(key, result.state.du_kien)

    def test_timeout_and_missing_candidates_keep_previous_state(self):
        import threading
        from legal_calc.extract import extract_turn
        first = turn('Tôi hỏi lương hưu', payload('pension', {}))
        gate = threading.Event()

        class Slow(FakeGemini):
            def generate_structured(self, **request):
                gate.wait(2)
                return super().generate_structured(**request)

        try:
            r = extract_turn('Tôi là nam', Slow(payload('pension', {})), previous=first.state, timeout=0.01)
            self.assertEqual(r.status, 'extract_error')
            self.assertIs(r.state, first.state)
        finally:
            gate.set()
        for response in (SimpleNamespace(candidates=[]), SimpleNamespace(candidates=None)):
            client = SimpleNamespace(generate_structured=lambda **kw: response)
            r = extract_turn('Tôi là nam', client, previous=first.state)
            self.assertEqual(r.status, 'extract_error')
            self.assertIsNone(r.result)

    def test_spoken_questions_from_the_repository(self):
        # Dùng nguyên văn qua ID để thay đổi bộ đề không thể âm thầm đổi số trong fixture.
        corpus = {}
        for file in (Path(__file__).resolve().parents[1] / 'eval').glob('bo_de*.json'):
            corpus.update({r['id']: r['question'] for r in json.loads(file.read_text())})
        cases = [
            ('RT004', 'unemployment', 'unapplied_months', None, '5 năm'),
            ('RT005', 'unemployment', 'avg_last_six', 8_000_000, '8 triệu'),
            ('RT009', 'maternity', 'gestation_weeks', 10, '10 tuần'),
            ('RT012', 'social_pension', 'age_on_event', 71, '71 tuổi'),
            ('RT016', 'health_coverage', 'route', 'registered', 'đúng nơi đăng ký'),
            ('RT017', 'contributions', 'kind', 'voluntary', 'tự nguyện'),
            ('RT024', 'maternity', 'event_date', '2026-07', 'tháng 7 năm 2026'),
            ('RT029', 'pension_shortfall', 'total_months', 144, '12 năm'),
            ('RT031', 'contributions', 'household_rank', 2, 'thứ 2'),
            ('RT037', 'maternity', 'scheme', 'voluntary', 'tự nguyện'),
            ('DT002', 'pension', 'total_months', 240, '20 năm'),
            ('DT003', 'maternity', 'surgery', True, 'sinh mổ'),
            ('DT005', 'pension_shortfall', 'total_months', 168, '14 năm'),
            ('DT010', 'contributions', 'kind', 'voluntary', 'tự nguyện'),
            ('DT033', 'retirement_age', 'age_months', 672, '56 tuổi'),
            ('DT035', 'unemployment', 'unapplied_months', None, '24 tháng'),
            ('DT041', 'retirement_age', 'age_months', 720, '60 tuổi'),
            ('DT043', 'unemployment', 'end_on', '2026-02-28', '28022026'),
            ('NT010', 'pension', 'total_months', 264, '22 năm'),
            ('NT011', 'pension', 'total_months', 300, '25 năm'),
            ('NT012', 'pension', 'total_months', 204, '17 năm'),
            ('NT013', 'pension', 'total_months', 420, '35 năm'),
            ('NT014', 'contributions', 'insured_wage', 10_000_000, '10 triệu'),
            ('NT018', 'pension', 'total_months', 120, '10 năm'),
            ('M6-01', 'maternity', 'avg_insured_wage', 9_000_000, '9 triệu'),
            ('M6-02', 'pension_shortfall', 'total_months', 174, '14,5 năm'),
            ('M6-03', 'lump_sum', 'months_pre2014', 18, '1,5 năm'),
            ('M6-05', 'sickness', 'approved_work_days', 6, '6 ngày làm việc'),
            ('M6-06', 'pension', 'impairment_pct', 61, '61%'),
            ('M6-07b', 'maternity', 'event_date', '2026-06-01', '1/6/2026'),
            ('M6-11a', 'sickness', 'voluntary_months', None, '5 ngày'),
            ('M6-12', 'lump_sum', 'total_months', 120, '10 năm'),
            ('M6-14', 'pension', 'total_months', 240, '20 năm'),
            ('MOC02', 'lump_sum', 'total_months', 84, '7 năm'),
            ('MOC03', 'maternity', 'event', 'birth', 'sắp sinh con đầu'),
            ('MOC04', 'maternity', 'surgery', True, 'vợ em sinh mổ'),
            ('MOC05', 'sickness', 'approved_work_days', 5, '5 ngày'),
            ('MOC06', 'unemployment', 'end_on', '2026-11-15', '15/11/2026'),
            ('MOC07', 'health_coverage', 'age_years', 70, '70 tuổi'),
            ('MOC08', 'contributions', 'kind', 'voluntary', 'tự nguyện'),
            ('MOC10', 'contributions', 'insured_wage', 10_000_000, '10 triệu'),
        ]
        for row, op, key, expected, quote in cases:
            person = 'mother' if row in ('RT012', 'MOC07') else 'self'
            with self.subTest(row=row):
                unknown = {'M6-11a': 5, 'RT004': 60, 'DT035': 24}
                wire = unknown[row] if expected is None else expected
                r = turn(corpus[row], payload(op, {key: fact(wire, quote)}, person))
                if expected is None:
                    self.assertNotIn(key, r.state.du_kien)
                    continue
                actual = r.state.du_kien[key]
                if isinstance(actual, DateRange):
                    self.assertEqual(actual, DateRange.month(*map(int, expected.split('-'))))
                elif isinstance(actual, date):
                    self.assertEqual(actual.isoformat(), expected)
                else:
                    self.assertEqual(actual, expected)

    def test_subject_and_polarity_must_come_from_utterance_or_pending_profile(self):
        other = turn('Năm 2026 nghỉ hưu lúc nào?', payload('retirement_age', {
            'as_of': fact('2026', 'Năm 2026')}, 'wife'))
        self.assertEqual(other.result.missing_slots[0].key, 'chu_the')
        first = turn('Mẹ tôi bao giờ nghỉ hưu?', payload('retirement_age', {}, 'mother'))
        next_turn = turn('Năm 2026 ạ', payload('retirement_age', {'as_of': fact('2026', 'Năm 2026')}, 'mother'), first.state)
        self.assertEqual(next_turn.state.du_kien['as_of'], DateRange.year(2026))
        r = turn('Em không phải sinh mổ.', payload('maternity', {'surgery': fact(True, 'sinh mổ')}))
        self.assertNotIn('surgery', r.state.du_kien)

    def test_bare_followup_number_only_in_explicit_unit(self):
        first = turn('Mình là công dân Việt Nam, hỏi trợ cấp xã hội năm 2026.', payload('social_pension', {
            'as_of': fact('2026', 'năm 2026'), 'vn_citizen': fact(True, 'công dân Việt Nam')}))
        self.assertEqual(first.state.missing_key, 'age_on_event')
        r = turn('Bảy mươi ba ạ', payload('social_pension', {'age_on_event': fact(73, 'Bảy mươi ba')}), first.state)
        self.assertEqual(r.state.du_kien['age_on_event'], 73)
        r = turn('Bảy mươi ba ạ', payload('social_pension', {'age_on_event': fact(73, 'Bảy mươi ba')}))
        self.assertNotIn('age_on_event', r.state.du_kien)

    def test_fields_must_belong_to_selected_op_and_known_domains(self):
        cases = [('retirement_age', 'event_date', '2026'), ('retirement_age', 'mode', 'fiction'),
                 ('retirement_age', 'sex', 'unlisted'), ('pension', 'x', 1), ('pension', 'total_months', True),
                 ('pension', 'impairment_pct', 105), ('maternity', 'gestation_weeks', -2)]
        for op, key, value in cases:
            with self.subTest(op=op, key=key):
                r = turn('Nam tra cứu năm 2026', payload(op, {key: fact(value, '2026')}))
                self.assertEqual(r.status, 'need_input')
                self.assertIn(key, r.rejected_fields)
                self.assertNotIn(key, r.state.du_kien)
        for reply in ['{"bai_toan":"pension","chu_the":"self","du_kien":{"total_months":{"gia_tri":NaN,"trich_dan":"NaN"}}}',
                      'Trả lời ' + json.dumps(payload('none', {}))]:
            self.assertEqual(turn('Tôi hỏi thủ tục', reply).status, 'extract_error')

    def test_nested_relatives_keep_their_own_ages(self):
        text = 'Mẹ tôi 70 tuổi, con tôi 10 tuổi.'
        family = [{'person': 'mother', 'relation': 'parent', 'age_months': 840, 'trich_dan': 'Mẹ tôi 70 tuổi'},
                  {'person': 'child_1', 'relation': 'child', 'age_months': 120, 'trich_dan': 'con tôi 10 tuổi'}]
        def run():
            return turn(text, payload('survivor', {'relatives': fact(family, text)}))
        actual = run().state.du_kien['relatives']
        self.assertEqual([(r.person, r.age_months) for r in actual], [('mother', 840), ('child_1', 120)])
        family[0]['age_months'], family[1]['age_months'] = 120, 840
        self.assertNotIn('relatives', run().state.du_kien)
        family[0]['trich_dan'], family[1]['trich_dan'] = family[1]['trich_dan'], family[0]['trich_dan']
        self.assertNotIn('relatives', run().state.du_kien)
