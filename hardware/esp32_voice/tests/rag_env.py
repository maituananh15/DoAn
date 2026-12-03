"""Test RAG cần torch/dotenv/fastembed của .runtime/rag-venv; trong .venv (robot) thì bỏ qua, không báo lỗi nạp."""
import importlib.util
import unittest

RAG_LIBRARIES = ('torch', 'dotenv', 'fastembed')


def skip_without_rag_venv():
    missing = [name for name in RAG_LIBRARIES if importlib.util.find_spec(name) is None]
    if missing:
        raise unittest.SkipTest(f'cần .runtime/rag-venv (thiếu {", ".join(missing)}); chạy ./run_tests.sh')
