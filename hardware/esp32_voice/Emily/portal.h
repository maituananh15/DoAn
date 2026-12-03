#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>
#include <atomic>
#include <esp_wifi.h>
#include "setup_flow.h"
#include "setup_secret.h"

namespace emily_portal {
inline WebServer web(80);
inline DNSServer dns;
inline bool active = false, scheduled = false, trying = false, succeeded = false;
inline char password[9]{};
inline String nonce, nextSSID, nextPassword;
inline const char* status = "idle";
inline uint32_t applyAt = 0, startedAt = 0, resultAt = 0;
inline int8_t setupResult = 0;
inline std::atomic<uint8_t> reason{0};
inline std::atomic<bool> watchDisconnect{false};
inline SetupFlow* flow = nullptr;
inline void (*saveNetwork)(const char*, const char*) = nullptr;

inline void renewNonce() {
  char value[33];
  snprintf(value, sizeof(value), "%08lx%08lx%08lx%08lx",
           (unsigned long)esp_random(), (unsigned long)esp_random(),
           (unsigned long)esp_random(), (unsigned long)esp_random());
  nonce = value;
}

inline bool localRequest() {
  if (!active || web.client().localIP() != WiFi.softAPIP()) {
    web.send(403, "text/plain", "Local setup only");
    return false;
  }
  web.sendHeader("Cache-Control", "no-store");
  return true;
}

inline void servePage() {
  if (!localRequest()) return;
  String html = R"HTML(<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Kết nối WiFi cho Emily</title><style>body{background:#fff;color:#17212b;font:18px sans-serif;max-width:500px;margin:24px auto;padding:16px}select,input,button{box-sizing:border-box;width:100%;padding:12px;margin:8px 0;font:inherit}</style><h1>Kết nối WiFi cho Emily</h1><p>Chọn mạng WiFi 2,4 GHz có Internet.</p><button id="scan" type="button">Quét lại</button><form id="form"><label>Mạng WiFi<select id="nets" name="ssid" required></select></label><label>Mật khẩu<input id="password" name="password" type="password" minlength="8" maxlength="63" required></label><label><input id="open" style="width:auto" type="checkbox" name="open" value="1">Mạng không mật khẩu</label><input id="nonce" type="hidden" name="nonce" value=")HTML";
  html += nonce;
  html += R"HTML("><button id="connect">Kết nối</button></form><p id="msg" role="status"></p><script>
const msg=document.getElementById('msg'),form=document.getElementById('form'),nets=document.getElementById('nets'),pass=document.getElementById('password'),openNet=document.getElementById('open'),connect=document.getElementById('connect'),scanButton=document.getElementById('scan'),nonce=document.getElementById('nonce');
let pollTimer,scanTimer,busy=false,scanning=false;
const messages={connecting:'Đang kết nối…',wrong_password:'Sai mật khẩu, nhập lại.',no_ap:'Không thấy mạng này. Hãy dùng WiFi 2,4 GHz.',ok:'Thành công! Robot đang kết nối máy chủ.'};
openNet.onchange=()=>{pass.disabled=openNet.checked;pass.required=!openNet.checked;if(openNet.checked)pass.value='';};
async function scan(){if(busy)return;scanning=true;scanButton.disabled=true;clearTimeout(scanTimer);msg.textContent='Đang quét…';try{const r=await fetch('/scan',{cache:'no-store'});if(r.status===202){scanTimer=setTimeout(scan,1500);return;}if(!r.ok)throw 0;const a=await r.json();nets.replaceChildren();for(const n of a){const o=document.createElement('option');o.value=n.ssid;o.textContent=n.ssid+' ('+n.rssi+' dBm)';nets.append(o);}msg.textContent=a.length?'Chọn mạng rồi nhập mật khẩu.':'Không tìm thấy mạng.';}catch(e){msg.textContent='Không quét được, bấm quét lại.';}scanning=false;scanButton.disabled=false;}
async function poll(){clearTimeout(pollTimer);try{const r=await fetch('/status',{cache:'no-store'});if(!r.ok)throw 0;const s=await r.json();nonce.value=s.nonce;if(s.status==='idle'){if(!scanning)scan();return;}msg.textContent=messages[s.status]||'';busy=s.status==='connecting'||s.status==='ok';connect.disabled=busy;scanButton.disabled=busy;if(s.status!=='connecting')return;}catch(e){msg.textContent='Đang chờ robot. Hãy giữ kết nối với mạng Emily.';}pollTimer=setTimeout(poll,1000);}
form.onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;connect.disabled=true;scanButton.disabled=true;clearTimeout(scanTimer);msg.textContent=messages.connecting;try{const body=new URLSearchParams(new FormData(form));if(openNet.checked)body.set('password','');const r=await fetch('/save',{method:'POST',body});if(!r.ok){busy=false;connect.disabled=false;scanButton.disabled=false;msg.textContent=await r.text();return;}nonce.value=(await r.json()).nonce;pollTimer=setTimeout(poll,1000);}catch(e){pollTimer=setTimeout(poll,1000);}};
scanButton.onclick=scan;poll();
</script></html>)HTML";
  web.send(200, "text/html; charset=utf-8", html);
}

inline int8_t classifyReason(uint8_t value) {
  switch (value) {
    case WIFI_REASON_AUTH_FAIL:
    case WIFI_REASON_AUTH_EXPIRE:
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_802_1X_AUTH_FAILED: return 1;
    case WIFI_REASON_NO_AP_FOUND: return 2;
    default: return 0;
  }
}

inline void close() {
  if (!active) return;
  watchDisconnect.store(false);
  if (trying) WiFi.disconnect(false, false);
  web.stop();
  dns.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  active = scheduled = trying = succeeded = false;
  setupResult = 0;
  nextPassword = "";
  nonce = "";
  memset(password, 0, sizeof(password));
  Serial.println("SETUP CLOSED");
}
}  // namespace emily_portal

inline void initPortal(SetupFlow& setup, void (*save)(const char*, const char*)) {
  using namespace emily_portal;
  flow = &setup;
  saveNetwork = save;
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t info) {
    if (watchDisconnect.load()) reason.store(info.wifi_sta_disconnected.reason);
  }, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  web.on("/", HTTP_GET, servePage);
  web.on("/hotspot-detect.html", HTTP_GET, servePage);
  web.on("/library/test/success.html", HTTP_GET, servePage);
  web.on("/generate_204", HTTP_GET, servePage);
  web.on("/gen_204", HTTP_GET, servePage);
  web.on("/scan", HTTP_GET, []() {
    if (!localRequest()) return;
    if (scheduled || trying || succeeded) { web.send(409, "text/plain", "Busy"); return; }
    int n = WiFi.scanComplete();
    if (n == WIFI_SCAN_FAILED) {
      WiFi.scanNetworks(true, false);
      web.send(202, "text/plain", "");
      return;
    }
    if (n == WIFI_SCAN_RUNNING) { web.send(202, "text/plain", ""); return; }
    JsonDocument d;
    JsonArray list = d.to<JsonArray>();
    for (int i = 0; i < n && list.size() < 20; ++i) {
      String name = WiFi.SSID(i);
      if (name.isEmpty()) continue;
      JsonObject item = list.add<JsonObject>();
      item["ssid"] = name;
      item["rssi"] = WiFi.RSSI(i);
    }
    String body;
    serializeJson(d, body);
    WiFi.scanDelete();
    web.send(200, "application/json", body);
  });
  web.on("/status", HTTP_GET, []() {
    if (!localRequest()) return;
    JsonDocument d;
    d["status"] = status;
    d["nonce"] = nonce;
    String body;
    serializeJson(d, body);
    web.send(200, "application/json", body);
  });
  web.on("/save", HTTP_POST, []() {
    if (!localRequest()) return;
    if (nonce.isEmpty() || web.arg("nonce") != nonce) {
      web.send(403, "text/plain", "Invalid request");
      return;
    }
    if (scheduled || trying || succeeded) { web.send(409, "text/plain", "Busy"); return; }
    String name = web.arg("ssid"), pass = web.arg("password");
    bool open = web.arg("open") == "1";
    if (name.isEmpty() || name.length() > 32 || pass.length() > 63 ||
        strlen(name.c_str()) != name.length() || strlen(pass.c_str()) != pass.length() ||
        (!open && pass.length() < 8) || (open && !pass.isEmpty())) {
      web.send(400, "text/plain; charset=utf-8", "Kiểm tra tên mạng/mật khẩu. Mạng mở cần đánh dấu và để trống mật khẩu.");
      return;
    }
    nextSSID = name;
    nextPassword = pass;
    applyAt = millis() + 500;
    scheduled = true;
    setupResult = 0;
    status = "connecting";
    renewNonce();  // A POST consumes its nonce even if association later fails.
    JsonDocument d;
    d["nonce"] = nonce;
    String body;
    serializeJson(d, body);
    web.send(200, "application/json", body);
  });
  web.onNotFound([]() {
    if (!localRequest()) return;
    web.sendHeader("Location", "http://10.0.0.1/");
    web.send(302, "text/plain", "");
  });
}

inline bool portalActive() { return emily_portal::active; }
inline const char* portalPassword() { return emily_portal::password; }
inline int8_t portalSetupResult() { return emily_portal::setupResult; }

inline void portalSync(SetupFlow& flow) {
  using namespace emily_portal;
  if (!flow.active()) { close(); return; }
  if (active) return;
  makeSetupPassword(password, esp_random);
  renewNonce();
  WiFi.mode(WIFI_AP_STA);
  const IPAddress ip(10, 0, 0, 1);
  if (!WiFi.softAPConfig(ip, ip, IPAddress(255, 255, 255, 0)) ||
      !WiFi.softAP("Emily", password)) {
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    flow.close();
    Serial.println("SETUP AP ERROR");
    return;
  }
  scheduled = trying = succeeded = false;
  setupResult = 0;
  status = "idle";
  active = true;
  dns.start(53, "*", ip);
  web.begin();
  Serial.println("SETUP OPEN");
}

inline void portalTick(uint32_t now) {
  using namespace emily_portal;
  if (!active) return;
  dns.processNextRequest();
  web.handleClient();
  if (scheduled && int32_t(now - applyAt) >= 0) {
    scheduled = false;
    esp_wifi_scan_stop();
    WiFi.scanDelete();
    WiFi.setAutoReconnect(false);
    WiFi.disconnect(false, false);
    reason.store(0);
    watchDisconnect.store(true);
    startedAt = now;
    trying = true;
    WiFi.begin(nextSSID.c_str(), nextPassword.c_str());
    Serial.println("WIFI CONNECT REQUESTED");
  }
  if (trying) {
    if (WiFi.status() == WL_CONNECTED && WiFi.SSID() == nextSSID) {
      trying = false;
      succeeded = true;
      resultAt = now;
      status = "ok";
      watchDisconnect.store(false);
      WiFi.setAutoReconnect(true);
      if (saveNetwork) saveNetwork(nextSSID.c_str(), nextPassword.c_str());
      nextPassword = "";
      Serial.println("WIFI CONNECTED");
    } else {
      int8_t result = classifyReason(reason.load());
      if (result || uint32_t(now - startedAt) >= 20000) {
        setupResult = result ? result : 2;
        status = setupResult == 1 ? "wrong_password" : "no_ap";
        resultAt = now;
        trying = false;
        watchDisconnect.store(false);
        WiFi.disconnect(false, false);
        nextPassword = "";
        Serial.println("WIFI SETUP FAILED");
      }
    }
  }
  if (setupResult && uint32_t(now - resultAt) >= 4000) {
    setupResult = 0;
    if (flow->screen() == Screen::Qr1) flow->middleShort(now);
  }
  if (succeeded && uint32_t(now - resultAt) >= 8000) flow->close();
}
