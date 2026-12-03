"""Kiểm tra truy xuất bằng engine giả, không nạp backend hay mô hình."""
import ast
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from adaptive_rag import K_BY_KIND
from query_router import classify, expand_terms
from question_text import clean_question


class RetrievePayloadTests(unittest.TestCase):
    def retrieve(self, engine, text):
        from retrieve_api import retrieve_payload
        return retrieve_payload(engine, text)

    def test_chunks_giu_thu_tu_payload_va_rerank_score(self):
        engine = Mock()
        engine._retrieve.return_value = SimpleNamespace(chunks=[
            SimpleNamespace(original=SimpleNamespace(
                dieu='Điều 66. Mức hưởng', source_file='41.docx', rerank_score=.4)),
            {'original': {'payload': {'dieu': 'Điều 67. Trợ cấp',
                                      'source_file': 'khac.docx'}, 'rerank_score': .9}},
            {'payload': {'dieu': 'Điều 1. Khác', 'source_file': 'a.docx'},
             'rerank_score': -.2},
        ])
        text = '  Lương hưu là gì?  '
        result = self.retrieve(engine, text)
        cleaned = clean_question(text)
        kind = classify(cleaned, False)
        self.assertEqual(result, {'question': cleaned, 'kind': kind, 'chunks': [
            {'dieu': 'Điều 66. Mức hưởng', 'file': '41.docx', 'score': .4},
            {'dieu': 'Điều 67. Trợ cấp', 'file': 'khac.docx', 'score': .9},
            {'dieu': 'Điều 1. Khác', 'file': 'a.docx', 'score': -.2},
        ]})
        engine._retrieve.assert_called_once_with([expand_terms(cleaned)], K_BY_KIND[kind])

    def test_khong_co_chunk(self):
        for found in (None, SimpleNamespace(chunks=[])):
            with self.subTest(found=found):
                engine = SimpleNamespace(_retrieve=lambda *args: found)
                self.assertEqual(self.retrieve(engine, 'Hỏi?')['chunks'], [])

    def test_cau_khong_dau_duoc_lam_sach_truoc_khi_truy_xuat(self):
        engine = Mock()
        engine._retrieve.return_value = None
        text = '  toi dong bhxh 20 nam   duoc bao nhieu  '
        cleaned = clean_question(text)
        self.assertNotEqual(cleaned, ' '.join(text.split()))
        result = self.retrieve(engine, text)
        self.assertEqual(result['question'], cleaned)
        self.assertEqual(result['kind'], classify(cleaned, False))
        engine._retrieve.assert_called_once_with(
            [expand_terms(cleaned)], K_BY_KIND[result['kind']])


class RetrieveHandlerTests(unittest.TestCase):
    def setUp(self):
        # Chỉ biên dịch class: import rag_hybrid sẽ nạp mô hình và mở server.
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'rag_hybrid.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                    and n.name == 'AdaptiveHandler')
        self.semaphore = threading.Semaphore(1)
        self.calls = []

        def retrieve(queries, final_k):
            self.assertFalse(self.semaphore.acquire(blocking=False))
            self.calls.append((queries, final_k))
            return None

        rag = SimpleNamespace(RAGHandler=object, LOCAL_RAG_SEMAPHORE=self.semaphore, log=Mock())
        self.engine = SimpleNamespace(_retrieve=retrieve)
        namespace = {'rag': rag, 'json': json, 'engine': self.engine}
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<handler>', 'exec'), namespace)
        self.handler = object.__new__(namespace['AdaptiveHandler'])
        self.handler._send_json = Mock()

    def request(self, body):
        raw = json.dumps(body).encode('utf-8')
        self.handler.path = '/api/retrieve'
        self.handler.headers = {'Content-Length': str(len(raw))}
        self.handler.rfile = io.BytesIO(raw)
        self.handler.do_POST()

    def test_retrieve_duoi_semaphore_va_tra_json(self):
        self.request({'text': 'Lương hưu là gì?'})
        self.assertEqual(len(self.calls), 1)
        self.handler._send_json.assert_called_once_with({
            'question': 'Lương hưu là gì?', 'kind': 'lookup', 'chunks': []})
        self.assertTrue(self.semaphore.acquire(blocking=False))
        self.semaphore.release()

    def test_thieu_text_tra_400(self):
        for body in ({}, {'text': ''}, {'text': '  '}, {'text': None}, {'text': 12}, []):
            with self.subTest(body=body):
                self.handler._send_json.reset_mock()
                self.request(body)
                self.assertEqual(self.calls, [])
                self.handler._send_json.assert_called_once_with(
                    {'success': False, 'error': 'Thiếu text'}, status=400)

    def test_loi_engine_tra_500_va_nha_semaphore(self):
        def fail(*args):
            raise RuntimeError('Lỗi truy xuất')

        self.engine._retrieve = fail
        self.request({'text': 'Hỏi?'})
        self.handler._send_json.assert_called_once_with(
            {'success': False, 'error': 'Lỗi truy xuất'}, status=500)
        self.assertTrue(self.semaphore.acquire(blocking=False))
        self.semaphore.release()


if __name__ == '__main__':
    unittest.main()
