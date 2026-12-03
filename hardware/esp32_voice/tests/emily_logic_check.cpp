#include <cassert>
#include <cstdint>
#include <cstring>

#include "../Emily/setup_flow.h"
#include "../Emily/volume.h"
#include "../Emily/setup_secret.h"
#include "../Emily/button_input.h"
#include "../Emily/wifi_store.h"
#include "../Emily/net_status.h"
#include "../Emily/pair_combo.h"

namespace {

void flow_open_shows_qr1() {
  SetupFlow flow;
  flow.open(0);
  assert(flow.screen() == Screen::Qr1);
  assert(flow.active());
}

void flow_auto_qr2_on_join() {
  SetupFlow flow;
  flow.open(0);
  flow.stations(1, 1000);
  assert(flow.screen() == Screen::Qr2);
  flow.stations(0, 2000);
  assert(flow.screen() == Screen::Qr1);
}

void flow_manual_not_overridden() {
  SetupFlow flow;
  flow.open(0);
  flow.middleShort(1000);
  assert(flow.screen() == Screen::Qr2);
  flow.stations(0, 2000);
  flow.stations(0, 3000);
  assert(flow.screen() == Screen::Qr2);
  flow.middleShort(4000);
  assert(flow.screen() == Screen::Qr1);
  flow.stations(1, 5000);
  flow.middleShort(6000);
  assert(flow.screen() == Screen::Qr1);
  flow.stations(1, 7000);
  flow.stations(2, 8000);
  flow.stations(1, 9000);
  assert(!flow.tick(10000));
  assert(flow.screen() == Screen::Qr1);
}

// Two quick presses leave the QR screens; a slow second press only toggles.
void flow_double_press_exits() {
  SetupFlow flow;
  flow.middleShort(0);            // opens QR1
  flow.middleShort(300);          // quick press right after opening: toggles only
  assert(flow.screen() == Screen::Qr2);
  flow.middleShort(2000);         // slow press: toggle back
  assert(flow.screen() == Screen::Qr1);
  flow.middleShort(2450);         // within 500 ms of the previous press: exit
  assert(!flow.active());
  assert(flow.screen() == Screen::Hidden);
  flow.middleShort(2700);         // closed: a press reopens instead of exiting
  assert(flow.screen() == Screen::Qr1);
  flow.middleShort(3300);         // 600 ms later: toggles, does not exit
  assert(flow.screen() == Screen::Qr2);
  flow.middleShort(0xFFFFFF00u);  // millis() rollover: far apart, toggles
  flow.middleShort(0x00000050u);  // 336 ms after the previous press: exit
  assert(!flow.active());
}

void flow_station_flapping() {
  SetupFlow flow;
  flow.open(0);
  const uint8_t counts[] = {0, 1, 1, 0, 0, 1};
  const Screen expected[] = {Screen::Qr1, Screen::Qr2, Screen::Qr2,
                             Screen::Qr1, Screen::Qr1, Screen::Qr2};
  unsigned changes = 0;
  Screen previous = flow.screen();
  for (unsigned i = 0; i < 6; ++i) {
    flow.stations(counts[i], i * 500);
    assert(flow.screen() == expected[i]);
    if (flow.screen() != previous) ++changes;
    previous = flow.screen();
  }
  assert(changes == 3);
}

void flow_timeout_5min() {
  SetupFlow flow;
  flow.open(0);
  flow.stations(0, 200000);
  flow.middleShort(299998);
  assert(!flow.tick(299999));
  assert(flow.tick(300000));
  assert(flow.screen() == Screen::NoWifi);
  assert(!flow.active());
  assert(!flow.tick(300001));
}

void flow_no_timeout_while_connected() {
  SetupFlow flow;
  flow.open(0);
  flow.stations(1, 1000);
  assert(!flow.tick(900000));
  assert(flow.active());
  flow.stations(0, 900000);
  assert(!flow.tick(1199999));
  assert(flow.tick(1200000));
  assert(flow.screen() == Screen::NoWifi);
  assert(!flow.active());
}

void flow_long_cancels() {
  SetupFlow flow;
  flow.open(0);
  flow.middleLong(2000);
  assert(!flow.active());
  assert(flow.screen() == Screen::Hidden);
  flow.middleLong(4000);
  assert(flow.active());
  assert(flow.screen() == Screen::Qr1);
}

void flow_close_and_reopen() {
  SetupFlow flow;
  assert(!flow.active());
  assert(flow.screen() == Screen::Hidden);
  flow.stations(1, 0);
  assert(!flow.tick(300000));
  assert(flow.screen() == Screen::Hidden);
  flow.middleShort(400000);
  assert(flow.active());
  assert(flow.screen() == Screen::Qr1);
  flow.stations(1, 400001);
  flow.close();
  assert(!flow.active());
  assert(flow.screen() == Screen::Hidden);
  flow.open(500000);
  assert(!flow.tick(799999));
  assert(flow.tick(800000));
  flow.open(900000);
  flow.showNoWifi();
  assert(!flow.active());
  assert(flow.screen() == Screen::NoWifi);
  flow.stations(1, 900001);
  assert(flow.screen() == Screen::NoWifi);
  flow.middleShort(900002);
  assert(flow.active());
  assert(flow.screen() == Screen::Qr1);
}

void flow_timeout_rollover() {
  SetupFlow flow;
  flow.open(UINT32_MAX - 1000);
  assert(!flow.tick(298998));
  assert(flow.tick(298999));
  assert(!flow.active());
  assert(flow.screen() == Screen::NoWifi);
}

void flow_disconnect_starts_timeout() {
  SetupFlow flow;
  flow.open(0);
  flow.stations(1, 1000);
  flow.stations(0, 900000);
  assert(!flow.tick(900000));
  flow.stations(0, 1199999);
  assert(!flow.tick(1199999));
  assert(flow.tick(1200000));
}

void volume_clamps() {
  Volume v(10);
  assert(!v.up());
  Volume v0(0);
  assert(!v0.down());
  assert(v0.apply(1000) == 0);
  assert(Volume(5).apply(1000) == 500);
  assert(Volume(255).level() == 10);
  assert(!Volume(255).up());
  assert(v.down());
  assert(v.level() == 9);
  assert(v0.up());
  assert(v0.level() == 1);
}

void volume_scaling_boundaries() {
  Volume volume;
  assert(volume.level() == 6);
  assert(volume.apply(1000) == 600);
  assert(volume.apply(-1000) == -600);
  assert(Volume(0).apply(INT16_MIN) == 0);
  assert(Volume(10).apply(INT16_MIN) == -32767);
  assert(Volume(10).apply(INT16_MAX) == 32767);
  assert(Volume(5).apply(INT16_MIN) == -16384);
  assert(Volume(5).apply(INT16_MAX) == 16383);
  assert(Volume(5).apply(-3) == -1);
}

uint32_t random_value() {
  static uint32_t state = 0x12345678;
  state = state * 1664525u + 1013904223u;
  return state;
}

void secret_alphabet() {
  for (unsigned i = 0; i < 1000; ++i) {
    char guarded[11];
    std::memset(guarded, '#', sizeof(guarded));
    char* password = guarded + 1;
    makeSetupPassword(password, random_value);
    assert(password[8] == '\0');
    assert(std::strlen(password) == 8);
    assert(std::strpbrk(password, "0o1l") == nullptr);
    for (unsigned j = 0; j < 8; ++j) {
      assert(std::strchr("abcdefghijkmnpqrstuvwxyz23456789", password[j]));
    }
    assert(guarded[0] == '#');
    assert(guarded[10] == '#');
  }
}

void qr_text_fits_v2() {
  char text[33];
  const char password[] = "abcd2345";
  size_t length = wifiQrText(text, sizeof(text), "Emily", password);
  assert(length <= 32);
  assert(length == std::strlen("WIFI:T:WPA;S:Emily;P:abcd2345;;"));
  assert(std::strcmp(text, "WIFI:T:WPA;S:Emily;P:abcd2345;;") == 0);
  length = wifiQrText(text, sizeof(text), "a;b", "p:q");
  assert(std::strcmp(text, "WIFI:T:WPA;S:a\\;b;P:p\\:q;;") == 0);
  assert(length == std::strlen(text));
}

void qr_text_escapes_special_chars() {
  char text[64];
  const char expected[] = "WIFI:T:WPA;S:a\\\\\\;\\,\\:\\\";P:b\\\\\\;\\,\\:\\\";;";
  const size_t length = wifiQrText(text, sizeof(text), "a\\;,:\"", "b\\;,:\"");
  assert(length == sizeof(expected) - 1);
  assert(std::strcmp(text, expected) == 0);
  assert(wifiQrText(text, sizeof(text), "", "") == 18);
  assert(std::strcmp(text, "WIFI:T:WPA;S:;P:;;") == 0);
}

void qr_text_capacity() {
  const char expected[] = "WIFI:T:WPA;S:Emily;P:abcd2345;;";
  char guarded[sizeof(expected) + 2];
  for (size_t cap = 0; cap <= sizeof(expected); ++cap) {
    std::memset(guarded, '#', sizeof(guarded));
    char* text = guarded + 1;
    const size_t length = wifiQrText(text, cap, "Emily", "abcd2345");
    assert(guarded[0] == '#');
    assert(guarded[cap + 1] == '#');
    if (cap < sizeof(expected)) {
      assert(length == 0);
      if (cap > 0) assert(text[0] == '\0');
    } else {
      assert(length == sizeof(expected) - 1);
      assert(std::strcmp(text, expected) == 0);
    }
  }
  assert(wifiQrText(nullptr, 0, "Emily", "abcd2345") == 0);
}

void button_press_events() {
  using E = ButtonInput::Event;
  ButtonInput button;
  assert(button.update(true, 100) == E::None);
  assert(button.update(false, 110) == E::None);
  assert(button.update(true, 120) == E::None);
  assert(button.update(true, 150) == E::None);
  assert(button.update(false, 200) == E::None);
  assert(button.update(false, 230) == E::ShortPress);
  assert(button.update(false, 260) == E::None);
  assert(button.update(true, 1000) == E::None);
  assert(button.update(true, 1030) == E::None);
  assert(button.update(true, 3029) == E::None);
  assert(button.update(true, 3030) == E::LongPress);
  assert(button.update(true, 6000) == E::None);
  assert(button.update(false, 6100) == E::None);
  assert(button.update(false, 6130) == E::None);
  ButtonInput wrap;
  assert(wrap.update(true, UINT32_MAX - 100) == E::None);
  assert(wrap.update(true, UINT32_MAX - 70) == E::None);
  assert(wrap.update(true, 1930) == E::LongPress);
}

void store_order_and_evict() {
  WifiStore store;
  assert(store.count() == 0);
  store.remember("A", "pass-a");
  assert(store.count() == 1);
  store.remember("B", "pass-b");
  assert(store.count() == 2);
  store.remember("C", "pass-c");
  assert(store.count() == 3);
  store.remember("D", "pass-d");
  assert(store.count() == WifiStore::kMax);
  const char* ssids[] = {"D", "C", "B"};
  const char* passwords[] = {"pass-d", "pass-c", "pass-b"};
  const WifiStore& saved = store;
  for (int i = 0; i < saved.count(); ++i) {
    assert(std::strcmp(saved.at(i).ssid, ssids[i]) == 0);
    assert(std::strcmp(saved.at(i).pass, passwords[i]) == 0);
  }
}

void store_same_ssid_updates() {
  WifiStore store;
  store.remember("A", "old");
  store.remember("A", "first-update");
  assert(store.count() == 1);
  assert(std::strcmp(store.at(0).pass, "first-update") == 0);
  store.remember("B", "pass-b");
  store.remember("C", "pass-c");
  store.remember("B", "new-b");
  assert(store.count() == 3);
  assert(std::strcmp(store.at(0).ssid, "B") == 0);
  assert(std::strcmp(store.at(0).pass, "new-b") == 0);
  assert(std::strcmp(store.at(1).ssid, "C") == 0);
  assert(std::strcmp(store.at(2).ssid, "A") == 0);
  store.remember("A", "new-a");
  assert(store.count() == 3);
  assert(std::strcmp(store.at(0).ssid, "A") == 0);
  assert(std::strcmp(store.at(0).pass, "new-a") == 0);
  assert(std::strcmp(store.at(1).ssid, "B") == 0);
  assert(std::strcmp(store.at(2).ssid, "C") == 0);
  store.remember("a", "case-sensitive");
  assert(store.count() == 3);
  assert(std::strcmp(store.at(0).ssid, "a") == 0);
  assert(std::strcmp(store.at(1).ssid, "A") == 0);
}

void store_special_chars() {
  WifiStore store;
  const char ssid[] = u8"Nh\u00e0 T\u00e2m;1";
  const char punctuation[] = " ;,:\"\\";
  char password[64];
  for (size_t i = 0; i < 63; ++i) {
    password[i] = punctuation[i % (sizeof(punctuation) - 1)];
  }
  password[63] = '\0';
  store.remember(ssid, password);
  assert(store.count() == 1);
  assert(std::memcmp(store.at(0).ssid, ssid, sizeof(ssid)) == 0);
  assert(std::memcmp(store.at(0).pass, password, sizeof(password)) == 0);
  store.remember(punctuation, "");
  assert(store.count() == 2);
  assert(std::memcmp(store.at(0).ssid, punctuation, sizeof(punctuation)) == 0);
  assert(store.at(0).pass[0] == '\0');
  const char* scanned[] = {ssid, punctuation};
  const int32_t rssi[] = {-35, -70};
  assert(store.pickBest(scanned, rssi, 2) == 1);
}

void store_limits_and_invalid() {
  WifiStore store;
  const char ssid32[] = u8"\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0"
                         "\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0\u00e0";
  static_assert(sizeof(ssid32) == 33, "SSID fixture must be 32 bytes");
  char ssid33[34];
  std::memcpy(ssid33, ssid32, 32);
  ssid33[32] = 'x';
  ssid33[33] = '\0';
  char password64[65];
  std::memset(password64, 'p', 64);
  password64[64] = '\0';
  store.remember("A", "pass-a");
  store.remember("B", "pass-b");
  store.remember(ssid32, "");
  assert(store.count() == 3);
  assert(std::memcmp(store.at(0).ssid, ssid32, sizeof(ssid32)) == 0);
  const SavedNet before[] = {store.at(0), store.at(1), store.at(2)};
  const char* invalidSsids[] = {ssid33, "B", "new", "", nullptr, "A"};
  const char* invalidPasses[] = {"pass", password64, password64,
                                "pass", "pass", nullptr};
  for (int attempt = 0; attempt < 6; ++attempt) {
    store.remember(invalidSsids[attempt], invalidPasses[attempt]);
    assert(store.count() == 3);
    for (int i = 0; i < 3; ++i) {
      assert(std::strcmp(store.at(i).ssid, before[i].ssid) == 0);
      assert(std::strcmp(store.at(i).pass, before[i].pass) == 0);
    }
  }
}

void store_copies_inputs() {
  WifiStore store;
  char ssid[] = "A";
  char password[] = "original";
  store.remember(ssid, password);
  ssid[0] = 'B';
  password[0] = 'x';
  assert(std::strcmp(store.at(0).ssid, "A") == 0);
  assert(std::strcmp(store.at(0).pass, "original") == 0);
  store.remember("B", "pass-b");
  store.remember("C", "pass-c");
  store.remember(store.at(2).ssid, store.at(2).pass);
  assert(store.count() == 3);
  assert(std::strcmp(store.at(0).ssid, "A") == 0);
  assert(std::strcmp(store.at(0).pass, "original") == 0);
  assert(std::strcmp(store.at(1).ssid, "C") == 0);
  assert(std::strcmp(store.at(2).ssid, "B") == 0);
}

void pick_strongest_saved() {
  WifiStore store;
  store.remember("A", "pass-a");
  store.remember("B", "pass-b");
  const char* scanned[] = {"B", "C", "A"};
  const int32_t rssi[] = {-40, -30, -70};
  assert(store.pickBest(scanned, rssi, 3) == 0);
  const int32_t strongerA[] = {-80, -30, -40};
  assert(store.pickBest(scanned, strongerA, 3) == 1);
  const char* repeated[] = {"A", "B", "A"};
  const int32_t repeatedRssi[] = {-80, -50, -20};
  assert(store.pickBest(repeated, repeatedRssi, 3) == 1);
  const int32_t tiedRssi[] = {-40, -40, -40};
  assert(store.pickBest(repeated, tiedRssi, 3) == 1);
  const char* weakest[] = {"A"};
  const int32_t minimum[] = {INT32_MIN};
  assert(store.pickBest(weakest, minimum, 1) == 1);
}

void pick_none() {
  WifiStore store;
  const char* scanned[] = {nullptr, "", "C", "a"};
  const int32_t rssi[] = {-10, -20, -30, -40};
  assert(store.pickBest(scanned, rssi, 4) == -1);
  store.remember("A", "pass-a");
  assert(store.pickBest(scanned, rssi, 4) == -1);
  assert(store.pickBest(scanned, rssi, 0) == -1);
  assert(store.pickBest(scanned, rssi, -1) == -1);
  assert(store.pickBest(nullptr, rssi, 1) == -1);
  assert(store.pickBest(scanned, nullptr, 1) == -1);
  assert(store.pickBest(nullptr, nullptr, 0) == -1);
  const char* withMatch[] = {nullptr, "", "A"};
  assert(store.pickBest(withMatch, rssi, 3) == 0);
}

void classify_e1_e2() {
  NetInputs input{};
  input.setupActive = true;
  input.hadWifi = true;
  input.wifiDownMs = 30000;
  input.setupResult = 1;
  assert(classify(input) == NetError::E1);
  input.setupResult = 2;
  assert(classify(input) == NetError::E2);
  input.wifiUp = true;
  input.upNoTimeMs = 20000;
  input.upNoServerMs = 20000;
  assert(classify(input) == NetError::E2);
  input.timeSynced = true;
  assert(classify(input) == NetError::E2);
  input.serverReady = true;
  input.setupResult = 1;
  assert(classify(input) == NetError::E1);
  input.setupResult = 2;
  assert(classify(input) == NetError::E2);
  input.setupActive = false;
  assert(classify(input) == NetError::None);
  input.serverReady = false;
  assert(classify(input) == NetError::E4);
  input = NetInputs{};
  input.setupResult = 1;
  assert(classify(input) == NetError::None);
  input.setupResult = 2;
  assert(classify(input) == NetError::None);
  input.setupActive = true;
  input.setupResult = 0;
  assert(classify(input) == NetError::None);
}

void classify_e5_30s() {
  NetInputs input{};
  input.hadWifi = true;
  input.wifiDownMs = 29999;
  assert(classify(input) == NetError::None);
  input.wifiDownMs = 30000;
  assert(classify(input) == NetError::E5);
  input.wifiDownMs = UINT32_MAX;
  assert(classify(input) == NetError::E5);
  input.hadWifi = false;
  assert(classify(input) == NetError::None);
  input.hadWifi = true;
  input.wifiUp = true;
  assert(classify(input) == NetError::None);
  input.wifiUp = false;
  input.setupActive = true;
  // Đang cài đặt: lỗi vận hành không được che QR (chỉ E1/E2 hiện).
  assert(classify(input) == NetError::None);
  input.setupActive = false;
  input.serverReady = true;  // cờ server cũ chưa kịp xoá khi mất WiFi
  assert(classify(input) == NetError::E5);
}

void classify_e3_vs_e4() {
  NetInputs input{};
  input.wifiUp = true;
  input.upNoTimeMs = 19999;
  input.upNoServerMs = 20000;
  assert(classify(input) == NetError::None);
  input.upNoTimeMs = 20000;
  assert(classify(input) == NetError::E3);
  input.wifiUp = false;
  assert(classify(input) == NetError::None);
  input.wifiUp = true;
  input.timeSynced = true;
  input.upNoServerMs = 19999;
  assert(classify(input) == NetError::None);
  input.upNoServerMs = 20000;
  assert(classify(input) == NetError::E4);
  input.wifiUp = false;
  assert(classify(input) == NetError::None);
}

void classify_none_when_ready() {
  NetInputs input{};
  assert(classify(input) == NetError::None);
  input.wifiUp = true;
  input.timeSynced = true;
  input.serverReady = true;
  input.hadWifi = true;
  input.wifiDownMs = 30000;
  input.upNoTimeMs = 20000;
  input.upNoServerMs = 20000;
  assert(classify(input) == NetError::None);
  input.timeSynced = false;
  assert(classify(input) == NetError::None);
  input.wifiUp = false;  // mất WiFi > 30 s thắng cờ server cũ
  assert(classify(input) == NetError::E5);
}

void combo_3s_once() {
  PairCombo combo;
  assert(!combo.update(true, true, 0));
  assert(!combo.update(true, true, 2999));
  assert(combo.update(true, true, 3000));
  assert(!combo.update(true, true, 3000));
  assert(!combo.update(true, true, 3001));
  assert(!combo.update(true, true, 100000));
  assert(!combo.update(false, false, 100001));
  assert(!combo.update(true, true, 100100));
  assert(combo.update(true, true, 103101));
  assert(!combo.update(true, true, 106101));
}

void combo_reset_on_release() {
  for (int released = 0; released < 2; ++released) {
    const bool releaseLeft = released == 0;
    PairCombo combo;
    assert(!combo.update(false, false, 0));
    assert(!combo.update(true, false, 100));
    assert(!combo.update(true, false, 5000));
    assert(!combo.update(true, true, 6000));
    assert(!combo.update(!releaseLeft, releaseLeft, 8999));
    assert(!combo.update(true, true, 9000));
    assert(!combo.update(true, true, 11999));
    assert(combo.update(true, true, 12000));
    assert(!combo.update(!releaseLeft, releaseLeft, 12001));
    assert(!combo.update(true, true, 13000));
    assert(!combo.update(true, true, 15999));
    assert(combo.update(true, true, 16000));
  }
}

void combo_rollover() {
  PairCombo combo;
  assert(!combo.update(true, true, UINT32_MAX - 1000));
  assert(!combo.update(true, true, 1998));
  assert(combo.update(true, true, 1999));
  assert(!combo.update(true, true, 2000));
}

}  // namespace

int main() {
  flow_open_shows_qr1();
  flow_auto_qr2_on_join();
  flow_manual_not_overridden();
  flow_station_flapping();
  flow_timeout_5min();
  flow_no_timeout_while_connected();
  flow_long_cancels();
  flow_double_press_exits();
  flow_close_and_reopen();
  flow_timeout_rollover();
  flow_disconnect_starts_timeout();
  volume_clamps();
  volume_scaling_boundaries();
  secret_alphabet();
  qr_text_fits_v2();
  qr_text_escapes_special_chars();
  qr_text_capacity();
  button_press_events();
  store_order_and_evict();
  store_same_ssid_updates();
  store_special_chars();
  store_limits_and_invalid();
  store_copies_inputs();
  pick_strongest_saved();
  pick_none();
  classify_e1_e2();
  classify_e5_30s();
  classify_e3_vs_e4();
  classify_none_when_ready();
  combo_3s_once();
  combo_reset_on_release();
  combo_rollover();
}
