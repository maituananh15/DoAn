#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "../Emily/adpcm.h"

namespace {

constexpr double kPi = 3.14159265358979323846;

std::array<int16_t, 512> sine_block() {
  std::array<int16_t, 512> pcm{};
  for (size_t i = 0; i < pcm.size(); ++i) {
    pcm[i] = static_cast<int16_t>(
        8000 * std::sin(2 * kPi * 440 * i / 16000));
  }
  return pcm;
}

std::array<int16_t, 2048> noise_block() {
  std::array<int16_t, 2048> pcm{};
  uint32_t x = 1;
  for (auto& sample : pcm) {
    x = (1103515245u * x + 12345u) & 0x7fffffffu;
    sample = static_cast<int16_t>(static_cast<int32_t>(x >> 15) - 32768);
  }
  return pcm;
}

void tone_round_trip() {
  const auto pcm = sine_block();
  std::array<uint8_t, 6 + 512 / 2> encoded{};
  std::array<int16_t, 512> decoded{};
  assert(encodeADPCM(pcm.data(), pcm.size(), encoded.data(), encoded.size()) ==
         encoded.size());
  const uint8_t header[] = {0, 2, 0, 0, 32, 0};
  assert(std::memcmp(encoded.data(), header, sizeof(header)) == 0);
  assert((encoded.back() & 0xf0) == 0);
  assert(decodeADPCM(encoded.data(), encoded.size(), decoded.data(),
                     decoded.size()) == pcm.size());
  assert(decoded[0] == pcm[0]);
  double signal = 0;
  double error = 0;
  for (size_t i = 0; i < pcm.size(); ++i) {
    const double difference = static_cast<double>(pcm[i]) - decoded[i];
    signal += static_cast<double>(pcm[i]) * pcm[i];
    error += difference * difference;
  }
  assert(10 * std::log10(signal / error) > 25);
}

void count_boundaries_and_padding() {
  for (int16_t sample : {int16_t{0}, int16_t{32767}, int16_t{-32768}}) {
    std::array<uint8_t, 6> encoded{};
    int16_t decoded = 0;
    assert(encodeADPCM(&sample, 1, encoded.data(), encoded.size()) == 6);
    const uint16_t predictor = static_cast<uint16_t>(sample);
    const uint8_t expected[] = {1, 0, static_cast<uint8_t>(predictor),
                                static_cast<uint8_t>(predictor >> 8), 32, 0};
    assert(std::memcmp(encoded.data(), expected, sizeof(expected)) == 0);
    assert(decodeADPCM(encoded.data(), encoded.size(), &decoded, 1) == 1);
    assert(decoded == sample);
  }

  const auto pcm = noise_block();
  std::array<uint8_t, 6 + 2048 / 2> encoded;
  encoded.fill(0xff);
  std::array<int16_t, 2048> decoded{};
  assert(encodeADPCM(pcm.data(), pcm.size(), encoded.data(), encoded.size()) ==
         encoded.size());
  assert((encoded.back() & 0xf0) == 0);
  assert(decodeADPCM(encoded.data(), encoded.size(), decoded.data(),
                     decoded.size()) == pcm.size());
  assert(decoded[0] == pcm[0]);

  const int16_t short_pcm[] = {0, 100, -100};
  std::array<uint8_t, 8> short_encoded;
  short_encoded.fill(0xff);
  assert(encodeADPCM(short_pcm, 2, short_encoded.data(), 7) == 7);
  assert((short_encoded[6] & 0xf0) == 0);
  assert(short_encoded[7] == 0xff);
  assert(encodeADPCM(short_pcm, 3, short_encoded.data(), 7) == 7);
  assert((short_encoded[6] & 0xf0) != 0);
  assert(short_encoded[7] == 0xff);
}

void rejects_invalid_input() {
  const auto pcm = noise_block();
  std::array<uint8_t, 6 + 2048 / 2> encoded;
  encoded.fill(0xa5);
  const auto untouched = encoded;
  assert(encodeADPCM(pcm.data(), 0, encoded.data(), encoded.size()) == 0);
  assert(encodeADPCM(pcm.data(), 2049, encoded.data(), encoded.size()) == 0);
  assert(encodeADPCM(pcm.data(), SIZE_MAX, encoded.data(), encoded.size()) == 0);
  assert(encodeADPCM(nullptr, 1, encoded.data(), encoded.size()) == 0);
  assert(encodeADPCM(pcm.data(), 1, nullptr, encoded.size()) == 0);
  assert(encodeADPCM(pcm.data(), 1, encoded.data(), 0) == 0);
  assert(encodeADPCM(pcm.data(), 1, encoded.data(), 5) == 0);
  assert(encodeADPCM(pcm.data(), 2, encoded.data(), 6) == 0);
  assert(encodeADPCM(pcm.data(), 7, encoded.data(), 8) == 0);
  assert(encodeADPCM(pcm.data(), pcm.size(), encoded.data(),
                     encoded.size() - 1) == 0);
  assert(encoded == untouched);
}

void decoder_rejects_malformed_blocks() {
  uint8_t block[] = {1, 0, 0, 0, 32, 0, 0};
  int16_t decoded = 123;
  assert(decodeADPCM(block, 5, &decoded, 1) == 0);
  assert(decodeADPCM(block, 7, &decoded, 1) == 0);
  assert(decodeADPCM(block, 6, &decoded, 0) == 0);
  block[0] = 0;
  assert(decodeADPCM(block, 6, &decoded, 1) == 0);
  block[0] = 1;
  block[1] = 8;
  assert(decodeADPCM(block, 6, &decoded, 2049) == 0);
  block[1] = 0;
  block[4] = 89;
  assert(decodeADPCM(block, 6, &decoded, 1) == 0);
  block[4] = 32;
  block[5] = 1;
  assert(decodeADPCM(block, 6, &decoded, 1) == 0);
  assert(decoded == 123);
}

void dump_block(const int16_t* pcm, size_t count) {
  std::array<uint8_t, 6 + 2048 / 2> encoded{};
  const size_t length = encodeADPCM(pcm, count, encoded.data(), encoded.size());
  assert(length == 6 + count / 2);
  for (size_t i = 0; i < length; ++i) {
    std::printf("%02x", static_cast<unsigned>(encoded[i]));
  }
  std::putchar('\n');
}

}  // namespace

int main(int argc, char** argv) {
  if (argc == 2 && std::strcmp(argv[1], "--dump") == 0) {
    const auto sine = sine_block();
    const int16_t extremes[] = {0, 32767, -32768, 1000, -1000, 5, -5};
    const auto noise = noise_block();
    dump_block(sine.data(), sine.size());
    dump_block(extremes, sizeof(extremes) / sizeof(extremes[0]));
    dump_block(noise.data(), noise.size());
    return 0;
  }
  if (argc != 1) return 1;
  tone_round_trip();
  count_boundaries_and_padding();
  rejects_invalid_input();
  decoder_rejects_malformed_blocks();
  std::puts("ADPCM_OK");
}
