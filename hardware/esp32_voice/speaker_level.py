"""Đưa PCM TTS về mức an toàn cho loa nhỏ của robot, không cắt phẳng."""
import numpy as np

MAX_TTS_BYTES = 24000 * 2 * 120
LIFT_MIN_RMS = 80.0
# Robot Emily: ampli chạy 5 V qua buck; loa đã chạy liên tục tiếng 440 Hz đỉnh 6000 mà không sao.
# Cầu nối USB cũ (ampli 3V3) giữ đỉnh 1200.
EMILY_PEAK = 6000


def prepare_audio(pcm, peak=1200):
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_TTS_BYTES:
        raise ValueError('PCM TTS trống/sai độ dài/quá dài')
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32)
    # Các ngưỡng dưới đây chỉnh cho đỉnh 1200; đổi đỉnh thì co giãn theo cùng tỷ lệ.
    unit = peak / 1200
    loudest = float(np.max(np.abs(samples)))
    if loudest > peak:
        samples *= peak / loudest
    # Nâng nhẹ các âm tiết nhỏ sau chuẩn hóa đỉnh. Không nâng tiếng hơi/xì (RMS thấp)
    # và không bao giờ nâng quá mức làm đỉnh vượt 1200 (trước đây bị cắt phẳng gây rè).
    positions, gains, allowed = [], [], []
    gain = 1.0
    for start in range(0, len(samples), 1920):
        block = samples[start:start + 1920]
        rms = float(np.sqrt(np.mean(block * block)))
        block_peak = float(np.max(np.abs(block))) if len(block) else 0.0
        target = min(2.5, max(1.0, 300.0 * unit / rms)) if rms >= LIFT_MIN_RMS * unit else 1.0
        gain += 0.5 * (target - gain)
        positions.append(start + (len(block) - 1) / 2)
        gains.append(gain)
        allowed.append(peak / block_peak if block_peak > 0 else 2.5)
    # Giới hạn theo cả khối bên cạnh để phần nội suy giữa hai khối cũng không vượt đỉnh.
    gains = [min(g, *allowed[max(0, i - 1):i + 2]) for i, g in enumerate(gains)]
    samples *= np.interp(np.arange(len(samples)), positions, gains)
    np.clip(samples, -peak, peak, out=samples)
    fade = min(240, len(samples) // 2)
    if fade:
        ramp = np.linspace(0, 1, fade)
        samples[:fade] *= ramp
        samples[-fade:] *= ramp[::-1]
    return samples.astype('<i2').tobytes()
