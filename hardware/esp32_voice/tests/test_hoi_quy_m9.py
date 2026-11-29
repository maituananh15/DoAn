"""M9: dữ kiện nói thành câu ngắn, giữ số và kết quả của câu hỏi thật từ A25."""
import importlib
import inspect
import json
import re
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval_moc import MAX_SENTENCE_WORDS, longest_sentence
from question_text import clean_question

TODAY = date(2026, 11, 29)
MODULES = 'maternity_facts sickness_facts benefit_facts bhyt_facts unemployment_fact retirement_age participant_facts'.split()
FUNCTIONS = {
    name: fn for mod in MODULES
    for name, fn in vars(importlib.import_module(mod)).items()
    if name.endswith('_fact') and inspect.isfunction(fn)
}
NUMBERS = re.compile(r'\d+(?:[.,/]\d+)*(?:%|/[A-ZĐ0-9/-]+)?')


def fact_for(name, question, *, cleaned=False):
    fn = FUNCTIONS[name]
    text = question if cleaned else clean_question(question, today=TODAY)
    return fn(text, today=TODAY) if 'today' in inspect.signature(fn).parameters else fn(text)


class M9RegressionTests(unittest.TestCase):
    def assert_spoken_fact(self, fact, numbers=(), result_numbers=()):
        self.assertIsNotNone(fact)
        self.assertLessEqual(longest_sentence(fact), MAX_SENTENCE_WORDS, fact)
        self.assertLessEqual(fact.count('Như vậy,'), 1, fact)
        for forbidden in ('(', ')', ';'):
            self.assertNotIn(forbidden, fact)
        actual = set(NUMBERS.findall(fact))
        self.assertTrue(set(numbers) <= actual, f'Số bị mất: {set(numbers) - actual}: {fact}')
        if result_numbers:
            result = fact.split('Như vậy,', 1)[1] if 'Như vậy,' in fact else fact
            result_numbers = {n for n in result_numbers if '/' not in n or n[0].isdigit() and n.count('/') == 2 and n.split('/')[-1].isdigit()}
            self.assertTrue(result_numbers <= set(NUMBERS.findall(result)), fact)

    def test_pension_rate_fact(self):
        self.assert_spoken_fact(fact_for('pension_rate_fact', 'Tính lương hưu cho nam đủ tuổi, tròn 25 năm BHXH, mức bình quân lương đã điều chỉnh 13.500.000 đồng giúp tôi.'),
                                ['1', '13.500.000', '2%', '20', '25', '41/2024/QH15', '45%', '55%', '66', '7.425.000', '75%'], ['13.500.000', '25', '55%', '7.425.000'])

    def test_retirement_fact(self):
        self.assert_spoken_fact(fact_for('retirement_fact', 'Tính lương hưu cho nam đủ tuổi, tròn 25 năm BHXH, mức bình quân lương đã điều chỉnh 13.500.000 đồng giúp tôi.'),
                                ['10', '169', '2', '2026', '3', '4', '41/2024/QH15', '45/2019/QH14', '5', '57', '6', '61', '64', '65'], ['10', '169', '2', '2026', '3', '4', '41/2024/QH15', '45/2019/QH14', '5', '57', '6', '61', '64', '65'])

    def test_withdraw_once_fact(self):
        self.assert_spoken_fact(fact_for('withdraw_once_fact', 'chị đang thắc mắc, chị đủ điều kiện hưởng BHXH một lần, có 10 năm trước 2014 và 0 năm từ 2014 trở đi, lương bình quân đã điều chỉnh 10.400.000 đồng, tính giúp số tiền. chị cần biết cho rõ'),
                                ['0', '01', '01/7/2025', '02', '06', '07', '1', '1,5', '10', '10.400.000', '11', '12', '15', '156.000.000', '20', '2014', '3', '41/2024/QH15', '5', '6', '70', '81%'], ['0', '01', '01/7/2025', '02', '06', '07', '1', '1,5', '10', '10.400.000', '11', '12', '15', '156.000.000', '20', '2014', '3', '41/2024/QH15', '5', '6', '70', '81%'])

    def test_unemployment_fact(self):
        self.assert_spoken_fact(fact_for('unemployment_fact', 'anh xin hỏi thêm, Năm 2027, đủ điều kiện hưởng thất nghiệp, bình quân lương đóng 6 th cuối 14.900.000 đồng, giả sử chưa chạm trần thì nhận bao nhiêu mỗi th? với ạ'),
                                ['03', '05', '06', '1', '11', '14.900.000', '15', '16', '3', '374/2025/NĐ-CP', '38', '39', '40', '60%', '74/2025/QH15', '8.940.000'], ['03', '05', '06', '1', '11', '14.900.000', '15', '16', '3', '374/2025/NĐ-CP', '38', '39', '40', '74/2025/QH15', '8.940.000'])

    def test_contribution_fact(self):
        self.assert_spoken_fact(fact_for('contribution_fact', 'anh xin hỏi, Năm 2026 tôi làm công ty, lương làm căn cứ đóng bảo hiểm xã hội là 19.100.000 đồng, phần người lao động bị trừ mỗi th bnhiu? nhờ tư vấn thêm ạ'),
                                ['0,5%', '1', '1%', '1,5%', '1.528.000', '10,5%', '14%', '158/2025/NĐ-CP', '17.094.500', '188/2025/NĐ-CP', '19.100.000', '191.000', '2.005.500', '286.500', '3%', '3.342.500', '33', '34', '374/2025/NĐ-CP', '4', '4,5%', '4.106.500', '41/2024/QH15', '43', '573.000', '6', '8%'], ['0,5%', '1', '1%', '1.528.000', '10,5%', '14%', '158/2025/NĐ-CP', '17.094.500', '19.100.000', '191.000', '2.005.500', '286.500', '3%', '3.342.500', '34', '4,5%', '4.106.500', '41/2024/QH15', '43', '573.000'])

    def test_mother_leave_fact(self):
        self.assert_spoken_fact(fact_for('mother_leave_fact', 'Ngày 14/12/2026 em bắt đầu nghỉ và sinh một con, đây là con thứ 1, theo luật được nghỉ thai sản bao lâu?'),
                                ['06', '1', '139', '41/2024/QH15', '53'], ['06'])

    def test_father_leave_fact(self):
        self.assert_spoken_fact(fact_for('father_leave_fact', 'tôi hỏi nhờ chút, Chế độ thai sản cho nam đang đóng BHXH: vợ sinh thường một con đủ tháng vào 02/09/2025, bố dc nghỉ bao lâu? nhờ bạn nói rõ hơn'),
                                ['05', '2', '41/2024/QH15', '53'], ['05'])

    def test_sickness_rate_fact(self):
        self.assert_spoken_fact(fact_for('sickness_rate_fact', 'thật sự chx rõ, chị đóng BHXH 16 năm, làm việc trong điều kiện bình thường, chế độ ốm đau trong năm được bn ngày, không hỏi bệnh dài ngày? mong dc giải đáp'),
                                ['1', '16', '40', '41/2024/QH15', '43'], ['16', '40'])

    def test_bhyt_rate_fact(self):
        self.assert_spoken_fact(fact_for('bhyt_rate_fact', 'em ơi, BHYT chi trả theo mức của nhóm nào cho người lao động công ty chỉ thuộc nhóm thông thường, tỷ lệ bao nhiêu khi nội trú đúng tuyến chuyên sâu, chưa đủ 5 năm liên tục? chị chưa hiểu rõ'),
                                ['1', '100%', '2', '22', '40/VBHN-VPQH', '5', '6', '80%', '95%'], ['1', '100%', '2', '22', '5', '6', '80%', '95%'])

    def test_pension_shortfall_fact(self):
        self.assert_spoken_fact(fact_for('pension_shortfall_fact', 'Đã đủ tuổi nghỉ hưu mà đóng bắt buộc thiếu 10 tháng so với 15 năm, có cách nào đóng cho đủ?'),
                                ['06', '1', '10', '14', '15', '159/2025/NĐ-CP', '2', '33', '41/2024/QH15', '5', '64', '7'], ['10', '14', '15', '2', '5'])

    def test_survivor_fact(self):
        self.assert_spoken_fact(fact_for('survivor_fact', 'Người đang hưởng lương hưu mất, giả sử mức tham chiếu tháng mất 2500000 đồng thì trợ cấp mai táng bao nhiêu?'),
                                ['0,5', '01/7/2026', '02', '03', '1', '1.250.000', '1.750.000', '10', '13', '141', '161/2026/NĐ-CP', '18', '2', '2.500.000', '25.000.000', '3', '41/2024/QH15', '48', '50%', '70%', '81%', '85', '86', '87', '89', '90', '91'], ['1.250.000', '1.750.000', '25.000.000', '90'])

    def test_bhyt_payer_fact(self):
        # Câu sinh-0076014 trong A25, giữ nguyên cách gõ của người hỏi.
        question = 'cho tôi hỏii, BHYT chi tra theo mức của nhóm nào cho người đang hưởng lương hưu, ko thuộc nhóm hưởng cao hơn, tỷ le bao nhiêu khi nộội trú đúng tuyến chuyên sâu, chưa đủ 5 năm liên tục? giúp tôi một chút nhé'
        self.assert_spoken_fact(fact_for('bhyt_payer_fact', question), ('2', '12', '14', '22', '40/VBHN-VPQH'))

    def test_maternity_recovery_fact(self):
        self.assert_spoken_fact(fact_for('maternity_recovery_fact', 'em nghỉ dưỡng sức sau sinh được mấy ngày'),
                                ['05', '07', '1', '10', '11', '12/2025/TT-BNV', '2', '3', '30', '30%', '41/2024/QH15', '60'], ['05', '07', '10'])

    def test_miscarriage_fact(self):
        self.assert_spoken_fact(fact_for('miscarriage_fact', 'sảy thai 10 tuần được nghỉ mấy ngày'),
                                ['05', '1', '10', '13', '2', '20', '22', '3', '40', '41/2024/QH15', '5', '50', '52'], ['05', '10', '13', '20'])

    def test_quit_before_birth_fact(self):
        self.assert_spoken_fact(fact_for('quit_before_birth_fact', 'nghỉ việc trước khi sinh có được hưởng thai sản không'),
                                ['06', '12', '2', '3', '4', '41/2024/QH15', '5', '50', '53', '58', '62'], ['06', '12', '2', '62'])

    def test_maternity_eligibility_fact(self):
        self.assert_spoken_fact(fact_for('maternity_eligibility_fact', 'người hoạt động không chuyên trách cấp xã có được hưởng thai sản không'),
                                ['03', '06', '12', '2', '24', '3', '41/2024/QH15', '5', '50'], ['06', '12'])

    def test_sickness_recovery_fact(self):
        self.assert_spoken_fact(fact_for('sickness_recovery_fact', 'nghỉ dưỡng sức sau ốm được bao nhiêu tiền'),
                                ['05', '07', '1', '10', '12/2025/TT-BNV', '2', '3', '30', '30%', '41/2024/QH15', '46', '7'], ['05', '07', '10', '30%'])

    def test_disability_pension_fact(self):
        self.assert_spoken_fact(fact_for('disability_pension_fact', 'Tôi là nữ đúng 55 tuổi năm 2026, đóng bảo hiểm xã hội 25 năm, suy giảm khả năng lao động 61%, bình quân lương 10 triệu, nghỉ hưu trước tuổi được bao nhiêu phần trăm?'),
                                ['05', '06', '1', '1%', '10', '10.000.000', '12', '15', '2', '2%', '20', '2026', '25', '3', '4%', '41/2024/QH15', '45%', '55', '57', '6.100.000', '61%', '65', '65%', '66', '75%', '81%'], ['10.000.000', '2', '2026', '25', '4%', '55', '57', '6.100.000', '61%', '65%'])

    def test_voluntary_maternity_fact(self):
        self.assert_spoken_fact(fact_for('voluntary_maternity_fact', 'em đóng bảo hiểm tự nguyện thì sinh con có được tiền thai sản không'),
                                ['06', '1', '12', '2.000.000', '41/2024/QH15', '94', '95'], [])

    def test_bhyt_multi_group_fact(self):
        self.assert_spoken_fact(fact_for('bhyt_multi_group_fact', 'học sinh đi làm có hợp đồng lao động thì đóng bảo hiểm y tế ở đâu'),
                                ['01', '1', '12', '13', '4', '40/VBHN-VPQH', '5'], ['01'])

    def test_bhyt_self_referral_fact(self):
        self.assert_spoken_fact(fact_for('bhyt_self_referral_fact', 'tự đi khám bhyt ở bệnh viện tỉnh không có giấy chuyển tuyến thì được trả bao nhiêu'),
                                ['01/01/2025', '01/7/2026', '100%', '188/2025/NĐ-CP', '19', '22', '3', '4', '40/VBHN-VPQH', '5', '50%', '80%', '95%'], ['100%', '50%', '80%', '95%'])

    def test_bhyt_forgot_card_fact(self):
        self.assert_spoken_fact(fact_for('bhyt_forgot_card_fact', 'đi khám bảo hiểm y tế mà quên mang thẻ thì có được không'),
                                ['1', '188/2025/NĐ-CP', '2', '37'], ['2'])

    def test_commune_part_time_rate_fact(self):
        self.assert_spoken_fact(fact_for('commune_part_time_rate_fact', 'người hoạt động không chuyên trách ở thôn đóng bhxh bao nhiêu %'),
                                ['1', '2', '33', '41/2024/QH15', '8%'], ['8%'])

    def test_business_owner_with_contract_fact(self):
        self.assert_spoken_fact(fact_for('business_owner_with_contract_fact', 'chủ hộ kinh doanh có hợp đồng lao động ở công ty thì đóng ở đâu'),
                                ['01', '1', '158/2025/NĐ-CP', '2', '3', '41/2024/QH15'], [])

    def test_voluntary_regimes_fact(self):
        self.assert_spoken_fact(fact_for('voluntary_regimes_fact', 'bảo hiểm xã hội tự nguyện được hưởng những chế độ nào'),
                                ['2', '3', '4', '41/2024/QH15'], [])

    def test_unit_info_change_fact(self):
        self.assert_spoken_fact(fact_for('unit_info_change_fact', 'Đơn vị tôi chuyển địa bàn sang quận khác cần lập thủ tục gì?'),
                                ['02', '1', '1900', '2', '29', '3', '366/QĐ-BHXH', '4', '41/2024/QH15', '9068'], ['1900', '3', '9068'])

    def test_voluntary_eligibility_fact(self):
        self.assert_spoken_fact(fact_for('voluntary_eligibility_fact', 'tôi làm tự do, bán hàng ở chợ thì có đóng bảo hiểm xã hội được không'),
                                ['1', '15', '1900', '2', '4', '41/2024/QH15', '9068'], ['1', '15', '1900', '2', '9068'])

    def test_unpaid_manager_rate_fact(self):
        self.assert_spoken_fact(fact_for('unpaid_manager_rate_fact',
            'Giám đốc không hưởng lương thuộc diện bhxh bắt buộc thì tự đóng vào những quỹ nào, tỷ lệ bao nhiêu?'),
            ('1', '2', '3%', '4', '22%', '25%', '33', '41/2024/QH15'), ('3%', '22%', '25%'))

    def test_employer_any_size_fact(self):
        self.assert_spoken_fact(fact_for('employer_any_size_fact',
            'Doanh nghiệp có bao nhiêu người lao động trở lên thì phải đăng ký đóng bảo hiểm xã hội?'),
            ('01', '2', '3', '41/2024/QH15'), ('01',))

    def test_first_2000_a25_questions_with_facts(self):
        path = ROOT / '.runtime/sinh/A25-ket-qua.chi-tiet.jsonl'
        if not path.exists():
            self.skipTest('Không có file A25')
        count = 0
        with path.open() as stream:
            for line in stream:
                row = json.loads(line)
                if not row.get('nguon_facts'):
                    continue
                old = {item['ham']: item['text'] for item in row['nguon_facts']}
                text = clean_question(row['question'], today=TODAY)
                for name in FUNCTIONS:
                    fact = fact_for(name, text, cleaned=True)
                    if fact is None:
                        continue
                    before = old.get(name, '')
                    numbers = NUMBERS.findall(before)
                    result_numbers = NUMBERS.findall(before.split('Như vậy,', 1)[1]) if 'Như vậy,' in before else ()
                    with self.subTest(row=row['id'], function=name):
                        self.assert_spoken_fact(fact, numbers, result_numbers)
                count += 1
                if count >= 2000:
                    break
        self.assertGreater(count, 0)


if __name__ == '__main__':
    unittest.main()
