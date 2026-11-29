import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SR = 24000


def phrase(seconds, amplitude, freq=220):
    t = np.arange(int(seconds * SR)) / SR
    return (np.sin(2 * np.pi * freq * t) * amplitude).astype(np.float32)


def gap(seconds=0.4):
    return np.zeros(int(seconds * SR), dtype=np.float32)


class CleanReferenceTests(unittest.TestCase):
    def test_phrases_with_clipping_are_dropped_and_level_is_normalised(self):
        from voice_reference import clean_reference
        clipped = np.clip(phrase(1.0, 1.6, 330), -1.0, 1.0)
        audio = np.concatenate([gap(), phrase(1.0, 0.5), gap(), clipped, gap(), phrase(1.2, 0.4, 260), gap()])
        cleaned, report = clean_reference(audio, SR)
        self.assertEqual((report['kept'], report['dropped']), (2, 1))
        self.assertAlmostEqual(float(np.max(np.abs(cleaned))), 10 ** (-3 / 20), places=3)
        self.assertLess(len(cleaned), len(audio) - SR * 0.9)
        self.assertEqual(int(np.sum(np.abs(cleaned) >= 0.99)), 0)

    def test_kept_phrases_are_separated_by_short_silence(self):
        from voice_reference import clean_reference
        audio = np.concatenate([phrase(1.0, 0.5), gap(1.5), phrase(1.0, 0.5)])
        cleaned, report = clean_reference(audio, SR)
        self.assertEqual(report['kept'], 2)
        # Khoảng lặng dài được rút về ~0,25 giây.
        self.assertLess(len(cleaned), int(2.4 * SR))

    def test_all_clipped_reference_is_rejected(self):
        from voice_reference import clean_reference
        with self.assertRaises(ValueError):
            clean_reference(np.clip(phrase(2.0, 2.0), -1, 1), SR)


class DeclipTests(unittest.TestCase):
    def test_short_clipped_runs_are_rebuilt_and_phrase_is_kept(self):
        from voice_reference import clean_reference
        tone = phrase(1.0, 1.05)            # đỉnh vượt 1.0 một chút → mỗi đỉnh bị cắt vài mẫu
        clipped = np.clip(tone, -1.0, 1.0)
        cleaned, report = clean_reference(np.concatenate([gap(), clipped, gap()]), SR)
        self.assertEqual((report['kept'], report['dropped']), (1, 0))
        self.assertGreater(report['repaired_runs'], 0)
        # Phần vá gần với sóng gốc chưa bị cắt (so trên cùng các mẫu).
        from voice_reference import declip
        rebuilt, unrepaired, _ = declip(clipped)
        self.assertFalse(unrepaired.any())
        self.assertLess(float(np.max(np.abs(rebuilt - tone))), 0.02)

    def test_long_clipped_runs_still_drop_the_phrase(self):
        from voice_reference import clean_reference
        long_clip = np.clip(phrase(1.0, 3.0, 50), -1, 1)    # đỉnh phẳng rất dài, không vá được
        _, report = clean_reference(np.concatenate([gap(), phrase(1.0, 0.5), gap(), long_clip, gap()]), SR)
        self.assertEqual(report['dropped'], 1)


if __name__ == '__main__':
    unittest.main()


class QualityReportTests(unittest.TestCase):
    def speech(self, seconds):
        parts = []
        while sum(len(p) for p in parts) < seconds * SR:
            parts += [phrase(1.5, 0.5), gap(0.3)]
        return np.concatenate(parts)

    def test_good_recording_has_no_warnings(self):
        from voice_reference import quality_report
        self.assertEqual(quality_report(self.speech(15), SR)['warnings'], [])

    def test_short_recording_is_flagged(self):
        from voice_reference import quality_report
        self.assertTrue(any('ngắn' in w for w in quality_report(self.speech(5), SR)['warnings']))

    def test_heavy_clipping_is_flagged(self):
        from voice_reference import quality_report
        loud = np.clip(self.speech(15) * 3, -1, 1)
        self.assertTrue(any('cắt đỉnh' in w for w in quality_report(loud, SR)['warnings']))

    def test_quiet_and_noisy_recordings_are_flagged(self):
        from voice_reference import quality_report
        rng = np.random.default_rng(1)
        quiet = self.speech(15) * 0.03
        noisy = self.speech(15) + rng.normal(0, 0.02, int(len(self.speech(15)))).astype(np.float32)
        self.assertTrue(any('nhỏ' in w for w in quality_report(quiet, SR)['warnings']))
        self.assertTrue(any('ồn' in w for w in quality_report(noisy, SR)['warnings']))


class FrequentClipTests(unittest.TestCase):
    def test_many_small_clips_mean_recording_too_loud(self):
        from voice_reference import quality_report
        parts = []
        for _ in range(8):
            parts += [np.clip(phrase(1.5, 1.05), -1, 1), gap(0.3)]
        report = quality_report(np.concatenate(parts), SR)
        self.assertGreater(report['repaired_clips'], 20)
        self.assertTrue(any('cắt đỉnh' in w for w in report['warnings']), report)
