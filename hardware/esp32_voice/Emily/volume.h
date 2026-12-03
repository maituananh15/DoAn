#pragma once
#include <stdint.h>

class Volume {
 public:
  explicit Volume(uint8_t level = 6) : level_(level > 10 ? 10 : level) {}

  bool up() {
    if (level_ == 10) return false;
    ++level_;
    return true;
  }

  bool down() {
    if (level_ == 0) return false;
    --level_;
    return true;
  }

  uint8_t level() const { return level_; }

  int32_t apply(int16_t sample) const {
    const int32_t scaled = int32_t(sample) * level_ / 10;
    if (scaled < -32767) return -32767;
    if (scaled > 32767) return 32767;
    return scaled;
  }

 private:
  uint8_t level_;
};
