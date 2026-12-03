"""Bộ test chạy ở hai môi trường: .venv (robot, Python 3.14) và .runtime/rag-venv (RAG, có torch/dotenv).

28/11: 10 test lỗi lặp lại do (1) test_scope_fix tắt log toàn cục khi nạp, (2) test RAG nạp lỗi trong .venv,
(3) test_emily_gateway_store import sai đường dẫn.
"""
import importlib
import logging
import unittest
from pathlib import Path
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent


class RagEnvTests(unittest.TestCase):
    def test_skip_with_clear_message_when_rag_libraries_missing(self):
        from tests.rag_env import skip_without_rag_venv
        real = importlib.util.find_spec
        with patch('importlib.util.find_spec', side_effect=lambda name, *a: None if name == 'torch' else real(name, *a)):
            with self.assertRaises(unittest.SkipTest) as caught:
                skip_without_rag_venv()
        self.assertIn('torch', str(caught.exception))
        self.assertIn('run_tests.sh', str(caught.exception))

    def test_rag_test_files_skip_instead_of_failing_to_import(self):
        for name in ('test_createdb_safety', 'test_rebuild_kb', 'test_post_retrieval_scope', 'test_scope_fix',
                     'test_add_kb_source'):
            source = (TESTS / f'{name}.py').read_text(encoding='utf-8')
            self.assertIn('skip_without_rag_venv()', source, name)

    def test_loading_scope_fix_keeps_logging_on(self):
        try:
            importlib.import_module('tests.test_scope_fix')
        except unittest.SkipTest:
            self.skipTest('cần rag-venv để nạp test_scope_fix')
        self.assertEqual(logging.root.manager.disable, logging.NOTSET)

    def test_gateway_store_imports_helpers_from_tests_package(self):
        source = (TESTS / 'test_emily_gateway_store.py').read_text(encoding='utf-8')
        self.assertIn('from tests.test_emily_gateway import', source)


if __name__ == '__main__':
    unittest.main()
