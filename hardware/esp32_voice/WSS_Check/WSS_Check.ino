/* Authenticated WSS diagnostic, OLED face and windowed PCM playback; no mic/AI.
 * GPIO18 setup button; OLED SDA8/SCL9. Wi-Fi entered on local AP page.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <qrcode.h>
#include <time.h>
#include "../Hardware_Check/button_input.h"
#include "pairing.h"
#include "trust_roots.h"
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0,U8X8_PIN_NONE);
WebSocketsClient ws;
Preferences settings;
WebServer web(80);
DNSServer dns;
ButtonInput button;
String savedSSID,savedPassword,session,authHeaders;
uint8_t sessionBytes[16];
uint32_t pingSequence=0,frameSequence=0,goodFrames=0,lastPing=0,lastFrame=0,connectAt=0;
bool wssStarted=false,serverReady=false,turnReady=false;
uint32_t diagnosticReconnectAt=0;
void screen(const char* a,const char* b="") {
 oled.clearBuffer();oled.setDrawColor(1);oled.setFont(u8g2_font_6x12_tf);
 oled.drawStr(0,18,a);oled.drawStr(0,40,b);oled.sendBuffer();
}
#include "setup_portal.h"
#include "audio_player.h"
#include "face.h"
uint32_t lastAudioProgress=0,lastAudioReported=0;
bool diagnosticFacePaused=false;
bool sendJSON(JsonDocument& document){
 uint8_t buffer[WEBSOCKETS_MAX_HEADER_SIZE+512]={0};size_t n=measureJson(document);
 if(n>512)return false;
 serializeJson(document,buffer+WEBSOCKETS_MAX_HEADER_SIZE,512);
 // One TLS write per WebSocket frame; avoid separate tiny header/payload records.
 return ws.sendTXT(buffer,n,true);
}
void sendControl(const char* type) {
 JsonDocument d;d["type"]=type;d["session"]=session;
 if(!strcmp(type,"begin"))d["turn"]=1;
 if(!strcmp(type,"audio_ready"))d["turn"]=2;
 if(!strcmp(type,"ping"))d["seq"]=++pingSequence;
 bool sent=sendJSON(d);Serial.printf("CONTROL TX type=%s ok=%d\n",type,sent);
}
void showOnline() {
 // Face is rendered by loop(); transport packets must not overwrite its frame.
}
void websocketEvent(WStype_t type,uint8_t* payload,size_t size) {
 if(type==WStype_DISCONNECTED) {
  audioAbort();serverReady=turnReady=false;session="";goodFrames=0;
  Serial.println("WSS DISCONNECTED");if(!setupActive)screen("Mat ket noi server");
 }else if(type==WStype_CONNECTED){Serial.println("WSS TLS CONNECTED");}
 else if(type==WStype_TEXT) {
  JsonDocument d;auto error=deserializeJson(d,payload,size);
  if(error){Serial.printf("CONTROL JSON ERROR size=%u reason=%s\n",(unsigned)size,error.c_str());return;}
  const char* kind=d["type"]|"";
  const char* sid=d["session"]|"";
  Serial.printf("CONTROL RX type=%s size=%u sidlen=%u\n",kind,(unsigned)size,(unsigned)strlen(sid));
  if(!strcmp(kind,"hello")) {
   if(d["protocol"].as<int>()!=1 || strlen(sid)!=32){ws.disconnect();return;}
   for(int i=0;i<32;++i)if(!isxdigit(sid[i])){ws.disconnect();return;}
   session=sid;
   for(int i=0;i<16;++i){char pair[]={sid[i*2],sid[i*2+1],0};sessionBytes[i]=strtoul(pair,nullptr,16);}
   frameSequence=goodFrames=pingSequence=0;sendControl("ready");
  }else if(session.length()==32 && session==sid) {
   if(!strcmp(kind,"ready")) {
    serverReady=true;Serial.println("WSS AUTH READY");sendControl("begin");
    if(setupActive && pendingWifi){closeSetup();pendingWifi=false;}
    showOnline();
   }else if(!strcmp(kind,"begin") && d["turn"].as<int>()==1){turnReady=true;lastFrame=millis()-10000;}
   else if(!strcmp(kind,"pong"))Serial.println("HEARTBEAT OK");
   else if(!strcmp(kind,"audio_begin")) {
    if(d["turn"].as<int>()!=2 || d["rate"].as<int>()!=24000 || strcmp(d["codec"]|"","ima-adpcm") || !audioBegin(d["total"].as<uint32_t>())){ws.disconnect();return;}
    lastAudioReported=0;sendControl("audio_ready");Serial.println("AUDIO BEGIN");
   }else if(!strcmp(kind,"audio_end")) {
    if(d["turn"].as<int>()!=2 || !audioEnd()){ws.disconnect();return;}
    Serial.println("AUDIO ALL RECEIVED");
   }
  }
 }else if(type==WStype_BIN) {
  if(!turnReady || size<24 || memcmp(payload,sessionBytes,16))return;
  uint32_t turn=(uint32_t(payload[16])<<24)|(uint32_t(payload[17])<<16)|(uint32_t(payload[18])<<8)|payload[19];
  uint32_t sequence=(uint32_t(payload[20])<<24)|(uint32_t(payload[21])<<16)|(uint32_t(payload[22])<<8)|payload[23];
  if(turn==2){if(!audioPush(payload+24,size-24,sequence)){Serial.println("AUDIO FRAME ERROR");ws.disconnect();}return;}
  if(size!=1048)return;
  if(turn!=1 || sequence!=goodFrames){Serial.println("FRAME ORDER ERROR");ws.disconnect();return;}
  for(size_t i=24;i<size;++i)if(payload[i]!=uint8_t((i-24)%251)){Serial.println("DATA MISMATCH");ws.disconnect();return;}
  ++goodFrames;Serial.printf("BINARY ROUNDTRIP OK %lu\n",(unsigned long)goodFrames);showOnline();
 }
}
void sendTestFrame() {
 uint8_t packet[WEBSOCKETS_MAX_HEADER_SIZE+1048]={0};uint8_t* data=packet+WEBSOCKETS_MAX_HEADER_SIZE;memcpy(data,sessionBytes,16);
 for(int i=0;i<4;++i){data[16+i]=(1UL>>(24-8*i))&255;data[20+i]=(frameSequence>>(24-8*i))&255;}
 for(size_t i=24;i<1048;++i)data[i]=uint8_t((i-24)%251);
 if(ws.sendBIN(packet,1048,true))++frameSequence;
}
void setup() {
 Serial.begin(115200);pinMode(18,INPUT_PULLUP);initAudio();
 Wire.begin(8,9);Wire.setClock(400000);oled.setI2CAddress(0x3C<<1);oled.setBusClock(400000);oled.begin();
 settings.begin("robot-wifi",false);savedSSID=settings.getString("ssid","");savedPassword=settings.getString("password","");
 WiFi.mode(WIFI_STA);WiFi.setSleep(false);WiFi.setAutoReconnect(true);
 configTime(0,0,"pool.ntp.org","time.google.com","time.cloudflare.com");
 if(savedSSID.isEmpty())openSetup();
 else{WiFi.begin(savedSSID.c_str(),savedPassword.c_str());connectAt=millis();screen("Dang noi Wi-Fi");}
}
void loop() {
 if(Serial.available()) {
  char command=Serial.read();
  if(command=='?')Serial.printf("STATUS setup=%d clients=%u wifi=%d server=%d heap=%u rssi=%d uptime=%lu\n",setupActive,
   (unsigned)WiFi.softAPgetStationNum(),(int)WiFi.status(),serverReady,
   (unsigned)ESP.getFreeHeap(),WiFi.RSSI(),(unsigned long)millis());
  // Local USB diagnostics only; never erase saved credentials.
  if(command=='W' && !setupActive && !savedSSID.isEmpty()) {
   WiFi.setAutoReconnect(false);WiFi.disconnect(false,false);
   diagnosticReconnectAt=millis()+8000;Serial.println("TEST WIFI OFF 8s");
  }
  if(command=='R')ESP.restart();
  if(command=='T' && serverReady)sendControl("audio_test");
  if(command=='F'){diagnosticFacePaused=!diagnosticFacePaused;Serial.printf("TEST FACE PAUSED=%d\n",diagnosticFacePaused);}
 }
 if(diagnosticReconnectAt && int32_t(millis()-diagnosticReconnectAt)>=0) {
  diagnosticReconnectAt=0;WiFi.setAutoReconnect(true);
  WiFi.begin(savedSSID.c_str(),savedPassword.c_str());Serial.println("TEST WIFI RESTORE");
 }
 auto event=button.update(digitalRead(18)==LOW,millis());
 if(event==ButtonInput::Event::LongPress){if(setupActive)closeSetup();else openSetup();}
 else if(event==ButtonInput::Event::ShortPress && setupActive){showSetupQR();}
 handleSetup();
 if(WiFi.status()==WL_CONNECTED) {
  if(pendingWifi && !wifiSaved){settings.putString("ssid",savedSSID);settings.putString("password",savedPassword);wifiSaved=true;Serial.println("WIFI SAVED");if(setupActive)closeSetup();pendingWifi=false;}
  if(!wssStarted && time(nullptr)>1700000000) {
   // WebSocketsClient appends CRLF itself; a trailing CRLF would end HTTP early.
   authHeaders="Authorization: Bearer "+String(DEVICE_TOKEN)+"\r\nX-Device-ID: bao-01";
   ws.beginSslWithCA("robot.ragbhxh.bond",443,"/device",ROOT_CA,"");
   ws.setExtraHeaders(authHeaders.c_str());ws.onEvent(websocketEvent);
   ws.setReconnectInterval(3000+esp_random()%1000);ws.enableHeartbeat(10000,5000,2);wssStarted=true;
   Serial.println("WSS START (CA VERIFIED)");if(!setupActive)screen("Dang noi server");
  }else if(!wssStarted && !setupActive){screen("Dang dong bo gio");}
 }else if(wssStarted){ws.disconnect();wssStarted=serverReady=turnReady=false;if(!setupActive)screen("Mat ket noi Wi-Fi");}
 if(wssStarted){uint32_t before=millis();ws.loop();if(millis()-before>100)Serial.printf("SLOW WS %lu ms\n",(unsigned long)(millis()-before));}
 if(serverReady && uint32_t(millis()-lastPing)>=5000){lastPing=millis();sendControl("ping");}
 if(turnReady && uint32_t(millis()-lastFrame)>=10000){lastFrame=millis();sendTestFrame();}
 auto playback=audioStatus();
 if(playback.failed || (playback.active && !playback.ended && uint32_t(millis()-playback.lastData)>10000)){Serial.println("AUDIO INTERRUPTED");ws.disconnect();}
 if(serverReady && (playback.complete || (playback.active && playback.total>AUDIO_WINDOW && playback.consumed-lastAudioReported>=AUDIO_WINDOW/4 && uint32_t(millis()-lastAudioProgress)>=250))) {
  lastAudioProgress=millis();lastAudioReported=playback.consumed;JsonDocument d;d["type"]=playback.complete?"audio_done":"audio_progress";
  d["session"]=session;d["turn"]=2;d["consumed"]=playback.consumed;
  uint32_t sentAt=millis();sendJSON(d);if(millis()-sentAt>100)Serial.printf("SLOW CREDIT %lu ms\n",(unsigned long)(millis()-sentAt));
  if(playback.complete)Serial.printf("AUDIO DONE bytes=%lu underruns=%lu elapsed=%lu start_delay=%lu\n",(unsigned long)playback.consumed,(unsigned long)playback.underruns,(unsigned long)(playback.finishedAt-playback.startedAt),(unsigned long)(playback.startedAt-playback.beginAt));
 }
 if(!diagnosticFacePaused){uint32_t before=millis();drawFace(millis(),playback.active,playback.level);if(millis()-before>100)Serial.printf("SLOW OLED %lu ms\n",(unsigned long)(millis()-before));}
 delay(2);
}
