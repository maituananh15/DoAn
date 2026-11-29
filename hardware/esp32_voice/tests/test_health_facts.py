"""Dữ kiện nêu sẵn cho mức hưởng BHYT, ốm đau, dưỡng sức và thai sản (chẩn đoán 28/11/2026).

Gemini có đúng điều luật trong ngữ cảnh nhưng không nối được mã nhóm (vd. "điểm a khoản 2 Điều 12") với người hỏi:
người hưởng lương hưu được trả 80% thay vì 95%, trẻ dưới 6 tuổi 80% thay vì 100%, ốm đau thông thường 50/55/65%.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bhyt_facts import bhyt_multi_group_fact, bhyt_payer_fact, bhyt_rate_fact, bhyt_self_referral_fact
from eval_rag import cites_law
from maternity_facts import (father_leave_fact, maternity_recovery_fact, miscarriage_fact, mother_leave_fact,
                             quit_before_birth_fact)
from sickness_facts import sickness_rate_fact, sickness_recovery_fact

BHYT_LAW = 'Luật Bảo hiểm y tế, Văn bản hợp nhất số 40/VBHN-VPQH'
BHXH_LAW = 'Luật Bảo hiểm xã hội số 41/2024/QH15'


def conclusion(fact: str) -> str:
    return fact.split('Như vậy, ', 1)[1]


class BhytRateTests(unittest.TestCase):
    def test_pensioner_gets_95_percent(self):
        fact = bhyt_rate_fact('Người hưởng lương hưu khám chữa bệnh BHYT đúng quy định được thanh toán bao nhiêu phần trăm?')
        self.assertTrue(fact.startswith(f'Theo điểm đ khoản 1 Điều 22 {BHYT_LAW}'), fact)
        self.assertIn('điểm a khoản 2 Điều 12', fact)
        self.assertIn('95%', conclusion(fact))

    def test_child_under_six_gets_100_percent(self):
        fact = bhyt_rate_fact('Con em 5 tuổi đi khám đúng nơi đăng ký bhyt thì được thanh toán bao nhiêu phần trăm?')
        self.assertTrue(fact.startswith(f'Theo điểm a khoản 1 Điều 22 {BHYT_LAW}'), fact)
        self.assertIn('điểm h khoản 3 Điều 12', fact)
        self.assertIn('100%', conclusion(fact))

    def test_child_six_or_older_is_not_child_group(self):
        fact = bhyt_rate_fact('con em 7 tuổi đi khám bhyt được trả bao nhiêu phần trăm')
        self.assertNotIn('điểm h khoản 3 Điều 12', fact)

    def test_near_poor_gets_95_and_poor_gets_100(self):
        self.assertIn('95%', conclusion(bhyt_rate_fact('nhà em hộ cận nghèo đi khám bhyt được trả bao nhiêu %')))
        self.assertIn('100%', conclusion(bhyt_rate_fact('nhà em hộ nghèo đi khám bhyt được trả bao nhiêu %')))

    def test_relative_of_meritorious_person_gets_95_not_100(self):
        fact = bhyt_rate_fact('thân nhân người có công đi khám bhyt được hưởng bao nhiêu phần trăm')
        self.assertIn('95%', conclusion(fact))

    def test_no_group_lists_all_levels_and_80_for_workers(self):
        fact = bhyt_rate_fact('đi khám bảo hiểm y tế đúng nơi đăng ký thì được trả bao nhiêu phần trăm')
        self.assertTrue(fact.startswith(f'Theo khoản 1 Điều 22 {BHYT_LAW}'), fact)
        for level in ('100%', '95%', '80%'):
            self.assertIn(level, fact)
        self.assertIn('80%', conclusion(fact))

    def test_everyone_100_question_gets_all_levels(self):
        fact = bhyt_rate_fact('Đi khám bhyt ở bệnh viện có phải ai cũng được trả 100% không?')
        self.assertIn('không phải ai cũng', conclusion(fact))
        for level in ('100%', '95%', '80%'):
            self.assertIn(level, fact)

    def test_primary_care_and_five_years_rules_are_mentioned(self):
        fact = bhyt_rate_fact('người lao động đi khám bhyt được trả bao nhiêu phần trăm')
        self.assertIn('5 năm liên tục', fact)
        self.assertIn('ban đầu', fact)

    def test_not_for_contribution_or_wrong_facility(self):
        for question in ('đóng bhyt hộ gia đình bao nhiêu tiền', 'mua thẻ bhyt bao nhiêu tiền một năm',
                         'đi khám bhyt trái tuyến được trả bao nhiêu phần trăm',
                         'tôi đi khám không đúng nơi đăng ký bhyt thì được bao nhiêu %',
                         'nghỉ ốm thì được hưởng bao nhiêu phần trăm lương'):
            self.assertIsNone(bhyt_rate_fact(question), question)


class BhytPayerTests(unittest.TestCase):
    def test_unemployment_benefit_means_social_insurance_pays_health_insurance(self):
        fact = bhyt_payer_fact('Em vừa mua thẻ hộ gia đình rồi được hưởng thất nghiệp thì bhyt chuyển sang nhóm nào?')
        self.assertTrue(fact.startswith(f'Theo khoản 2 Điều 12 {BHYT_LAW}'), fact)
        self.assertIn('điểm d khoản 2 Điều 12', fact)
        self.assertIn('cơ quan bảo hiểm xã hội đóng', conclusion(fact))

    def test_sick_leave_14_days_keeps_health_insurance(self):
        fact = bhyt_payer_fact('Em nghỉ hưởng chế độ ốm đau từ 14 ngày làm việc trong tháng, cty báo giảm thì còn quyền lợi bhyt không?')
        self.assertIn('14 ngày làm việc', fact)
        self.assertIn('cơ quan bảo hiểm xã hội đóng', conclusion(fact))

    def test_not_for_plain_rate_question(self):
        self.assertIsNone(bhyt_payer_fact('đi khám bhyt được trả bao nhiêu phần trăm'))
        self.assertIsNone(bhyt_payer_fact('hưởng thất nghiệp được mấy tháng'))


class BhytMultiGroupTests(unittest.TestCase):
    def test_student_with_labour_contract_pays_at_workplace(self):
        # GQ072: kết luận đúng nhưng thiếu căn cứ khoản 5 Điều 13 (thuộc nhiều nhóm thì đóng theo đối tượng đầu tiên).
        fact = bhyt_multi_group_fact('Em là sinh viên, đi làm thêm có hợp đồng từ 1 tháng và lương đủ mức phải đóng '
                                     'bhxh, vậy bhyt đóng ở trường hay theo cty?')
        self.assertTrue(fact.startswith(f'Theo điểm a khoản 5 Điều 13 {BHYT_LAW}'), fact)
        self.assertIn('đối tượng đầu tiên', conclusion(fact))
        self.assertIn('tại nơi làm việc', conclusion(fact))

    def test_not_for_student_without_job(self):
        self.assertIsNone(bhyt_multi_group_fact('sinh viên đóng bhyt ở trường bao nhiêu tiền'))
        self.assertIsNone(bhyt_multi_group_fact('đi làm có hợp đồng thì đóng bhyt bao nhiêu phần trăm'))


class SicknessTests(unittest.TestCase):
    def test_ordinary_sickness_is_75_percent_divided_by_24(self):
        fact = sickness_rate_fact('Tiền ốm đau thông thường mỗi ngày tính theo tỷ lệ nào và chia bao nhiêu ngày?')
        self.assertTrue(fact.startswith(f'Theo khoản 2 Điều 45 {BHXH_LAW}'), fact)
        self.assertIn('75%', conclusion(fact))
        self.assertIn('24 ngày', conclusion(fact))
        self.assertNotIn('65%', fact)

    def test_sickness_rate_not_for_duration_or_recovery(self):
        self.assertIn('Điều 43', sickness_rate_fact('nghỉ ốm được tối đa bao nhiêu ngày một năm'))
        self.assertIsNone(sickness_rate_fact('nghỉ dưỡng sức sau ốm được bao nhiêu tiền'))
        self.assertIsNone(sickness_rate_fact('đi khám bhyt được trả bao nhiêu phần trăm'))

    def test_recovery_days_follow_last_sick_leave(self):
        fact = sickness_recovery_fact('Em nghỉ ốm đủ 30 ngày trong năm, đợt cuối là bệnh thông thường, trước đó có mổ; '
                                      'đủ điều kiện dưỡng sức thì tối đa được mấy ngày?')
        self.assertTrue(fact.startswith(f'Theo khoản 2 Điều 46 {BHXH_LAW}'), fact)
        self.assertIn('lần nghỉ việc hưởng chế độ ốm đau cuối cùng', fact)
        self.assertIn('Thông tư số 12/2025/TT-BNV', fact)
        self.assertIn('05 ngày', conclusion(fact))

    def test_recovery_last_surgery_gets_7_days(self):
        fact = sickness_recovery_fact('lần nghỉ ốm cuối cùng em phải phẫu thuật thì được dưỡng sức mấy ngày')
        self.assertIn('07 ngày', conclusion(fact))

    def test_recovery_without_last_type_lists_all(self):
        fact = sickness_recovery_fact('nghỉ dưỡng sức sau ốm đau được bao nhiêu ngày, bao nhiêu tiền')
        for days in ('10 ngày', '07 ngày', '05 ngày', '30% mức tham chiếu', 'liên tục'):
            self.assertIn(days, fact)

    def test_recovery_after_birth_is_not_sickness(self):
        self.assertIsNone(sickness_recovery_fact('em nghỉ dưỡng sức sau sinh được mấy ngày'))


class MaternityTests(unittest.TestCase):
    def test_recovery_after_birth_must_be_continuous(self):
        fact = maternity_recovery_fact('Em đủ điều kiện nghỉ dưỡng sức sau sinh, có được tách 5 ngày thành hai đợt rời nhau không?')
        self.assertTrue(fact.startswith(f'Theo khoản 1 Điều 60 {BHXH_LAW}'), fact)
        self.assertIn('liên tục', conclusion(fact))
        self.assertIn('07 ngày', fact)

    def test_father_leave_c_section(self):
        fact = father_leave_fact('Vợ tôi sắp sinh mổ, tôi đang đóng bảo hiểm bắt buộc. Tôi được nghỉ mấy ngày, phải nghỉ '
                                 'trong thời hạn nào, và vợ tôi được trợ cấp một lần bao nhiêu?')
        self.assertTrue(fact.startswith(f'Theo khoản 2 Điều 53 {BHXH_LAW}'), fact)
        verdict = conclusion(fact)
        for part in ('07 ngày làm việc', '60 ngày', '02 lần mức tham chiếu'):
            self.assertIn(part, verdict)

    def test_father_leave_normal_birth(self):
        self.assertIn('05 ngày làm việc', conclusion(father_leave_fact('vợ em sinh thường thì chồng được nghỉ mấy ngày')))

    def test_father_leave_money_when_asked(self):
        # NT008 (bộ đề người thường 28/11): "vợ đẻ" không khớp "vợ ... sinh" nên dữ kiện không bật, Gemini lấy nhầm
        # Điều 94 (thai sản tự nguyện); câu hỏi tiền phải có khoản 2 Điều 59 (một ngày = một tháng chia 24 ngày).
        fact = father_leave_fact('thế chồng nghỉ chăm vợ đẻ thì có được tiền không')
        self.assertIsNotNone(fact)
        self.assertIn('khoản 2 Điều 59', fact)
        verdict = conclusion(fact)
        self.assertIn('100%', verdict)
        self.assertIn('chia cho 24 ngày', verdict)

    def test_father_leave_no_money_clause_for_days_question(self):
        self.assertNotIn('Điều 59', father_leave_fact('vợ em sinh thường thì chồng được nghỉ mấy ngày'))

    def test_father_leave_not_for_mother_leave(self):
        self.assertIsNone(father_leave_fact('em sinh con được nghỉ mấy tháng'))

    def test_stillbirth_after_22_weeks_is_like_birth(self):
        fact = miscarriage_fact('Thai bị lưu ở tuần 32, em đã đóng bhxh liên tục 5 năm và đủ điều kiện thai sản thì hưởng '
                                'như sinh con hay chỉ nghỉ theo ngày?')
        self.assertTrue(fact.startswith(f'Theo khoản 2 Điều 52 {BHXH_LAW}'), fact)
        self.assertIn('như trường hợp lao động nữ sinh con', conclusion(fact))
        self.assertIn('22 tuần tuổi', fact)

    def test_miscarriage_under_5_weeks_is_10_days(self):
        fact = miscarriage_fact('em bị sảy thai 4 tuần thì được nghỉ bao nhiêu ngày')
        self.assertIn('10 ngày', conclusion(fact))

    def test_quit_before_birth_still_gets_maternity(self):
        fact = quit_before_birth_fact('Em nghỉ hẳn cty trước sinh nhưng vẫn đủ 6 tháng đóng bhxh trong 12 tháng trước sinh, '
                                      'có được hưởng thai sản không?')
        self.assertTrue(fact.startswith(f'Theo khoản 4 Điều 50 {BHXH_LAW}'), fact)
        self.assertIn('vẫn được hưởng', conclusion(fact))

    def test_quit_before_birth_not_for_plain_maternity(self):
        self.assertIsNone(quit_before_birth_fact('sinh con được hưởng thai sản bao nhiêu tiền'))


class InfertilityTests(unittest.TestCase):
    # C18 M6-04a: hỏi điều trị vô sinh có được hưởng không; Gemini đọc khoản 5 Điều 50 thành "được hưởng thai sản khi
    # điều trị vô sinh". Khoản 5 chỉ là điều kiện đóng khi sinh con sau thời gian nghỉ điều trị.
    def test_treatment_itself_has_no_maternity_benefit(self):
        from maternity_facts import infertility_fact
        for question in ('Em dieu tri vo sinh co duoc huong BHXH khong?',
                         'Nghỉ điều trị vô sinh có được hưởng chế độ gì không?'):
            fact = infertility_fact(question)
            self.assertIn('khoản 5 Điều 50', fact, question)
            self.assertIn('không có chế độ thai sản cho chính thời gian nghỉ điều trị vô sinh', fact)
            self.assertIn('06 tháng trở lên trong 24 tháng', fact)
            # Không nói quá thành "không được hưởng bảo hiểm xã hội": luật không nêu chế độ khác cho việc điều trị.
            self.assertIn('không nêu riêng chế độ khác', fact)
            self.assertIn('1900 9068', fact)

    def test_birth_condition_question_left_to_eligibility_fact(self):
        from maternity_facts import infertility_fact
        self.assertIsNone(infertility_fact('Tôi phải nghỉ việc để điều trị vô sinh, đóng 8 tháng trong 24 tháng '
                                           'trước khi sinh thì có được hưởng thai sản không?'))
        self.assertIsNone(infertility_fact('Sinh con thì được nghỉ mấy tháng?'))

    def test_wife_giving_birth_is_not_infertility(self):
        # Bỏ dấu thì "vợ sinh" thành "vo sinh" (bản đầu bắt nhầm 7.400 câu tầng A).
        from maternity_facts import infertility_fact
        for question in ('vợ sinh con thứ hai thì chồng được nghỉ mấy ngày', 'vo sinh con thi chong duoc nghi may ngay',
                         'Xin thai sản sau điều trị vô sinh thì ngoài giấy khai sinh của con cần chứng minh thêm việc gì?'):
            self.assertIsNone(infertility_fact(question), question)


class NoFalseTriggerTests(unittest.TestCase):
    """Các câu trong 5 bộ đề mà bản đầu bật nhầm dữ kiện (rà 28/11)."""

    def test_father_leave_not_for_retirement_of_men(self):
        for question in ('Tuổi nghỉ hưu của lao động nam năm 2026 là bao nhiêu?', 'Còn lao động nam thì sao?',
                         'Lao động nam đủ điều kiện nghỉ hưu, đóng BHXH 15 năm thì tỷ lệ lương hưu là bao nhiêu?'):
            self.assertIsNone(father_leave_fact(question), question)

    def test_father_leave_second_child_is_10_days_under_population_law(self):
        # Khoản 2 Điều 29 Luật Dân số 113/2025/QH15 sửa điểm c khoản 2 Điều 53 Luật BHXH (từ 01/7/2026).
        fact = father_leave_fact('vợ sinh con thứ hai thì chồng được nghỉ mấy ngày')
        self.assertIn('Luật Dân số số 113/2025/QH15', fact)
        self.assertIn('10 ngày làm việc', conclusion(fact))
        self.assertIn('con thứ hai', conclusion(fact))

    def test_mother_leave_second_child_is_7_months(self):
        fact = mother_leave_fact('Sinh con thứ hai từ tháng 7 năm 2026 thì được nghỉ thai sản mấy tháng')
        self.assertTrue(fact.startswith(f'Theo khoản 1 Điều 53 {BHXH_LAW}'), fact)
        self.assertIn('khoản 1 Điều 29 Luật Dân số số 113/2025/QH15', fact)
        self.assertIn('07 tháng', conclusion(fact))

    def test_mother_leave_default_is_6_months(self):
        fact = mother_leave_fact('Lao động nữ sinh con được nghỉ thai sản bao nhiêu tháng?')
        self.assertIn('06 tháng', conclusion(fact))
        self.assertNotIn('02 tháng', fact)

    def test_mother_leave_not_for_father_contribution_or_loss(self):
        for question in ('vợ sinh con thì chồng được nghỉ mấy ngày',
                         'Muốn hưởng thai sản khi sinh con thì phải đóng bhxh đủ mấy tháng trước sinh?',
                         'sảy thai 10 tuần được nghỉ mấy ngày', 'đóng bhxh tự nguyện sinh con được bao nhiêu tiền'):
            self.assertIsNone(mother_leave_fact(question), question)

    def test_bhyt_rate_not_for_self_referral_to_specialized_hospital(self):
        self.assertIsNone(bhyt_rate_fact('Từ tháng 7/2026, tự khám ngoại trú ở bệnh viện cấp chuyên sâu trước đây là '
                                         'tuyến tỉnh thì bhyt trả tỷ lệ nào theo mức hưởng?'))

    def test_five_year_question_says_extra_condition(self):
        fact = bhyt_rate_fact('Đủ 5 năm bhyt liên tục là được miễn cùng chi trả luôn hay còn cần điều kiện gì?')
        self.assertIn('6 lần mức tham chiếu', conclusion(fact).split('Ngoài ra')[0])

    def test_recovery_after_birth_counts_each_maternity_leave(self):
        fact = maternity_recovery_fact('Em đã nghỉ dưỡng sức sau sinh, sau đó sảy thai cùng năm; hết đợt thai sản mới mà '
                                       'sức khỏe chưa hồi phục thì có được xét dưỡng sức nữa không?')
        self.assertIn('từng lần nghỉ việc hưởng chế độ thai sản', fact)
        self.assertIsNone(miscarriage_fact('Em đã nghỉ dưỡng sức sau sinh, sau đó sảy thai cùng năm; hết đợt thai sản '
                                           'mới mà sức khỏe chưa hồi phục thì có được xét dưỡng sức nữa không?'))

    def test_recovery_after_birth_not_for_contribution_question(self):
        self.assertIsNone(maternity_recovery_fact('Em hết thai sản rồi nghỉ dưỡng sức 10 ngày, còn lại đi làm hưởng lương '
                                                  'bình thường thì tháng đó có đóng bhxh không?'))


class TangAFixTests(unittest.TestCase):
    """Lỗi dữ kiện tìm ra ở tầng A (100.000 câu sinh tự động, 29/11/2026)."""

    def test_premature_under_32_weeks_is_7_days_even_if_normal_birth(self):
        fact = father_leave_fact('Vợ sinh thường một con ở tuần thứ 30 ngày 21/05/2026, người chồng đang tham gia bảo hiểm '
                                 'xã hội bắt buộc được nghỉ bao nhiêu ngày?')
        self.assertIn('07 ngày làm việc', conclusion(fact))
        self.assertNotIn('05 ngày làm việc vì', conclusion(fact))

    def test_weeks_after_birth_is_not_gestational_age(self):
        self.assertIn('05 ngày làm việc', conclusion(father_leave_fact('vợ em sinh thường được 2 tuần rồi, chồng còn nghỉ '
                                                                       'được mấy ngày')))
        self.assertIn('07 ngày làm việc', conclusion(father_leave_fact('vợ sinh non 30 tuần tuổi thì chồng nghỉ mấy ngày')))

    def test_32_weeks_or_more_normal_birth_stays_5_days(self):
        self.assertIn('05 ngày làm việc', conclusion(father_leave_fact('vợ sinh thường ở tuần 38 chồng nghỉ mấy ngày')))

    def test_triplets(self):
        self.assertIn('13 ngày làm việc', conclusion(father_leave_fact('Vợ sinh ba thường, chồng đang đóng bhxh bắt buộc '
                                                                       'được nghỉ bao nhiêu ngày?')))
        self.assertIn('17 ngày làm việc', conclusion(father_leave_fact('vợ sinh ba phải mổ thì chồng nghỉ mấy ngày')))

    def test_second_child_born_before_population_law(self):
        fact = mother_leave_fact('Ngày 28/06/2026 em bắt đầu nghỉ và sinh một con, đây là con thứ 2, theo luật được nghỉ '
                                 'thai sản bao lâu?')
        self.assertIn('06 tháng', conclusion(fact))
        fact = mother_leave_fact('em sinh con thứ 2 ngày 15/08/2026 thì được nghỉ thai sản mấy tháng')
        self.assertIn('07 tháng', conclusion(fact))


class TangA2FixTests(unittest.TestCase):
    """Lượt tầng A thứ hai (đã làm sạch câu như dịch vụ thật, 29/11)."""

    def test_unaccented_father_question_not_answered_with_mother_leave(self):
        from question_text import clean_question
        text = clean_question('Che do thai sản cho nam dang đóng bảo hiểm xã hội: vo sinh doi thuong, lần dau sinh con '
                              'vao 14/01/2027, bo được nghỉ bao lau?')
        self.assertIsNone(mother_leave_fact(text), text)
        self.assertIn('10 ngày làm việc', conclusion(father_leave_fact(text)))
        text = clean_question('Vo sinh doi phai phau thuat, nguoi chong dang tham gia bảo hiểm xã hội bắt buộc được nghỉ '
                              'bao nhiêu ngay?')
        self.assertIn('14 ngày làm việc', conclusion(father_leave_fact(text)))

    def test_mother_leave_not_for_male_asker(self):
        self.assertIsNone(mother_leave_fact('chế độ thai sản cho lao động nam khi vợ sinh con được nghỉ bao lâu'))

    def test_salary_with_long_words_between(self):
        fact = sickness_rate_fact('Lương bảo hiểm xã hội tháng liền trước 12.800.000 đồng, nghỉ ốm đau thông thường 19 '
                                  'ngày làm việc thì hưởng bao nhiêu tiền')
        self.assertIn('7.600.000 đồng', fact)

    def test_heavy_work_sickness_days(self):
        fact = sickness_rate_fact('em đóng bảo hiểm xã hội 17 năm, làm việc nghề nặng nhọc thuộc danh mục, chế độ ốm đau '
                                  'trong năm được bao nhiêu ngày')
        self.assertIn('tối đa 50 ngày', fact)

    def test_bhyt_rate_correct_referral_specialised_level(self):
        text = ('bảo hiểm y tế chi trả theo mức của nhóm nào cho người đang hưởng lương hưu, tỷ lệ bao nhiêu khi nội trú '
                'đúng tuyến chuyên sâu')
        self.assertIn('95%', conclusion(bhyt_rate_fact(text)))
        self.assertIsNone(bhyt_payer_fact(text))


class BhytSelfReferralTests(unittest.TestCase):
    # Câu mốc M07: người hưởng lương hưu 95% × 50% = 47,5%; ví dụ 1 triệu → quỹ trả 475.000 đồng.
    def test_pensioner_outpatient_province_m07(self):
        fact = bhyt_self_referral_fact('mẹ em 70 tuổi có lương hưu, tự đi khám ngoại trú ở bệnh viện tỉnh không có giấy '
                                       'chuyển thì bhyt trả bao nhiêu')
        self.assertTrue(fact.startswith('Theo khoản 3 và khoản 4 Điều 19 Nghị định số 188/2025/NĐ-CP'), fact)
        for part in ('50% mức hưởng', '95%', '47,5%', '475.000 đồng', 'cấp cứu', 'nơi đăng ký'):
            self.assertIn(part, fact)

    def test_unknown_group_gives_rule_only(self):
        fact = bhyt_self_referral_fact('tự đi khám bhyt ở bệnh viện tỉnh không có giấy chuyển tuyến thì được trả bao nhiêu')
        self.assertIn('50% mức hưởng', fact)
        self.assertNotIn('475.000', fact)

    def test_not_for_inpatient_or_correct_place(self):
        for text in ('nằm viện nội trú ở bệnh viện tỉnh trái tuyến bhyt trả bao nhiêu',
                     'người hưởng lương hưu khám bhyt đúng tuyến được bao nhiêu phần trăm'):
            self.assertIsNone(bhyt_self_referral_fact(text), text)


class MocAmountTests(unittest.TestCase):
    """Câu mốc M03, M04, M05: giữ tiền đã tính, chỉ nói hạn và nơi nộp hồ sơ khi được hỏi."""

    def test_sickness_amount_m05(self):
        fact = sickness_rate_fact('em bị sốt xuất huyết nghỉ 5 ngày có giấy bác sĩ, lương đóng bh 7 triệu, đóng được 4 năm '
                                  'thì được bao nhiêu tiền')
        for part in ('218.750 đồng', '1.093.750 đồng'):
            self.assertIn(part, fact)
        for part in ('30 ngày', '45 ngày', 'Điều 48'):
            self.assertNotIn(part, fact)

    def test_sickness_days_with_words_between(self):
        fact = sickness_rate_fact('Lương BHXH tháng liền trước 12.800.000 đồng, nghỉ ốm đau thông thường 19 ngày làm việc '
                                  'thì hưởng bao nhiêu tiền')
        self.assertIn('7.600.000 đồng', fact)

    def test_sickness_days_per_year_from_years_paid(self):
        fact = sickness_rate_fact('mình đóng BHXH 26 năm, làm việc trong điều kiện bình thường, chế độ ốm đau trong năm '
                                  'được bao nhiêu ngày')
        self.assertIsNotNone(fact)
        self.assertIn('tối đa 40 ngày', fact)

    def test_sickness_without_salary_has_no_amount(self):
        self.assertNotIn('đồng', sickness_rate_fact('ốm đau được hưởng bao nhiêu phần trăm lương'))

    def test_father_amount_m04(self):
        fact = father_leave_fact('vợ em sinh mổ tuần trước, em đóng bhxh 2 năm lương 8 triệu thì em được nghỉ mấy ngày, '
                                 'được bao nhiêu tiền')
        for part in ('07 ngày làm việc', '2.333.333 đồng'):
            self.assertIn(part, fact)
        self.assertNotIn('45 ngày', fact)

    def test_father_amount_needs_known_days(self):
        # Chưa biết sinh thường hay mổ thì không tự chọn số ngày để tính tiền.
        self.assertNotIn('đồng', father_leave_fact('vợ em sinh, lương 8 triệu thì chồng được bao nhiêu tiền'))

    def test_mother_amount_m03(self):
        fact = mother_leave_fact('chị đóng bhxh 3 năm, lương đóng 9 triệu, sắp sinh con đầu thì được nghỉ mấy tháng, '
                                 'nhận tất cả bao nhiêu tiền')
        self.assertIsNotNone(fact)
        for part in ('06 tháng', '54.000.000 đồng', '5.060.000 đồng', '59.060.000 đồng', 'khoản 2 Điều 50'):
            self.assertIn(part, fact)
        self.assertNotIn('45 ngày', fact)

    def test_mother_fact_still_skips_question_about_paying(self):
        self.assertIsNone(mother_leave_fact('nghỉ thai sản 6 tháng có phải đóng bhxh không'))


class StyleTests(unittest.TestCase):
    def test_every_new_fact_cites_law_and_concludes(self):
        facts = [
            bhyt_rate_fact('trẻ dưới 6 tuổi khám bhyt được trả bao nhiêu phần trăm'),
            bhyt_payer_fact('đang hưởng trợ cấp thất nghiệp thì ai đóng bhyt'),
            sickness_rate_fact('ốm đau được hưởng bao nhiêu phần trăm lương'),
            sickness_recovery_fact('dưỡng sức sau ốm đau được mấy ngày'),
            maternity_recovery_fact('dưỡng sức sau sinh được mấy ngày'),
            father_leave_fact('vợ sinh thì chồng được nghỉ mấy ngày'),
            miscarriage_fact('sảy thai 10 tuần được nghỉ mấy ngày'),
            quit_before_birth_fact('nghỉ việc trước khi sinh có được hưởng thai sản không'),
            bhyt_multi_group_fact('học sinh đi làm có hợp đồng lao động thì đóng bảo hiểm y tế ở đâu'),
        ]
        for fact in facts:
            self.assertIsNotNone(fact)
            self.assertTrue(fact.startswith('Theo '), fact)
            self.assertTrue(cites_law(fact), fact)
            self.assertIn('Như vậy, ', fact)


class TangA3FixTests(unittest.TestCase):
    """Lượt tầng A thứ ba (29/11): sửa "sinh thuong" làm lộ ra "con thu hai", "tuan thu 30" chưa có dấu."""

    def test_unaccented_second_child_and_premature(self):
        from question_text import clean_question
        text = clean_question('Vo sinh thuong mot be, la con thu hai ngay 08/11/2026, nguoi chong dang tham gia bhxh '
                              'bat buoc dc nghi bn ngay? cam on ban')
        self.assertIn('10 ngày làm việc', conclusion(father_leave_fact(text)))
        text = clean_question('Che do thai san cho nam dang dong BHXH: vo sinh thuong mot con o tuan thu 30 vao '
                              '18/06/2026, bo dc nghi bao lau?')
        self.assertIn('07 ngày làm việc', conclusion(father_leave_fact(text)))

    def test_less_than_five_years_is_group_rate(self):
        fact = bhyt_rate_fact('BHYT chi trả theo mức của nhóm nào cho người lao động công ty chỉ thuộc nhóm thông '
                              'thường, tỷ lệ bao nhiêu khi nội trú đúng tuyến chuyên sâu, chưa đủ 5 năm liên tục?')
        self.assertIn('80%', conclusion(fact))


class TangC2FactTests(unittest.TestCase):
    """Tầng C lượt 2 (29/11): MOC03 khẳng định "3 năm là đủ điều kiện"; NT008 nói "5 đến 14 ngày" (sai với sinh ba)."""

    def test_total_years_do_not_decide_maternity_condition(self):
        fact = mother_leave_fact('chị đóng bảo hiểm xã hội 3 năm, lương đóng 9 triệu, sắp sinh con đầu thì được nghỉ '
                                 'mấy tháng, nhận tất cả bao nhiêu tiền')
        self.assertIn('vẫn đang đóng', fact)
        self.assertIn('06 tháng trong 12 tháng', fact.split('Cụ thể', 1)[1])

    def test_father_unknown_case_lists_twins_surgery_and_triplets(self):
        tail = conclusion(father_leave_fact('chồng nghỉ chăm vợ đẻ thì có được tiền không'))
        self.assertIn('14 ngày làm việc', tail)
        self.assertIn('thêm 03 ngày làm việc cho mỗi con từ con thứ ba', tail)


if __name__ == '__main__':
    unittest.main()
