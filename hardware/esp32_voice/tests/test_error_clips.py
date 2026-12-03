import contextlib
import io
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

VOICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VOICE_DIR))

import audio_codec
import make_error_clips


EXPECTED_CLIPS = {
    1: 'Mật khẩu WiFi chưa đúng, bạn nhập lại giúp mình nhé.',
    2: 'Mình không thấy mạng WiFi này. Hãy dùng WiFi 2,4 gigahertz.',
    3: 'WiFi chưa có Internet. Bấm nút giữa để chọn mạng khác.',
    4: 'Mình chưa kết nối được máy chủ, mình đang thử lại.',
    5: 'Mình bị mất WiFi. Bấm nút giữa để cài lại.',
}


def sine_pcm(sample_count):
    values = (int(8000 * math.sin(2 * math.pi * 440 * i / 24000))
              for i in range(sample_count))
    return struct.pack('<' + 'h' * sample_count, *values)


class FakeTTS:
    def __init__(self, sample_counts=None):
        self.sample_counts = sample_counts or {
            code: 512 + code * 3 for code in EXPECTED_CLIPS}
        self.pcm = {text: sine_pcm(self.sample_counts[code])
                    for code, text in EXPECTED_CLIPS.items()}
        self.calls = []

    def __call__(self, text):
        self.calls.append(text)
        return self.pcm[text]


def header_clips(header):
    arrays = re.findall(
        r'static const uint8_t kErrorClipE([1-5])\[\] PROGMEM = \{(.*?)\};',
        header, flags=re.DOTALL)
    return {int(code): bytes(int(value, 16) for value in
                            re.findall(r'0x([0-9a-fA-F]{2})', body))
            for code, body in arrays}


class ErrorClipTests(unittest.TestCase):
    def split_blocks(self, clip):
        blocks = []
        offset = 0
        while offset < len(clip):
            self.assertGreaterEqual(len(clip) - offset, 6)
            count, _, index, reserved = struct.unpack_from('<HhBB', clip, offset)
            self.assertTrue(1 <= count <= 512)
            self.assertLessEqual(index, 88)
            self.assertEqual(reserved, 0)
            length = 6 + count // 2
            block = clip[offset:offset + length]
            self.assertEqual(len(block), length)
            blocks.append((count, block))
            offset += length
        self.assertEqual(offset, len(clip))
        return blocks

    def test_header_has_five_clips(self):
        tts = FakeTTS()
        header = make_error_clips.build_header(tts)
        self.assertEqual(make_error_clips.CLIPS, EXPECTED_CLIPS)
        self.assertEqual(tts.calls, list(EXPECTED_CLIPS.values()))
        self.assertEqual(set(header_clips(header)), {1, 2, 3, 4, 5})
        entries = re.findall(
            r'\{\s*([1-5]),\s*kErrorClipE([1-5]),\s*'
            r'sizeof\(kErrorClipE([1-5])\)\s*\}', header)
        self.assertEqual(entries, [(str(i),) * 3 for i in range(1, 6)])
        self.assertIn('Tự sinh bởi make_error_clips.py — không sửa tay', header)
        for body in re.findall(r'PROGMEM = \{(.*?)\};', header, re.DOTALL):
            rows = [line for line in body.splitlines() if line.strip()]
            self.assertTrue(rows)
            self.assertTrue(all(len(re.findall(r'0x[0-9a-fA-F]{2}', row)) == 16
                                for row in rows[:-1]))
            self.assertTrue(1 <= len(re.findall(r'0x[0-9a-fA-F]{2}', rows[-1])) <= 16)

    def test_blocks_decode_to_sample_count(self):
        tts = FakeTTS()
        clips = header_clips(make_error_clips.build_header(tts))
        self.assertEqual(len(clips), 5)
        for code, clip in clips.items():
            with self.subTest(code=code):
                blocks = self.split_blocks(clip)
                self.assertEqual([count for count, _ in blocks[:-1]], [512])
                decoded = b''.join(audio_codec.decode(block) for _, block in blocks)
                self.assertEqual(len(decoded) // 2, tts.sample_counts[code])

    def test_clips_fit_speaker_peak_without_flat_clipping(self):
        # Firmware cắt cứng ở ±6000; câu báo lỗi phải được co trước, không để loa phát sóng bị xén (rè).
        tts = FakeTTS({code: 24000 for code in EXPECTED_CLIPS})
        for code, clip in header_clips(make_error_clips.build_header(tts)).items():
            with self.subTest(code=code):
                decoded = b''.join(audio_codec.decode(block) for _, block in self.split_blocks(clip))
                samples = struct.unpack(f'<{len(decoded) // 2}h', decoded)
                self.assertLessEqual(max(abs(v) for v in samples), 6300)  # ADPCM lệch nhẹ quanh đỉnh
                self.assertGreater(max(abs(v) for v in samples), 4500)

    def test_too_long_rejected(self):
        counts = {code: 512 for code in EXPECTED_CLIPS}
        counts[3] = 156000  # 6.5 seconds at 24 kHz.
        with self.assertRaisesRegex(ValueError, r'\bE3\b'):
            make_error_clips.build_header(FakeTTS(counts))

    def test_total_limit(self):
        # Each clip occupies 262 bytes; the five together exceed 1000.
        tts = FakeTTS({code: 512 for code in EXPECTED_CLIPS})
        with self.assertRaises(ValueError):
            make_error_clips.build_header(tts, max_total=1000)

    def test_exact_limits_are_accepted(self):
        tts = FakeTTS({code: 513 for code in EXPECTED_CLIPS})
        header = make_error_clips.build_header(
            tts, max_seconds=513 / 24000, max_total=1340)
        self.assertEqual(sum(map(len, header_clips(header).values())), 1340)

    def test_odd_tail_block(self):
        for tail in (1, 3, 511):
            with self.subTest(tail=tail):
                pcm = sine_pcm(1024 + tail)
                clip = make_error_clips.encode_clip(pcm)
                blocks = self.split_blocks(clip)
                self.assertEqual([count for count, _ in blocks], [512, 512, tail])
                self.assertEqual(len(blocks[-1][1]), 6 + tail // 2)
                self.assertEqual(sum(len(audio_codec.decode(block))
                                     for _, block in blocks), len(pcm))

    def test_header_compiles_on_host(self):
        compiler = shutil.which('g++')
        if compiler is None:
            self.skipTest('Khong co g++')
        header = make_error_clips.build_header(FakeTTS())
        source = '''#include "error_clips.h"
#include "adpcm.h"
#include <iostream>
int main() {
  const ErrorClip* clip = findErrorClip(3);
  if (!clip || clip->code != 3 || findErrorClip(0) || findErrorClip(6)) return 1;
  for (uint8_t code = 1; code <= 5; ++code) {
    const ErrorClip* item = findErrorClip(code);
    if (!item || item->code != code || !item->length) return 2;
  }
  int16_t pcm[512];
  size_t count = clip->data[0] | (uint16_t(clip->data[1]) << 8);
  size_t decoded = decodeADPCM(clip->data, 6 + count / 2, pcm, 512);
  if (decoded != 512) return 3;
  std::cout << decoded << '\\n';
}
'''
        with tempfile.TemporaryDirectory(prefix='emily-error-clips-') as directory:
            root = Path(directory)
            (root / 'error_clips.h').write_text(header, encoding='utf-8')
            (root / 'check.cpp').write_text(source, encoding='utf-8')
            executable = root / 'check'
            build = subprocess.run(
                [compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                 '-I', str(VOICE_DIR / 'Emily'), str(root / 'check.cpp'),
                 '-o', str(executable)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), '512')

    def test_main_writes_header_and_reports_sizes(self):
        tts = FakeTTS({code: 2400 for code in EXPECTED_CLIPS})
        output = io.StringIO()
        with tempfile.TemporaryDirectory(prefix='emily-error-cli-') as directory:
            destination = Path(directory) / 'error_clips.h'
            with patch.object(sys, 'argv', ['make_error_clips.py', '--out', str(destination)]), \
                    patch('ai_client.AIClient.tts', side_effect=tts), \
                    contextlib.redirect_stdout(output):
                make_error_clips.main()
            self.assertEqual(len(header_clips(destination.read_text(encoding='utf-8'))), 5)
        for code in EXPECTED_CLIPS:
            self.assertRegex(output.getvalue(), rf'E{code}:\s+0\.100\s+s')
        self.assertRegex(output.getvalue(), r'6\.15\s+KB')
        self.assertEqual(tts.calls, list(EXPECTED_CLIPS.values()))


if __name__ == '__main__':
    unittest.main()
