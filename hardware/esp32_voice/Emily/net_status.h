#pragma once
#include <stdint.h>

enum class NetError { None, E1, E2, E3, E4, E5 };

struct NetInputs {
  bool setupActive;
  int8_t setupResult;  // 0: pending, 1: wrong password, 2: network not found.
  bool wifiUp;
  uint32_t wifiDownMs;
  bool hadWifi;
  bool timeSynced;
  uint32_t upNoTimeMs;
  bool serverReady;
  uint32_t upNoServerMs;
};

inline NetError classify(const NetInputs& input) {
  if (input.setupActive) {
    if (input.setupResult == 1) return NetError::E1;
    if (input.setupResult == 2) return NetError::E2;
    // Đang cài đặt: không để lỗi vận hành che QR.
    return NetError::None;
  }
  // WiFi là tầng dưới: xét trước cờ server (có thể chưa kịp xoá).
  if (!input.wifiUp) {
    return input.hadWifi && input.wifiDownMs >= 30000u
               ? NetError::E5 : NetError::None;
  }
  if (input.serverReady) return NetError::None;
  if (!input.timeSynced) {
    return input.upNoTimeMs >= 20000u ? NetError::E3 : NetError::None;
  }
  return input.upNoServerMs >= 20000u ? NetError::E4 : NetError::None;
}
