"""Làm sạch giọng mẫu cho XTTS: vá cắt đỉnh ngắn, bỏ câu cắt đỉnh dài, rút khoảng lặng, chuẩn hoá −3 dBFS.

XTTS sao chép mọi đặc điểm của giọng mẫu, kể cả tiếng rè do cắt đỉnh. Đoạn cắt ngắn được
dựng lại từ mẫu hai bên; câu có đoạn cắt dài (không dựng lại được) bị loại.
"""
import numpy as np

FRAME_S = 0.02
MIN_GAP_S = 0.15
JOIN_GAP_S = 0.25
PAD_S = 0.02
CLIP_LEVEL = 0.98
TARGET_PEAK = 10 ** (-3 / 20)
MAX_REPAIR_RUN = 16   # mẫu (~0,7 ms ở 24 kHz)
CONTEXT = 8


def _phrases(audio, sr):
    frame = max(1, int(FRAME_S * sr))
    count = len(audio) // frame
    if count == 0:
        return []
    rms = np.sqrt(np.mean(audio[:count * frame].reshape(count, frame) ** 2, axis=1))
    loud = rms > max(1e-4, np.percentile(rms, 95) * 0.03)
    spans, start, quiet = [], None, 0
    min_gap = int(MIN_GAP_S / FRAME_S)
    for i, is_loud in enumerate(loud):
        if is_loud:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet >= min_gap:
                spans.append((start, i - quiet + 1))
                start, quiet = None, 0
    if start is not None:
        spans.append((start, count - quiet))
    pad = int(PAD_S * sr)
    return [(max(0, a * frame - pad), min(len(audio), b * frame + pad)) for a, b in spans]


def declip(audio):
    """Dựng lại các đoạn cắt đỉnh ngắn bằng đa thức bậc ba từ mẫu hai bên.

    Trả về (audio đã vá, mặt nạ các mẫu cắt đỉnh không vá được, số đoạn đã vá).
    """
    audio = audio.copy()
    clipped = np.abs(audio) >= CLIP_LEVEL
    unrepaired = np.zeros(len(audio), dtype=bool)
    repaired = 0
    i = 0
    while i < len(audio):
        if not clipped[i]:
            i += 1
            continue
        j = i
        while j < len(audio) and clipped[j] and np.sign(audio[j]) == np.sign(audio[i]):
            j += 1
        before = np.arange(max(0, i - CONTEXT), i)
        after = np.arange(j, min(len(audio), j + CONTEXT))
        if j - i <= MAX_REPAIR_RUN and len(before) >= 3 and len(after) >= 3:
            x = np.concatenate([before, after])
            coeffs = np.polyfit(x - i, audio[x], 3)
            rebuilt = np.polyval(coeffs, np.arange(i, j) - i)
            # Phần dựng lại không được thấp hơn mức đã bị cắt.
            audio[i:j] = np.sign(audio[i]) * np.maximum(np.abs(rebuilt), np.abs(audio[i:j]))
            repaired += 1
        else:
            unrepaired[i:j] = True
        i = j
    return audio, unrepaired, repaired


def clean_reference(audio, sr):
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    phrases = _phrases(audio, sr)
    audio, unrepaired, repaired = declip(audio)
    kept, dropped = [], 0
    for start, end in phrases:
        if int(np.sum(unrepaired[start:end])) >= 2:
            dropped += 1
        else:
            kept.append(audio[start:end])
    if not kept:
        raise ValueError('Mọi câu trong giọng mẫu đều bị cắt đỉnh; cần thu lại nhỏ hơn.')
    silence = np.zeros(int(JOIN_GAP_S * sr), dtype=np.float32)
    joined = np.concatenate([part for segment in kept for part in (segment, silence)][:-1])
    joined = joined - float(np.mean(joined))
    joined *= TARGET_PEAK / float(np.max(np.abs(joined)))
    return joined, {'kept': len(kept), 'dropped': dropped, 'repaired_runs': repaired,
                    'seconds': round(len(joined) / sr, 2)}


MIN_SPEECH_S = 10.0
MIN_PEAK = 0.1          # −20 dBFS
MIN_SNR_DB = 35.0
MAX_SMALL_CLIPS = 20


def quality_report(audio, sr):
    """Kiểm tra bản thu giọng mẫu trước khi tạo giọng: độ dài, cắt đỉnh, âm lượng, tiếng ồn."""
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    phrases = _phrases(audio, sr)
    speech_s = sum(end - start for start, end in phrases) / sr
    _, unrepaired, repaired = declip(audio)
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    frame = max(1, int(FRAME_S * sr))
    count = len(audio) // frame
    rms = np.sqrt(np.mean(audio[:count * frame].reshape(count, frame) ** 2, axis=1)) if count else np.zeros(1)
    levels = 20 * np.log10(rms + 1e-9)
    snr = float(np.percentile(levels, 90) - np.percentile(levels, 10))
    warnings = []
    if speech_s < MIN_SPEECH_S:
        warnings.append(f'Bản thu quá ngắn: {speech_s:.1f} giây lời nói, cần ít nhất {MIN_SPEECH_S:.0f} giây.')
    if unrepaired.any():
        warnings.append('Bị cắt đỉnh nặng (nói quá to hoặc mic quá gần): thu lại nhỏ hơn.')
    elif repaired > MAX_SMALL_CLIPS:
        warnings.append(f'Có {repaired} chỗ cắt đỉnh nhẹ (thu hơi to); đã vá được nhưng nên thu lại nhỏ hơn.')
    if peak < MIN_PEAK:
        warnings.append('Âm lượng quá nhỏ: đưa mic gần hơn hoặc tăng mức thu.')
    if snr < MIN_SNR_DB:
        warnings.append(f'Phòng ồn: lời nói chỉ to hơn nền {snr:.0f} dB (nên trên {MIN_SNR_DB:.0f} dB).')
    return {'speech_seconds': round(speech_s, 1), 'peak_dbfs': round(20 * np.log10(peak + 1e-9), 1),
            'snr_db': round(snr, 1), 'repaired_clips': repaired, 'warnings': warnings}
