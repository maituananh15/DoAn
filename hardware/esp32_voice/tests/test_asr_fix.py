import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class SpokenAbbreviationTests(unittest.TestCase):
    """Người hỏi hay nói tắt "bê hát xê hát"; ASR chép thành chuỗi chữ cái (đo 29/11)."""

    def fix(self, text):
        from asr_fix import fix_terms
        return fix_terms(text)

    def test_spelled_social_insurance_becomes_the_term(self):
        for heard in ('bê hát xê hát một lần', 'bể hát xé hát một lần', 'b h x h một lần',
                      'bhxh một lần', 'bhch một lần', 'BHXH một lần', 'bể hát chảy hát một lần'):
            with self.subTest(heard=heard):
                self.assertEqual(self.fix(heard), 'bảo hiểm xã hội một lần')

    def test_spelled_health_and_unemployment_insurance(self):
        self.assertEqual(self.fix('đóng b h y t hộ gia đình'), 'đóng bảo hiểm y tế hộ gia đình')
        self.assertEqual(self.fix('thẻ bê hát y tê hết hạn'), 'thẻ bảo hiểm y tế hết hạn')
        self.assertEqual(self.fix('bay hát y tế hộ gia đình'), 'bảo hiểm y tế hộ gia đình')
        self.assertEqual(self.fix('bê hát tê en được mấy tháng'), 'bảo hiểm thất nghiệp được mấy tháng')
        self.assertEqual(self.fix('b h t n được mấy tháng'), 'bảo hiểm thất nghiệp được mấy tháng')

    def test_app_name(self):
        self.assertEqual(self.fix('tra trên ứng dụng v s s id'), 'tra trên ứng dụng VssID')
        self.assertEqual(self.fix('tra trên vê ét ét ai đi'), 'tra trên VssID')

    def test_near_homophones_of_benefit_names(self):
        self.assertEqual(self.fix('nghị ốm được mấy ngày'), 'nghỉ ốm được mấy ngày')
        self.assertEqual(self.fix('thay sàn được nghỉ mấy tháng'), 'thai sản được nghỉ mấy tháng')
        self.assertEqual(self.fix('nhì thai sản bao lâu'), 'nghỉ thai sản bao lâu')

    def test_misheard_words_from_voice_trial(self):
        # Thử 20 câu bằng giọng tổng hợp 30/11: ASR nghe nhầm các từ này.
        cases = {
            'giờ nghỉ việc thì có sút một lần được không': 'giờ nghỉ việc thì có rút một lần được không',
            'sút bảo hiểm xã hội': 'rút bảo hiểm xã hội',
            'người thứ hai trong nhà thì đóng bỏ nhiều.': 'người thứ hai trong nhà thì đóng bao nhiêu.',
            'đóng bảo hiểm vào nhiều mỗi tháng': 'đóng bảo hiểm bao nhiêu mỗi tháng',
            'làm sao trắc cứu quá trình đóng': 'làm sao tra cứu quá trình đóng',
            'trên ứng dụng về ét ét ai đi': 'trên ứng dụng VssID',
            'đóng truyện ứng dụng v s s ai đi': 'đóng trên ứng dụng VssID',
            'vậy lương hữu của tôi được bao nhiêu phần trăm': 'vậy lương hưu của tôi được bao nhiêu phần trăm',
        }
        for heard, fixed in cases.items():
            with self.subTest(heard=heard):
                self.assertEqual(self.fix(heard), fixed)

    def test_real_uses_of_those_words_stay(self):
        for text in ('đóng vào nhiều quỹ khác nhau', 'bỏ nhiều thời gian', 'về quê', 'đá sút bóng'):
            with self.subTest(text=text):
                self.assertEqual(self.fix(text), text)

    def test_ordinary_words_are_left_alone(self):
        for text in ('nghị định một trăm năm mươi tám', 'tôi thay sàn nhà', 'bể bơi', 'hát karaoke',
                     'bao nhiêu tuổi thì được nghỉ hưu'):
            with self.subTest(text=text):
                self.assertEqual(self.fix(text), text)


class TranscribeAppliesFixTests(unittest.TestCase):
    def test_question_sent_to_rag_uses_fixed_terms(self):
        from unittest.mock import patch
        from pc_ai import PCAI
        from asr import Transcript
        import io, wave
        out = io.BytesIO()
        with wave.open(out, 'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(b'\x01\x00' * 1600)
        with patch('pc_ai.recognize', return_value=Transcript('bê hát xê hát một lần', -.2, .01, False)):
            result = PCAI(object(), 'unused').transcribe(out.getvalue())
        self.assertEqual(result['text'], 'bảo hiểm xã hội một lần')


class SpokenNumberTests(unittest.TestCase):
    """ASR chép số bằng chữ; bộ tính sẵn chỉ đọc chữ số (29/11: mất 3/6 loại dữ kiện qua giọng nói)."""

    def digits(self, text):
        from asr_fix import spoken_numbers
        return spoken_numbers(text)

    def test_ages_years_and_counts(self):
        cases = {
            'tôi nữ năm nay năm mươi hai tuổi đã đóng mười lăm năm': 'tôi nữ năm nay 52 tuổi đã đóng 15 năm',
            'đóng bảo hiểm thất nghiệp bốn năm thì được mấy tháng': 'đóng bảo hiểm thất nghiệp 4 năm thì được mấy tháng',
            'đóng hai mươi năm thì lương hưu bao nhiêu': 'đóng 20 năm thì lương hưu bao nhiêu',
            'đã đóng năm năm rồi': 'đã đóng 5 năm rồi',
            'tôi bảy mươi sáu tuổi không có lương hưu': 'tôi 76 tuổi không có lương hưu',
            'đóng được mười bốn năm rưỡi': 'đóng được 14 năm rưỡi',
            'sinh con thứ hai được nghỉ hai mươi tư ngày': 'sinh con thứ hai được nghỉ 24 ngày',
            'nghỉ ốm ba mươi mốt ngày': 'nghỉ ốm 31 ngày',
            # ASR hay nghe "mươi" thành "mười"; sau một chữ số thì chỉ có thể là "mươi".
            'tôi nữ năm nay năm mười hai tuổi': 'tôi nữ năm nay 52 tuổi',
            'chồng tôi sáu mười tuổi': 'chồng tôi 60 tuổi',
            # "năm mười tám tuổi" là năm người đó 18 tuổi.
            'năm mười tám tuổi tôi đi làm': 'năm 18 tuổi tôi đi làm',
        }
        for spoken, written in cases.items():
            with self.subTest(spoken=spoken):
                self.assertEqual(self.digits(spoken), written)

    def test_birth_years_and_document_numbers(self):
        self.assertEqual(self.digits('nam sinh năm một nghìn chín trăm bảy mươi thì khi nào nghỉ hưu'),
                         'nam sinh năm 1970 thì khi nào nghỉ hưu')
        self.assertEqual(self.digits('từ năm hai nghìn không trăm hai mươi sáu'), 'từ năm 2026')
        self.assertEqual(self.digits('nghị định một trăm năm mươi tám'), 'nghị định 158')
        self.assertEqual(self.digits('nghị định một trăm lẻ năm'), 'nghị định 105')

    def test_money(self):
        cases = {
            'lương tôi tám triệu rưỡi thì đóng bao nhiêu': 'lương tôi 8,5 triệu thì đóng bao nhiêu',
            'bình quân lương mười triệu': 'bình quân lương 10 triệu',
            'lương tám triệu năm trăm nghìn': 'lương 8.500.000',
            'lương tám triệu năm trăm': 'lương 8.500.000',
            'lương mười hai triệu hai': 'lương 12,2 triệu',
            'đóng tám phần trăm': 'đóng 8%',
        }
        for spoken, written in cases.items():
            with self.subTest(spoken=spoken):
                self.assertEqual(self.digits(spoken), written)

    def test_unit_after_number_is_not_read_as_five(self):
        # "năm" ngay sau một số là đơn vị năm, không phải chữ số 5 (rà soát 29/11).
        cases = {
            'tôi đóng hai năm năm tháng': 'tôi đóng 2 năm 5 tháng',
            'mười năm năm tháng': '10 năm 5 tháng',
            'đóng hai mươi năm năm tháng thì được bao nhiêu': 'đóng 20 năm 5 tháng thì được bao nhiêu',
        }
        for spoken, written in cases.items():
            with self.subTest(spoken=spoken):
                self.assertEqual(self.digits(spoken), written)

    def test_colloquial_tail_after_million(self):
        cases = {
            'lương tám triệu tư': 'lương 8,4 triệu',
            'lương năm triệu mốt thì được bao nhiêu': 'lương 5,1 triệu thì được bao nhiêu',
            'lương bảy triệu năm': 'lương 7,5 triệu',
            'lương bảy triệu năm thì đóng bao nhiêu': 'lương 7,5 triệu thì đóng bao nhiêu',
            # "năm nay" không phải phần lẻ của lương.
            'lương mười triệu năm nay': 'lương 10 triệu năm nay',
        }
        for spoken, written in cases.items():
            with self.subTest(spoken=spoken):
                self.assertEqual(self.digits(spoken), written)

    def test_years_with_zero_hundreds(self):
        self.assertEqual(self.digits('từ năm hai nghìn không trăm linh tám'), 'từ năm 2008')
        self.assertEqual(self.digits('đóng từ hai nghìn lẻ năm'), 'đóng từ 2005')

    def test_words_that_are_not_numbers_stay(self):
        for text in ('bảo hiểm xã hội một lần', 'năm nay tôi nghỉ việc', 'tháng tư năm nay', 'có không',
                     'con thứ hai', 'một mình tôi nuôi con', 'hai vợ chồng', 'năm ngoái', 'mấy năm',
                     # "một năm" là "mỗi năm"; "1 năm" bị bộ đọc năm đóng hiểu là đã đóng 1 năm.
                     'nghỉ ốm tối đa bao nhiêu ngày một năm', 'lương 30 triệu một tháng',
                     'sinh ba ngày 1/11/2026', 'sinh con thứ hai ngày 30/6/2026'):
            with self.subTest(text=text):
                self.assertEqual(self.digits(text), text)

    def test_transcribe_sends_digits_to_rag(self):
        from unittest.mock import patch
        from pc_ai import PCAI
        from asr import Transcript
        import io, wave
        out = io.BytesIO()
        with wave.open(out, 'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(b'\x01\x00' * 1600)
        heard = 'bê hát tê en đóng bốn năm được mấy tháng'
        with patch('pc_ai.recognize', return_value=Transcript(heard, -.2, .01, False)):
            result = PCAI(object(), 'unused').transcribe(out.getvalue())
        self.assertEqual(result['text'], 'bảo hiểm thất nghiệp đóng 4 năm được mấy tháng')
