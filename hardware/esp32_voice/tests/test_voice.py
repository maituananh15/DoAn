import io
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class VoiceTests(unittest.TestCase):
    def test_fragmented_binary_and_following_event(self):
        from protocol import Link
        class Port(io.BytesIO):
            def read(self, n=1):
                return super().read(min(n, 3))
        link = Link(Port(b'MIC 8\n\x00\n\xff\x00abcdARMED\n'))
        self.assertEqual(link.receive(), ('MIC', b'\x00\n\xff\x00abcd'))
        self.assertEqual(link.receive(), ('ARMED', b''))

    def test_reject_malformed_sizes_before_read(self):
        from protocol import Link, ProtocolError
        for line in [b'MIC 99999999\n', b'AUDIO 3\n', b'AUDIO -2\n', b'MIC nope\n']:
            with self.subTest(line=line), self.assertRaises(ProtocolError):
                Link(io.BytesIO(line)).receive()

    def test_truncated_packet_times_out(self):
        from protocol import read_exact
        with self.assertRaises(TimeoutError):
            read_exact(io.BytesIO(b'ab'), 4, timeout=0.01)

    def test_ack_does_not_discard_captured_audio(self):
        from protocol import Link
        link = Link(io.BytesIO(b'AUDIO 4\n1234FRAME_OK\n'))
        link.wait_for('FRAME_OK', timeout=0.1)
        self.assertEqual(link.receive(), ('AUDIO', b'1234'))

    def test_playback_is_chunked_and_quiet_for_long_answers(self):
        import numpy as np
        from voice_bridge import prepare_audio, play_audio
        pcm = np.full(24000 * 12, 30000, dtype='<i2').tobytes()
        result = prepare_audio(pcm)
        self.assertEqual(len(result), len(pcm))
        self.assertLessEqual(np.abs(np.frombuffer(result, dtype='<i2')).max(), 1200)
        class Link:
            def __init__(self): self.commands=[]; self.blocks=[]
            def command(self, line): self.commands.append(line)
            def wait_for(self, *args, **kwargs): pass
            def binary(self, name, data): self.blocks.append((name, data))
        link = Link()
        play_audio(link, result)
        self.assertEqual(link.commands, ['PLAY_BEGIN 24000', 'PLAY_END'])
        self.assertEqual(b''.join(data for _, data in link.blocks), result)
        self.assertTrue(all(len(data) <= 1024 and len(data) % 2 == 0 for _, data in link.blocks))

    def test_tts_rejects_odd_pcm(self):
        from voice_bridge import prepare_audio
        with self.assertRaises(ValueError): prepare_audio(b'123')

    def test_unicode_oled(self):
        from display import render_pages
        pages = render_pages('Astrobot', 'Xin chào! Tôi là trợ lý bảo hiểm xã hội. ' * 8)
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(p) == 1024 and any(p) for p in pages))

    def test_api_requires_answer_and_rejects_http_error(self):
        from voice_bridge import ask_ai
        class Response:
            def raise_for_status(self): pass
            def json(self): return {'answer': '  '}
        class Session:
            def post(self, *args, **kwargs): return Response()
        with self.assertRaises(ValueError): ask_ai(Session(), 'http://test/api/chat', 'Xin chào')
        class Failed(Response):
            def raise_for_status(self): raise RuntimeError('HTTP 500')
        class BadSession:
            def post(self, *args, **kwargs): return Failed()
        with self.assertRaises(RuntimeError): ask_ai(BadSession(), 'http://test/api/chat', 'Xin chào')

    def test_speech_chunks_keep_all_words_without_oversized_sentences(self):
        from voice_bridge import speech_chunks
        text = 'Xin chào. ' + 'Người lao động được hưởng chế độ thai sản theo quy định. ' * 10
        chunks = speech_chunks(text, max_chars=150)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 150 for c in chunks))
        self.assertEqual(' '.join(' '.join(chunks).split()), ' '.join(text.split()))

    def test_default_chunks_fit_one_breath(self):
        from voice_bridge import speech_chunks
        text = ('Lao động nam đang đóng bảo hiểm xã hội khi vợ sinh con được nghỉ từ năm ngày đến mười bốn ngày '
                'làm việc tùy từng trường hợp và thời gian nghỉ phải thực hiện trong khoảng sáu mươi ngày đầu kể từ ngày vợ sinh con.')
        chunks = speech_chunks(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 120 for c in chunks), chunks)
        self.assertEqual(' '.join(' '.join(chunks).split()), ' '.join(text.split()))

    def test_tiny_last_chunk_is_joined_to_the_previous_one(self):
        from voice_bridge import speech_chunks
        text = ('Lao động nữ sinh con được nghỉ thai sản tổng cộng sáu tháng. Thời gian nghỉ trước khi sinh tối đa không quá hai tháng. '
                'Trường hợp sinh đôi trở lên thì tính từ con thứ hai trở đi cứ mỗi con được nghỉ thêm một tháng. '
                'Quy định này căn cứ theo Bộ luật Lao động 2019 và tài liệu dự thảo Luật Bảo hiểm xã hội năm 2014.')
        chunks = speech_chunks(text)
        self.assertTrue(all(len(c) >= 30 for c in chunks), [len(c) for c in chunks])
        self.assertTrue(chunks[-1].endswith('năm hai nghìn không trăm mười bốn.'), chunks[-1])

    def test_document_label_stays_with_its_number(self):
        from voice_bridge import speech_chunks
        chunks = speech_chunks('Căn cứ: Luật Bảo hiểm xã hội năm 2024 và Nghị định 158 năm 2025. '
                               'Năm 2026, tuổi nghỉ hưu là sáu mươi mốt tuổi sáu tháng đối với nam.')
        for chunk in chunks[:-1]:
            self.assertNotRegex(chunk.lower(), r'(nghị|nghị định|điều|khoản|luật|thông|thông tư)$', chunks)
        self.assertTrue(any('Nghị định một trăm năm mươi tám' in c for c in chunks), chunks)

    def test_prefetch_next_sentence_while_first_is_playing(self):
        import threading
        from unittest.mock import patch
        from voice_bridge import speak_answer
        second_started = threading.Event()
        calls = []
        played = []
        def fetch(session, url, text, **kwargs):
            calls.append(text)
            if len(calls) == 2:
                second_started.set()
            return b'\x01\x00' * 100
        def play(link, audio, answer=''):
            if not played:
                self.assertTrue(second_started.wait(2), 'Câu kế tiếp chưa được tạo trong lúc phát câu đầu')
            played.append((audio, answer))
        class Link:
            def command(self, value): pass
            def wait_for(self, *args, **kwargs): pass
        with patch('voice_bridge.fetch_tts', side_effect=fetch), patch('voice_bridge.play_audio', side_effect=play):
            speak_answer(Link(), object(), 'http://test', 'Một câu trả lời rất dài. ' * 25)
        self.assertGreater(len(played), 1)
        self.assertEqual([text for _, text in played], calls)
        self.assertTrue(all(audio == b'\x01\x00' * 100 for audio, _ in played))

    def test_tts_failure_before_first_audio_does_not_start_speaker(self):
        from unittest.mock import patch
        import requests
        from voice_bridge import speak_answer
        with patch('voice_bridge.fetch_tts', side_effect=requests.Timeout), patch('voice_bridge.play_audio') as play:
            with self.assertRaises(requests.Timeout):
                speak_answer(object(), object(), 'http://test', 'Xin chào.')
            play.assert_not_called()

    def test_worker_timeout_is_not_mistaken_for_still_generating(self):
        from unittest.mock import patch
        from voice_bridge import speak_answer
        class Link:
            def command(self, value):
                raise AssertionError('TTS đã lỗi, không được chờ vô hạn bằng PING')
        with patch('voice_bridge.fetch_tts', side_effect=TimeoutError('worker failed')):
            with self.assertRaises(TimeoutError):
                speak_answer(Link(), object(), 'http://test', 'Xin chào.')


if __name__ == '__main__': unittest.main()

class AITimeoutTests(unittest.TestCase):
    def test_ai_request_has_finite_response_timeout(self):
        from voice_bridge import ask_ai
        from unittest.mock import Mock
        session=Mock()
        session.post.return_value.json.return_value={'answer':'Xin chào.'}
        self.assertEqual(ask_ai(session,'http://test','Chào'),'Xin chào.')
        self.assertEqual(session.post.call_args.kwargs['timeout'],(5,45))
