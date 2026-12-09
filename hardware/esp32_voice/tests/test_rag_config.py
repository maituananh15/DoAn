"""Giá trị mặc định trong mã RAG phải khớp cấu hình thật (.env.example), không để tên mô hình cũ."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RAG = ROOT / 'rag_system'


def env_example():
    pairs = {}
    for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            pairs[key.strip()] = value.strip()
    return pairs


class RagConfigDefaultsTests(unittest.TestCase):
    def test_env_example_has_no_secret(self):
        for key, value in env_example().items():
            if 'KEY' in key:
                self.assertEqual(value, '', key)

    def test_config_defaults_match_env_example(self):
        source = (RAG / 'config.py').read_text(encoding='utf-8')
        env = env_example()
        for key in ('DENSE_EMBED_MODEL', 'RERANKER_MODEL', 'GEMINI_MODEL', 'COLLECTION_NAME'):
            match = re.search(rf'os\.getenv\("{key}",\s*"([^"]*)"\)', source)
            self.assertIsNotNone(match, key)
            self.assertEqual(match.group(1), env[key], key)

    def test_no_openai_model_name_left_in_rag_code(self):
        for path in RAG.glob('*.py'):
            self.assertNotIn('gpt-4o', path.read_text(encoding='utf-8'), path.name)


if __name__ == '__main__':
    unittest.main()
