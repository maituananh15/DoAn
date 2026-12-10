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

    def test_decimals_and_ranges_are_read_whole(self):
        # Người nghe không thấy chữ số: số thập phân và khoảng số đọc trọn, không đọc dở.
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('1,5 triệu; 15-20 năm.'), 'một phẩy năm triệu; mười lăm đến hai mươi năm.')
        self.assertEqual(normalize_speech('gọi 1900-9068'), 'gọi 1900-9068')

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
        self.assertEqual(normalize_speech('khoảng 2.333.333 đồng', round_approximate=True),
                         'khoảng hai triệu ba trăm ba mươi ba nghìn đồng')
        self.assertEqual(normalize_speech('khoảng 2.333.333 đồng'),
                         'khoảng hai triệu ba trăm ba mươi ba nghìn ba trăm ba mươi ba đồng')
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


    def test_roman_numerals_after_section_names_are_numbers(self):
        # Rà soát 29/11: "Chương II" bị đánh vần "i i"; vùng lương tối thiểu I-IV hay gặp ở trợ cấp thất nghiệp.
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('Theo Chương II của luật'), 'Theo Chương hai của luật')
        self.assertEqual(normalize_speech('Chương V Luật'), 'Chương năm Luật')
        self.assertEqual(normalize_speech('lương tối thiểu vùng I và vùng IV'),
                         'lương tối thiểu vùng một và vùng bốn')
        self.assertEqual(normalize_speech('Phụ lục III'), 'Phụ lục ba')

    def test_hyphenated_document_number_without_agency(self):
        # Gặp trong câu trả lời đã lưu: "Nghị định 176-2025." bị đọc lẫn chữ số.
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('nêu tại Nghị định 176-2025.'),
                         'nêu tại Nghị định số một trăm bảy mươi sáu năm hai nghìn không trăm hai mươi lăm.')
        # Khoảng năm đọc "đến", không phải số hiệu văn bản.
        self.assertEqual(normalize_speech('giai đoạn 2021-2025'),
                         'giai đoạn hai nghìn không trăm hai mươi mốt đến hai nghìn không trăm hai mươi lăm')

    def test_math_symbols_and_common_names_are_spoken(self):
        # Bộ dữ kiện BHYT viết "80% × 50%"; tên dịch bệnh, "OK" không đánh vần từng chữ.
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('mức hưởng 80% × 50% = 40%'),
                         'mức hưởng tám mươi phần trăm nhân năm mươi phần trăm bằng bốn mươi phần trăm')
        self.assertEqual(normalize_speech('6 tháng + 2 tháng'), 'sáu tháng cộng hai tháng')
        self.assertEqual(normalize_speech('mắc COVID-19'), 'mắc cô vít mười chín')
        self.assertEqual(normalize_speech('OK, mình hiểu rồi'), 'ô kê, mình hiểu rồi')
        self.assertEqual(normalize_speech('tại TP.HCM'), 'tại thành phố Hồ Chí Minh')

    def test_slash_between_abbreviations_is_spoken(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('mang CMND/CCCD'), 'mang chứng minh nhân dân hoặc căn cước công dân')
        self.assertEqual(normalize_speech('đóng BHXH/BHYT'), 'đóng bảo hiểm xã hội hoặc bảo hiểm y tế')

    def test_day_month_in_date_ranges(self):
        from speech_text import normalize_speech
        self.assertEqual(normalize_speech('Ngày 30/4 và 1/5 nghỉ'), 'Ngày ba mươi tháng tư và ngày một tháng năm nghỉ')
        self.assertEqual(normalize_speech('Từ 1/7 đến 31/12/2025'),
                         'Từ ngày một tháng bảy đến ngày ba mươi mốt tháng mười hai năm hai nghìn không trăm hai mươi lăm')
        self.assertEqual(normalize_speech('từ 1/7 đến 31/12'), 'từ ngày một tháng bảy đến ngày ba mươi mốt tháng mười hai')
        # Phân số giữ nguyên nghĩa phân số.
        self.assertNotIn('tháng', normalize_speech('từ 1/2 mức lương cơ sở'))


class SpokenFormTests(unittest.TestCase):
    """Chat giữ chữ viết; giọng nói phải đọc được mọi chữ (đo 29/11 trên 3.982 câu trả lời đã lưu)."""

    def say(self, text):
        from voice_bridge import tts_text
        return tts_text(text)

    def test_document_code_with_agency_abbreviation_reads_cleanly(self):
        self.assertEqual(self.say('Theo Quyết định số 3668/QĐ-BHXH, khiếu nại'),
                         'Theo Quyết định số ba nghìn sáu trăm sáu mươi tám. Khiếu nại')
        self.assertEqual(self.say('Công văn số 144/BHXH-QLT-PTNTG.'), 'Công văn số một trăm bốn mươi tư.')

    def test_document_number_with_hyphen_and_no_year_reads_cleanly(self):
        self.assertEqual(self.say('Điều 1 Quyết định 3668-QĐ-BHXH.'),
                         'Điều một Quyết định số ba nghìn sáu trăm sáu mươi tám.')

    def test_internal_block_labels_are_not_read(self):
        self.assertEqual(self.say('Theo [DỮ KIỆN TÍNH SẴN THEO LUẬT], người lao động đóng 8%.'),
                         'Người lao động đóng tám phần trăm.')
        self.assertEqual(self.say('Theo điểm g Mục [BẢNG SỐ LIỆU] Quyết định 595'),
                         'Theo điểm g Mục Quyết định năm trăm chín mươi lăm')

    def test_bracketed_document_name_is_kept_and_read(self):
        self.assertEqual(self.say('Cần nộp [GIẤY KHAI SINH] để hoàn tất hồ sơ.'),
                         'Cần nộp giấy khai sinh để hoàn tất hồ sơ.')
        self.assertEqual(self.say('Không làm [KHÔNG LIÊN QUAN] nữa.'), 'Không làm nữa.')
        self.assertEqual(self.say('[NGỮ CẢNH] Người lao động'), 'Người lao động')

    def test_decimal_point_before_percent_or_scale_is_read(self):
        self.assertEqual(self.say('Người lao động bị trừ 10.5%.'), 'Người lao động bị trừ mười phẩy năm phần trăm.')
        self.assertEqual(self.say('đóng 10,5 % tiền lương'), 'đóng mười phẩy năm phần trăm tiền lương')
        self.assertEqual(self.say('mức 5.5 triệu đồng'), 'mức năm phẩy năm triệu đồng')
        self.assertEqual(self.say('5.000.000 đồng'), 'năm triệu đồng')
        self.assertEqual(self.say('Theo khoản 5.2 Điều 23'), 'Theo khoản năm chấm hai, Điều hai mươi ba')

    def test_document_number_written_with_hyphens_reads_like_slashes(self):
        self.assertEqual(self.say('Nghị định 188-2025-NĐ-CP.'),
                         'Nghị định số một trăm tám mươi tám năm hai nghìn không trăm hai mươi lăm.')

    def test_decimal_comma_is_read(self):
        self.assertEqual(self.say('bằng 1,5 tháng, không quá 0,15 lần'),
                         'bằng một phẩy năm tháng, không quá không phẩy mười lăm lần')

    def test_sub_clause_number_is_read_with_cham(self):
        self.assertEqual(self.say('Theo khoản 5.2 Điều 23'), 'Theo khoản năm chấm hai, Điều hai mươi ba')

    def test_date_without_year_is_read(self):
        self.assertEqual(self.say('nghỉ việc ngày 30/4 thì nộp đến hết ngày 30/7.'),
                         'nghỉ việc ngày ba mươi tháng tư thì nộp đến hết ngày ba mươi tháng bảy.')

    def test_zero_padded_count_is_read(self):
        self.assertEqual(self.say('được nghỉ từ 05 đến 14 ngày'), 'được nghỉ từ năm đến mười bốn ngày')

    def test_per_one_unit_is_read(self):
        self.assertEqual(self.say('720 đồng/1 năm'), 'bảy trăm hai mươi đồng mỗi năm')

    def test_app_and_disease_names_are_read_in_vietnamese(self):
        self.assertEqual(self.say('ứng dụng VssID hoặc VNeID'), 'ứng dụng vê ét ét ai đi hoặc vê nê ai đi')
        self.assertEqual(self.say('lao nặng, AIDS và HIV/AIDS'), 'lao nặng, ết và hát i vê, ết')

    def test_form_codes_are_spelled(self):
        self.assertEqual(self.say('kê khai Mẫu TK3-TS và mẫu C18-TS, 01D-HSB'),
                         'kê khai Mẫu tê ca ba tê ét và mẫu xê mười tám tê ét, không một đê hát ét bê')

    def test_common_abbreviations_are_expanded(self):
        self.assertEqual(self.say('NLĐ và NSDLĐ ký HĐLĐ tại UBND, mang CCCD'),
                         'người lao động và người sử dụng lao động ký hợp đồng lao động tại ủy ban nhân dân, mang căn cước công dân')

    def test_stored_answers_leave_nothing_unreadable(self):
        # Mọi câu trả lời trong bộ đo: không còn chữ số, chữ Latin viết hoa liền nhau hay ký hiệu.
        import json, re
        root = Path(__file__).resolve().parents[1]
        answers = []
        for path in sorted((root / 'kho').glob('*.json')):
            data = json.loads(path.read_text(encoding='utf-8'))
            stack = [data]
            while stack:
                item = stack.pop()
                if isinstance(item, dict):
                    for key, value in item.items():
                        if key in ('answer', 'tra_loi') and isinstance(value, str):
                            answers.append(value)
                        else:
                            stack.append(value)
                elif isinstance(item, list):
                    stack.extend(item)
        self.assertGreaterEqual(len(answers), 5)
        for answer in answers:
            spoken = self.say(answer)
            self.assertNotRegex(spoken, r'\d|[A-ZĐ][A-ZĐ]|[%/&=<>≥≤]|\w-\w', answer[:80])
