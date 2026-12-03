import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


class AudioLevelTests(unittest.TestCase):
    def test_quiet_speech_tail_is_lifted_without_raising_peak_limit(self):
        from voice_bridge import prepare_audio
        wave=np.sin(np.arange(24000)*2*np.pi*220/24000)
        raw=np.concatenate((wave*10000,wave*1800)).astype('<i2')
        processed=np.frombuffer(prepare_audio(raw.tobytes()),dtype='<i2').astype(float)
        old_tail=raw[30000:42000].astype(float)*1200/np.abs(raw).max()
        self.assertGreater(np.sqrt(np.mean(processed[30000:42000]**2)),np.sqrt(np.mean(old_tail**2))*1.5)
        self.assertLessEqual(np.abs(processed).max(),1200)
        self.assertEqual(len(processed),len(raw))

    def test_silence_and_tiny_noise_are_not_boosted(self):
        from voice_bridge import prepare_audio
        raw=np.tile(np.array([-10,10],dtype='<i2'),24000)
        processed=np.frombuffer(prepare_audio(raw.tobytes()),dtype='<i2')
        self.assertLessEqual(np.abs(processed).max(),10)
        self.assertFalse(any(np.frombuffer(prepare_audio(bytes(48000)),dtype='<i2')))


class NoHardClipTests(unittest.TestCase):
    def test_lifted_block_with_a_sharp_peak_is_not_flattened(self):
        from voice_bridge import prepare_audio
        quiet=(np.sin(np.arange(24000)*2*np.pi*220/24000)*1500).astype(float)
        quiet[12000:12048]=np.sin(np.arange(48)*2*np.pi*1000/24000)*10000  # tiếng bật ngắn: trước đây bị nâng rồi cắt phẳng
        processed=np.frombuffer(prepare_audio(quiet.astype('<i2').tobytes()),dtype='<i2').astype(float)
        self.assertLessEqual(np.abs(processed).max(),1200)
        self.assertLessEqual(int(np.sum(np.abs(processed)>=1199)),4)

    def test_breath_level_noise_is_not_amplified(self):
        from voice_bridge import prepare_audio
        rng=np.random.default_rng(0)
        speech=np.sin(np.arange(24000)*2*np.pi*220/24000)*10000
        breath=rng.normal(0,420,24000)   # ~-28 dB so với lời nói, kiểu tiếng hơi/xì
        raw=np.concatenate((speech,breath)).astype('<i2')
        processed=np.frombuffer(prepare_audio(raw.tobytes()),dtype='<i2').astype(float)
        linear=raw[30000:42000].astype(float)*1200/np.abs(raw).max()
        self.assertLess(np.sqrt(np.mean(processed[30000:42000]**2)),np.sqrt(np.mean(linear**2))*1.15)
