import io
import struct
import sys
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, call, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pc_ai import BackendError, make_server, pcm_wav


class FakeService:
    pcm = b'\x01\x00\xff\x7f\x00\x80' * 80

    def __init__(self):
        self.received = []
        self.detected = True
        self.filler_audio = None

    def status(self):
        return {'tts_ready': True, 'rag_ready': True}

    def wake(self, data):
        self.received.append(('wake', data))
        return {'detected': self.detected, 'text': 'Hi Emily'}

    def transcribe(self, data):
        self.received.append(('transcribe', data))
        return {'text': 'Hoi BHXH', 'needs_repeat': False, 'language': 'vi'}

    def chat(self, text):
        self.received.append(('chat', text))
        return {'answer': 'Tra loi.', 'chunks': ['Tra loi.'],
                'sources': [{'id': 'source-1'}], 'question': text}

    def speak(self, text):
        self.received.append(('speak', text))
        return pcm_wav(self.pcm)

    def filler(self):
        return self.filler_audio


class AIClientHTTPTests(unittest.TestCase):
    def setUp(self):
        from ai_client import AIClient
        self.service = FakeService()
        self.server = make_server(self.service, port=0)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={'poll_interval': 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.session = requests.Session()
        self.addCleanup(self.session.close)
        self.responses = []
        self.session.hooks['response'].append(self.record_response)
        self.client = AIClient(
            f'http://127.0.0.1:{self.server.server_port}/',
            session=self.session,
        )

    def record_response(self, response, **kwargs):
        self.responses.append(response)

    def stop_server(self):
        if self.thread.is_alive():
            self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())

    def test_round_trip(self):
        pcm = b'\x34\x12\xcc\xed' * 800
        self.assertIs(self.client.confirm_wake(pcm), True)
        self.service.detected = False
        self.assertIs(self.client.confirm_wake(pcm), False)
        transcript = self.client.transcribe(pcm)
        self.assertIn('elapsed_seconds', transcript)
        transcript.pop('elapsed_seconds')
        self.assertEqual(transcript, {
            'text': 'Hoi BHXH', 'needs_repeat': False, 'language': 'vi',
        })
        for operation, data in self.service.received:
            self.assertIn(operation, ('wake', 'transcribe'))
            with wave.open(io.BytesIO(data), 'rb') as audio:
                self.assertEqual(
                    (audio.getframerate(), audio.getnchannels(),
                     audio.getsampwidth(), audio.getcomptype()),
                    (16000, 1, 2, 'NONE'),
                )
                self.assertEqual(audio.readframes(audio.getnframes()), pcm)
        self.assertEqual(len(self.service.received), 3)
        self.assertTrue(all(r.request.headers['Content-Type'] == 'audio/wav'
                            for r in self.responses))
        answer = self.client.chat('Hoi BHXH')
        self.assertIn('elapsed_seconds', answer)
        answer.pop('elapsed_seconds')
        self.assertEqual(answer, {
            'answer': 'Tra loi.', 'chunks': ['Tra loi.'],
            'sources': [{'id': 'source-1'}], 'question': 'Hoi BHXH',
        })
        self.assertEqual(self.client.tts('Xin chao.'), self.service.pcm)
        self.assertEqual(self.service.received[-2:],
                         [('chat', 'Hoi BHXH'), ('speak', 'Xin chao.')])
        self.assertIsNone(self.client.filler())
        self.service.filler_audio = pcm_wav(self.service.pcm)
        self.assertEqual(self.client.filler(), self.service.pcm)

    def test_ai_busy_and_down(self):
        from ai_client import AIUnavailable
        chat = self.server.locks['/api/chat']
        with chat, chat, patch('ai_client.time.sleep') as sleep:
            with self.assertRaises(AIUnavailable) as caught:
                self.client.chat('Hoi BHXH')
        self.assertEqual([r.status_code for r in self.responses], [429] * 3)
        self.assertEqual(str(caught.exception), self.responses[-1].json()['error'])
        self.assertEqual(sleep.call_args_list, [call(0.5), call(0.5)])
        self.assertEqual(self.service.received, [])
        self.stop_server()
        with self.assertRaises(AIUnavailable) as caught:
            self.client.chat('Hoi BHXH')
        self.assertEqual(str(caught.exception),
                         'D\u1ecbch v\u1ee5 AI ch\u01b0a ph\u1ea3n h\u1ed3i.')

    def test_bad_input(self):
        for method in (self.client.confirm_wake, self.client.transcribe):
            for pcm in (b'', b'\x00', b'\x00\x00\x00'):
                with self.subTest(method=method.__name__, pcm=pcm):
                    with self.assertRaises(ValueError):
                        method(pcm)
        self.assertEqual(self.responses, [])
        for method in (self.client.chat, self.client.tts):
            with self.subTest(method=method.__name__):
                with self.assertRaises(ValueError) as caught:
                    method(' ')
                self.assertEqual(self.responses[-1].status_code, 400)
                self.assertEqual(str(caught.exception),
                                 self.responses[-1].json()['error'])
        self.assertEqual(len(self.responses), 2)

    def test_busy_recovers_after_retry(self):
        self.client.retry_delay = 0.125
        chat = self.server.locks['/api/chat']
        with chat:
            chat.acquire()
            with patch('ai_client.time.sleep',
                       side_effect=lambda delay: chat.release()) as sleep:
                self.assertEqual(self.client.chat('Hoi BHXH')['answer'], 'Tra loi.')
            self.assertEqual([r.status_code for r in self.responses], [429, 200])
            sleep.assert_called_once_with(0.125)

    def test_server_failure_preserves_message(self):
        from ai_client import AIUnavailable
        message = 'D\u1ecbch v\u1ee5 \u0111ang b\u1ea3o tr\u00ec.'
        with patch.object(self.service, 'chat', side_effect=BackendError(message)):
            with self.assertRaises(AIUnavailable) as caught:
                self.client.chat('Hoi BHXH')
        self.assertEqual(str(caught.exception), message)
        self.assertEqual([r.status_code for r in self.responses], [502])



class AIClientTransportTests(unittest.TestCase):
    def test_first_audio_deadline_travels_with_chat(self):
        from ai_client import AIClient
        session = Mock()
        session.request.return_value.status_code = 200
        client = AIClient(session=session, clock=lambda: 0)
        with patch('ai_client.time.time_ns', return_value=100_000_000_000), client.until(8):
            client.chat('Hồ sơ gồm những gì?')
        self.assertEqual(session.request.call_args.kwargs['json'].get('turn_deadline_ns'), 108_000_000_000)

    def setUp(self):
        from ai_client import AIClient
        self.session = Mock(spec=requests.Session)
        self.client = AIClient(session=self.session)

    def response(self, status, data):
        response = requests.Response()
        response.status_code = status
        response._content = data
        return response

    def test_invalid_wav_output_is_rejected(self):
        valid = pcm_wav(FakeService.pcm)
        invalid = [b'bad', valid[:-1], valid[:-2],
                   b'RIFF' + struct.pack('<I', 12) + b'WAVEJUNK'
                   + struct.pack('<I', 0xffffffff)]
        for rate, channels, width, pcm in (
                (16000, 1, 2, FakeService.pcm),
                (24000, 2, 2, FakeService.pcm),
                (24000, 1, 1, FakeService.pcm),
                (24000, 1, 2, b''),
                (24000, 1, 2, b'\x00\x00\x00')):
            out = io.BytesIO()
            with wave.open(out, 'wb') as audio:
                audio.setparams((channels, width, rate, 0, 'NONE', ''))
                audio.writeframes(pcm)
            invalid.append(out.getvalue())
        for data in invalid:
            with self.subTest(size=len(data)):
                self.session.request.return_value = self.response(200, data)
                with self.assertRaises(ValueError):
                    self.client.tts('Xin chao.')
                with self.assertRaises(ValueError):
                    self.client.filler()

    def test_wav_with_metadata_returns_only_pcm(self):
        data = pcm_wav(FakeService.pcm)
        junk = b'JUNK' + struct.pack('<I', 4) + b'test'
        data = (data[:4] + struct.pack('<I', len(data) - 8 + len(junk))
                + data[8:36] + junk + data[36:])
        self.session.request.return_value = self.response(200, data)
        self.assertEqual(self.client.tts('Xin chao.'), FakeService.pcm)


    def test_endpoint_timeouts(self):
        from ai_client import AIClient
        session = Mock(spec=requests.Session)
        client = AIClient(session=session)
        cases = (
            ('confirm_wake', (b'\x00\x00',), 'POST', '/api/wake',
             (5, 30), b'{"detected": true}'),
            ('transcribe', (b'\x00\x00',), 'POST', '/api/transcribe',
             (5, 30), b'{"text": "", "needs_repeat": true}'),
            ('chat', ('Hoi BHXH',), 'POST', '/api/chat',
             (5, 160), b'{"answer": "Tra loi."}'),
            ('tts', ('Xin chao.',), 'POST', '/api/tts',
             (5, 70), pcm_wav(b'\x00\x00')),
            ('filler', (), 'GET', '/api/filler',
             (2, 5), pcm_wav(b'\x00\x00')),
        )
        for method, args, verb, path, timeout, body in cases:
            with self.subTest(method=method):
                session.request.return_value = self.response(200, body)
                getattr(client, method)(*args)
                sent = session.request.call_args
                self.assertEqual(sent.args, (verb, 'http://127.0.0.1:8877' + path))
                self.assertEqual(sent.kwargs['timeout'], timeout)
                if method in ('chat', 'tts'):
                    self.assertEqual(sent.kwargs['json'], {'text': args[0]})
        self.assertEqual(session.request.call_count, len(cases))

    def test_deadline_caps_read_timeout(self):
        from ai_client import AIClient
        session = Mock(spec=requests.Session)
        now = [100.0]
        client = AIClient(session=session, clock=lambda: now[0])
        session.request.return_value = self.response(200, b'{"answer": "Tra loi."}')
        with client.until(40):
            now[0] = 125.0
            client.chat('Hoi')
        self.assertEqual(session.request.call_args.kwargs['timeout'], (5, 15.0))
        client.chat('Hoi')
        self.assertEqual(session.request.call_args.kwargs['timeout'], (5, 160))

    def test_expired_deadline_skips_the_request(self):
        from ai_client import AIClient, AIUnavailable
        session = Mock(spec=requests.Session)
        now = [100.0]
        client = AIClient(session=session, clock=lambda: now[0])
        with client.until(40):
            now[0] = 141.0
            with self.assertRaises(AIUnavailable):
                client.chat('Hoi')
        session.request.assert_not_called()

    def test_transport_errors_and_non_json_errors(self):
        from ai_client import AIClient, AIUnavailable
        session = Mock(spec=requests.Session)
        client = AIClient(session=session, retry_delay=0)
        fallback = 'D\u1ecbch v\u1ee5 AI ch\u01b0a ph\u1ea3n h\u1ed3i.'
        for error in (requests.ConnectionError('private diagnostic'),
                      requests.Timeout('private diagnostic')):
            with self.subTest(error=type(error).__name__):
                session.request.reset_mock()
                session.request.side_effect = error
                with self.assertRaises(AIUnavailable) as caught:
                    client.chat('Hoi BHXH')
                self.assertEqual(str(caught.exception), fallback)
                self.assertEqual(session.request.call_count, 1)
        session.request.side_effect = None
        for status in (500, 502, 503, 429, 403):
            for body in (b'not json', b'{}', b'[]', b'{"error": null}'):
                with self.subTest(status=status, body=body):
                    session.request.reset_mock()
                    session.request.return_value = self.response(status, body)
                    error_type = ValueError if status == 403 else AIUnavailable
                    with self.assertRaises(error_type) as caught:
                        client.chat('Hoi BHXH')
                    self.assertEqual(str(caught.exception), fallback)
                    self.assertEqual(session.request.call_count, 3 if status == 429 else 1)


if __name__ == '__main__':
    unittest.main()
