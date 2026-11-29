#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

inline void makeSetupPassword(char out[9], uint32_t (*rnd)()) {
  constexpr char alphabet[] = "abcdefghijkmnpqrstuvwxyz23456789";
  for (size_t i = 0; i < 8; ++i) {
    out[i] = alphabet[rnd() % (sizeof(alphabet) - 1)];
  }
  out[8] = '\0';
}

inline size_t wifiQrText(char* out, size_t cap, const char* ssid,
                         const char* pw) {
  if (cap == 0 || out == nullptr) return 0;
  size_t length = 0;
  const auto append = [&](const char* text, bool escape) {
    for (; *text != '\0'; ++text) {
      const bool quoted = escape && strchr("\\;,:\"", *text) != nullptr;
      const size_t needed = quoted ? 2 : 1;
      if (needed > cap - 1 - length) return false;
      if (quoted) out[length++] = '\\';
      out[length++] = *text;
    }
    return true;
  };
  if (!append("WIFI:T:WPA;S:", false) || !append(ssid, true) ||
      !append(";P:", false) || !append(pw, true) || !append(";;", false)) {
    out[0] = '\0';
    return 0;
  }
  out[length] = '\0';
  return length;
}
