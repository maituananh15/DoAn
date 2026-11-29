#pragma once
#include <Arduino.h>
#include <U8g2lib.h>

enum class FaceState { Idle, Listening, Thinking, Speaking };

// Draw into the caller's buffer; display.h alone owns and refreshes the OLED.
inline void drawFace(U8G2& canvas, FaceState state, uint32_t now,
                     uint16_t microphone, uint16_t speaker) {
  bool blink = state == FaceState::Idle && now % 4300 < 130;
  if (blink) {
    canvas.drawHLine(25, 24, 22);
    canvas.drawHLine(81, 24, 22);
  } else if (state == FaceState::Listening) {
    canvas.drawRBox(24, 9, 24, 30, 9);
    canvas.drawRBox(80, 9, 24, 30, 9);
  } else if (state == FaceState::Thinking) {
    canvas.drawRBox(27, 6, 18, 18, 7);
    canvas.drawRBox(83, 6, 18, 18, 7);
  } else {
    canvas.drawRBox(27, 13, 18, 23, 7);
    canvas.drawRBox(83, 13, 18, 23, 7);
  }
  if (state == FaceState::Thinking) {
    for (int i = 0; i < 3; ++i) {
      canvas.drawDisc(48 + i * 16, 48, (now / 300) % 3 == unsigned(i) ? 4 : 2);
    }
  } else if (state == FaceState::Listening) {
    uint8_t bars = min(10, int(microphone) / 80);
    for (int i = 0; i < 10; ++i) {
      if (i < bars) canvas.drawBox(30 + i * 7, 49, 5, 7);
      else canvas.drawHLine(30 + i * 7, 55, 5);
    }
  } else if (state == FaceState::Speaking && speaker > 30) {
    uint8_t height = 4 + min(15, int(speaker) / 45);
    canvas.drawRBox(49, 46 - height / 2, 30, height, 4);
  } else {
    canvas.drawLine(49, 44, 55, 49);
    canvas.drawHLine(55, 49, 18);
    canvas.drawLine(73, 49, 79, 44);
  }
}
