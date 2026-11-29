import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class SpeechSyncTests(unittest.TestCase):
    def test_natural_segments_preserve_all_words(self):
        from voice_bridge import speech_chunks, tts_text
        from display import render_pages
        text = ('Bảo hiểm xã hội tự nguyện là loại hình bảo hiểm xã hội mà người lao động tự nguyện tham gia, '
                'được lựa chọn mức đóng và phương thức đóng phù hợp với thu nhập của mình để hưởng chế độ hưu trí và tử tuất. '
                'Quy định này được ghi nhận tại khoản 3 Điều 3 Luật Bảo hiểm xã hội 2014.')
        chunks = speech_chunks(text)
        self.assertEqual(' '.join(chunks), tts_text(text))
        self.assertTrue(all(len(chunk) <= 220 for chunk in chunks))
        self.assertTrue(any(len(render_pages('Đang phát', chunk)) > 1 for chunk in chunks))

    def test_page_boundary_does_not_split_common_insurance_word_groups(self):
        from voice_bridge import speech_chunks
        text = ('Bảo hiểm xã hội tự nguyện là loại hình bảo hiểm xã hội mà người lao động tự nguyện tham gia, '
                'được lựa chọn mức đóng và phương thức đóng phù hợp với thu nhập của mình.')
        chunks = speech_chunks(text)
        self.assertFalse(any(chunk.lower().endswith(' với') for chunk in chunks))
        for phrase in ('bảo hiểm xã hội', 'tự nguyện', 'lao động', 'thu nhập', 'phương thức'):
            self.assertEqual(sum(chunk.lower().count(phrase) for chunk in chunks), text.lower().count(phrase), phrase)

    def test_short_lead_in_stays_with_its_sentence(self):
        # Đo trên robot 30/11: đoạn kết thúc bằng "Như vậy," rồi đoạn sau mới đọc tiếp câu, nghe khựng.
        from voice_bridge import speech_chunks
        text = ('Người thứ tư đóng 683.100 đồng cho 1 năm. Từ người thứ năm trở đi đóng 546.480 đồng cho 1 năm. '
                'Như vậy, gia đình bạn có bao nhiêu người cùng tham gia bảo hiểm y tế theo hộ gia đình?')
        chunks = speech_chunks(text)
        for lead in ('Như vậy,',):
            self.assertFalse(any(chunk.endswith(lead) for chunk in chunks), chunks)
        self.assertTrue(any(chunk.startswith('Như vậy, gia đình') for chunk in chunks), chunks)

    def test_citation_is_not_split_between_clause_and_article(self):
        from voice_bridge import speech_chunks
        text = ('Theo khoản 2 Điều 36 Luật Bảo hiểm xã hội số 41/2024/QH15, người tham gia bảo hiểm xã hội tự nguyện '
                'được chọn phương thức đóng một lần cho nhiều năm về sau. Theo khoản 1 Điều 6 Nghị định số '
                '159/2025/NĐ-CP, thời gian đóng một lần không quá 5 năm tương đương 60 tháng một lần.')
        chunks = speech_chunks(text)
        self.assertFalse(any(chunk.endswith('khoản một,') for chunk in chunks), chunks)

    def test_long_audio_keeps_its_single_page_and_displays_before_playback(self):
        from voice_bridge import play_audio
        events = []
        class Link:
            def command(self, value): events.append(('command', value))
            def wait_for(self, value, **kwargs): events.append(('ack', value))
            def binary(self, name, data): events.append((name, data))
        play_audio(Link(), b'\x01\x00' * (24000 * 13), 'Bảo hiểm xã hội tự nguyện.')
        self.assertEqual(sum(name == 'FRAME' for name, _ in events), 1)
        frame = next(i for i, item in enumerate(events) if item[0] == 'FRAME')
        play = events.index(('command', 'PLAY_BEGIN 24000'))
        self.assertLess(frame, play)
        self.assertEqual(events[-1], ('ack', 'DONE'))

    def test_multi_page_text_is_rejected_before_sending_audio(self):
        from voice_bridge import play_audio
        link = Mock()
        with self.assertRaises(ValueError):
            play_audio(link, b'\x01\x00' * 100, 'Người lao động tham gia bảo hiểm xã hội. ' * 8)
        link.command.assert_not_called()
        link.binary.assert_not_called()

    def test_clear_voice_uses_natural_speed_and_closes_unpunctuated_phrase(self):
        from clear_tts import configure_inference
        import numpy as np
        wav = np.full(24000, .1, dtype=np.float32)
        inference = Mock(return_value={'wav': wav})
        configured = configure_inference(inference)
        result = configured(text='Bảo hiểm xã hội', speed=0.95, temperature=0.7, language='vi')
        args = inference.call_args.kwargs
        self.assertEqual(args['text'], 'Bảo hiểm xã hội.')
        self.assertEqual(args['speed'], 1.)
        self.assertEqual(args['temperature'], 0.75)
        self.assertEqual(args['repetition_penalty'], 10.)
        self.assertEqual(args['language'], 'vi')
        from voice_eq import dehiss
        np.testing.assert_allclose(result['wav'], dehiss(wav, 24000), rtol=0, atol=1e-6)
