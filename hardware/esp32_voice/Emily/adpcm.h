#pragma once

#include <stddef.h>
#include <stdint.h>

namespace emily_adpcm_detail {

inline constexpr int steps[] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31,
    34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143,
    157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494,
    544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552,
    1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428,
    4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487,
    12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086,
    29794, 32767};
inline constexpr int indices[] = {-1, -1, -1, -1, 2, 4, 6, 8};

}  // namespace emily_adpcm_detail

// Decoder copied from WSS_Check/audio_codec.h; tables are shared locally.
inline size_t decodeADPCM(const uint8_t* data, size_t length, int16_t* out,
                          size_t capacity) {
  if (length < 6) return 0;
  size_t count = data[0] | (uint16_t(data[1]) << 8);
  int predictor = int16_t(data[2] | (uint16_t(data[3]) << 8));
  int index = data[4];
  if (!count || count > 2048 || count > capacity || index > 88 || data[5] ||
      length != 6 + count / 2) return 0;
  out[0] = predictor;
  for (size_t i = 0; i < count - 1; ++i) {
    int code = (data[6 + i / 2] >> (4 * (i % 2))) & 15;
    int step = emily_adpcm_detail::steps[index];
    int delta = step >> 3;
    if (code & 4) delta += step;
    if (code & 2) delta += step >> 1;
    if (code & 1) delta += step >> 2;
    predictor += (code & 8) ? -delta : delta;
    if (predictor > 32767) predictor = 32767;
    if (predictor < -32768) predictor = -32768;
    index += emily_adpcm_detail::indices[code & 7];
    if (index < 0) index = 0;
    if (index > 88) index = 88;
    out[i + 1] = predictor;
  }
  return count;
}

inline size_t encodeADPCM(const int16_t* pcm, size_t count, uint8_t* out,
                          size_t cap) {
  if (!pcm || !out || count < 1 || count > 2048 || cap < 6 + count / 2) {
    return 0;
  }
  int predictor = pcm[0];
  int index = 32;
  const uint16_t first = static_cast<uint16_t>(pcm[0]);
  out[0] = static_cast<uint8_t>(count);
  out[1] = static_cast<uint8_t>(count >> 8);
  out[2] = static_cast<uint8_t>(first);
  out[3] = static_cast<uint8_t>(first >> 8);
  out[4] = static_cast<uint8_t>(index);
  out[5] = 0;

  for (size_t i = 1; i < count; ++i) {
    const int step = emily_adpcm_detail::steps[index];
    int difference = pcm[i] - predictor;
    int code = difference < 0 ? 8 : 0;
    if (difference < 0) difference = -difference;
    int delta = step >> 3;
    if (difference >= step) {
      code |= 4;
      difference -= step;
      delta += step;
    }
    if (difference >= (step >> 1)) {
      code |= 2;
      difference -= step >> 1;
      delta += step >> 1;
    }
    if (difference >= (step >> 2)) {
      code |= 1;
      delta += step >> 2;
    }
    predictor += (code & 8) ? -delta : delta;
    if (predictor > 32767) predictor = 32767;
    if (predictor < -32768) predictor = -32768;
    index += emily_adpcm_detail::indices[code & 7];
    if (index < 0) index = 0;
    if (index > 88) index = 88;

    const size_t nibble = i - 1;
    if (nibble % 2 == 0) {
      // Writing the low nibble also clears unused high-nibble padding.
      out[6 + nibble / 2] = static_cast<uint8_t>(code);
    } else {
      out[6 + nibble / 2] |= static_cast<uint8_t>(code << 4);
    }
  }
  return 6 + count / 2;
}
