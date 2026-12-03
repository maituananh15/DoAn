/* Astrobot Wi-Fi voice v2 — ESP32-S3 / Arduino ESP32 core 3.3.12.
 * Mic: SD=7 WS=15 SCK=16 L/R=GND, 3V3.
 * OLED SSD1306 128x64 0x3C: SDA=8 SCL=9, 3V3.
 * MAX98357A: BCLK=4 LRC=5 DIN=6, VIN=3V3. Giữ âm lượng nhỏ.
 * Protocol2 over TCP, LAN only. Wi-Fi configured via web and saved in NVS.
 */
#include <Arduino.h>
#include <WiFi.h>
WiFiClient channel;
uint32_t nextConnect=0;
#include <Wire.h>
#include <U8g2lib.h>
#include <ESP_I2S.h>
#include <esp_heap_caps.h>
#include <math.h>

I2SClass sound;
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
constexpr size_t RATE=16000, BLOCK=512, CAPACITY=RATE*8, PRE=RATE/4;
constexpr int MAX_VOLUME=1200; // Giới hạn cả ở firmware, kể cả PC gửi sai gain.
enum Mode { DISCONNECTED, IDLE, LISTEN, WAIT, PLAYBACK };
Mode mode=DISCONNECTED;
int16_t *recording=nullptr, preroll[PRE], pcm[BLOCK];
int32_t raw[BLOCK];
size_t recorded=0, prepos=0, precount=0;
unsigned quiet=0, voiced=0;
bool capturing=false, i2sRunning=false;
float floorRms=18; // Cùng thang PCM16 không khuếch đại x8.
uint32_t modeSince=0, lastCommand=0, ignoreUntil=0;
String command;

void screen(const char *a, const char *b="") {
  oled.clearBuffer(); oled.setFont(u8g2_font_6x12_tf);
  oled.drawStr(0,15,a); oled.drawStr(0,36,b); oled.sendBuffer();
}
void endSound() { if(i2sRunning) sound.end(); i2sRunning=false; }
void disconnected() {
  endSound(); mode=DISCONNECTED; command="";
  screen("Cho Wi-Fi...", "Astrobot WiFi v2");
}
bool writePacket(const uint8_t *data, size_t size) {
  size_t sent=0;
  uint32_t started=millis();
  while(sent<size && channel.connected() && millis()-started<3000) {
    size_t n=channel.write(data+sent,min((size_t)1024,size-sent));
    if(!n) break;
    sent+=n;
  }
  if(sent!=size) { channel.stop(); disconnected(); return false; }
  return true;
}
bool startMic() {
  endSound(); sound.setPins(16,15,-1,7);
  i2sRunning=sound.begin(I2S_MODE_STD,RATE,I2S_DATA_BIT_WIDTH_32BIT,
                         I2S_SLOT_MODE_MONO,I2S_STD_SLOT_LEFT);
  return i2sRunning;
}
void setMicMode(Mode target) {
  if(!startMic()) { channel.println("ERROR MIC"); disconnected(); return; }
  mode=target; modeSince=lastCommand=millis();
  recorded=prepos=precount=0; quiet=voiced=0; capturing=false;
  ignoreUntil=millis()+300; // Loại bỏ tiếng loa còn đọng và phần cuối từ gọi.
  screen(target==IDLE?"Cho goi":"Moi noi", target==IDLE?"Hey Robot":"Toi da 8 giay");
  channel.println(target==IDLE?"IDLE_OK":"ARMED");
}
void fail(const char *message) {
  endSound(); mode=WAIT; modeSince=millis();
  channel.print("ERROR "); channel.println(message);
}
void handle(const String &s) {
  lastCommand=millis();
  if(s=="HELLO") {
    disconnected(); mode=WAIT; modeSince=millis(); channel.println("READY 2");
  } else if(s=="IDLE") setMicMode(IDLE);
  else if(s=="LISTEN") setMicMode(LISTEN);
  else if(s=="STOP") { disconnected(); channel.println("STOPPED"); }
  else if(s=="PING") channel.println("PONG");
  else if(s=="FRAME 1024") {
    uint8_t frame[1024];
    if(channel.readBytes(frame,sizeof(frame))!=sizeof(frame)) { fail("FRAME"); return; }
    memcpy(oled.getBufferPtr(),frame,sizeof(frame)); oled.sendBuffer();
    channel.println("FRAME_OK");
  } else if(s=="PLAY_BEGIN 24000" && mode==WAIT) {
    endSound(); sound.setPins(4,5,6);
    i2sRunning=sound.begin(I2S_MODE_STD,24000,I2S_DATA_BIT_WIDTH_16BIT,I2S_SLOT_MODE_STEREO);
    if(!i2sRunning) { fail("SPEAKER"); return; }
    mode=PLAYBACK; modeSince=millis(); channel.println("PLAY_READY");
  } else if(s.startsWith("PCM ") && mode==PLAYBACK) {
    int n=s.substring(4).toInt();
    if(n<=0 || n>1024 || n%2) { fail("SIZE"); return; }
    int16_t mono[BLOCK], stereo[BLOCK*2];
    if(channel.readBytes((uint8_t*)mono,n)!=(size_t)n) { fail("PCM"); return; }
    for(int i=0;i<n/2;i++) {
      int16_t v=constrain(mono[i],-MAX_VOLUME,MAX_VOLUME);
      stereo[i*2]=stereo[i*2+1]=v;
    }
    size_t bytes=(size_t)n*2;
    if(sound.write((uint8_t*)stereo,bytes)!=bytes) { fail("I2S_WRITE"); return; }
    channel.println("PCM_OK");
  } else if(s=="PLAY_END" && mode==PLAYBACK) {
    int16_t zero[BLOCK*2]={0}; sound.write((uint8_t*)zero,sizeof(zero));
    delay(150); endSound(); mode=WAIT; modeSince=millis(); channel.println("DONE");
  } else { fail("COMMAND_OR_STATE"); }
}
float readBlock() {
  size_t n=sound.readBytes((char*)raw,sizeof(raw))/4;
  if(n!=BLOCK) return -1;
  double sum=0,sq=0;
  for(size_t i=0;i<BLOCK;i++) {
    // I2S 32-bit MSB-aligned -> PCM16. >>13 amplified x8 and clipped close speech.
    pcm[i]=constrain(raw[i]>>16,-32768,32767);
    sum+=pcm[i]; sq+=(double)pcm[i]*pcm[i];
  }
  return sqrt(fmax(0.0,sq/BLOCK-(sum/BLOCK)*(sum/BLOCK)));
}

#include "wifi_portal.h"

void setup() {
  channel.setTimeout(2000);
  Wire.begin(8,9); Wire.setClock(400000); Wire.setTimeOut(100);
  oled.setI2CAddress(0x3C<<1); oled.setBusClock(400000); oled.begin();
  recording=(int16_t*)heap_caps_malloc(CAPACITY*2,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
  if(!recording) { screen("PSRAM ERROR"); while(true) delay(1000); }
  disconnected(); beginWifi();
}
void loop() {
  if(handleWifiPortal())return;
  if(WiFi.status()!=WL_CONNECTED || !channel.connected()) {
    if(mode!=DISCONNECTED) { disconnected(); channel.stop(); }
    if((int32_t)(millis()-nextConnect)>=0) {
      nextConnect=millis()+3000;
      if(WiFi.status()!=WL_CONNECTED) { screen("Cho Wi-Fi...", "Kiem tra mang 2.4G"); }
      else {
        if(!portalActive)screen("Ket noi PC...", "Astrobot Wi-Fi");
        if(channel.connect(serverHost.c_str(),serverPort,2000)) {
          channel.setNoDelay(true);
          channel.print("AUTH ");channel.print(robotToken);channel.print("\n");
          lastCommand=millis();
        }
      }
    }
    delay(10); return;
  }
  while(channel.available()) {
    char c=channel.read();
    if(c=='\n') { String line=command; command=""; handle(line); }
    else if(c!='\r') {
      if(command.length()>=80) { fail("HEADER"); command=""; }
      else command+=c;
    }
  }
  if(mode==DISCONNECTED) { delay(5); return; }
  uint32_t now=millis();
  // PC gửi PING mỗi 2 giây khi idle; WAIT đủ lâu cho mô hình/HTTP.
  uint32_t timeout=mode==WAIT?240000:15000;
  if((uint32_t)(now-lastCommand)>timeout) {
    channel.println("TIMEOUT"); disconnected(); return;
  }
  if(mode==WAIT || mode==PLAYBACK) { delay(1); return; }
  float rms=readBlock(); if(rms<0) { fail("MIC_READ"); return; }
  if((int32_t)(millis()-ignoreUntil)<0) {
    floorRms=0.9f*floorRms+0.1f*rms; return;
  }
  if(mode==IDLE) {
    if(rms<floorRms*3.5f) floorRms=0.995f*floorRms+0.005f*rms;
    channel.println("MIC 1024"); writePacket((uint8_t*)pcm,sizeof(pcm)); return;
  }
  float threshold=fmaxf(48.0f,floorRms*3.5f);
  if(!capturing) {
    if((uint32_t)(millis()-modeSince)>12000) {
      endSound(); mode=WAIT; modeSince=millis(); channel.println("NO_SPEECH"); return;
    }
    for(size_t i=0;i<BLOCK;i++) {
      preroll[prepos]=pcm[i]; prepos=(prepos+1)%PRE; precount=min(PRE,precount+1);
    }
    voiced=rms>threshold?voiced+1:0;
    if(voiced>=3) {
      capturing=true; quiet=0; recorded=precount;
      size_t first=(prepos+PRE-precount)%PRE;
      for(size_t i=0;i<precount;i++) recording[i]=preroll[(first+i)%PRE];
      channel.println("LISTENING");
    } else if(rms<threshold) floorRms=0.995f*floorRms+0.005f*rms;
    return;
  }
  size_t n=min(BLOCK,CAPACITY-recorded);
  memcpy(recording+recorded,pcm,n*2); recorded+=n;
  quiet=rms<threshold?quiet+1:0;
  if((quiet>=30 && recorded>=RATE) || recorded>=CAPACITY) {
    endSound(); mode=WAIT; modeSince=millis();
    channel.printf("AUDIO %u\n",(unsigned)(recorded*2));
    writePacket((uint8_t*)recording,recorded*2); channel.flush();
  }
}
