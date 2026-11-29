/* Temporary hardware diagnostic; no Wi-Fi, server, credentials or NVS writes.
 * Button: GPIO18 to GND. Mic: SD7 WS15 SCK16 L/R=GND, 3V3.
 * OLED: SDA8 SCL9 0x3C, 3V3. MAX98357A: BCLK4 LRC5 DIN6.
 * Serial 115200: s=tone, m=mic, o=OLED test. Long press=quiet tone.
 * This is NOT the product firmware; long press does not open Wi-Fi here.
 */
#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <ESP_I2S.h>
#include <math.h>
#include "button_input.h"

constexpr int BUTTON_PIN = 18;
constexpr uint32_t MIC_RATE = 16000, SPEAKER_RATE = 24000;
constexpr size_t BLOCK = 256;
constexpr int TONE_PEAK = 1200;  // Same conservative ceiling as current firmware.
I2SClass sound;
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
ButtonInput button;
bool oledReady = false, i2sRunning = false, playing = false;
uint32_t toneSamples = 0, shortCount = 0, longCount = 0, lastScreen = 0;
float micRms = 0;
int micPeak = 0;
unsigned micClipped = 0;
const char *statusText = "MIC";

void drawStatus() {
  if (!oledReady) return;
  oled.clearBuffer(); oled.setFont(u8g2_font_6x12_tf);
  oled.drawStr(0,10,"BAO HARDWARE CHECK");
  oled.setCursor(0,23); oled.print(statusText);
  oled.setCursor(0,36); oled.print("RMS "); oled.print(micRms,0);
  oled.setCursor(0,49); oled.print("S:"); oled.print(shortCount);
  oled.print(" L:"); oled.print(longCount);
  oled.drawStr(0,62,"HOLD 2s: QUIET TONE"); oled.sendBuffer();
}
void stopSound() {
  if (i2sRunning) sound.end();
  i2sRunning = playing = false;
}
void beginMic() {
  stopSound(); sound.setPins(16,15,-1,7);
  i2sRunning = sound.begin(I2S_MODE_STD,MIC_RATE,I2S_DATA_BIT_WIDTH_32BIT,
                          I2S_SLOT_MODE_MONO,I2S_STD_SLOT_LEFT);
  statusText = i2sRunning ? "MIC" : "MIC I2S ERROR";
  Serial.println(statusText); drawStatus();
}
void beginTone() {
  stopSound(); sound.setPins(4,5,6);
  i2sRunning = sound.begin(I2S_MODE_STD,SPEAKER_RATE,I2S_DATA_BIT_WIDTH_16BIT,
                          I2S_SLOT_MODE_STEREO);
  playing = i2sRunning; toneSamples = 0;
  statusText = playing ? "TONE 440Hz 1s" : "SPEAKER I2S ERROR";
  Serial.println(statusText); drawStatus();
}
void toneBlock() {
  int16_t stereo[BLOCK*2];
  size_t count = min(size_t(BLOCK),size_t(SPEAKER_RATE-toneSamples));
  for (size_t i=0; i<count; ++i) {
    uint32_t sample = toneSamples+i;
    // Fade 10ms at each end to avoid an abrupt click.
    float fade = min(1.0f,min(float(sample)/240.0f,float(SPEAKER_RATE-1-sample)/240.0f));
    int16_t value = int16_t(TONE_PEAK*fade*sinf(2.0f*PI*440.0f*sample/SPEAKER_RATE));
    stereo[i*2] = stereo[i*2+1] = value;
  }
  size_t bytes = count*4;
  if (sound.write(reinterpret_cast<uint8_t*>(stereo),bytes) != bytes) {
    stopSound(); statusText="SPEAKER WRITE ERROR"; Serial.println(statusText); drawStatus(); return;
  }
  toneSamples += count;
  if (toneSamples == SPEAKER_RATE) {
    int16_t zeros[BLOCK*2] = {};
    sound.write(reinterpret_cast<uint8_t*>(zeros),sizeof(zeros));
    // Leave time for queued TX DMA to drain before closing the shared I2S.
    delay(150); beginMic();
  }
}
void micBlock() {
  int32_t raw[BLOCK];
  size_t n = sound.readBytes(reinterpret_cast<char*>(raw),sizeof(raw))/4;
  if (n != BLOCK) {
    stopSound(); statusText="MIC READ ERROR"; Serial.println(statusText); drawStatus(); return;
  }
  double sum=0, square=0; micPeak=0; micClipped=0;
  for (size_t i=0;i<n;++i) {
    int value=int(raw[i]>>16);
    sum+=value; square+=double(value)*value;
    micPeak=max(micPeak,abs(value));
    if (value>=32767 || value<=-32768) ++micClipped;
  }
  micRms=sqrt(fmax(0.0,square/n-(sum/n)*(sum/n)));
}
void oledTest() {
  if (!oledReady) { Serial.println("OLED NOT FOUND 0x3C"); return; }
  oled.clearBuffer(); oled.drawFrame(0,0,128,64);
  oled.drawCircle(40,23,6); oled.drawCircle(88,23,6);
  oled.drawLine(45,42,55,49); oled.drawLine(55,49,73,49); oled.drawLine(73,49,83,42);
  oled.sendBuffer(); lastScreen=millis();
}
void setup() {
  Serial.begin(115200);  // Never wait for USB: also boots on standalone power.
  pinMode(BUTTON_PIN,INPUT_PULLUP);
  Wire.begin(8,9); Wire.setClock(400000); Wire.setTimeOut(100);
  Wire.beginTransmission(0x3C); oledReady=Wire.endTransmission()==0;
  if (oledReady) { oled.setI2CAddress(0x3C<<1); oled.setBusClock(400000); oled.begin(); }
  Serial.printf("Hardware check; OLED=%s PSRAM=%u reset=%u\n",
                oledReady?"FOUND":"MISSING",unsigned(ESP.getPsramSize()),unsigned(esp_reset_reason()));
  Serial.println("GPIO18-GND button; short=count; hold 2s=tone; s=tone m=mic o=OLED");
  beginMic();
}
void loop() {
  auto event=button.update(digitalRead(BUTTON_PIN)==LOW,millis());
  if (event==ButtonInput::Event::ShortPress) {
    ++shortCount; Serial.printf("SHORT %u\n",unsigned(shortCount)); drawStatus();
  } else if (event==ButtonInput::Event::LongPress) {
    ++longCount; Serial.printf("LONG %u\n",unsigned(longCount)); beginTone();
  }
  if (Serial.available()) {
    char cmd=Serial.read();
    if (cmd=='s') beginTone();
    else if (cmd=='m') beginMic();
    else if (cmd=='o') oledTest();
  }
  if (i2sRunning) { if (playing) toneBlock(); else micBlock(); }
  else delay(5);
  if (uint32_t(millis()-lastScreen)>=1000) {
    lastScreen=millis();
    Serial.printf("RMS=%.0f PEAK=%d CLIPPED=%u HEAP=%u\n",
                  micRms,micPeak,micClipped,unsigned(ESP.getFreeHeap()));
    drawStatus();
  }
}
