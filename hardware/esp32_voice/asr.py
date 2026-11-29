"""Nhận dạng tiếng Việt; giữ nguyên lời nhận được, không vá từ bằng từ điển."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class Transcript:
    text: str
    avg_logprob: float
    no_speech_prob: float
    needs_repeat: bool


def recognize(model, pcm):
    if not pcm or len(pcm) % 2:
        raise ValueError('PCM nhận dạng trống hoặc sai độ dài')
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
    samples -= np.mean(samples)  # Loại DC của mic trước khi chuẩn hóa mức tín hiệu.
    peak = float(np.max(np.abs(samples)))
    if peak < 1e-6:
        return Transcript('', -100.0, 1.0, True)
    # Không khuếch đại nhiễu rất nhỏ lên full-scale và không làm cắt đỉnh.
    samples *= min(8.0, 0.8 / peak)
    segments, _ = model.transcribe(
        samples, language='vi', beam_size=5, condition_on_previous_text=False,
        vad_filter=True,
    )
    segments = list(segments)
    text = ' '.join(segment.text.strip() for segment in segments).strip()
    if not segments or not text:
        return Transcript('', -100.0, 1.0, True)
    logprob = float(np.mean([segment.avg_logprob for segment in segments]))
    no_speech = float(np.mean([segment.no_speech_prob for segment in segments]))
    # Đây là guard kết quả kém, không phải xác suất đúng của từng từ/giọng vùng miền.
    repeat = logprob < -1.0 or (no_speech > 0.6 and logprob < -0.5)
    return Transcript(text, logprob, no_speech, repeat)
