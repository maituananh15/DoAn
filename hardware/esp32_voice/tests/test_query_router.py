import unittest

from query_router import SITUATION, classify, expand_terms


class QueryRouterTests(unittest.TestCase):
    def test_expand_terms_adds_legal_terms(self):
        self.assertEqual(expand_terms('Rút bảo hiểm một lần được không'),
                         'Rút bảo hiểm một lần được không (hưởng bảo hiểm xã hội một lần)')

    def test_expand_terms_unchanged_without_match(self):
        self.assertEqual(expand_terms('Điều kiện hưởng thai sản?'), 'Điều kiện hưởng thai sản?')

    def test_expand_terms_prefers_longer_matches_and_deduplicates(self):
        self.assertEqual(expand_terms('Công ty, doanh nghiệp cho nghỉ sinh'),
                         'Công ty, doanh nghiệp cho nghỉ sinh '
                         '(người sử dụng lao động; chế độ thai sản khi sinh con)')
        self.assertEqual(expand_terms('làm thêm hai nơi'),
                         'làm thêm hai nơi (giao kết hợp đồng lao động với nhiều người sử dụng lao động)')

    def test_expand_terms_accepts_common_variants(self):
        for question in ('Làm việc hai nơi thì đóng bảo hiểm xã hội, bảo hiểm y tế thế nào',
                         'Làm ở hai nơi thì đóng bảo hiểm thế nào'):
            self.assertIn('giao kết hợp đồng lao động với nhiều người sử dụng lao động', expand_terms(question))
        self.assertIn('tờ khai đơn vị đăng ký, điều chỉnh thông tin tham gia bảo hiểm xã hội',
                      expand_terms('Đơn vị tôi chuyển địa bàn sang quận khác cần lập thủ tục gì?'))

    def test_expand_terms_pension_wording_adds_condition_term(self):
        # Lỗi web 27/11: thiếu cụm này thì Điều 64 Luật 41/2024 (đủ 15 năm) không vào top 5.
        for question in ('Cần phải đóng bảo hiểm xã hội bao nhiêu năm để được hưởng lương hưu',
                         'Phải đóng bảo hiểm bao nhiêu năm mới được nhận lương hưu?',
                         'Đóng bảo hiểm xã hội bao lâu thì được lương hưu'):
            self.assertIn('(điều kiện hưởng lương hưu)', expand_terms(question), question)

    def test_slang_expanded(self):
        self.assertIn('(sổ bảo hiểm xã hội)', expand_terms('mất bìa xanh thì làm sao'))
        self.assertIn('báo giảm', expand_terms('công ty cắt bảo hiểm của tôi'))
        self.assertIn('tờ rời sổ bảo hiểm xã hội', expand_terms('tờ rời bị mất'))
        self.assertIn('(nhận', expand_terms('lãnh tiền mai táng'))

    def test_withdraw_once_slang_expanded(self):
        # DT030: "rút 1 lần" phải tra điều kiện hưởng một lần (sau 12 tháng), không phải thủ tục chốt sổ.
        for question in ('nghỉ việc chốt sổ xong bao lâu thì rút 1 lần được', 'rút một lần cần gì',
                         'muốn rút sổ bảo hiểm thì làm sao'):
            self.assertIn('hưởng bảo hiểm xã hội một lần', expand_terms(question), question)

    def test_real_portal_wording_maps_to_legal_terms(self):
        # Câu thật trên cổng BHXH (RT003, RT019, RT037, RT014, RT027): cách nói đời thường không khớp điều luật.
        cases = {
            'Tôi nghỉ việc 2 tháng rồi mà cty cũ chưa chốt sổ thì phải làm sao': 'hoàn thành thủ tục xác nhận thời gian đóng',
            'công ty cũ không chốt sổ, giờ làm thất nghiệp họ không nhận hồ sơ': 'hoàn thành thủ tục xác nhận thời gian đóng',
            'em đóng bảo hiểm tự nguyện thì sinh con có được tiền thai sản không': 'trợ cấp thai sản',
            'con nhỏ dưới 6 tuổi có phải mua bảo hiểm y tế không': 'nhóm do ngân sách nhà nước đóng',
            'công ty không đóng bảo hiểm cho tôi thì tôi báo ở đâu': 'khiếu nại, tố cáo về bảo hiểm xã hội',
        }
        for question, term in cases.items():
            self.assertIn(term, expand_terms(question), question)

    def test_basic_salary_not_only_base_salary(self):
        # "Lương cơ bản" thường là lương hợp đồng, không chỉ là lương cơ sở của Nhà nước.
        expanded = expand_terms('Lương cơ bản 7 triệu cộng phụ cấp thì tiền đóng BHXH tính thế nào?')
        self.assertIn('tiền lương làm căn cứ đóng bảo hiểm xã hội', expanded)
        self.assertNotIn('lương cơ sở', expanded)

    def test_receive_unemployment_slang_means_benefit_not_contribution(self):
        # DT029: "lãnh thất nghiệp bao nhiêu phần trăm" là mức hưởng (60%), không phải mức đóng (1%).
        for question in ('cty cắt bảo hiểm của tôi rồi thì lãnh thất nghiệp được bao nhiêu phần trăm lương',
                         'ăn thất nghiệp được mấy tháng', 'nhận thất nghiệp được bao nhiêu tiền'):
            self.assertIn('hưởng trợ cấp thất nghiệp', expand_terms(question), question)

    def test_classify_follow_up_needs_history(self):
        self.assertEqual(classify('Còn lao động nam thì sao?', True), 'follow_up')
        self.assertEqual(classify('Còn lao động nam thì sao?', False), 'lookup')

    def test_classify_short_question_without_topic_is_follow_up(self):
        # Lỗi web 27/11: "cụ thể là bao nhiêu năm" sau câu về lương hưu bị tìm như câu độc lập.
        for question in ('cụ thể là bao nhiêu năm', 'Tại sao vậy?', 'nếu tôi 58 tuổi thì được không'):
            self.assertEqual(classify(question, True), 'follow_up', question)
            self.assertNotEqual(classify(question, False), 'follow_up', question)

    def test_classify_short_question_with_topic_stays_standalone(self):
        for question in ('Thai sản được nghỉ mấy tháng?', 'Mức đóng bảo hiểm y tế?'):
            self.assertEqual(classify(question, True), 'lookup', question)

    def test_classify_situation_is_reasoning(self):
        question = 'Công ty tôi có 3 người thì có phải đóng bảo hiểm xã hội không?'
        self.assertIsNotNone(SITUATION.search(question))
        self.assertEqual(classify(question, False), 'reasoning')

    def test_classify_year_or_document_number_is_lookup(self):
        # Năm trong câu hỏi tra cứu không làm câu thành suy luận (đi đường viết lại câu, chậm gấp 2–3 lần).
        for question in ('Tuổi nghỉ hưu năm 2026 là bao nhiêu?',
                         'Theo Luật bảo hiểm xã hội 41/2024/QH15, thời gian đóng bảo hiểm xã hội tối thiểu '
                         'để hưởng lương hưu là bao nhiêu năm?',
                         'Lao động nam đủ điều kiện nghỉ hưu, đóng BHXH 15 năm thì tỷ lệ lương hưu là bao nhiêu?',
                         'Nghỉ chăm con dưới 3 tuổi bị ốm được hưởng tối đa bao nhiêu ngày làm việc trong một năm?'):
            self.assertEqual(classify(question, False), 'lookup', question)

    def test_classify_personal_or_money_calculation_is_reasoning(self):
        for question in ('Tôi là nữ 56 tuổi, đã đóng bảo hiểm xã hội 16 năm, tôi có được hưởng lương hưu không?',
                         'Tôi nam 61 tuổi năm 2026 đã nghỉ hưu được chưa?',
                         'Đóng 20 năm với mức lương 10 triệu đồng thì lương hưu bao nhiêu?',
                         'Người có mức hưởng sau tăng 8% không quá 3.500.000 đồng được tăng thêm bao nhiêu?'):
            self.assertEqual(classify(question, False), 'reasoning', question)

    def test_bo_de_lookups_go_fast_path(self):
        import json
        from pathlib import Path
        items = json.loads((Path(__file__).resolve().parents[1] / 'eval' / 'bo_de.json').read_text(encoding='utf-8'))
        tra_cuu = [x['question'] for x in items if x['group'] == 'tra_cuu']
        self.assertGreaterEqual(sum(classify(q, False) == 'lookup' for q in tra_cuu), 40)
        personal = {x['id']: x['question'] for x in items if x['id'] in ('S010', 'S011', 'S014', 'S037')}
        for key, question in personal.items():
            self.assertEqual(classify(question, False), 'reasoning', key)

    def test_multi_question_is_reasoning(self):
        self.assertEqual(classify('Thai sản nghỉ mấy tháng? Chồng được nghỉ mấy ngày?', False), 'reasoning')
        story = ('Vợ sắp sinh mổ, đang đóng bảo hiểm bắt buộc ở công ty, được nghỉ mấy ngày, phải nghỉ trong '
                 'thời hạn nào, và vợ được trợ cấp một lần bao nhiêu, nếu sinh đôi thì nghỉ thêm bao nhiêu ngày nữa '
                 'và có cần giấy tờ gì không')
        self.assertGreater(len(story.split()), 35)
        self.assertEqual(classify(story, False), 'reasoning')

    def test_classify_plain_lookup(self):
        self.assertEqual(classify('Mức đóng bảo hiểm xã hội tự nguyện là bao nhiêu phần trăm?', False), 'lookup')
