import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SR = 24000


def tone(freq, seconds=0.5, amplitude=0.5):
    return (np.sin(2 * np.pi * freq * np.arange(int(seconds * SR)) / SR) * amplitude).astype(np.float32)


def level_db(x):
    x = x[len(x) // 4:]  # bỏ phần khởi động của bộ lọc
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)))


class DehissTests(unittest.TestCase):
    def test_hiss_band_is_reduced_about_six_db(self):
        from voice_eq import dehiss
        for freq in (9000, 10500):
            drop = level_db(tone(freq)) - level_db(dehiss(tone(freq), SR))
            self.assertTrue(5.0 <= drop <= 7.0, (freq, drop))

    def test_voice_band_is_untouched(self):
        from voice_eq import dehiss
        for freq in (200, 1000, 2500):
            change = abs(level_db(tone(freq)) - level_db(dehiss(tone(freq), SR)))
            self.assertLess(change, 0.5, (freq, change))

    def test_shape_and_type_are_kept(self):
        from voice_eq import dehiss
        out = dehiss(tone(1000), SR)
        self.assertEqual((out.shape, out.dtype), ((SR // 2,), np.float32))
        self.assertTrue(np.isfinite(out).all())


class TtsAdapterTests(unittest.TestCase):
    def test_generated_speech_is_dehissed_before_returning(self):
        from clear_tts import configure_inference
        noisy = np.concatenate([tone(1000, 1.0, .3) + tone(10000, 1.0, .1)] * 3)
        clearer = configure_inference(lambda **kwargs: {'wav': noisy.copy()})
        out = np.asarray(clearer(text='Một hai ba bốn năm sáu bảy tám.')['wav'], dtype=np.float32)
        hiss_before = level_db(noisy - tone(1000, 3.0, .3))
        hiss_after = level_db(out - tone(1000, 3.0, .3))
        self.assertGreater(hiss_before - hiss_after, 4.0)


if __name__ == '__main__':
    unittest.main()
