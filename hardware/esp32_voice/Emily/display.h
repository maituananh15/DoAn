#pragma once
#include <Arduino.h>
#include <U8g2lib.h>
#include <Wire.h>
#include <qrcode.h>
#include "face.h"
#include "net_status.h"
#include "setup_flow.h"
#include "setup_secret.h"

namespace emily_display {
inline U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
inline uint32_t lastDraw = 0, volumeAt = 0, pairAt = 0, pairDuration = 0, pairErrorAt = 0;
inline bool volumeVisible = false, pairVisible = false, pairError = false;
inline char pairCode[7]{};
inline uint8_t qrModules[25 * 25]{};
inline int qrSize = 0;
inline String qrText;

inline void center(const char* text, int baseline) {
  oled.drawStr((128 - oled.getStrWidth(text)) / 2, baseline, text);
}

inline void cacheQR(esp_qrcode_handle_t code) {
  int n = esp_qrcode_get_size(code);
  qrSize = n <= 25 ? n : 0;
  for (int y = 0; y < qrSize; ++y) {
    for (int x = 0; x < qrSize; ++x) qrModules[y * qrSize + x] = esp_qrcode_get_module(code, x, y);
  }
}

inline void drawQR(Screen screen, const char* password) {
  char text[64];
  if (screen == Screen::Qr1) wifiQrText(text, sizeof(text), "Emily", password);
  else strcpy(text, "http://10.0.0.1/");
  if (qrText != text) {
    qrText = text;
    qrSize = 0;
    esp_qrcode_config_t config = ESP_QRCODE_CONFIG_DEFAULT();
    config.display_func = cacheQR;
    config.max_qrcode_version = 2;
    config.qrcode_ecc_level = ESP_QRCODE_ECC_LOW;
    if (esp_qrcode_generate(&config, text) != ESP_OK) qrSize = 0;
  }
  if (!qrSize) {
    oled.setFont(u8g2_font_6x12_tf);
    center("QR ERROR", 32);
    return;
  }
  int outer = (qrSize + 6) * 2, origin = (64 - outer) / 2;
  oled.drawBox(origin, origin, outer, outer);
  oled.setDrawColor(0);
  for (int y = 0; y < qrSize; ++y) {
    for (int x = 0; x < qrSize; ++x) {
      if (qrModules[y * qrSize + x]) oled.drawBox(origin + (x + 3) * 2, origin + (y + 3) * 2, 2, 2);
    }
  }
  oled.setDrawColor(1);
  oled.setFont(u8g2_font_logisoso24_tf);
  const char* label = screen == Screen::Qr1 ? "B1" : "B2";
  oled.drawStr(64 + (64 - oled.getStrWidth(label)) / 2, screen == Screen::Qr1 ? 29 : 44, label);
  if (screen == Screen::Qr1) {
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(72, 45, password);
    oled.setFont(u8g2_font_5x8_tf);
    oled.drawStr(78, 59, "Bam: B2");
  }
}
}  // namespace emily_display

inline void initDisplay() {
  using namespace emily_display;
  Wire.begin(9, 8);  // Robot wiring: OLED SDA on GPIO9, SCL on GPIO8.
  Wire.setClock(400000);
  Wire.setTimeOut(100);
  oled.setI2CAddress(0x3C << 1);
  oled.setBusClock(400000);
  oled.begin();
}

inline void displayVolume(uint32_t now) {
  emily_display::volumeAt = now;
  emily_display::volumeVisible = true;
}

inline void displayPairCode(const char* code, uint32_t seconds, uint32_t now) {
  using namespace emily_display;
  memcpy(pairCode, code, 6);
  pairCode[6] = '\0';
  pairAt = now;
  pairDuration = min(seconds, uint32_t(300)) * 1000;
  pairVisible = pairDuration != 0;
  pairError = false;
}

inline bool displayPairVisible(uint32_t now) {
  using namespace emily_display;
  if (pairVisible && uint32_t(now - pairAt) >= pairDuration) pairVisible = false;
  return pairVisible;
}

inline void displayDismissPair() {
  emily_display::pairVisible = false;
  memset(emily_display::pairCode, 0, sizeof(emily_display::pairCode));
}

inline void displayPairError(uint32_t now) {
  displayDismissPair();
  emily_display::pairError = true;
  emily_display::pairErrorAt = now;
}

inline void displayRender(uint32_t now, NetError error, Screen screen,
                          const char* password, bool online, FaceState face,
                          uint8_t volume, uint16_t microphone, uint16_t speaker) {
  using namespace emily_display;
  if (uint32_t(now - lastDraw) < 50) return;
  lastDraw = now;
  if (volumeVisible && uint32_t(now - volumeAt) >= 1500) volumeVisible = false;
  if (pairError && uint32_t(now - pairErrorAt) >= 3000) pairError = false;
  displayPairVisible(now);
  oled.clearBuffer();
  oled.setDrawColor(1);
  if (error != NetError::None) {
    const char* hints[] = {"", "Sai mat khau", "Can WiFi 2.4G", "Bam nut giua", "Doi may chu", "Bam nut giua"};
    unsigned code = static_cast<unsigned>(error);
    char label[] = {'E', char('0' + code), '\0'};
    oled.setFont(u8g2_font_logisoso24_tf);
    center(label, 34);
    oled.setFont(u8g2_font_6x12_tf);
    center(hints[code], 55);
  } else if (pairError) {
    oled.setFont(u8g2_font_6x12_tf);
    center("LOI LIEN KET", 36);
  } else if (screen == Screen::Qr1 || screen == Screen::Qr2) {
    drawQR(screen, password);
  } else if (pairVisible) {
    oled.setFont(u8g2_font_6x12_tf);
    center("LIEN KET", 15);
    oled.setFont(u8g2_font_logisoso24_tf);
    center(pairCode, 52);
  } else if (volumeVisible) {
    oled.setFont(u8g2_font_6x12_tf);
    char label[20];
    snprintf(label, sizeof(label), "AM LUONG %u", unsigned(volume));
    center(label, 23);
    for (int i = 0; i < 10; ++i) {
      if (i < volume) oled.drawBox(5 + i * 12, 35, 10, 18);
      else oled.drawFrame(5 + i * 12, 35, 10, 18);
    }
  } else if (screen == Screen::NoWifi) {
    // NoWifi is the closed-setup fallback, so temporary overlays still work.
    oled.setFont(u8g2_font_6x12_tf);
    center("CHUA CO WIFI", 26);
    center("Bam nut giua", 44);
  } else if (!online) {
    oled.setFont(u8g2_font_6x12_tf);
    center("Dang ket noi", 29);
    for (uint32_t i = 0; i <= (now / 350) % 3; ++i) oled.drawDisc(54 + i * 10, 45, 2);
  } else {
    drawFace(oled, face, now, microphone, speaker);
  }
  oled.sendBuffer();
}
