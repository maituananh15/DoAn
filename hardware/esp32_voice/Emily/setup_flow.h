#pragma once
#include <stdint.h>

enum class Screen { NoWifi, Qr1, Qr2, Hidden };

class SetupFlow {
 public:
  void open(uint32_t now) {
    screen_ = Screen::Qr1;
    lastStations_ = 0;
    lastSeenAt_ = now;
    hasToggle_ = false;
  }

  void close() {
    screen_ = Screen::Hidden;
    lastStations_ = 0;
    hasToggle_ = false;
  }

  // Two short presses within kDoublePressMs leave setup without scanning.
  // The press that opens setup does not count, so a quick double press from
  // the face never opens-and-closes in one go.
  static constexpr uint32_t kDoublePressMs = 500;

  void middleShort(uint32_t now) {
    if (!active()) {
      open(now);
      return;
    }
    if (hasToggle_ && uint32_t(now - lastToggleAt_) < kDoublePressMs) {
      close();
      return;
    }
    screen_ = screen_ == Screen::Qr1 ? Screen::Qr2 : Screen::Qr1;
    hasToggle_ = true;
    lastToggleAt_ = now;
  }

  void middleLong(uint32_t now) {
    if (active()) close();
    else open(now);
  }

  void stations(uint8_t count, uint32_t now) {
    if (!active()) return;
    // Include the disconnect edge so the full idle interval starts here.
    if (count > 0 || lastStations_ > 0) lastSeenAt_ = now;
    if (lastStations_ == 0 && count > 0) screen_ = Screen::Qr2;
    else if (lastStations_ > 0 && count == 0) screen_ = Screen::Qr1;
    lastStations_ = count;
  }

  bool tick(uint32_t now) {
    if (!active()) return false;
    if (lastStations_ > 0) {
      lastSeenAt_ = now;
      return false;
    }
    // Unsigned subtraction also handles millis() rollover.
    if (uint32_t(now - lastSeenAt_) < 300000u) return false;
    showNoWifi();
    return true;
  }

  bool active() const {
    return screen_ == Screen::Qr1 || screen_ == Screen::Qr2;
  }

  Screen screen() const { return screen_; }

  void showNoWifi() {
    close();
    screen_ = Screen::NoWifi;
  }

 private:
  Screen screen_ = Screen::Hidden;
  uint8_t lastStations_ = 0;
  uint32_t lastSeenAt_ = 0;
  bool hasToggle_ = false;
  uint32_t lastToggleAt_ = 0;
};
