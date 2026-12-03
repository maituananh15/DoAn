"""Dữ kiện nêu sẵn về đối tượng tham gia (chẩn đoán 28/11/2026, nhóm B).

Đoạn luật đúng không vào ngữ cảnh vì câu hỏi dùng tên nhóm ("không chuyên trách cấp xã", "chủ hộ kinh doanh có hợp đồng
lao động") còn luật dùng mã điểm ("điểm k khoản 1 Điều 2", "khoản 3 Điều 3 Nghị định 158").
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval_rag import cites_law
from participant_facts import (business_owner_with_contract_fact, commune_part_time_rate_fact, unit_info_change_fact,
                               voluntary_eligibility_fact, voluntary_regimes_fact)

BHXH_LAW = 'Luật Bảo hiểm xã hội số 41/2024/QH15'


def conclusion(fact: str) -> str:
    return fact.split('Như vậy, ', 1)[1]


class ParticipantFactTests(unittest.TestCase):
    def test_commune_part_time_pays_8_percent(self):
        fact = commune_part_time_rate_fact('Người hoạt động không chuyên trách cấp xã tự đóng vào quỹ hưu trí, tử tuất '
                                           'bao nhiêu phần trăm?')
        self.assertTrue(fact.startswith(f'Theo điểm a khoản 1 Điều 33 {BHXH_LAW}'), fact)
        self.assertIn('điểm k khoản 1 Điều 2', fact)
        self.assertIn('8%', conclusion(fact))

    def test_commune_part_time_not_for_other_topics(self):
        self.assertIsNone(commune_part_time_rate_fact('người hoạt động không chuyên trách cấp xã có được hưởng thai sản không'))
        self.assertIsNone(commune_part_time_rate_fact('lao động hợp đồng đóng bao nhiêu phần trăm'))

    def test_business_owner_with_labour_contract_follows_contract_first(self):
        fact = business_owner_with_contract_fact('Tôi vừa là chủ hộ kinh doanh vừa có hợp đồng lao động và đóng bhxh ở cty, '
                                                 'có phải đóng thêm theo hộ kinh doanh không?')
        self.assertTrue(fact.startswith('Theo điểm a khoản 3 Điều 3 Nghị định số 158/2025/NĐ-CP'), fact)
        self.assertIn('theo thứ tự đến trước', fact)
        self.assertIn('không phải đóng thêm', conclusion(fact))

    def test_business_owner_alone_gets_no_dual_fact(self):
        self.assertIsNone(business_owner_with_contract_fact('chủ hộ kinh doanh có phải đóng bhxh bắt buộc không'))

    def test_voluntary_regimes_list(self):
        fact = voluntary_regimes_fact('bhxh tự nguyện có những chế độ gì, có thai sản không?')
        self.assertTrue(fact.startswith(f'Theo khoản 3 Điều 4 {BHXH_LAW}'), fact)
        for regime in ('trợ cấp thai sản', 'hưu trí', 'tử tuất', 'tai nạn lao động'):
            self.assertIn(regime, conclusion(fact))
        self.assertIn('ốm đau', conclusion(fact))

    def test_voluntary_regimes_not_for_rate_question(self):
        self.assertIsNone(voluntary_regimes_fact('mức đóng bhxh tự nguyện bao nhiêu'))
        self.assertIsNone(voluntary_regimes_fact('bhxh bắt buộc có những chế độ gì'))

    def test_unit_moving_district_uses_tk3_ts(self):
        # S009: Gemini chỉ nêu "tờ khai điều chỉnh thông tin" (Điều 29), không nêu Mẫu TK3-TS của QĐ 366 có trong ngữ cảnh.
        fact = unit_info_change_fact('Đơn vị tôi chuyển địa bàn sang quận khác cần lập thủ tục gì?')
        self.assertTrue(fact.startswith(f'Theo khoản 1 Điều 29 {BHXH_LAW}'), fact)
        self.assertIn('Quyết định số 366/QĐ-BHXH', fact)
        self.assertIn('TK3-TS', conclusion(fact))
        self.assertIn('1900 9068', conclusion(fact))

    def test_unit_info_change_not_for_worker_changes(self):
        self.assertIsNone(unit_info_change_fact('tôi chuyển công ty thì sổ bảo hiểm xử lý thế nào'))
        self.assertIsNone(unit_info_change_fact('tôi đổi tên thì phải điều chỉnh sổ bhxh thế nào'))

    def test_compulsory_member_cannot_add_voluntary_same_time(self):
        # GQ052: kết luận đúng nhưng thiếu căn cứ khoản 4 Điều 2 (người tự nguyện phải không thuộc diện bắt buộc).
        fact = voluntary_eligibility_fact('Em đang đóng bhxh bắt buộc tại cty, muốn đóng thêm tự nguyện cùng thời gian '
                                          'để tăng lương hưu có được không?')
        self.assertTrue(fact.startswith(f'Theo điểm a khoản 4 Điều 2 {BHXH_LAW}'), fact)
        self.assertIn('không thuộc đối tượng', conclusion(fact))
        self.assertIn('không được đồng thời', conclusion(fact))

    def test_self_employed_can_join_voluntary(self):
        # RT040: "làm tự do, bán hàng ở chợ" không khớp chữ luật, điểm tìm kiếm 0,11 nên Emily từ chối.
        fact = voluntary_eligibility_fact('tôi làm tự do, bán hàng ở chợ thì có đóng bảo hiểm xã hội được không')
        self.assertIn('tự nguyện', conclusion(fact))
        self.assertIn('từ đủ 15 tuổi', fact)

    def test_voluntary_eligibility_not_for_rate_or_regimes(self):
        for question in ('mức đóng bhxh tự nguyện bao nhiêu', 'bhxh tự nguyện có những chế độ gì',
                         'tôi làm công ty có hợp đồng thì đóng bhxh bao nhiêu phần trăm',
                         'Khoản thưởng doanh số của em biến động theo kết quả bán hàng hằng tháng thì có tính vào lương '
                         'đóng bhxh không?'):
            self.assertIsNone(voluntary_eligibility_fact(question), question)

    def test_style(self):
        for fact in (commune_part_time_rate_fact('người hoạt động không chuyên trách ở thôn đóng bhxh bao nhiêu %'),
                     business_owner_with_contract_fact('chủ hộ kinh doanh có hợp đồng lao động ở công ty thì đóng ở đâu'),
                     voluntary_regimes_fact('bảo hiểm xã hội tự nguyện được hưởng những chế độ nào'),
                     unit_info_change_fact('công ty tôi đổi địa chỉ trụ sở thì báo bhxh thế nào'),
                     voluntary_eligibility_fact('lao động tự do có tham gia bảo hiểm xã hội được không')):
            self.assertIsNotNone(fact)
            self.assertTrue(fact.startswith('Theo ') and cites_law(fact) and 'Như vậy, ' in fact, fact)


if __name__ == '__main__':
    unittest.main()
