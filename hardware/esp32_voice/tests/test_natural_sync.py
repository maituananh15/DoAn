import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

class NaturalTests(unittest.TestCase):
    def test_reject_runaway_audio(self):
        from clear_tts import validate_audio
        with self.assertRaises(ValueError):
            validate_audio(np.ones(24000*32), 'tự nguyện tham gia được lựa chọn mức đóng')
    def test_scroll_visits_every_line(self):
        from speech_timing import scroll_cues
        from display import wrap_lines
        text = 'Người lao động tham gia bảo hiểm xã hội tự nguyện được lựa chọn mức đóng phù hợp với thu nhập của mình.'
        cues = scroll_cues(text, list(np.arange(len(text.split()))*.3))
        self.assertEqual(len(cues), max(1,len(wrap_lines(text))-3))
        self.assertEqual(cues[0][0], 0)
        self.assertEqual(sorted(t for t,_ in cues), [t for t,_ in cues])

    def test_bad_audio_retried_whole_not_trimmed(self):
        from clear_tts import configure_inference
        from unittest.mock import Mock
        good=np.full(24000*2,.1,dtype=np.float32)
        inference=Mock(side_effect=[{'wav':np.full(24000*32,.1)}, {'wav':good}])
        result=configure_inference(inference)(text='tự nguyện tham gia được lựa chọn mức đóng')
        from voice_eq import dehiss
        # Lấy nguyên bản sinh lần hai (không cắt bớt), chỉ qua bộ lọc giảm xì.
        np.testing.assert_allclose(result['wav'],dehiss(good,24000),rtol=0,atol=1e-6)
        self.assertEqual(inference.call_count,2)

    def test_cues_are_sent_in_order_during_audio_without_losing_pcm(self):
        from voice_bridge import play_audio
        events=[]
        class Link:
            def command(self,value):events.append((value,None))
            def wait_for(self,*args):pass
            def binary(self,name,data):events.append((name,data))
        pcm=b'\x01\x00'*24000
        cues=[(0,b'a'*1024),(.2,b'b'*1024),(.6,b'c'*1024)]
        play_audio(Link(),pcm,cues=cues)
        self.assertEqual([data for name,data in events if name=='FRAME'],[frame for _,frame in cues])
        self.assertEqual(b''.join(data for name,data in events if name=='PCM'),pcm)
        self.assertEqual(events[0],('FRAME',cues[0][1]))

    def test_alignment_uses_recognized_time_and_rejects_unrelated_speech(self):
        from speech_timing import word_starts
        from types import SimpleNamespace as NS
        class Model:
            def transcribe(self,*args,**kwargs):
                return iter([NS(words=[NS(word='bảo hiểm',start=.4),NS(word='xã hội',start=1.2)])]),None
        starts=word_starts(Model(),b'\x01\x00'*24000,'bảo hiểm xã hội')
        self.assertEqual(starts,[.4,.4,1.2,1.2])
        with self.assertRaises(ValueError):word_starts(Model(),b'\x01\x00'*24000,'một câu hoàn toàn khác với âm thanh')
