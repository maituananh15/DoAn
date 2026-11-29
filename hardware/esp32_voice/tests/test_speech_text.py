import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


class SpeechTextTests(unittest.TestCase):
    def test_legal_numbers_are_spoken_as_words_with_a_pause(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('Khoản 3 Điều 3.'), 'Khoản ba, Điều ba.')

    def test_year_and_quantity_keep_their_numeric_meaning(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('Năm 2014, đóng 15 năm.'), 'Năm hai nghìn không trăm mười bốn, đóng mười lăm năm.')

    def test_numbers_are_read_the_standard_vietnamese_way(self):
        from speech_text import read_number
        cases = {2026: 'hai nghìn không trăm hai mươi sáu', 2024: 'hai nghìn không trăm hai mươi tư',
                 2019: 'hai nghìn không trăm mười chín', 2010: 'hai nghìn không trăm mười',
                 2006: 'hai nghìn không trăm lẻ sáu', 2000: 'hai nghìn', 1995: 'một nghìn chín trăm chín mươi lăm',
                 158: 'một trăm năm mươi tám', 105: 'một trăm lẻ năm', 21: 'hai mươi mốt', 15: 'mười lăm',
                 10005: 'mười nghìn không trăm lẻ năm', 1000005: 'một triệu không trăm lẻ năm',
                 3800000: 'ba triệu tám trăm nghìn', 0: 'không'}
        for number, words in cases.items():
            self.assertEqual(read_number(number), words, number)

    def test_ambiguous_decimals_and_ranges_are_not_partially_rewritten(self):
        from speech_text import normalize_speech
        text='1,5 triệu; 15-20 năm.'
        self.assertEqual(normalize_speech(text),text)

    def test_dates_and_document_numbers_are_spoken_for_listeners(self):
        # Người dùng 29/11: Emily chủ yếu nói cho người nghe; ngày và số hiệu văn bản phải đọc trọn, bỏ đuôi cơ quan.
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('từ 01/7/2026'), 'từ ngày một tháng bảy năm hai nghìn không trăm hai mươi sáu')
        self.assertEqual(normalize_speech('ngày 15/08/2025'), 'ngày mười lăm tháng tám năm hai nghìn không trăm hai mươi lăm')
        self.assertEqual(normalize_speech('Luật Bảo hiểm xã hội số 41/2024/QH15,'),
                         'Luật Bảo hiểm xã hội số bốn mươi mốt năm hai nghìn không trăm hai mươi tư,')
        self.assertEqual(normalize_speech('Nghị định số 159/2025/NĐ-CP'),
                         'Nghị định số một trăm năm mươi chín năm hai nghìn không trăm hai mươi lăm')
        self.assertEqual(normalize_speech('Văn bản hợp nhất số 40/VBHN-VPQH'), 'Văn bản hợp nhất số bốn mươi')
        self.assertEqual(normalize_speech('Nghị định 158/2025/NĐ-CP'),
                         'Nghị định số một trăm năm mươi tám năm hai nghìn không trăm hai mươi lăm')
        self.assertEqual(normalize_speech('tháng 7/2026'), 'tháng bảy năm hai nghìn không trăm hai mươi sáu')
        self.assertNotIn('ngày ngày', normalize_speech('ngày 05/8/2026'))
        # Không phải ngày hợp lệ thì giữ nguyên.
        self.assertEqual(normalize_speech('tỷ lệ 45/75'), 'tỷ lệ 45/75')

    def test_parentheses_become_pauses(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('được 49% (khi đủ tuổi).'), 'được bốn mươi chín phần trăm, khi đủ tuổi.')

    def test_citation_lead_is_its_own_spoken_sentence(self):
        # C15: phần "Theo ... số hiệu" đọc lên dài ~25 tiếng; ngắt câu ở đó cho người nghe kịp.
        from speech_text import split_citation_lead
        text = ('Theo điểm c khoản 2 Điều 53 Luật Bảo hiểm xã hội số 41/2024/QH15, lao động nam được nghỉ 10 ngày. '
                'Theo khoản 2 Điều này, mức trợ cấp bằng 10 lần.')
        self.assertEqual(split_citation_lead(text),
                         'Theo điểm c khoản 2 Điều 53 Luật Bảo hiểm xã hội số 41/2024/QH15. Lao động nam được nghỉ 10 '
                         'ngày. Theo khoản 2 Điều này, mức trợ cấp bằng 10 lần.')
        self.assertEqual(split_citation_lead('Theo Công văn số 144/BHXH-QLT-PTNTG, người sử dụng lao động phải đóng.'),
                         'Theo Công văn số 144/BHXH-QLT-PTNTG. Người sử dụng lao động phải đóng.')

    def test_spoken_text_splits_citation_lead(self):
        from speech_text import normalize_speech
        spoken = normalize_speech('Theo khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, nam được 45%.')
        self.assertIn('hai mươi tư. Nam được bốn mươi lăm phần trăm.', spoken)

    def test_per_unit_slash_spoken(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('500.000 đồng/tháng'), 'năm trăm nghìn đồng mỗi tháng')
        self.assertEqual(normalize_speech('2 lần/năm'), 'hai lần mỗi năm')
        # R1 (29/11): "%/ngày" sau phần trăm vẫn còn dấu gạch chéo.
        self.assertEqual(normalize_speech('Mức 0,03%/ngày.'), 'Mức không phẩy không ba phần trăm mỗi ngày.')

    def test_hotline_read_digit_by_digit(self):
        # R1 (29/11): Emily hay chỉ "gọi tổng đài 1900 9068"; đọc như số đếm thành "một nghìn chín trăm chín nghìn…".
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('Bạn gọi tổng đài 1900 9068 để được hỗ trợ.'),
                         'Bạn gọi tổng đài một chín không không, chín không sáu tám để được hỗ trợ.')
        self.assertEqual(normalize_speech('Gọi 19009068.'), 'Gọi một chín không không, chín không sáu tám.')
        self.assertEqual(normalize_speech('năm 1900 có 9068 người'), 'năm một nghìn chín trăm có chín nghìn không trăm sáu mươi tám người')

    def test_approximate_amount_rounded_to_thousands(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('khoảng 2.333.333 đồng'), 'khoảng hai triệu ba trăm ba mươi ba nghìn đồng')
        self.assertEqual(normalize_speech('được 1.093.750 đồng'), 'được một triệu không trăm chín mươi ba nghìn bảy trăm năm mươi đồng')

    def test_percent_is_spoken(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('từ 31% trở lên'), 'từ ba mươi mốt phần trăm trở lên')
        self.assertEqual(normalize_speech('nộp thêm 0,03% mỗi ngày'), 'nộp thêm không phẩy không ba phần trăm mỗi ngày')
        self.assertEqual(normalize_speech('bằng 4,5% tiền lương'), 'bằng bốn phẩy năm phần trăm tiền lương')
        self.assertEqual(normalize_speech('60%, 50% và 40%'), 'sáu mươi phần trăm, năm mươi phần trăm và bốn mươi phần trăm')

    def test_thousand_separated_amount_is_spoken(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('mức 2.530.000 đồng một tháng'),
                         'mức hai triệu năm trăm ba mươi nghìn đồng một tháng')

    def test_leading_zero_quantity_is_spoken(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('đủ 06 tháng trở lên, không quá 05 tuổi'),
                         'đủ sáu tháng trở lên, không quá năm tuổi')

    def test_new_forms_are_idempotent(self):
        from speech_text import normalize_speech
        text = normalize_speech('31%, 0,03%, 2.530.000 đồng, 06 tháng')
        self.assertEqual(normalize_speech(text), text)
        self.assertNotRegex(text, r'\d')

    def test_normalization_is_idempotent(self):
        from speech_text import normalize_speech
        text=normalize_speech('Khoản 3 Điều 139, năm 2019.')
        self.assertEqual(normalize_speech(text),text)

    def test_oled_and_tts_receive_the_same_normalized_words(self):
        from voice_bridge import speech_chunks
        spoken=' '.join(speech_chunks('Quy định tại Khoản 3 Điều 3 Luật Bảo hiểm xã hội 2014.'))
        self.assertIn('Khoản ba, Điều ba, Luật',spoken)
        self.assertNotRegex(spoken,r'\d')
