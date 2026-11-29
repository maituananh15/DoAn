#pragma once
#include <stdint.h>

class PairCombo {
 public:
  bool update(bool leftDown, bool rightDown, uint32_t now) {
    if (!leftDown || !rightDown) {
      holding_ = false;
      fired_ = false;
      return false;
    }
    if (!holding_) {
      holding_ = true;
      startedAt_ = now;
    }
    // Unsigned subtraction also handles millis() rollover.
    if (fired_ || uint32_t(now - startedAt_) < 3000u) return false;
    fired_ = true;
    return true;
  }

 private:
  bool holding_ = false;
  bool fired_ = false;
  uint32_t startedAt_ = 0;
};
