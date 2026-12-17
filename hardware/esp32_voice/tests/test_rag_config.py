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
    def test_lookup_uses_configured_final_top_k(self):
        import os
        import subprocess
        import sys
        command = ("from adaptive_rag import AdaptiveRAG; "
                   "engine=AdaptiveRAG(None, None, None, None, None, None); "
                   "print(engine.plan('Bảo hiểm xã hội là gì?', 't', history=[]).final_k)")
        out = subprocess.check_output([sys.executable, '-c', command], cwd=ROOT / 'hardware/esp32_voice',
                                      env=dict(os.environ, FINAL_TOP_K='3'), text=True)
        self.assertEqual(out.strip(), '3')

    def test_launcher_model_precedence(self):
        import os
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            voice = root / 'hardware/esp32_voice'
            python = voice / '.runtime/rag-venv/bin/python'
            python.parent.mkdir(parents=True)
            (root / 'rag_system').mkdir()
            launcher = voice / 'run_rag_hybrid.sh'
            shutil.copyfile(ROOT / 'hardware/esp32_voice' / launcher.name, launcher)
            python.write_text('#!/bin/sh\nprintf "%s\\n" "${GEMINI_MODEL:-from-project-config}"\n')
            python.chmod(0o700)
            for override, expected in [('', 'base-test'), ('override-test', 'override-test')]:
                env = {'PATH': os.defpath, 'GEMINI_MODEL': 'base-test', 'ASTROBOT_GEMINI_MODEL': override}
                self.assertEqual(subprocess.check_output(['bash', launcher], env=env, text=True).strip(), expected)
            result = subprocess.check_output(['bash', launcher], env={'PATH': os.defpath}, text=True)
            self.assertEqual(result.strip(), 'from-project-config')

    def test_standalone_generation_uses_same_model_as_config(self):
        import os
        import subprocess
        import sys
        command = """import sys
from types import SimpleNamespace
sys.modules['dotenv'] = SimpleNamespace(load_dotenv=lambda *args: None)
sys.modules['post_retrieval'] = SimpleNamespace(PostRetrievalResult=object)
import config, generation
print(config.GEMINI_MODEL, generation.DEFAULT_LLM_MODEL)
"""
        env = dict(os.environ, GEMINI_API_KEY='offline-test', GEMINI_MODEL='base-test',
                   ASTROBOT_GEMINI_MODEL='override-test')
        out = subprocess.check_output([sys.executable, '-c', command], cwd=RAG, env=env, text=True)
        self.assertEqual(out.strip(), 'override-test override-test')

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
