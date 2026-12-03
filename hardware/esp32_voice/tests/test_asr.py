import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ASRTests(unittest.TestCase):
    def test_dc_only_audio_is_not_sent_to_whisper(self):
        from asr import recognize
        class Model:
            def transcribe(self, *args, **kwargs):
                raise AssertionError('Không nhận dạng tín hiệu DC không có giọng nói')
        result = recognize(Model(), np.full(16000, 200, dtype='<i2').tobytes())
        self.assertTrue(result.needs_repeat)
        self.assertEqual(result.text, '')

    def test_clear_transcript_keeps_original_words_without_dictionary_rewrite(self):
        from asr import recognize
        class Model:
            def transcribe(self, audio, **kwargs):
                self.audio = audio
                self.options = kwargs
                return iter([SimpleNamespace(text='Bạng là ai?', avg_logprob=-0.25, no_speech_prob=0.01)]), None
        model = Model()
        pcm = (np.sin(np.arange(16000) * 0.2) * 1000 + 300).astype('<i2').tobytes()
        result = recognize(model, pcm)
        self.assertEqual(result.text, 'Bạng là ai?')
        self.assertFalse(result.needs_repeat)
        self.assertLess(abs(float(np.mean(model.audio))), 0.001)
        self.assertEqual(model.options['language'], 'vi')
        self.assertEqual(model.options['beam_size'], 5)
        self.assertNotIn('initial_prompt', model.options)

    def test_low_quality_transcript_requests_repeat(self):
        from asr import recognize
        class Model:
            def transcribe(self, *args, **kwargs):
                return iter([SimpleNamespace(text='câu không chắc', avg_logprob=-1.5, no_speech_prob=0.7)]), None
        pcm = np.tile(np.array([-500, 500], dtype='<i2'), 8000).tobytes()
        self.assertTrue(recognize(Model(), pcm).needs_repeat)

    def test_uncertain_audio_does_not_reach_ai(self):
        from asr import Transcript
        from voice_bridge import process_question
        with patch('voice_bridge.recognize', return_value=Transcript('câu chưa rõ', -1.5, 0.7, True)), \
             patch('voice_bridge.show'), patch('voice_bridge.time.sleep'), patch('voice_bridge.ask_ai') as ask:
            process_question(object(), b'\x00\x00', object(), object(), SimpleNamespace(log_text=False))
            ask.assert_not_called()
