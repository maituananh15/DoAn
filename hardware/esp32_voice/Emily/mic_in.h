#pragma once
#include <Arduino.h>
#include <ESP_I2S.h>
#include <esp_heap_caps.h>
#include "audio_ring.h"

namespace emily_mic {
inline I2SClass input(I2S_NUM_1);  // See audio_out.h: speaker uses I2S0.
inline AudioRing* ring = nullptr;
inline SemaphoreHandle_t mutex = nullptr;
inline uint16_t level = 0;
inline uint32_t generation = 0;
constexpr size_t capacity = 16000 * 2 * 2;

inline void worker(void*) {
  input.setPins(15, 16, -1, 7);  // Robot wiring: SCK GPIO15, WS GPIO16, SD GPIO7.
  if (!input.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT,
                   I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT)) {
    Serial.println("MIC I2S ERROR");
    vTaskDelete(nullptr);
    return;
  }
  int32_t raw[512];
  int16_t pcm[512], discarded[512];
  for (;;) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    uint32_t before = generation;
    xSemaphoreGive(mutex);
    size_t n = input.readBytes(reinterpret_cast<char*>(raw), sizeof(raw)) / 4;
    uint32_t sum = 0;
    for (size_t i = 0; i < n; ++i) {
      pcm[i] = raw[i] >> 16;
      sum += abs(int(pcm[i]));
    }
    xSemaphoreTake(mutex, portMAX_DELAY);
    level = n ? sum / n : 0;
    if (before == generation && n) {
      if (capacity - ring->used() < n * 2) {
        ring->pop(reinterpret_cast<uint8_t*>(discarded), n * 2);
      }
      ring->push(reinterpret_cast<const uint8_t*>(pcm), n * 2);
    }
    xSemaphoreGive(mutex);
    if (!n) vTaskDelay(pdMS_TO_TICKS(2));
  }
}
}  // namespace emily_mic

inline void initMic() {
  using namespace emily_mic;
  auto* memory = static_cast<uint8_t*>(
      heap_caps_malloc(capacity, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  if (!memory) { Serial.println("MIC PSRAM ERROR"); return; }
  mutex = xSemaphoreCreateMutex();
  if (!mutex) {
    heap_caps_free(memory);
    Serial.println("MIC MUTEX ERROR");
    return;
  }
  ring = new AudioRing(memory, capacity);
  if (xTaskCreatePinnedToCore(worker, "emily-mic", 6144, nullptr, 2,
                             nullptr, 1) != pdPASS) {
    Serial.println("MIC TASK ERROR");
  }
}

inline bool micTake(int16_t out[512]) {
  using namespace emily_mic;
  if (!mutex) return false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool ready = ring->used() >= 512 * sizeof(int16_t);
  if (ready) ring->pop(reinterpret_cast<uint8_t*>(out), 512 * sizeof(int16_t));
  xSemaphoreGive(mutex);
  return ready;
}

inline void micFlush() {
  using namespace emily_mic;
  if (!mutex) return;
  xSemaphoreTake(mutex, portMAX_DELAY);
  ++generation;  // Drop an I2S read already in flight when muting/unmuting.
  ring->clear();
  xSemaphoreGive(mutex);
}

inline uint16_t micLevel() {
  using namespace emily_mic;
  if (!mutex) return 0;
  xSemaphoreTake(mutex, portMAX_DELAY);
  uint16_t result = level;
  xSemaphoreGive(mutex);
  return result;
}
