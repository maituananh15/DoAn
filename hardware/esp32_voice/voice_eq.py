"""Giảm tiếng xì của giọng XTTS: high-shelf −6 dB từ ~6,5 kHz, không chạm dải giọng nói.

Đo ngày 15/11/2026: năng lượng >8 kHz giảm ~5,6 dB, độ giống giọng Emily không đổi (0,757 → 0,756).
"""
import numpy as np

SHELF_HZ = 6500.0
SHELF_DB = -6.0


def _shelf_coefficients(sr, f0, gain_db, q=0.707):
    # Biquad high-shelf theo RBJ Audio EQ Cookbook.
    a_gain = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / sr
    alpha = np.sin(w0) / (2 * q)
    cos_w0 = np.cos(w0)
    root = 2 * np.sqrt(a_gain) * alpha
    b = np.array([a_gain * ((a_gain + 1) + (a_gain - 1) * cos_w0 + root),
                  -2 * a_gain * ((a_gain - 1) + (a_gain + 1) * cos_w0),
                  a_gain * ((a_gain + 1) + (a_gain - 1) * cos_w0 - root)])
    a = np.array([(a_gain + 1) - (a_gain - 1) * cos_w0 + root,
                  2 * ((a_gain - 1) - (a_gain + 1) * cos_w0),
                  (a_gain + 1) - (a_gain - 1) * cos_w0 - root])
    return b / a[0], a / a[0]


def dehiss(wav, sr, f0=SHELF_HZ, gain_db=SHELF_DB):
    x = np.asarray(wav, dtype=np.float64).reshape(-1)
    b, a = _shelf_coefficients(sr, f0, gain_db)
    try:
        from scipy.signal import lfilter
        y = lfilter(b, a, x)
    except ImportError:
        y = np.empty_like(x)
        x1 = x2 = y1 = y2 = 0.0
        for i, sample in enumerate(x):
            out = b[0] * sample + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2
            x2, x1, y2, y1 = x1, sample, y1, out
            y[i] = out
    return y.astype(np.float32)
