"""R2: hồi quy các lỗi R1, chạy cục bộ qua clean_question, không gọi mô hình."""
import sys
import unittest
from unittest.mock import patch
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adaptive_rag import add_missing_results
from eval_moc import longest_sentence, run_one
from question_text import clean_question
from maternity_facts import father_leave_fact, mother_leave_fact, maternity_eligibility_fact
from benefit_facts import contribution_fact, disability_pension_fact, pension_rate_fact, survivor_fact
from money import salary_vnd
from sickness_facts import sickness_rate_fact
from speech_text import normalize_speech
from key_fallback import _minute_wait

TODAY = date(2026, 11, 29)


def clean(text):
    return clean_question(text, today=TODAY)


class R2RegressionTests(unittest.TestCase):
    def assert_fact(self, fact):
        self.assertIsNotNone(fact)
        self.assertLessEqual(longest_sentence(fact), 35, fact)
        for char in '();':
            self.assertNotIn(char, fact)
        self.assertIn('Như vậy,', fact)
        return fact.split('Như vậy,', 1)[1]

    def test_r9_insert_before_question_with_grouped_money(self):
        question = clean('Bình quân lương có phải là 10.000.000 đồng không?')
        result = 'Hiện tại, tỷ lệ lương hưu là 55%.'
        for prefix in ('', 'Theo Điều 66, tỷ lệ phụ thuộc số năm đóng. ', 'Đã đủ điều kiện! ', 'Đủ điều kiện? '):
            with self.subTest(prefix=prefix):
                self.assertEqual(add_missing_results(prefix + question, [('55%', result)]),
                                 ' '.join(p for p in (prefix.strip(), result, question) if p))

    # DOCX Luật-113-2025-QH15, khoản 1 Điều 30:
    # "Luật này có hiệu lực kể từ ngày 01 tháng 7 năm 2026, trừ trường hợp quy định tại khoản 2 Điều này."
    # Khoản 1 Điều 29: "trường hợp sinh con thứ hai, lao động nữ được nghỉ thai sản trước và sau khi sinh con là 07 tháng".
    # Khoản 2 Điều 29: "Trường hợp vợ sinh đôi hoặc vợ sinh con thứ hai thì được nghỉ 10 ngày làm việc."
    def test_r7_mother_uses_birth_date_not_filing_date(self):
        fact = mother_leave_fact(clean('Em sinh con thứ hai ngày 30/6/2026, nộp hồ sơ ngày 10/8/2026 thì được nghỉ mấy tháng?'))
        result = self.assert_fact(fact)
        self.assertIn('06 tháng', result)
        self.assertNotIn('07 tháng', result)

    def test_r7_father_and_amounts_use_birth_date(self):
        question = ('Vợ tôi sinh thường con thứ hai ngày 30/6/2026, nộp hồ sơ ngày 10/8/2026, '
                    'lương đóng BHXH 8 triệu, nghỉ bao lâu và tiền sinh con bao nhiêu?')
        result = self.assert_fact(father_leave_fact(clean(question)))
        self.assertIn('05 ngày làm việc', result)
        self.assertIn('1.666.667 đồng', result)
        result = self.assert_fact(mother_leave_fact(clean(
            'Sinh con thứ hai ngày 30/6/2026, nộp hồ sơ ngày 10/8/2026, '
            'lương đóng 8 triệu, nghỉ mấy tháng và tổng cộng bao nhiêu tiền?')))
        self.assertIn('52.680.000 đồng', result)

    def test_r7_father_old_birth_without_delivery_method_does_not_offer_new_entitlement(self):
        result = self.assert_fact(father_leave_fact(clean(
            'Vợ tôi sinh con thứ hai ngày 30/6/2026, nộp hồ sơ ngày 10/8/2026, chồng được nghỉ mấy ngày?')))
        self.assertNotIn('Nếu vợ sinh đôi hoặc sinh con thứ hai', result)
        self.assertIn('Nếu vợ sinh đôi thì được nghỉ 10 ngày làm việc', result)

    def test_r7_birth_date_found_in_typo_and_unaccented_questions(self):
        # Tầng A31 (29/11): bản sửa R7 bỏ sót 28 câu "xinh một bé", câu không dấu "Ngay … bat dau nghi va sinh" nên
        # trả 07 tháng cho con thứ hai sinh trước 01/7/2026.
        for question in (
                'chị cần hỏi thhêm, chị xinh một bé là con thứ 2 ngày 03/04/2026, bắt đầu nghỉ thai sản từ ngày sinh, '
                'tổng dc nghỉ mấy tháng?',
                'cho em hoi mot chut, Ngaay 04/05/2026 em bat dau nghi va sinh mot con, day la con thu 2, theo luat '
                'duoc nghi thai san bao lau?',
                'Ngày 16/04/2026 tôi sinh con thứ 2, ngày 10/8/2026 nộp hồ sơ, nghỉ thai sản mấy tháng?',
                'Ngay 15/04/2026 chi bat dau nghi va siinh mot con, day la con thu 2, theo luat duoc nghi thai san bao lau? cam on em'):
            with self.subTest(question=question):
                result = self.assert_fact(mother_leave_fact(clean(question)))
                self.assertIn('06 tháng', result)
                self.assertNotIn('07 tháng', result)

    def test_r7_unrelated_date_does_not_select_old_birth_rules(self):
        result = self.assert_fact(mother_leave_fact(clean(
            'Nộp hồ sơ ngày 30/6/2026, sinh con thứ hai ngày 01/7/2026, nghỉ mấy tháng?')))
        self.assertIn('07 tháng', result)
        result = self.assert_fact(mother_leave_fact(clean(
            'Sinh con thứ hai, khám thai ngày 30/6/2026, nghỉ mấy tháng?')))
        self.assertIn('07 tháng', result)

    def test_r7_shared_date_for_leave_and_birth_still_identifies_birth(self):
        result = self.assert_fact(mother_leave_fact(clean(
            'Ngày 28/06/2026 em bắt đầu nghỉ và sinh một con, đây là con thứ 2, theo luật được nghỉ thai sản bao lâu?')))
        self.assertIn('06 tháng', result)
        result = self.assert_fact(mother_leave_fact(clean(
            'Ngày 28/06/2026 em bắt đầu nghỉ, sinh con thứ hai ngày 01/7/2026, nghỉ mấy tháng?')))
        self.assertIn('07 tháng', result)

    def test_r7_birth_phrase_can_include_comma_or_partial_accents(self):
        for question in (
            'Lao động nữ đủ điều kiện bảo hiểm xã hội sinh con thứ 2, một bé ngày 21/05/2026, bắt đầu nghỉ cùng ngày thì thời gian nghỉ sinh là bao nhiêu tháng?',
            'Ngay 17/02/2026 toi bat dau nghỉ va sinh mot con, day là con thứ 2, theo luat được nghỉ thai sản bao lâu?',
            'Ngày 17/02/2026 em bắt đầuu nghỉ và sinh một con, đây là con thứ 2, theo luật được nghỉ thai sản bao lâu?',
            'NNgày 18/01/2026 mình bắt đầu nghỉ và sinh một con, đây là con thứ 2, theo luật được nghỉ thai sản bao lâu?',
        ):
            with self.subTest(question=question):
                result = self.assert_fact(mother_leave_fact(clean(question)))
                self.assertIn('06 tháng', result)

    # DOCX Luật-41-2024-QH15, khoản 6 Điều 5:
    # "Trường hợp tính mức hưởng, thời gian đóng bảo hiểm xã hội có tháng lẻ từ 01 tháng đến 06 tháng
    # được tính là nửa năm, từ 07 tháng đến 11 tháng được tính là một năm."
    def test_r6_disability_rounds_odd_paid_months_for_amount_only(self):
        for months, rate in ((1, '46%'), (6, '46%'), (7, '47%'), (11, '47%')):
            with self.subTest(months=months):
                result = self.assert_fact(disability_pension_fact(clean(
                    f'Tôi là nam 56 tuổi 6 tháng, đóng BHXH bắt buộc 25 năm {months} tháng, '
                    'suy giảm khả năng lao động 61%, nghỉ hưu được bao nhiêu phần trăm?'), today=TODAY))
                self.assertIn(f'Tỷ lệ lương hưu còn {rate}', result)
                self.assertIn(f'25 năm {months} tháng', result)

    def test_r6_normal_pension_still_declines_odd_months(self):
        self.assertIsNone(pension_rate_fact(clean(
            'Nam đủ tuổi đóng BHXH 25 năm 7 tháng, lương hưu bao nhiêu phần trăm?'), today=TODAY))

    def test_r1_sickness_uses_insured_salary_not_take_home(self):
        result = self.assert_fact(sickness_rate_fact(clean(
            'Lương thực nhận của tôi 15 triệu, lương đóng BHXH 7 triệu, nghỉ ốm 5 ngày được bao nhiêu tiền?')))
        self.assertIn('1.093.750 đồng', result)
        self.assertNotIn('2.343.750 đồng', result)

    def test_r1_explicit_contribution_salary_has_priority(self):
        for phrase in ('lương đóng BHXH', 'lương làm căn cứ đóng', 'đóng bảo hiểm xã hội', 'mức đóng'):
            with self.subTest(phrase=phrase):
                self.assertEqual(salary_vnd(clean(f'Lương 15 triệu, {phrase} là 7 triệu')), 7_000_000)

    def test_r1_excludes_take_home_and_income_and_does_not_cross_them(self):
        for phrase in ('lương thực nhận', 'lương thực lĩnh', 'thu nhập'):
            with self.subTest(phrase=phrase):
                self.assertIsNone(salary_vnd(clean(f'{phrase} 15 triệu')))
                self.assertIsNone(salary_vnd(clean(f'Lương đóng chưa rõ, {phrase} 15 triệu')))

    # DOCX Luật-41-2024-QH15, khoản 1 Điều 65:
    # "khi nghỉ việc có thời gian đóng bảo hiểm xã hội bắt buộc từ đủ 20 năm trở lên"
    def test_r2_requires_twenty_compulsory_years_not_combined_total(self):
        for split in ('10 năm bắt buộc và 15 năm tự nguyện',
                      'bắt buộc 10 năm, tự nguyện 15 năm',
                      '19 năm 11 tháng bắt buộc, 5 năm 1 tháng tự nguyện'):
            with self.subTest(split=split):
                result = self.assert_fact(disability_pension_fact(clean(
                    f'Tôi nam 56 tuổi 6 tháng, tổng thời gian đóng BHXH 25 năm gồm {split}, '
                    'suy giảm khả năng lao động 61%, nghỉ hưu được bao nhiêu phần trăm?'), today=TODAY))
                self.assertIn('chưa đủ 20 năm đóng bắt buộc', result)
                self.assertNotIn('Tỷ lệ lương hưu còn', result)

    def test_r2_twenty_compulsory_years_can_meet_condition(self):
        result = self.assert_fact(disability_pension_fact(clean(
            'Năm 2026, nam 56 tuổi 6 tháng, đóng tổng 25 năm gồm 20 năm bắt buộc và 5 năm tự nguyện, '
            'suy giảm 61%, nghỉ hưu được bao nhiêu phần trăm?'), today=TODAY))
        self.assertIn('Tỷ lệ lương hưu còn 45%', result)

    # DOCX Luật-41-2024-QH15, điểm c khoản 1 Điều 65:
    # "Có từ đủ 15 năm trở lên làm nghề, công việc đặc biệt nặng nhọc, độc hại, nguy hiểm thuộc danh mục nghề,
    # công việc đặc biệt nặng nhọc, độc hại, nguy hiểm do Bộ trưởng Bộ Lao động - Thương binh và Xã hội ban hành
    # và bị suy giảm khả năng lao động từ 61% trở lên."
    def test_r3_special_job_branch_has_no_minimum_age(self):
        result = self.assert_fact(disability_pension_fact(clean(
            'Tôi là nam 50 tuổi, đóng BHXH bắt buộc 25 năm, có 15 năm làm nghề đặc biệt nặng nhọc độc hại '
            'nguy hiểm thuộc danh mục, suy giảm khả năng lao động 61%, nghỉ hưu được không?'), today=TODAY))
        self.assertNotIn('chưa đủ điều kiện', result)
        self.assertNotIn('phải chờ thêm', result)
        self.assertIn('điểm c khoản 1 Điều 65', result)
        # Điểm b khoản 2 Điều 13 NĐ 158/2025/NĐ-CP: "thì lấy mốc tuổi theo điểm b khoản 1 Điều 64
        # của Luật Bảo hiểm xã hội". Mốc năm 2026 là 56 tuổi 6 tháng, nghỉ sớm 6,5 năm giảm 13%.
        self.assertIn('Tỷ lệ lương hưu còn 42%', result)

    def test_r3_special_job_requires_duration_and_list_and_level(self):
        for job, level in (('14 năm làm nghề đặc biệt nặng nhọc thuộc danh mục', 61),
                           ('15 năm làm nghề nặng nhọc thuộc danh mục', 61),
                           ('15 năm làm nghề đặc biệt nặng nhọc', 61),
                           ('không có 15 năm làm nghề đặc biệt nặng nhọc thuộc danh mục', 61),
                           ('15 năm làm nghề đặc biệt nặng nhọc thuộc danh mục', 60)):
            with self.subTest(job=job, level=level):
                result = self.assert_fact(disability_pension_fact(clean(
                    f'Nam 50 tuổi, đóng bắt buộc 25 năm, có {job}, suy giảm {level}%, nghỉ hưu được không?'), today=TODAY))
                self.assertNotIn('đủ điều kiện theo điểm c', result)
                self.assertNotIn('Tỷ lệ lương hưu còn', result)

    # DOCX Luật-41-2024-QH15, khoản 3 Điều 86:
    # "đang hưởng lương hưu, trợ cấp mất sức lao động hằng tháng, trợ cấp hằng tháng mà mức hưởng bằng hoặc
    # cao hơn mức tham chiếu". Điều kiện này xét từng thân nhân, không phải người đã mất.
    def test_r5_deceased_pension_is_not_askers_pension(self):
        for question in (
            'Bố tôi đang hưởng lương hưu 6 triệu vừa mất. Mẹ tôi 70 tuổi không có thu nhập, có được tuất hằng tháng không?',
            'Chồng tôi đang hưởng lương hưu 6 triệu vừa mất, tôi 70 tuổi không có thu nhập hay lương hưu, có được tuất hằng tháng không?',
            'Chồng em đang hưởng lương hưu 6 triệu vừa mất, em 70 tuổi chưa có lương hưu, có được tuất hằng tháng không?',
            'Em tôi đang hưởng lương hưu 6 triệu vừa mất. Tôi 70 tuổi không có lương hưu, có được tuất hằng tháng không?',
        ):
            with self.subTest(question=question):
                result = self.assert_fact(survivor_fact(clean(question)))
                self.assertNotIn('Người hỏi đang hưởng lương hưu', result)
                self.assertNotIn('người hỏi không thuộc diện', result)
                self.assertIn('1.265.000 đồng', result)

    def test_r5_own_pension_is_recognized_only_without_negation(self):
        for pronoun in ('tôi', 'em', 'mình'):
            with self.subTest(pronoun=pronoun):
                prefix = 'Chồng tôi đang hưởng lương hưu vừa mất. '
                result = self.assert_fact(survivor_fact(clean(
                    prefix + f'{pronoun} 70 tuổi đang hưởng lương hưu 6 triệu, có được tuất hằng tháng không?')))
                self.assertIn('Người hỏi đang hưởng lương hưu 6.000.000 đồng', result)
                result = self.assert_fact(survivor_fact(clean(
                    prefix + f'{pronoun} 70 tuổi không đang hưởng lương hưu 6 triệu, có được tuất hằng tháng không?')))
                self.assertNotIn('Người hỏi đang hưởng lương hưu', result)

    def test_r10_rounding_overflow_keeps_original_number(self):
        text = clean('khoảng 999.999.999.999.999 đồng')
        self.assertEqual(normalize_speech(text), text)
        for number in ('1.000.000.000.000.000', '999.999.999.999.999.999', '1000000000000000'):
            with self.subTest(number=number):
                text = clean(f'khoảng {number} đồng')
                self.assertEqual(normalize_speech(text), text)

    def test_r12_retry_delay_supports_decimals_and_caps_wait(self):
        for message, expected in (('{"retryDelay": "1.500s"}', 2.5),
                                  ('Please retry in 1.500s', 2.5),
                                  ('retryDelay: "0.125s"', 1.125),
                                  ('retryDelay: "90.500s"', 30)):
            with self.subTest(message=message):
                self.assertEqual(_minute_wait(RuntimeError(clean(message))), expected)

    # Đầu vào nguyên văn ca R1 (rà soát mã 29/11).
    # DOCX Luật-41-2024-QH15, khoản 5 Điều 50:
    # "Đối tượng quy định tại điểm b khoản 1 Điều này đã đóng bảo hiểm xã hội bắt buộc từ đủ 06 tháng trở lên
    # trong thời gian 24 tháng liền kề trước khi sinh con đối với trường hợp phải nghỉ việc để điều trị vô sinh."
    def test_r4_r1_infertility_exception_before_no_recent_months(self):
        question = ('Em phải nghỉ để điều trị vô sinh, đóng BHXH bắt buộc đủ 6 tháng trong 24 tháng trước sinh, '
                    'nhưng 12 tháng trước sinh không đóng tháng nào, có đủ điều kiện thai sản không?')
        result = self.assert_fact(maternity_eligibility_fact(clean(question)))
        self.assertNotIn('chưa đủ điều kiện', result)
        self.assertIn('đủ điều kiện', result)
        self.assertIn('khoản 5 Điều 50', result)

    def test_r4_infertility_exception_handles_leave_wording_and_duration(self):
        for months, enough in ((5, False), (6, True)):
            with self.subTest(months=months):
                result = self.assert_fact(maternity_eligibility_fact(clean(
                    f'Em phải nghỉ việc để điều trị vô sinh, đã đóng bắt buộc {months} tháng trong 24 tháng trước sinh, '
                    '12 tháng trước sinh không đóng tháng nào, có đủ điều kiện thai sản không?')))
                self.assertEqual('chưa đủ điều kiện' in result, not enough)

    def test_r4_negated_infertility_does_not_apply_exception(self):
        result = self.assert_fact(maternity_eligibility_fact(clean(
            'Em đóng đủ 6 tháng trong 24 tháng trước sinh, 12 tháng trước sinh không đóng tháng nào, '
            'không thuộc diện điều trị vô sinh, có đủ điều kiện thai sản không?')))
        self.assertIn('chưa đủ điều kiện', result)

    # DOCX Luật-41-2024-QH15, điểm đ khoản 1 Điều 31:
    # "Tiền lương làm căn cứ đóng bảo hiểm xã hội bắt buộc thấp nhất bằng mức tham chiếu và cao nhất bằng
    # 20 lần mức tham chiếu tại thời điểm đóng."
    def test_r8_r1_contribution_applies_salary_cap(self):
        question = 'Tôi làm công ty ở vùng I, lương 60 triệu, bị trừ bao nhiêu tiền bảo hiểm mỗi tháng?'
        result = self.assert_fact(contribution_fact(clean(question)))
        self.assertIn('Bảo hiểm xã hội là 4.048.000 đồng', result)
        self.assertNotIn('Bảo hiểm xã hội là 4.800.000 đồng', result)
        # Điểm a khoản 1 Điều 6 NĐ 188/2025: "bằng 4,5% tiền lương tháng làm căn cứ đóng bảo hiểm xã hội bắt buộc".
        # Khoản 2 Điều 34 Luật 74/2025: "Tiền lương làm căn cứ đóng bảo hiểm thất nghiệp cao nhất bằng 20 lần
        # mức lương tối thiểu tháng theo vùng do Chính phủ công bố tại thời điểm đóng bảo hiểm thất nghiệp."
        self.assertIn('Bảo hiểm y tế là 759.000 đồng', result)
        self.assertIn('Bảo hiểm thất nghiệp là 600.000 đồng', result)
        self.assertIn('5.407.000 đồng', result)

    def test_r8_employer_applies_same_social_and_health_base_cap(self):
        result = self.assert_fact(contribution_fact(clean(
            'Công ty phải đóng bao nhiêu tiền bảo hiểm cho lương 60 triệu ở vùng I?')))
        self.assertIn('Bảo hiểm xã hội là 8.855.000 đồng', result)
        self.assertIn('Bảo hiểm y tế là 1.518.000 đồng', result)
        self.assertIn('Bảo hiểm thất nghiệp là 600.000 đồng', result)
        self.assertIn('10.973.000 đồng', result)

    def test_r11_history_sends_only_user_text_to_chat_api(self):
        first = clean('Tôi là nam, đóng BHXH 22 năm.')
        last = clean('Vậy lương hưu bao nhiêu phần trăm?')
        for history in ([{'role': 'user', 'content': first},
                         {'role': 'assistant', 'content': 'Anh muốn hỏi về tuổi hay tỷ lệ?'}],
                        [first]):
            with self.subTest(history=history):
                sent = []

                class Response:
                    def raise_for_status(self):
                        pass

                    def json(self):
                        return {'success': True, 'answer': 'Theo Điều 66 Luật Bảo hiểm xã hội, hưởng theo số năm. Như vậy, tỷ lệ là 49%. Anh đủ tuổi chưa?'}

                def post(url, *, json, timeout):
                    sent.append(json)
                    return Response()

                item = {'id': 'R2', 'question': last, 'history': history, 'group': 'suy_luan'}
                with patch('eval_rag.requests.post', side_effect=post):
                    result = run_one(item, 'http://unused.invalid/api/chat', 'r2', [], False)
                self.assertEqual(sent, [{'text': first, 'session': 'r2-R2', 'bo_qua_kho': True},
                                        {'text': last, 'session': 'r2-R2', 'bo_qua_kho': True}])
                self.assertIn('49%', result['answer'])
