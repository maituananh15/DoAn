import json
import threading
import time
import unittest
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from query_rewriter import rewrite


def fake_llm(content='', *, as_dict=False, error=None):
    result = ({'choices': [{'message': {'content': content}}]} if as_dict else
              SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))]))
    create = Mock(return_value=result, side_effect=error)
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class QueryRewriterTests(unittest.TestCase):
    def test_rewrite_parses_json_and_limits_three(self):
        content = json.dumps({'cau_hoi_doc_lap': ' Nghỉ thai sản? ',
                              'truy_van': ['', 'Nghỉ thai sản?', 'điều kiện', 'thời gian', 'mức hưởng']})
        for as_dict in (False, True):
            with self.subTest(as_dict=as_dict):
                llm = fake_llm(content, as_dict=as_dict)
                levels = []
                @contextmanager
                def thinking(level):
                    levels.append((level, threading.get_ident()))
                    yield
                self.assertEqual(rewrite('nghỉ sinh?', [('hỏi trước', 'đáp trước')], llm, thinking),
                                 ['Nghỉ thai sản?', 'điều kiện', 'thời gian'])
                self.assertEqual(levels[0][0], 'minimal')
                self.assertNotEqual(levels[0][1], threading.get_ident())
                kwargs = llm.chat.completions.create.call_args.kwargs
                self.assertEqual(kwargs['max_tokens'], 300)
                self.assertEqual(kwargs['temperature'], 0.0)
                messages = str(kwargs['messages'])
                self.assertIn('hỏi trước', messages)
                self.assertIn('đáp trước', messages)
                self.assertIn('nghỉ sinh?', messages)

    def test_rewrite_strips_text_around_json(self):
        llm = fake_llm('Đây là JSON:\n```json\n{"cau_hoi_doc_lap": "hỏi", "truy_van": ["tìm"]}\n```')
        self.assertEqual(rewrite('câu hỏi', [], llm, nullcontext), ['hỏi', 'tìm'])

    def test_rewrite_falls_back_on_llm_error(self):
        llm = fake_llm(error=RuntimeError('429'))
        self.assertEqual(rewrite('Còn chồng?', [('Nghỉ thai sản?', 'Sáu tháng.')], llm, nullcontext),
                         ['Nghỉ thai sản? Hỏi tiếp: Còn chồng?'])

    def test_rewrite_falls_back_on_bad_json_without_history(self):
        for content in ('invalid', '[]', '{}', '{"cau_hoi_doc_lap":"", "truy_van":[]}',
                        '{"cau_hoi_doc_lap":42,"truy_van":"abc"}'):
            with self.subTest(content=content):
                self.assertEqual(rewrite('nghỉ đẻ', [], fake_llm(content), nullcontext),
                                 ['nghỉ đẻ (chế độ thai sản)'])

    def test_rewrite_timeout_falls_back(self):
        release = threading.Event()
        finished = threading.Event()
        llm = fake_llm()
        def slow(**kwargs):
            try:
                release.wait(2)
                return None
            finally:
                finished.set()
        llm.chat.completions.create.side_effect = slow
        start = time.monotonic()
        try:
            with patch('query_rewriter.TIMEOUT_S', 0.1):
                self.assertEqual(rewrite('nghỉ đẻ', [], llm, nullcontext),
                                 ['nghỉ đẻ (chế độ thai sản)'])
            self.assertLess(time.monotonic() - start, 0.8)
        finally:
            release.set()
            self.assertTrue(finished.wait(1))
