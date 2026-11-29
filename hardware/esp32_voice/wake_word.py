"""Keyword spotting cục bộ; không chạy ASR toàn bộ âm thanh chờ gọi."""
from pathlib import Path
import numpy as np

MODEL_NAME = 'sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01'


class WakeWord:
    def __init__(self, model_dir, threshold=0.25, keywords_file='astrobot-keywords.txt'):
        import sherpa_onnx
        root = Path(model_dir)
        def model(part):
            path = root / f'{part}-epoch-12-avg-2-chunk-16-left-64.int8.onnx'
            if not path.is_file():
                raise FileNotFoundError(f'Thiếu {path.name}; chạy setup.sh trước')
            return str(path)
        self.spotter = sherpa_onnx.KeywordSpotter(
            tokens=str(root / 'tokens.txt'), encoder=model('encoder'),
            decoder=model('decoder'), joiner=model('joiner'), num_threads=2,
            keywords_file=str(root / keywords_file),
            keywords_threshold=threshold, keywords_score=1.5,
            num_trailing_blanks=2, provider='cpu',
        )
        self.reset()

    def reset(self):
        self.stream = self.spotter.create_stream()

    def accept(self, pcm):
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
        self.stream.accept_waveform(16000, samples)
        detected = False
        while self.spotter.is_ready(self.stream):
            self.spotter.decode_stream(self.stream)
            if self.spotter.get_result(self.stream):
                detected = True
                self.spotter.reset_stream(self.stream)
        return detected
