"""Hồi quy R5 ở API bộ tính và đường hỏi đáp với bộ sinh, truy hồi giả."""
import json
import unittest
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from adaptive_rag import AdaptiveRAG
from legal_calc import contributions, maternity, occupational_injury, sickness, unemployment
from legal_calc.answer import GroundedAnswer
from tests.test_adaptive_rag import FakeGenerator, FakePost, FakePre, FakeRetriever
from tests.test_legal_calc_extract import FakeGemini
from tests.test_legal_calc_flow import extraction


JULY = date(2026, 7, 1)


class FormulaReview(unittest.TestCase):
    def test_r5_02_injury_sixteen_months(self):
        # Ví dụ 2, khoản 1 Điều 9 TT 28 dùng 0,5 tháng lương cho 1 năm 4 tháng.
        # Giữ thời gian của ví dụ, thay Lmin và L bằng mức của hồ sơ đang xét.
        sixteen_months = Decimal(16) / 12
        result = occupational_injury.calculate(occupational_injury.InjuryInput(
            as_of=JULY, mode='amount', impairment_pct=20, first_assessment=True,
            fund_years=sixteen_months, insured_wage=8_000_000,
        ))
        # Chấp nhận yêu cầu xác minh t nếu API chỉ nhận số năm đã quy đổi.
        if result.status == 'ok':
            self.assertEqual(result.value('injury_benefit'), 35_625_000)
        else:
            self.assertIn(result.status, ('need_input', 'no_authority'))

    def test_r5_03_injury_reassessment(self):
        # Đã nhận một lần trước 2007, cũ 8%, nay giám định lại 8%.
        # Điều 10.1.a TT 28 cho trường hợp không hưởng khoản trợ cấp mới.
        result = occupational_injury.calculate(occupational_injury.InjuryInput(
            as_of=JULY, mode='benefit_type', impairment_pct=8, first_assessment=False,
        ))
        self.assertFalse(result.status == 'ok' and any(
            v.key == 'injury_benefit_type' and v.amount == 'một lần' for v in result.values
        ), result.values)

    def test_r5_04_injury_type_before_circular(self):
        # Chỉ hỏi loại trợ cấp, không cần tra lương cơ sở.
        result = occupational_injury.calculate(occupational_injury.InjuryInput(
            as_of=date(2022, 2, 28), mode='benefit_type', impairment_pct=31,
            first_assessment=True,
        ))
        self.assertEqual(result.status, 'ok', result.reason)
        self.assertEqual(result.value('injury_benefit_type'), 'hằng tháng')

    def test_r5_05_mother_odd_day_citation(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=JULY, mode='all', role='mother', scheme='compulsory', event='birth',
            prior_children=2, children_this_birth=3, eligible_bb_months_12=6,
            avg_insured_wage=9_000_000, paid_full_months=1, approved_days=1,
        ))
        self.assertEqual(result.status, 'ok', result.reason)
        self.assertEqual(result.value('combined_amount'), 24_480_000)
        state = SimpleNamespace(bai_toan='maternity', muc_tieu='all', chu_the='self', du_kien={})
        answer = GroundedAnswer(SimpleNamespace(result=result, state=state))
        self.assertIn(('59', '3'), {(s.article, s.clause) for s in answer.sources},
                      'Ngày lẻ của mẹ chia 30, khoản 3 Điều 59 phải tới được câu trả lời.')
        self.assertNotIn(('59', '2'), {(s.article, s.clause) for s in answer.sources})

    def test_r5_07_no_employee_arrears(self):
        result = contributions.calculate(contributions.ContributionInput(
            period=JULY, kind='late_payment', party='employee', covered_funds=('social',),
            mode='amount', arrears_amount=10_000_000, overdue_days=20,
        ))
        self.assertFalse(result.status == 'ok' and any(v.key == 'surcharge' for v in result.values),
                         result.values)

    def test_r5_14_daily_when_ordinary_band_is_confirmed(self):
        result = sickness.calculate(sickness.SicknessInput(
            leave_on=JULY, mode='daily', kind='self', participant_group='employee',
            eligible_event=True, overlapping=False, ordinary_exhausted=False,
            salary_basis=9_600_000,
        ))
        self.assertEqual(result.status, 'ok', result.reason)
        self.assertEqual(result.value('daily_amount'), 300_000)

    def test_r5_15_sickness_last_day_of_year(self):
        # Một ngày còn lại của 2026. Hai ngày nghỉ làm việc không thể cùng ở năm đó.
        result = sickness.calculate(sickness.SicknessInput(
            leave_on=date(2026, 12, 31), mode='daily', kind='self', participant_group='employee',
            eligible_event=True, overlapping=False, compulsory_months=120, conditions='normal',
            year_days_used=29, approved_work_days=2, listed_long_illness=True, salary_basis=9_600_000,
        ))
        self.assertFalse(result.status == 'ok' and any(
            v.key == 'long_daily_amount' and v.amount == 200_000 for v in result.values
        ), result.values)

    def test_r5_18_father_two_months_cannot_have_six_contribution_wages(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=JULY, event='birth', role='father', scheme='compulsory',
            mode='daily', current_bb=True, total_bb=2,
            insured_wages=(6_000_000,) * 4 + (9_000_000,) * 2,
        ))
        self.assertEqual(result.status, 'need_input', result.values)

    def test_r5_19_filing_window_starts_from_official_confirmation(self):
        result = unemployment.calculate(unemployment.UnemploymentInput(
            mode='filing_window', as_of=date(2026, 8, 20), end_on=date(2026, 7, 15),
            employer_unable_to_pay=True, employer_confirmation_on=date(2026, 8, 20),
        ))
        self.assertEqual(result.status, 'ok', result.reason)
        self.assertEqual(result.value('filing_months'), 3)
        state = SimpleNamespace(bai_toan='unemployment', muc_tieu='filing_window', chu_the='self', du_kien={})
        rendered = GroundedAnswer(SimpleNamespace(result=result, state=state)).render().casefold()
        self.assertIn('xác nhận', rendered, 'Hạn của hồ sơ này tính từ ngày có xác nhận của cơ quan có thẩm quyền.')
        self.assertIn(('14', '2.a'), {(s.article, s.clause) for s in GroundedAnswer(SimpleNamespace(
            result=result, state=state)).sources})

    def test_r5_20_father_wage_exceeds_cap_in_known_contribution_month(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=date(2026, 8, 1), event='birth', role='father', scheme='compulsory',
            mode='daily', current_bb=True, total_bb=1,
            contribution_months=(date(2026, 7, 1),), insured_wages=(120_000_000,),
        ))
        # Một tháng đóng đã có ngày. Cơ sở tối đa là 20 × 2.530.000 đồng.
        if result.status == 'ok':
            self.assertLessEqual(result.value('daily_amount'), Decimal(50_600_000) / 24)
        else:
            self.assertIn(result.status, ('need_input', 'no_authority'))

    def test_dated_average_for_a_single_paid_month_uses_the_same_cap(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=date(2026, 8, 1), event='birth', role='father', scheme='compulsory',
            mode='daily', current_bb=True, total_bb=1, contribution_months=(JULY,),
            avg_insured_wage=120_000_000,
        ))
        self.assertEqual(result.status, 'need_input', result.values)
        self.assertNotIn('daily_amount', {v.key for v in result.values})

    def test_father_with_no_paid_months_cannot_use_a_declared_average(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=JULY, event='birth', role='father', scheme='compulsory',
            mode='daily', current_bb=True, total_bb=0, avg_insured_wage=8_000_000,
        ))
        self.assertEqual(result.status, 'need_input')
        self.assertNotIn('daily_amount', {v.key for v in result.values})

    def test_wage_paid_after_leave_cannot_establish_the_daily_amount(self):
        result = maternity.calculate(maternity.MaternityInput(
            event_date=date(2026, 8, 1), event='birth', role='father', scheme='compulsory',
            mode='daily', current_bb=True, total_bb=1, contribution_months=(date(2026, 12, 1),),
            insured_wages=(8_000_000,),
        ))
        self.assertEqual(result.status, 'need_input', result.values)


def echo_rewrite(*, messages, **kwargs):
    question = json.loads(messages[-1]['content'])['cau_hoi']
    content = json.dumps({'cau_hoi_doc_lap': question, 'truy_van': [question]}, ensure_ascii=False)
    return {'choices': [{'message': {'content': content}}]}


def engine_for(op, target, facts=(), *, legacy, form='ho_so', mode='on'):
    plan = extraction(*facts, op=op)
    plan.update(dang_ket_qua=form, muc_tieu=target)
    llm = FakeGemini(plan)
    llm.chat = SimpleNamespace(completions=SimpleNamespace(create=echo_rewrite))
    return AdaptiveRAG(
        FakePre(), FakeRetriever(), FakePost(), FakeGenerator({'level': 'low'}, [legacy]),
        lambda **kwargs: 'Văn bản trong kho.', lambda level: nullcontext(),
        llm=llm, calc_mode=mode, today=lambda: date(2026, 12, 10),
    )


PENSION_CONTEXT = ('Người nghỉ hưu trước năm 1995 thuộc khoản 2 Điều 1 Nghị định 162/2026 '
                   'được điều chỉnh lương hưu thế nào?')


class VoiceReview(unittest.TestCase):
    def test_sickness_limit_respects_exclusion_even_if_extractor_omits_it(self):
        q = ('Ngày 1/10/2026 tôi bị ốm, là nhân viên làm việc trong điều kiện bình thường, '
             'đã đóng BHXH bắt buộc 10 năm. Tôi bị loại vì tự gây thương tích. '
             'Tôi được hưởng tối đa bao nhiêu ngày ốm đau cho đợt này?')
        facts = [('leave_on', '2026-10-01', '1/10/2026'), ('kind', 'self', 'tôi bị ốm'),
                 ('participant_group', 'employee', 'nhân viên'), ('conditions', 'normal', 'bình thường'),
                 ('compulsory_months', 120, '10 năm')]
        engine = engine_for('sickness', 'limit', facts, legacy='Đợt nghỉ này không đủ điều kiện hưởng.')
        answer = engine.answer(q)
        self.assertEqual(engine.calc_choice[0], 'legacy', answer)
        self.assertIn('không đủ điều kiện', answer)

    def test_followup_preserves_the_quarterly_unit_of_the_only_amount(self):
        engine = engine_for('pension', 'adjustment', legacy='Cần xác nhận mức hưởng hằng tháng.')
        engine.memory.add('ho-so', PENSION_CONTEXT, 'Mức hưởng được xét theo tháng.')
        answer = engine.answer('Vậy nếu trả theo quý và sau tăng 8% còn 3,5 triệu thì được tăng thêm bao nhiêu?', 'ho-so')
        self.assertEqual(engine.calc_choice[0], 'legacy', answer)

    def test_r5_01_injury_excluded_personal_accident(self):
        q = ('Tôi bị tai nạn lao động ngày 1/10/2026 do mâu thuẫn cá nhân với người gây tai nạn, không liên quan '
             'đến công việc. Giám định lần đầu suy giảm 40%. Tôi có 3 năm đóng quỹ tai nạn lao động, '
             'lương đóng quỹ 8 triệu. Số tiền hằng tháng là bao nhiêu?')
        facts = [('as_of', '2026-10-01', '1/10/2026'), ('first_assessment', True, 'Giám định lần đầu'),
                 ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 8_000_000, '8 triệu')]
        engine = engine_for('occupational_injury', 'amount', facts,
                            legacy='Quỹ không chi trả nếu tai nạn do mâu thuẫn cá nhân với người gây tai nạn, không liên quan công việc.')
        answer = engine.answer(q)
        self.assertNotIn('1.302.400 đồng/tháng', answer, engine.calc_choice)

    def test_r5_06_surviving_father_wife_wage(self):
        q = ('Chỉ người mẹ tham gia BHXH bắt buộc, mẹ chết sau khi sinh. '
             'Chồng nghỉ khi vợ sinh có được tiền không?')
        engine = engine_for('maternity', 'grant', form='quy_tac',
                            legacy='Cha được hưởng thời gian còn lại của mẹ, tính trên tiền lương đóng của mẹ.')
        answer = engine.answer(q)
        self.assertNotIn('Trợ cấp một ngày của chồng'.casefold(), answer.casefold(), answer)
        self.assertIn('mẹ', answer.casefold())

    def test_r5_08_administrative_fine_is_separate(self):
        q = ('Tháng 10/2026 công ty chậm đóng BHXH. Tiền gốc chậm đóng 10 triệu trong 20 ngày chậm đóng. '
             'Số tiền phạt vi phạm hành chính là bao nhiêu?')
        facts = [('period', '2026-10', 'Tháng 10/2026'), ('kind', 'late_payment', 'chậm đóng BHXH'),
                 ('arrears_amount', 10_000_000, '10 triệu'), ('overdue_days', 20, '20 ngày')]
        engine = engine_for('contributions', 'amount', facts,
                            legacy='Mức phạt vi phạm hành chính phụ thuộc hành vi theo Điều 43 Nghị định 283/2026.')
        answer = engine.answer(q)
        self.assertRegex(answer.casefold(), r'phạt vi phạm hành chính|mức phạt tiền|xử phạt hành chính',
                         'Số tiền phải nộp thêm chưa trả lời được câu hỏi về tiền phạt.')
        if engine.calc_choice[0] == 'calculator' and '60.000 đồng' in answer:
            self.assertIn('283/2026', answer)

    def test_r5_09_quarterly_amount_is_not_monthly_pension(self):
        engine = engine_for('pension', 'adjustment', legacy='Cần mức hưởng sau điều chỉnh theo tháng.')
        engine.memory.add('ho-so', PENSION_CONTEXT, 'Mức hưởng được xét theo tháng.')
        answer = engine.answer('Vậy nếu sau tăng 8% còn 3,5 triệu đồng mỗi quý thì được tăng thêm bao nhiêu?', 'ho-so')
        self.assertNotIn('3.800.000 đồng/tháng', answer, answer)

    def test_r5_10_existing_excluded_sickness_claim(self):
        q = ('Ngày 1/10/2026 tôi bị ốm. Tôi là nhân viên làm việc trong điều kiện bình thường, '
             'đã đóng BHXH bắt buộc 10 năm. Đợt này tôi không đủ điều kiện hưởng ốm đau vì tự gây '
             'thương tích. Tôi được hưởng tối đa bao nhiêu ngày ốm đau cho đợt này?')
        facts = [('leave_on', '2026-10-01', '1/10/2026'), ('kind', 'self', 'tôi bị ốm'),
                 ('participant_group', 'employee', 'nhân viên'), ('conditions', 'normal', 'bình thường'),
                 ('compulsory_months', 120, '10 năm'),
                 ('eligible_event', False, 'không đủ điều kiện hưởng ốm đau')]
        engine = engine_for('sickness', 'limit', facts, legacy='Đợt nghỉ này không đủ điều kiện hưởng chế độ ốm đau.')
        answer = engine.answer(q)
        self.assertRegex(answer.casefold(), r'không (?:đủ điều kiện|được|thuộc)|\b0 ngày\b|loại trừ',
                         'Cần trả lời cho đợt nghỉ mà người lao động đã khai thuộc diện loại trừ.')

    def test_r5_11_mixed_question_preserves_independent_legacy_answer(self):
        q = 'Tuất tháng của thân nhân được tính thế nào? Chồng nghỉ chăm vợ đẻ có được tiền không?'
        legacy = ('Mức tuất hằng tháng của thân nhân đủ điều kiện bằng 50% mức tham chiếu. '
                  'Người chồng đang tham gia BHXH bắt buộc được nghỉ khi vợ sinh.')
        reference = engine_for('maternity', 'grant', legacy=legacy, form='quy_tac', mode='legacy')
        self.assertIn('50%', reference.answer(q))
        current = engine_for('maternity', 'grant', legacy=legacy, form='quy_tac')
        answer = current.answer(q).casefold()
        self.assertRegex(answer, r'50\s*%|50 phần trăm|năm mươi phần trăm|một nửa',
                         'Ý hỏi tuất tháng đã mất khỏi lời đáp.')

    def test_spoken_question_preserves_both_benefits_without_question_marks(self):
        q = ('Tôi muốn biết tuất tháng của thân nhân tính thế nào, đồng thời muốn hỏi '
             'chồng nghỉ chăm vợ đẻ có được tiền không')
        legacy = ('Thân nhân đủ điều kiện hưởng tuất hằng tháng bằng 50% mức tham chiếu. '
                  'Chồng đang tham gia BHXH bắt buộc được nghỉ khi vợ sinh.')
        reference = engine_for('maternity', 'grant', legacy=legacy, form='quy_tac', mode='legacy')
        engine = engine_for('maternity', 'grant', legacy=legacy, form='quy_tac')
        self.assertEqual(engine.answer(q), reference.answer(q))
        self.assertEqual(engine.sources(), reference.sources())

    def test_r5_12_pension_before_effective_date(self):
        engine = engine_for('pension', 'adjustment', legacy='Tháng 6 chưa áp dụng đợt điều chỉnh này.')
        engine.memory.add('ho-so', PENSION_CONTEXT, 'Đợt điều chỉnh áp dụng từ tháng 7.')
        q = 'Vậy vào tháng 6/2026, nếu sau tăng 8% còn 3,5 triệu thì được tăng thêm bao nhiêu?'
        answer = engine.answer(q, 'ho-so')
        self.assertNotIn('3.800.000 đồng/tháng', answer, answer)

    def test_r5_13_two_arrears_cannot_share_one_days_count(self):
        q = ('Tháng 10/2026 công ty chậm đóng BHXH. Khoản thứ nhất chậm đóng 10 triệu trong 5 ngày. '
             'Khoản thứ hai chậm đóng 20 triệu trong 20 ngày. '
             'Số tiền phải nộp thêm cho cả hai khoản là bao nhiêu?')
        facts = [('period', '2026-10', 'Tháng 10/2026'), ('kind', 'late_payment', 'chậm đóng BHXH'),
                 ('arrears_amount', 10_000_000, '10 triệu'), ('overdue_days', 20, '20 ngày')]
        engine = engine_for('contributions', 'amount', facts, legacy='Tổng hai khoản phải nộp thêm là 135.000 đồng.')
        answer = engine.answer(q)
        self.assertNotIn('60.000 đồng', answer, answer)
        if engine.calc_choice[0] == 'calculator':
            self.assertIn('135.000 đồng', answer)

    def test_r5_16_injury_only_counts_the_accident_fund(self):
        q = ('Tôi hưởng trợ cấp tai nạn lao động ngày 1/10/2026. Giám định lần đầu suy giảm 40%. '
             'Tôi có 3 năm đóng quỹ hưu trí tự nguyện. Tôi mới tham gia quỹ tai nạn lao động '
             'ngay tháng bị tai nạn, lương đóng quỹ 8 triệu. Số tiền hằng tháng là bao nhiêu?')
        facts = [('as_of', '2026-10-01', '1/10/2026'), ('first_assessment', True, 'Giám định lần đầu'),
                 ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 8_000_000, '8 triệu')]
        engine = engine_for('occupational_injury', 'amount', facts,
                            legacy='Mức trợ cấp theo hồ sơ tháng đầu là 1.254.400 đồng/tháng.')
        answer = engine.answer(q)
        self.assertNotIn('1.302.400 đồng/tháng', answer, answer)
        if engine.calc_choice[0] == 'calculator':
            self.assertIn('1.254.400 đồng/tháng', answer)

    def test_r5_17_injury_wage_uses_the_insurance_month(self):
        q = ('Tôi hưởng trợ cấp tai nạn lao động ngày 1/10/2026. Giám định lần đầu suy giảm 40%. '
             'Tôi có 3 năm đóng quỹ tai nạn lao động liên tục. Lương đóng quỹ tháng liền trước '
             'tháng bị tai nạn là 8 triệu. Hiện nay lương đóng quỹ 15 triệu. Số tiền hằng tháng là bao nhiêu?')
        facts = [('as_of', '2026-10-01', '1/10/2026'), ('first_assessment', True, 'Giám định lần đầu'),
                 ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 15_000_000, '15 triệu')]
        engine = engine_for('occupational_injury', 'amount', facts, legacy='Mức trợ cấp là 1.302.400 đồng/tháng.')
        answer = engine.answer(q)
        self.assertNotIn('1.379.400 đồng/tháng', answer, answer)
        if engine.calc_choice[0] == 'calculator':
            self.assertIn('1.302.400 đồng/tháng', answer)

    def test_wage_explicitly_paid_after_accident_cannot_be_the_injury_basis(self):
        facts = [('as_of', '2026-10-01', '1/10/2026'), ('first_assessment', True, 'Giám định lần đầu'),
                 ('impairment_pct', 40, '40%'), ('fund_years', 3, '3 năm'), ('insured_wage', 15_000_000, '15 triệu')]
        for period in ('Sau tai nạn', 'Sau khi bị tai nạn,'):
            with self.subTest(period=period):
                q = ('Tôi hưởng trợ cấp tai nạn lao động ngày 1/10/2026. Giám định lần đầu suy giảm 40%. '
                     f'Tôi có 3 năm đóng quỹ tai nạn lao động liên tục. {period} lương đóng quỹ là '
                     '15 triệu. Số tiền hằng tháng là bao nhiêu?')
                engine = engine_for('occupational_injury', 'amount', facts,
                                    legacy='Cần biết lương đóng quỹ tháng liền kề trước tháng bị tai nạn.')
                self.assertNotIn('1.379.400 đồng/tháng', engine.answer(q))
