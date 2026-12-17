"""Lời nhắc gửi Gemini có ngày hôm nay, để câu "năm nay", "tháng sau" tính đúng mốc."""
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tests.rag_env import skip_without_rag_venv

ROOT = Path(__file__).resolve().parents[3]


class TodayInPromptTests(unittest.TestCase):
    def setUp(self):
        skip_without_rag_venv()
        sys.path.insert(0, str(ROOT / 'rag_system'))
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    def test_user_message_states_today(self):
        import generation
        import adaptive_prompt
        with patch.object(generation, 'GENERATION_PROMPT_TEMPLATE', adaptive_prompt.USER_TEMPLATE), \
                patch.object(generation, 'today', return_value=date(2026, 12, 10)):
            messages = generation.build_messages('Tuổi nghỉ hưu năm nay?', 'NGỮ CẢNH', use_cot=False)
        self.assertIn('Hôm nay là ngày 10/12/2026.', messages[-1]['content'])
        self.assertIn('NGỮ CẢNH', messages[-1]['content'])

    def test_default_template_still_formats(self):
        import generation
        messages = generation.build_messages('Câu hỏi', 'Ngữ cảnh', use_cot=False)
        self.assertIn('Câu hỏi', messages[-1]['content'])


if __name__ == '__main__':
    unittest.main()
