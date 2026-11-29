#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct SavedNet {
  char ssid[33];
  char pass[64];
};

class WifiStore {
 public:
  static constexpr int kMax = 3;

  int count() const { return count_; }

  const SavedNet& at(int i) const { return nets_[i]; }

  void remember(const char* ssid, const char* pass) {
    if (ssid == nullptr || pass == nullptr || ssid[0] == '\0') return;
    SavedNet net{};
    const size_t ssidLength = boundedLength(ssid, sizeof(net.ssid));
    const size_t passLength = boundedLength(pass, sizeof(net.pass));
    if (ssidLength == sizeof(net.ssid) || passLength == sizeof(net.pass)) {
      return;
    }
    // Copy before shifting: callers may pass strings returned by at().
    memcpy(net.ssid, ssid, ssidLength + 1);
    memcpy(net.pass, pass, passLength + 1);

    int index = 0;
    while (index < count_ && strcmp(nets_[index].ssid, net.ssid) != 0) {
      ++index;
    }
    if (index == count_) {
      if (count_ < kMax) ++count_;
      index = count_ - 1;
    }
    for (int i = index; i > 0; --i) nets_[i] = nets_[i - 1];
    nets_[0] = net;
  }

  int pickBest(const char* const* scanSsid, const int32_t* scanRssi,
               int n) const {
    if (scanSsid == nullptr || scanRssi == nullptr) return -1;
    int best = -1;
    int32_t bestRssi = 0;
    for (int i = 0; i < n; ++i) {
      if (scanSsid[i] == nullptr || scanSsid[i][0] == '\0') continue;
      for (int j = 0; j < count_; ++j) {
        if (strcmp(scanSsid[i], nets_[j].ssid) == 0 &&
            (best < 0 || scanRssi[i] > bestRssi)) {
          best = j;
          bestRssi = scanRssi[i];
        }
      }
    }
    return best;
  }

 private:
  static size_t boundedLength(const char* text, size_t cap) {
    size_t length = 0;
    while (length < cap && text[length] != '\0') ++length;
    return length;
  }

  SavedNet nets_[kMax]{};
  int count_ = 0;
};
