"""Gửi qua serializer google-genai thật đến transport trong bộ nhớ (rag-venv)."""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    HAS_SDK = importlib.util.find_spec('google.genai') is not None
except ModuleNotFoundError:
    HAS_SDK = False


@unittest.skipUnless(HAS_SDK, 'google-genai nằm trong rag-venv')
class SDKTests(unittest.TestCase):
    def structured_client(self, send, wrap=lambda client: client):
        import httpx
        from google import genai
        from google.genai import types
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[3]), *sys.path]):
            from rag_system.gemini_client import GeminiClient
        raw = genai.Client(api_key='offline-test', http_options=types.HttpOptions(
            client_args={'transport': httpx.MockTransport(send)}))
        self.addCleanup(raw.close)
        with patch.object(genai, 'Client', return_value=wrap(raw)):
            return GeminiClient('offline-test', 'offline-model')

    def test_extraction_respects_service_minimum_deadline_and_local_timeout(self):
        import httpx
        from complete_stream import CompleteClient
        from legal_calc.extract import extract_turn

        def send(request):
            self.assertEqual(request.extensions['timeout']['read'], 6.0)
            if int(request.headers['X-Server-Timeout']) < 10:
                return httpx.Response(400, json={'error': {'code': 400, 'status': 'INVALID_ARGUMENT',
                    'message': 'Manually set deadline 6s is too short. Minimum allowed deadline is 10s.'}})
            data = {'bai_toan': 'none', 'chu_the': 'self', 'du_kien': [], 'truy_van': ['Hồ sơ']}
            return httpx.Response(200, json={'candidates': [{'finishReason': 'STOP', 'content': {
                'role': 'model', 'parts': [{'text': json.dumps(data)}]}}]})

        client = self.structured_client(send, lambda raw: CompleteClient(raw, 'on'))
        self.assertEqual(extract_turn('Hồ sơ gồm giấy tờ gì?', client, history=[]).status, 'none')

    def test_r3_19_wrapped_client_honors_six_second_timeout(self):
        import httpx
        from complete_stream import CompleteClient
        from key_fallback import KeyFallbackClient, MinuteRetryClient
        from legal_calc.extract import extract_turn
        timeouts = []

        def send(request):
            timeouts.append(request.extensions['timeout'])
            data = {'bai_toan': 'none', 'chu_the': 'self', 'du_kien': {}}
            return httpx.Response(200, json={'candidates': [{'finishReason': 'STOP', 'content': {
                'role': 'model', 'parts': [{'text': json.dumps(data)}]}}]})

        for wrap in (lambda raw: raw, lambda raw: MinuteRetryClient(KeyFallbackClient(CompleteClient(raw)))):
            result = extract_turn('Hồ sơ gồm những gì?', self.structured_client(send, wrap))
            self.assertEqual(result.status, 'none')
        self.assertEqual([t['read'] for t in timeouts], [6.0, 6.0])

    def test_r3_20_no_new_post_after_extraction_expired(self):
        from threading import Event
        from types import SimpleNamespace
        import httpx
        from complete_stream import CompleteClient
        from key_fallback import KeyFallbackClient, MinuteRetryClient
        from legal_calc.extract import extract_turn
        calls, release, finished = [], Event(), Event()

        def send(request):
            calls.append(request.method)
            return httpx.Response(429, json={'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED',
                                                       'message': 'free_tier quota per minute'}})

        client = self.structured_client(send, lambda raw: MinuteRetryClient(
            KeyFallbackClient(CompleteClient(raw)), sleep=lambda _: release.wait(3)))

        def generate(**kwargs):
            try:
                return client.generate_structured(**kwargs)
            finally:
                finished.set()

        try:
            result = extract_turn('Hồ sơ gồm những gì?', SimpleNamespace(generate_structured=generate), timeout=0.3)
            self.assertEqual(result.status, 'extract_error')
            self.assertEqual(calls, ['POST'])
        finally:
            release.set()
        self.assertTrue(finished.wait(3))
        self.assertEqual(calls, ['POST'])

    def test_real_sdk_posts_schema_and_rotates_keys_on_quota(self):
        import httpx
        from google import genai
        from google.genai import types
        from complete_stream import CompleteClient
        from key_fallback import KeyFallbackClient, MinuteRetryClient
        from legal_calc.extract import extract_turn
        from legal_calc.extract_schema import EXTRACTION_SCHEMA
        with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[3]), *sys.path]):
            from rag_system.gemini_client import GeminiClient

        calls = []

        def send(request):
            self.assertEqual(request.method, 'POST')
            self.assertTrue(request.url.path.endswith(':generateContent'))
            body = json.loads(request.content)
            cfg = body['generationConfig']
            self.assertEqual(cfg['responseMimeType'], 'application/json')
            self.assertEqual(cfg['responseJsonSchema'], EXTRACTION_SCHEMA)
            self.assertEqual(cfg['maxOutputTokens'], 1600)
            self.assertIn('systemInstruction', body)
            calls.append(body)
            if len(calls) == 1:
                return httpx.Response(429, json={'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED',
                                                           'message': 'free_tier quota per day'}})
            data = {'bai_toan': 'retirement_age', 'chu_the': 'self', 'du_kien': {
                'as_of': {'gia_tri': '2026', 'trich_dan': 'năm 2026'},
                'sex': {'gia_tri': 'female', 'trich_dan': 'Nữ'}}}
            return httpx.Response(200, json={'candidates': [{'finishReason': 'STOP', 'content': {
                'role': 'model', 'parts': [{'text': json.dumps(data)}]}}]})

        def offline_client():
            client = genai.Client(api_key='offline-test', http_options=types.HttpOptions(
                client_args={'transport': httpx.MockTransport(send)}))
            self.addCleanup(client.close)
            return CompleteClient(client)

        wrapped = MinuteRetryClient(KeyFallbackClient(offline_client(), offline_client()))
        with patch('rag_system.gemini_client.genai.Client', return_value=wrapped):
            llm = GeminiClient('offline-test', 'gemini-flash')
        result = extract_turn('Nữ nghỉ hưu năm 2026 bao nhiêu tuổi?', llm)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result.status, 'ok')
        self.assertEqual(calls[0], calls[1])
