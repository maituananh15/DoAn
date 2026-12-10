import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class EmilyTests(unittest.TestCase):
    def test_vietnamese_wake_variants_and_unrelated_speech(self):
        from persona import is_wake_phrase
        for phrase in ('Hi Emily!', 'hai e mi ly', 'Hai em mi li.', 'hi emily', 'hai emily'):
            self.assertTrue(is_wake_phrase(phrase),phrase)
        for phrase in ('','hai người lao động','em đi làm','Emily','Bảo ơi','Hey Robot','Hi Emily bảo hiểm xã hội là gì'):
            self.assertFalse(is_wake_phrase(phrase),phrase)

    def test_intro_has_new_name_without_rag(self):
        from pc_ai import PCAI
        service=PCAI(None,'hash')
        with patch('pc_ai.requests.post',side_effect=AssertionError('Không gọi RAG cho tên/lời chào')):
            for text in ('Xin chào Emily','Bạn tên là gì?','Hi Emily'):
                result=service.chat(text)
                self.assertIn('Emily',result['answer'])
                self.assertNotIn('Astrobot',result['answer'])

    def test_no_astrobot_persona(self):
        root=Path(__file__).resolve().parents[3]
        for name in ('rag_system/generation.py','rag_system/rag.py','web_demo/templates/base.html'):
            text=(root/name).read_text(encoding='utf-8')
            # Launcher và bộ sinh dùng cùng tên biến cấu hình.
            text = text.replace('os.getenv("ASTROBOT_GEMINI_MODEL")', 'os.getenv()')
            # Tên cũ chỉ còn được phép trong mẫu nhận lời chào (để "chào Astrobot" vẫn được hiểu).
            lines=[line for line in text.splitlines() if 'astrobot' in line.lower()
                   and 'bạn|ban|' not in line and '"Hello Astrobot"' not in line]
            self.assertEqual(lines,[],name)
            self.assertIn('Emily',text,name)

    def test_low_confidence_does_not_wake(self):
        from pc_ai import PCAI
        service=PCAI(None,'hash')
        service.transcribe=lambda data:{'text':'hai e mi ly','needs_repeat':True}
        self.assertFalse(service.wake(b'ignored')['detected'])
        service.transcribe=lambda data:{'text':'hai e mi ly','needs_repeat':False}
        self.assertTrue(service.wake(b'ignored')['detected'])
