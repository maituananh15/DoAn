#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WebSocketsClient.h>
#include <WiFi.h>
#include <ctype.h>
#include <time.h>
#include "audio_out.h"
#include "display.h"
#include "mic_in.h"
#include "pairing.h"
#include "trust_roots.h"

inline bool serverReady = false;

namespace emily_link {
inline WebSocketsClient ws;
inline String session, authHeaders;
inline uint8_t sessionBytes[16]{};
inline bool started = false, connected = false, micOn = false, sendingMic = false;
inline uint32_t connectedAt = 0, lastReceive = 0, lastPing = 0;
inline uint32_t pingSequence = 0, micSequence = 0, lastProgress = 0, reported = 0;
inline uint32_t micAudioGeneration = 0;
inline FaceState face = FaceState::Idle;

inline bool sendJSON(JsonDocument& document) {
  uint8_t buffer[WEBSOCKETS_MAX_HEADER_SIZE + 512]{};
  size_t n = measureJson(document);
  if (n > 512) return false;
  serializeJson(document, buffer + WEBSOCKETS_MAX_HEADER_SIZE, 512);
  // Header space requests a single TLS write for the whole WebSocket frame.
  return ws.sendTXT(buffer, n, true);
}

inline bool sendControl(const char* type) {
  JsonDocument d;
  d["type"] = type;
  d["session"] = session;
  if (!strcmp(type, "ping")) d["seq"] = ++pingSequence;
  return sendJSON(d);
}

inline void reset() {
  audioAbort();
  micFlush();
  serverReady = micOn = sendingMic = connected = false;
  session = "";
  memset(sessionBytes, 0, sizeof(sessionBytes));
  displayDismissPair();
  face = FaceState::Idle;
}

inline void reject() {
  Serial.println("WSS PROTOCOL ERROR");
  ws.disconnect();
}

inline uint32_t readBE(const uint8_t* p) {
  return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | p[3];
}

inline void event(WStype_t type, uint8_t* payload, size_t size) {
  uint32_t now = millis();
  if (type == WStype_DISCONNECTED) {
    reset();
    Serial.println("WSS DISCONNECTED");
    return;
  }
  if (type == WStype_CONNECTED) {
    connected = true;
    connectedAt = lastReceive = now;
    Serial.println("WSS TLS CONNECTED");
    return;
  }
  if (type == WStype_BIN) {
    if (!serverReady || size < 24 || memcmp(payload, sessionBytes, 16)) { reject(); return; }
    lastReceive = now;
    uint32_t turn = readBE(payload + 16), seq = readBE(payload + 20);
    if (!turn) { reject(); return; }
    // audioPush ignores a stale/completed/cancelled turn before decoding it.
    if (!audioPush(turn, payload + 24, size - 24, seq)) reject();
    return;
  }
  if (type != WStype_TEXT) return;
  if (size > 1024) { reject(); return; }
  JsonDocument d;
  if (deserializeJson(d, payload, size) || !d.is<JsonObject>()) { reject(); return; }
  const char* kind = d["type"] | "";
  const char* sid = d["session"] | "";
  if (!strcmp(kind, "hello")) {
    if (!session.isEmpty() || !d["protocol"].is<unsigned>() ||
        d["protocol"].as<unsigned>() != 2 || strlen(sid) != 32) { reject(); return; }
    for (int i = 0; i < 32; ++i) {
      if (!isxdigit(static_cast<unsigned char>(sid[i]))) { reject(); return; }
    }
    session = sid;
    for (int i = 0; i < 16; ++i) {
      char pair[] = {sid[i * 2], sid[i * 2 + 1], '\0'};
      sessionBytes[i] = strtoul(pair, nullptr, 16);
    }
    micSequence = pingSequence = 0;
    lastReceive = lastPing = now;
    if (!sendControl("ready")) ws.disconnect();
    return;
  }
  if (session.length() != 32 || session != sid) { reject(); return; }
  lastReceive = now;
  if (!strcmp(kind, "ready")) {
    if (serverReady) { reject(); return; }
    serverReady = true;
    Serial.println("WSS AUTH READY");
    return;
  }
  if (!serverReady) { reject(); return; }
  if (!strcmp(kind, "pong")) return;
  if (!strcmp(kind, "mic")) {
    if (!d["on"].is<bool>()) { reject(); return; }
    micOn = d["on"].as<bool>();
    if (micOn) micSequence = 0;
    sendingMic = false;
    micFlush();
  } else if (!strcmp(kind, "state")) {
    const char* value = d["state"] | "";
    if (!strcmp(value, "idle")) face = FaceState::Idle;
    else if (!strcmp(value, "listening")) face = FaceState::Listening;
    else if (!strcmp(value, "thinking")) face = FaceState::Thinking;
    else if (!strcmp(value, "speaking")) face = FaceState::Speaking;
    else reject();
  } else if (!strcmp(kind, "audio_begin")) {
    if (!d["turn"].is<uint32_t>() || !d["total"].is<uint32_t>() ||
        !d["rate"].is<uint32_t>() || !d["window"].is<uint32_t>() ||
        d["rate"].as<uint32_t>() != 24000 || d["window"].as<uint32_t>() != AUDIO_WINDOW ||
        (strcmp(d["codec"] | "", "ima-adpcm") && strcmp(d["codec"] | "", "pcm16")) ||
        !audioBegin(d["turn"].as<uint32_t>(), d["total"].as<uint32_t>(),
                    !strcmp(d["codec"] | "", "pcm16"))) { reject(); return; }
    reported = 0;
    lastProgress = now;
    sendingMic = false;
    micFlush();
    JsonDocument reply;
    reply["type"] = "audio_ready";
    reply["session"] = session;
    reply["turn"] = d["turn"].as<uint32_t>();
    if (!sendJSON(reply)) ws.disconnect();
  } else if (!strcmp(kind, "audio_end") || !strcmp(kind, "cancel")) {
    if (!d["turn"].is<uint32_t>() || !d["turn"].as<uint32_t>()) { reject(); return; }
    uint32_t turn = d["turn"].as<uint32_t>();
    if (!strcmp(kind, "cancel")) audioCancel(turn);
    else if (!audioEnd(turn)) reject();
  } else if (!strcmp(kind, "pair_code")) {
    const char* code = d["code"] | "";
    if (strlen(code) != 6 || !d["expires_in"].is<uint32_t>()) { reject(); return; }
    for (int i = 0; i < 6; ++i) {
      if (code[i] < '0' || code[i] > '9') { reject(); return; }
    }
    displayPairCode(code, d["expires_in"].as<uint32_t>(), now);
  } else if (!strcmp(kind, "pair_error")) {
    displayPairError(now);
  } else {
    reject();
  }
}

inline void sendMicrophone() {
  int16_t pcm[512];
  // Bound work per loop so button/portal/display processing cannot starve.
  for (int frame = 0; frame < 4 && micTake(pcm); ++frame) {
    uint8_t packet[WEBSOCKETS_MAX_HEADER_SIZE + 24 + 262]{};
    uint8_t* data = packet + WEBSOCKETS_MAX_HEADER_SIZE;
    memcpy(data, sessionBytes, 16);
    for (int i = 0; i < 4; ++i) data[20 + i] = (micSequence >> (24 - 8 * i)) & 255;
    size_t encoded = encodeADPCM(pcm, 512, data + 24, 262);
    if (!encoded || !ws.sendBIN(packet, 24 + encoded, true)) { ws.disconnect(); return; }
    ++micSequence;
  }
}
}  // namespace emily_link

inline FaceState linkFace() { return emily_link::face; }

inline void linkPairRequest() {
  if (serverReady && !emily_link::sendControl("pair_request")) emily_link::ws.disconnect();
}

inline void linkTick(uint32_t now) {
  using namespace emily_link;
  if (WiFi.status() != WL_CONNECTED) {
    if (started) { ws.disconnect(); reset(); started = false; }
    return;
  }
  if (!started && time(nullptr) > 1700000000) {
    // WebSocketsClient adds CRLF; a trailing CRLF here would end HTTP early.
    authHeaders = "Authorization: Bearer " + String(DEVICE_TOKEN) + "\r\nX-Device-ID: emily-01";
    ws.beginSslWithCA("robot.ragbhxh.bond", 443, "/device", ROOT_CA, "");
    ws.setExtraHeaders(authHeaders.c_str());
    ws.onEvent(event);
    ws.setReconnectInterval(3000 + esp_random() % 1000);
    ws.enableHeartbeat(10000, 5000, 2);
    started = true;
    Serial.println("WSS START");
  }
  if (!started) return;
  ws.loop();
  now = millis();
  if (connected && ((!serverReady && uint32_t(now - connectedAt) >= 5000) ||
                    uint32_t(now - lastReceive) >= 25000)) { ws.disconnect(); return; }
  if (!serverReady) return;
  if (uint32_t(now - lastPing) >= 5000) {
    lastPing = now;
    if (!sendControl("ping")) { ws.disconnect(); return; }
  }
  auto playback = audioStatus();
  if (playback.failed || (playback.active && !playback.ended &&
                          uint32_t(now - playback.lastData) > 10000)) {
    Serial.println("AUDIO INTERRUPTED");
    ws.disconnect();
    return;
  }
  if (playback.complete || (playback.active && playback.total > AUDIO_WINDOW &&
      playback.consumed - reported >= AUDIO_WINDOW / 4 && uint32_t(now - lastProgress) >= 250)) {
    JsonDocument d;
    d["type"] = playback.complete ? "audio_done" : "audio_progress";
    d["session"] = session;
    d["turn"] = playback.turn;
    d["consumed"] = playback.consumed;
    if (!sendJSON(d)) { ws.disconnect(); return; }
    reported = playback.consumed;
    lastProgress = now;
  }
  bool canSend = serverReady && micOn && !audioNetworkActive() && !audioLocalActive();
  uint32_t sourceGeneration = audioPlaybackGeneration();
  // A short local clip can start AND finish inside a slow ws.loop(). Its
  // generation still changes, so never send the mic audio captured over it.
  if (canSend != sendingMic || sourceGeneration != micAudioGeneration) {
    micFlush();
    sendingMic = canSend;
    micAudioGeneration = sourceGeneration;
  }
  if (canSend) sendMicrophone();
}
