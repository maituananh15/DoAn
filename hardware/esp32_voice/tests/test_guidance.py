"""Câu về app, tài khoản, hồ sơ riêng: chỉ hướng tới VssID, cơ quan BHXH và tổng đài 1900 9068."""
import unittest

from guidance import APP_REPLY, CHECK_NOTE, PERSONAL_NOTE, app_reply, personal_note
from refusal import REFUSAL_TEXT, is_refusal


def flow(question, rag_answer='Theo Điều 70, đủ 12 tháng.'):
    from answer_flow import wrap_answerer
    calls = []
    def process(text, session):
        calls.append(text)
        return rag_answer
    return wrap_answerer(process)(question), calls


class GuidanceTests(unittest.TestCase):
    def test_app_question_gets_hotline_without_rag(self):
        for text in ('quên mật khẩu vssid mà email cũ của công ty bị khóa rồi thì làm sao',
                     'vssid không hiện quá trình đóng bảo hiểm ở công ty cũ của tôi là sao vậy',
                     'không nhận được mã OTP khi đăng nhập'):
            answer, calls = flow(text)
            self.assertEqual((answer, calls), (APP_REPLY, []), text)
        self.assertIn('1900 9068', APP_REPLY)

    def test_bank_account_question_is_policy(self):
        for text in ('Nhận tiền BHXH qua tài khoản ngân hàng được không', 'Công ty đóng bảo hiểm vào tài khoản nào'):
            self.assertIsNone(app_reply(text), text)

    def test_app_word_with_benefit_topic_goes_to_rag(self):
        self.assertIsNone(app_reply('app VssID có hiện thời gian hưởng thai sản không'))
        answer, calls = flow('app VssID có hiện thời gian hưởng thai sản không')
        self.assertEqual(len(calls), 1)

    def test_app_question_refused_by_rag_gets_app_guidance(self):
        answer, calls = flow('app VssID có hiện thời gian hưởng thai sản không', REFUSAL_TEXT)
        self.assertEqual((answer, len(calls)), (REFUSAL_TEXT + ' ' + APP_REPLY, 1))

    def test_personal_progress_gets_note(self):
        answer, _ = flow('tôi nộp hồ sơ hưởng bhxh 1 lần được 20 ngày rồi mà chưa nhận được tiền là sao')
        self.assertTrue(answer.startswith('Theo Điều 70'))
        self.assertTrue(answer.endswith(PERSONAL_NOTE))
        answer, _ = flow('đã có quyết định hưởng thất nghiệp 2 tuần mà tiền chưa về là sao vậy ạ', REFUSAL_TEXT)
        self.assertEqual(answer, REFUSAL_TEXT + ' ' + PERSONAL_NOTE)
        self.assertIsNone(personal_note('Rút bảo hiểm xã hội một lần cần điều kiện gì?'))
        answer, _ = flow('Rút bảo hiểm xã hội một lần cần điều kiện gì?', REFUSAL_TEXT)
        self.assertEqual(answer, REFUSAL_TEXT)

    def test_real_portal_personal_record_wording_gets_note(self):
        # Diễn đạt lại từ cổng hỏi đáp BHXH (11/2026): nhóm câu hỏi đông nhất là quá trình đóng của riêng mình.
        for text in ('bảo hiểm của mình đã được chốt đầy đủ chưa vậy',
                     'tại sao vào công ty mới đóng bảo hiểm mà mất hết quá trình đóng 6 năm trước',
                     'sao tôi mất 2 năm bảo hiểm',
                     'tôi tra cứu lịch sử đóng bảo hiểm xã hội từ năm 2017 đến nay không có',
                     'mất quá trình tham gia',
                     'sao em nộp tiền gia hạn bảo hiểm y tế cả tháng rồi mà chưa thấy gia hạn',
                     'nghỉ việc gần 3 tháng mà vẫn chưa lấy được tờ rời'):
            self.assertEqual(personal_note(text), PERSONAL_NOTE, text)

    def test_check_employer_contribution_points_to_vssid(self):
        # NT021 (28/11): Emily chỉ nêu thủ tục xin xác nhận bằng văn bản, không chỉ cách tự tra trên VssID.
        for text in ('tôi muốn kiểm tra công ty có đóng bảo hiểm cho tôi không thì làm sao',
                     'làm sao biết cty có đóng bhxh cho mình không',
                     'xem công ty đã đóng bảo hiểm đủ chưa ở đâu'):
            self.assertEqual(personal_note(text), CHECK_NOTE, text)
        self.assertIn('VssID', CHECK_NOTE)
        self.assertIn('1900 9068', CHECK_NOTE)
        self.assertFalse(is_refusal(CHECK_NOTE))
        for text in ('công ty có đóng bảo hiểm cho người thử việc không', 'mức đóng bhxh của công ty là bao nhiêu'):
            self.assertIsNone(personal_note(text), text)

    def test_misspelled_app_names_get_app_reply(self):
        for text in ('trên áp vsside thấy thiếu thời gian đóng', 'trên phần mềm vissd của tôi bị mất 3 tháng',
                     'trên aap báo không đúng thời gian đóng', 'ứng dụng vss đang thiếu tháng đóng'):
            self.assertEqual(app_reply(text), APP_REPLY, text)

    def test_guidance_text_has_no_refusal_marker(self):
        # Câu chỉ hướng nối sau câu trả lời đúng không được làm bộ chấm/bộ nhớ coi là từ chối.
        self.assertFalse(is_refusal(APP_REPLY))
        self.assertFalse(is_refusal(PERSONAL_NOTE))


class AmountNoteTests(unittest.TestCase):
    """Số tiền mô hình tự tính cho ca riêng phải kèm lời nhắc đối chiếu."""
    ASK = 'Lương đóng bảo hiểm của tôi là 10 triệu, tôi nghỉ ốm 5 ngày thì được bao nhiêu tiền?'

    def test_computed_amount_gets_note_before_closing_question(self):
        from guidance import AMOUNT_NOTE
        answer, _ = flow(self.ASK, 'Theo khoản 2 Điều 45, bạn nhận 1.562.500 đồng. Bạn có muốn biết thêm gì không?')
        self.assertEqual(answer, 'Theo khoản 2 Điều 45, bạn nhận 1.562.500 đồng. ' + AMOUNT_NOTE
                         + ' Bạn có muốn biết thêm gì không?')

    def test_question_for_someone_else_gets_note(self):
        from guidance import AMOUNT_NOTE
        for text in ('Mẹ mất ở tháng thứ 8 hưởng lương hưu, lương hưu 4,8 triệu. Tiền tuất là bao nhiêu?',
                     'Lớp nghề có 31 ngày thực học thì nhận mấy đồng tiền ăn?'):
            self.assertIn(AMOUNT_NOTE, flow(text, 'Số tiền là 1.550.000 đồng.')[0], text)

    def test_no_note_without_new_amount(self):
        from guidance import AMOUNT_NOTE
        for text in ('Theo khoản 2 Điều 45, mức hưởng bằng 75%.',
                     'Lương của bạn là 10 triệu đồng, mức hưởng bằng 75%.',
                     REFUSAL_TEXT):
            self.assertNotIn(AMOUNT_NOTE, flow(self.ASK, text)[0], text)

    def test_general_lookup_has_no_note(self):
        from guidance import AMOUNT_NOTE
        for text in ('Mức tham chiếu hiện nay là bao nhiêu?', 'Mức tham chiếu năm 2026 là bao nhiêu?'):
            self.assertNotIn(AMOUNT_NOTE, flow(text, 'Mức tham chiếu là 2.530.000 đồng mỗi tháng.')[0], text)


if __name__ == '__main__':
    unittest.main()


class PersonalCaseMoi8Tests(unittest.TestCase):
    """Hồi quy moi8 (29/11): lời nhắc gọn làm Gemini bỏ câu chỉ nơi tra hồ sơ; code phải tự thêm."""

    def test_returned_or_not_updated_file(self):
        from guidance import PERSONAL_NOTE, personal_note
        for question in ('Hồ sơ ốm đau của em đã sửa giấy rồi vẫn bị trả lại nhiều lần, nhờ xem đang vướng chỗ nào?',
                         'Em đã đóng tiền gia hạn bhyt online, có biên nhận mà thẻ vẫn chưa cập nhật, nhờ kiểm tra giúp?'):
            with self.subTest(question=question):
                self.assertEqual(personal_note(question), PERSONAL_NOTE)

    def test_policy_question_about_files_has_no_note(self):
        from guidance import personal_note
        for question in ('Hồ sơ hưởng chế độ ốm đau gồm những giấy tờ gì?',
                         'Nộp hồ sơ thai sản ở đâu, bao lâu thì được giải quyết?'):
            with self.subTest(question=question):
                self.assertIsNone(personal_note(question))
