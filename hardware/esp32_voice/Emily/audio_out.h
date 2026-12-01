#pragma once
#include <Arduino.h>
#include <ESP_I2S.h>
#include <esp_heap_caps.h>
#include "adpcm.h"
#include "audio_ring.h"
#include "volume.h"

inline constexpr size_t AUDIO_WINDOW = 262144;
// Mức cắt an toàn cho loa nhỏ: máy chủ đã co câu về đỉnh này (speaker_level.EMILY_PEAK), nên
// bình thường không mẫu nào bị cắt. Loa đã chạy liên tục tiếng 440 Hz đỉnh 6000 mà không sao.
inline constexpr int SPEAKER_PEAK = 6000;
struct AudioStatus {
  bool active, complete, failed;
  uint32_t turn, consumed, total, lastData;
  bool ended;
  uint16_t level;
};

namespace emily_audio {
// Fixed controllers: the speaker owns I2S0 and the mic owns I2S1, so the
// speaker's end()/begin() resets never touch the running microphone.
inline I2SClass speaker(I2S_NUM_0);
inline AudioRing* ring = nullptr;
inline SemaphoreHandle_t mutex = nullptr;
inline bool hardware = false, active = false, ended = false;
inline bool complete = false, failed = false, resetPending = false;
inline uint32_t turn = 0, consumed = 0, received = 0, total = 0;
inline uint32_t sequence = 0, generation = 0, lastData = 0;
inline uint16_t mouth = 0;
inline uint8_t volume = 6;
inline int16_t decoded[2048];  // Only the main loop decodes network packets.
// Codec of the current network turn: PCM 16-bit (no ADPCM hiss) or IMA ADPCM.
inline bool rawPcm = false;
inline bool local = false, beep = false;
inline const uint8_t* localData = nullptr;
inline uint32_t localLength = 0, localOffset = 0, beepPosition = 0;

// Requires mutex. A generation change invalidates a write already in flight.
inline void clear() {
  ++generation;
  active = ended = complete = failed = local = beep = false;
  turn = 0;
  mouth = 0;
  localData = nullptr;
  ring->clear();
  resetPending = true;
}

inline bool startHardware() {
  return speaker.begin(I2S_MODE_STD, 24000, I2S_DATA_BIT_WIDTH_16BIT,
                       I2S_SLOT_MODE_STEREO);
}

inline void worker(void*) {
  speaker.setPins(4, 5, 6);
  bool ready = startHardware();
  xSemaphoreTake(mutex, portMAX_DELAY);
  hardware = ready;
  xSemaphoreGive(mutex);
  if (!ready) {
    Serial.println("AUDIO I2S ERROR");
    vTaskDelete(nullptr);
    return;
  }
  int16_t mono[512], stereo[1024], clip[2048];
  size_t clipCount = 0, clipAt = 0;
  uint32_t seenGeneration = 0, drainSamples = 0;
  bool primed = false;
  for (;;) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    const uint32_t current = generation;
    if (current != seenGeneration) {
      seenGeneration = current;
      primed = false;
      drainSamples = 0;
      clipCount = clipAt = 0;
    }
    if (resetPending) {
      xSemaphoreGive(mutex);
      // This task alone owns I2S; discard DMA from the previous source first.
      speaker.end();
      ready = startHardware();
      xSemaphoreTake(mutex, portMAX_DELAY);
      hardware = ready;
      if (current == generation) resetPending = false;
      if (!ready) { failed = true; active = local = false; }
      xSemaphoreGive(mutex);
      if (!ready) { Serial.println("AUDIO RESET ERROR"); vTaskDelete(nullptr); return; }
      continue;
    }
    size_t samples = 0;
    bool network = active, finishing = false;
    uint8_t gain = volume;
    if (active) {
      if (ring->used() >= min(size_t(total), AUDIO_WINDOW / 2) || ended) primed = true;
      if (primed) samples = ring->pop(reinterpret_cast<uint8_t*>(mono), sizeof(mono)) / 2;
      finishing = ended && consumed == total && !ring->used();
    } else if (local) {
      if (beep) {
        while (samples < 512 && beepPosition < 1920) {
          mono[samples++] = beepPosition++ % 24 < 12 ? 1000 : -1000;
        }
        finishing = !samples && beepPosition == 1920;
      } else {
        while (samples < 512) {
          if (clipAt == clipCount) {
            if (localOffset == localLength) break;
            size_t count = localData[localOffset] | (uint16_t(localData[localOffset + 1]) << 8);
            size_t bytes = 6 + count / 2;
            clipCount = decodeADPCM(localData + localOffset, bytes, clip, 2048);
            clipAt = 0;
            if (!clipCount) { local = false; break; }
            localOffset += bytes;
          }
          size_t take = min(size_t(512 - samples), clipCount - clipAt);
          memcpy(mono + samples, clip + clipAt, take * 2);
          samples += take;
          clipAt += take;
        }
        finishing = !samples && localOffset == localLength && clipAt == clipCount;
      }
    }
    xSemaphoreGive(mutex);

    uint32_t sum = 0;
    for (size_t i = 0; i < samples; ++i) {
      int16_t clipped = constrain(int(mono[i]), -SPEAKER_PEAK, SPEAKER_PEAK);
      sum += abs(int(clipped));
      stereo[i * 2] = stereo[i * 2 + 1] = Volume(gain).apply(clipped);
    }
    if (!samples) memset(stereo, 0, sizeof(stereo));
    size_t bytes = samples ? samples * 4 : sizeof(stereo);
    size_t written = speaker.write(reinterpret_cast<uint8_t*>(stereo), bytes);
    xSemaphoreTake(mutex, portMAX_DELAY);
    if (current == generation) {
      if (written != bytes) {
        failed = true;
        active = local = false;
        mouth = 0;
      } else {
        mouth = samples ? sum / samples : 0;
        if (network) consumed += samples * 2;
        // Keep mic muted until the last PCM has left the I2S DMA queue.
        if (finishing) {
          drainSamples += 512;
          if (drainSamples >= 4096) {
            if (network) { active = false; complete = true; }
            local = false;
            mouth = 0;
          }
        }
      }
    }
    xSemaphoreGive(mutex);
  }
}
}  // namespace emily_audio

inline void initAudio() {
  using namespace emily_audio;
  auto* memory = static_cast<uint8_t*>(
      heap_caps_malloc(AUDIO_WINDOW, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  if (!memory) { Serial.println("AUDIO PSRAM ERROR"); return; }
  mutex = xSemaphoreCreateMutex();
  if (!mutex) {
    heap_caps_free(memory);
    Serial.println("AUDIO MUTEX ERROR");
    return;
  }
  ring = new AudioRing(memory, AUDIO_WINDOW);
  if (xTaskCreatePinnedToCore(worker, "emily-speaker", 12288, nullptr, 2,
                             nullptr, 1) != pdPASS) Serial.println("AUDIO TASK ERROR");
}

inline void audioSetVolume(uint8_t level) {
  using namespace emily_audio;
  if (!mutex) return;
  xSemaphoreTake(mutex, portMAX_DELAY);
  volume = min(uint8_t(10), level);
  xSemaphoreGive(mutex);
}

inline void audioAbort() {
  using namespace emily_audio;
  if (!mutex) return;
  xSemaphoreTake(mutex, portMAX_DELAY);
  clear();
  xSemaphoreGive(mutex);
}

inline bool audioBegin(uint32_t newTurn, uint32_t bytes, bool raw = false) {
  using namespace emily_audio;
  if (!mutex || !newTurn || !bytes || bytes % 2 || bytes > 24000u * 2 * 60) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool ok = hardware;
  if (ok) {
    clear();
    turn = newTurn;
    total = bytes;
    rawPcm = raw;
    consumed = received = sequence = 0;
    active = true;
    lastData = millis();
  }
  xSemaphoreGive(mutex);
  return ok;
}

inline void audioCancel(uint32_t cancelledTurn) {
  using namespace emily_audio;
  if (!mutex) return;
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (turn == cancelledTurn) clear();
  xSemaphoreGive(mutex);
}

inline bool audioPush(uint32_t frameTurn, const uint8_t* bytes, size_t n, uint32_t seq) {
  using namespace emily_audio;
  if (!mutex) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (frameTurn != turn || !active) { xSemaphoreGive(mutex); return true; }
  size_t samples = 0;
  if (rawPcm) {
    if (n && n % 2 == 0 && n <= sizeof(decoded)) { memcpy(decoded, bytes, n); samples = n / 2; }
  } else {
    samples = decodeADPCM(bytes, n, decoded, 2048);
  }
  size_t pcmBytes = samples * 2;
  bool ok = samples && !ended && seq == sequence && pcmBytes <= total - received &&
            received - consumed + pcmBytes <= AUDIO_WINDOW &&
            ring->push(reinterpret_cast<const uint8_t*>(decoded), pcmBytes);
  if (ok) { ++sequence; received += pcmBytes; lastData = millis(); }
  xSemaphoreGive(mutex);
  return ok;
}

inline bool audioEnd(uint32_t endedTurn) {
  using namespace emily_audio;
  if (!mutex) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool ok = true;
  if (endedTurn == turn && active) {
    ok = received == total;
    if (ok) ended = true;
  }
  xSemaphoreGive(mutex);
  return ok;
}

inline AudioStatus audioStatus() {
  using namespace emily_audio;
  if (!mutex) return {};
  xSemaphoreTake(mutex, portMAX_DELAY);
  AudioStatus result{active, complete, failed, turn, consumed, total, lastData, ended, mouth};
  complete = failed = false;
  xSemaphoreGive(mutex);
  return result;
}

inline bool audioNetworkActive() {
  using namespace emily_audio;
  if (!mutex) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool result = active || complete;
  xSemaphoreGive(mutex);
  return result;
}

inline bool audioLocalActive() {
  using namespace emily_audio;
  if (!mutex) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool result = local;
  xSemaphoreGive(mutex);
  return result;
}

inline uint32_t audioPlaybackGeneration() {
  using namespace emily_audio;
  if (!mutex) return 0;
  xSemaphoreTake(mutex, portMAX_DELAY);
  uint32_t result = generation;
  xSemaphoreGive(mutex);
  return result;
}

inline uint16_t audioMouthLevel() {
  using namespace emily_audio;
  if (!mutex) return 0;
  xSemaphoreTake(mutex, portMAX_DELAY);
  uint16_t result = mouth;
  xSemaphoreGive(mutex);
  return result;
}

inline void audioPlayLocalADPCM(const uint8_t* data, uint32_t length) {
  using namespace emily_audio;
  if (!mutex || !data || !length) return;
  // Validate every self-described block before the worker dereferences it.
  for (uint32_t offset = 0; offset < length;) {
    if (length - offset < 6) return;
    uint16_t count = data[offset] | (uint16_t(data[offset + 1]) << 8);
    uint32_t bytes = 6 + count / 2;
    if (!count || count > 2048 || bytes > length - offset ||
        data[offset + 4] > 88 || data[offset + 5]) return;
    offset += bytes;
  }
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (hardware && !active && !complete) {
    clear();
    local = true;
    localData = data;
    localLength = length;
    localOffset = 0;
  }
  xSemaphoreGive(mutex);
}

inline void audioBeep() {
  using namespace emily_audio;
  if (!mutex) return;
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (hardware && !active && !complete) {
    clear();
    local = beep = true;
    beepPosition = 0;
  }
  xSemaphoreGive(mutex);
}
