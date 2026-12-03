#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <time.h>
#include "button_input.h"
#include "pair_combo.h"
#include "setup_flow.h"
#include "wifi_store.h"
#include "volume.h"
#include "net_status.h"
#include "audio_out.h"
#include "mic_in.h"
#include "display.h"
#include "portal.h"
#include "link.h"
#include "error_clips.h"

constexpr uint8_t LEFT_PIN = 17, MIDDLE_PIN = 3, RIGHT_PIN = 18;
Preferences settings;
SetupFlow flow;
WifiStore networks;
Volume volume;
ButtonInput leftButton, middleButton, rightButton;
PairCombo pairCombo;
bool settingsReady = false, selectingNetwork = false, scanDue = false;
bool wasWifiUp = false, wasTimed = false, wasServerReady = false;
uint32_t wifiDownSince = 0, wifiUpSince = 0, noServerSince = 0, lastScan = 0;
NetError previousError = NetError::None;
uint32_t errorSpokenAt[6]{};
bool errorSpoken[6]{};

void loadSettings() {
  settingsReady = settings.begin("emily", false);
  if (!settingsReady) { Serial.println("NVS ERROR"); return; }
  volume = Volume(settings.getUChar("volume", 6));
  uint8_t count = settings.getUChar("count", 0);
  if (!count || count > WifiStore::kMax ||
      settings.getBytesLength("nets") != count * sizeof(SavedNet)) return;
  SavedNet stored[WifiStore::kMax]{};
  if (settings.getBytes("nets", stored, count * sizeof(SavedNet)) != count * sizeof(SavedNet)) return;
  for (int i = count - 1; i >= 0; --i) {
    if (!memchr(stored[i].ssid, '\0', sizeof(stored[i].ssid)) ||
        !memchr(stored[i].pass, '\0', sizeof(stored[i].pass))) continue;
    networks.remember(stored[i].ssid, stored[i].pass);
  }
}

void rememberNetwork(const char* ssid, const char* password) {
  networks.remember(ssid, password);
  if (!settingsReady) return;
  SavedNet stored[WifiStore::kMax]{};
  for (int i = 0; i < networks.count(); ++i) stored[i] = networks.at(i);
  size_t bytes = networks.count() * sizeof(SavedNet);
  bool saved = settings.putBytes("nets", stored, bytes) == bytes;
  if (saved) saved = settings.putUChar("count", networks.count()) == 1;
  Serial.println(saved ? "WIFI SAVED" : "NVS WRITE ERROR");
}

void selectSavedNetwork(uint32_t now) {
  if (flow.active()) {
    if (selectingNetwork) {
      esp_wifi_scan_stop();
      WiFi.scanDelete();
      selectingNetwork = false;
    }
    return;
  }
  if (WiFi.status() == WL_CONNECTED || !networks.count()) return;
  if (!selectingNetwork && (scanDue ||
      (uint32_t(now - wifiDownSince) >= 30000 && uint32_t(now - lastScan) >= 30000))) {
    WiFi.scanDelete();
    WiFi.scanNetworks(true, false);
    selectingNetwork = true;
    scanDue = false;
    lastScan = now;
  }
  if (!selectingNetwork) return;
  int n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING) return;
  selectingNetwork = false;
  if (n < 0) return;
  const char* visible[WifiStore::kMax]{};
  int32_t strengths[WifiStore::kMax]{};
  int found = 0;
  for (int saved = 0; saved < networks.count(); ++saved) {
    bool seen = false;
    int32_t best = -127;
    for (int i = 0; i < n; ++i) {
      if (WiFi.SSID(i) == networks.at(saved).ssid) {
        int32_t signal = WiFi.RSSI(i);
        if (!seen || signal > best) best = signal;
        seen = true;
      }
    }
    if (seen) { visible[found] = networks.at(saved).ssid; strengths[found++] = best; }
  }
  int chosen = networks.pickBest(visible, strengths, found);
  WiFi.scanDelete();
  if (chosen >= 0) {
    const SavedNet& net = networks.at(chosen);
    WiFi.begin(net.ssid, net.pass);
    Serial.println("WIFI SAVED CONNECT");
  }
}

void volumeChanged(uint32_t now) {
  audioSetVolume(volume.level());
  if (settingsReady && settings.putUChar("volume", volume.level()) != 1) Serial.println("NVS WRITE ERROR");
  audioBeep();
  displayVolume(now);
}

void handleButtons(uint32_t now) {
  bool left = digitalRead(LEFT_PIN) == LOW, right = digitalRead(RIGHT_PIN) == LOW;
  auto leftEvent = leftButton.update(left, now);
  auto rightEvent = rightButton.update(right, now);
  auto middleEvent = middleButton.update(digitalRead(MIDDLE_PIN) == LOW, now);
  if (leftEvent == ButtonInput::Event::ShortPress && volume.down()) volumeChanged(now);
  if (rightEvent == ButtonInput::Event::ShortPress && volume.up()) volumeChanged(now);
  if (pairCombo.update(left, right, now) && serverReady) linkPairRequest();
  if (middleEvent == ButtonInput::Event::None) return;
  if (displayPairVisible(now)) displayDismissPair();
  else if (middleEvent == ButtonInput::Event::ShortPress) flow.middleShort(now);
  else if (middleEvent == ButtonInput::Event::LongPress) flow.middleLong(now);
}

NetError networkError(uint32_t now) {
  bool up = WiFi.status() == WL_CONNECTED;
  bool timed = up && time(nullptr) > 1700000000;
  if (up && !wasWifiUp) wifiUpSince = now;
  if (!up && wasWifiUp) wifiDownSince = now;
  if (timed && (!wasTimed || (wasServerReady && !serverReady))) noServerSince = now;
  wasWifiUp = up;
  wasTimed = timed;
  wasServerReady = serverReady;
  NetInputs inputs{flow.active(), portalSetupResult(), up, uint32_t(now - wifiDownSince),
                   networks.count() > 0, timed, uint32_t(now - wifiUpSince),
                   serverReady, uint32_t(now - noServerSince)};
  return classify(inputs);
}

void announceError(NetError error, uint32_t now) {
  if (error != previousError && error != NetError::None) {
    uint8_t code = static_cast<uint8_t>(error);
    if (!errorSpoken[code] || uint32_t(now - errorSpokenAt[code]) >= 60000) {
      errorSpoken[code] = true;
      errorSpokenAt[code] = now;
      const ErrorClip* clip = findErrorClip(code);
      if (clip) audioPlayLocalADPCM(clip->data, clip->length);
    }
    Serial.printf("NET E%u\n", unsigned(code));
  }
  previousError = error;
}

void setup() {
  Serial.begin(115200);
  pinMode(LEFT_PIN, INPUT_PULLUP);
  pinMode(MIDDLE_PIN, INPUT_PULLUP);
  pinMode(RIGHT_PIN, INPUT_PULLUP);
  loadSettings();
  initAudio();
  audioSetVolume(volume.level());
  initMic();
  initDisplay();
  WiFi.persistent(false);  // Provisioning credentials stay in RAM until GOT_IP.
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  initPortal(flow, rememberNetwork);
  configTime(0, 0, "pool.ntp.org", "time.google.com", "time.cloudflare.com");
  wifiDownSince = millis();
  if (networks.count()) scanDue = true;
  else flow.showNoWifi();
  Serial.println("BOOT EMILY");
}

void loop() {
  uint32_t now = millis();
  handleButtons(now);
  selectSavedNetwork(now);
  bool wasPortalActive = portalActive();
  portalSync(flow);
  portalTick(millis());
  now = millis();
  flow.stations(WiFi.softAPgetStationNum(), now);
  flow.tick(now);
  portalSync(flow);
  if (wasPortalActive && !portalActive()) {
    scanDue = networks.count() && WiFi.status() != WL_CONNECTED;
    if (!networks.count()) flow.showNoWifi();
  }
  linkTick(now);
  now = millis();
  NetError error = networkError(now);
  announceError(error, now);
  FaceState face = audioLocalActive() ? FaceState::Speaking : linkFace();
  displayRender(now, error, flow.screen(), portalPassword(), serverReady, face,
                volume.level(), micLevel(), audioMouthLevel());
  if (Serial.available() && Serial.read() == '?') {
    Serial.printf("STATUS setup=%d clients=%u wifi=%d server=%d volume=%u error=%u heap=%u uptime=%lu\n",
                  flow.active(), unsigned(WiFi.softAPgetStationNum()), int(WiFi.status()),
                  serverReady, unsigned(volume.level()), unsigned(error),
                  unsigned(ESP.getFreeHeap()), (unsigned long)now);
  }
  delay(2);
}
