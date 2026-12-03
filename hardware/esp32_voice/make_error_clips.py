#!/usr/bin/env python3
"""Generate the five offline Emily error messages as 24 kHz ADPCM."""
import argparse
from pathlib import Path

from ai_client import AIClient
import audio_codec
from speaker_level import EMILY_PEAK, prepare_audio


CLIPS = {
    1: 'Mật khẩu WiFi chưa đúng, bạn nhập lại giúp mình nhé.',
    2: 'Mình không thấy mạng WiFi này. Hãy dùng WiFi 2,4 gigahertz.',
    3: 'WiFi chưa có Internet. Bấm nút giữa để chọn mạng khác.',
    4: 'Mình chưa kết nối được máy chủ, mình đang thử lại.',
    5: 'Mình bị mất WiFi. Bấm nút giữa để cài lại.',
}
SAMPLE_RATE = 24000
BLOCK_SAMPLES = 512


def encode_clip(pcm: bytes) -> bytes:
    if not pcm or len(pcm) % 2:
        raise ValueError('PCM phải khác rỗng và gồm các mẫu 16-bit đầy đủ.')
    block_bytes = BLOCK_SAMPLES * 2
    return b''.join(audio_codec.encode(pcm[offset:offset + block_bytes])
                    for offset in range(0, len(pcm), block_bytes))


def build_header(tts, max_seconds=6.0, max_total=300_000) -> str:
    lines = [
        '#pragma once',
        '// Tự sinh bởi make_error_clips.py — không sửa tay',
        '#include <stdint.h>',
        '#ifdef ARDUINO',
        '#include <pgmspace.h>',
        '#else',
        '#ifndef PROGMEM',
        '#define PROGMEM',
        '#endif',
        '#endif',
        '',
        'struct ErrorClip { uint8_t code; const uint8_t* data; uint32_t length; };',
        '',
    ]
    total = 0
    for code, text in CLIPS.items():
        pcm = prepare_audio(tts(text), EMILY_PEAK)  # loa nhỏ: không để firmware xén
        seconds = len(pcm) / (SAMPLE_RATE * 2)
        if seconds > max_seconds:
            raise ValueError(f'E{code}: {seconds:.3f} s vượt giới hạn {max_seconds:g} s.')
        clip = encode_clip(pcm)
        total += len(clip)
        if total > max_total:
            raise ValueError(f'Tổng ADPCM {total} byte vượt giới hạn {max_total} byte.')
        lines.append(f'static const uint8_t kErrorClipE{code}[] PROGMEM = {{')
        for offset in range(0, len(clip), 16):
            lines.append('  ' + ', '.join(f'0x{value:02x}'
                                         for value in clip[offset:offset + 16]) + ',')
        lines.extend(['};', ''])

    lines.append('static const ErrorClip kErrorClips[] = {')
    for code in CLIPS:
        lines.append(f'  {{{code}, kErrorClipE{code}, sizeof(kErrorClipE{code})}},')
    lines.extend([
        '};',
        '',
        'inline const ErrorClip* findErrorClip(uint8_t code) {',
        '  for (const ErrorClip& clip : kErrorClips) {',
        '    if (clip.code == code) return &clip;',
        '  }',
        '  return nullptr;',
        '}',
        '',
    ])
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='Sinh câu báo lỗi lưu sẵn cho Emily.')
    parser.add_argument('--ai-url', default='http://127.0.0.1:8877')
    parser.add_argument('--out', type=Path,
                        default=Path(__file__).resolve().parent / 'Emily' / 'error_clips.h')
    args = parser.parse_args()
    tts = AIClient(args.ai_url).tts
    sample_counts = []

    def measured_tts(text):
        pcm = tts(text)
        sample_counts.append(len(pcm) // 2)
        return pcm

    header = build_header(measured_tts)
    args.out.write_text(header, encoding='utf-8')
    total = 0
    for code, samples in zip(CLIPS, sample_counts):
        print(f'E{code}: {samples / SAMPLE_RATE:.3f} s')
        # Full blocks have even counts; only the final block can have an odd tail.
        blocks = (samples + BLOCK_SAMPLES - 1) // BLOCK_SAMPLES
        total += 6 * blocks + samples // 2
    print(f'Tổng ADPCM: {total / 1000:.2f} KB ({total} byte)')


if __name__ == '__main__':
    main()
