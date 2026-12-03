#pragma once
#include <stdint.h>

// Independent of Arduino so bounce, hold and millis rollover can be tested.
class ButtonInput {
 public:
  enum class Event { None, ShortPress, LongPress };
  Event update(bool pressed, uint32_t now) {
    if (pressed != raw_) { raw_ = pressed; changedAt_ = now; }
    if (raw_ != stable_ && uint32_t(now - changedAt_) >= 30) {
      stable_ = raw_;
      if (stable_) { pressedAt_ = now; longSent_ = false; }
      else if (!longSent_) return Event::ShortPress;
    }
    if (stable_ && !longSent_ && uint32_t(now - pressedAt_) >= 2000) {
      longSent_ = true;
      return Event::LongPress;
    }
    return Event::None;
  }
 private:
  bool raw_ = false, stable_ = false, longSent_ = false;
  uint32_t changedAt_ = 0, pressedAt_ = 0;
};
