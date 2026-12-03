/* OLED QR scan test only: open AP Bao, read-only captive page.
 * No STA, saved Wi-Fi changes, server token, mic or speaker.
 * Short GPIO18 press switches Wi-Fi / page QR; hold2s returns Wi-Fi QR.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <qrcode.h>
#include "captive_route.h"
#include "../Hardware_Check/button_input.h"
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0,U8X8_PIN_NONE);
WebServer web(80);
DNSServer dns;
ButtonInput button;
bool pageQr=false;
void drawQR(esp_qrcode_handle_t qr) {
  int n=esp_qrcode_get_size(qr);
  int scale=64/(n+8); // Keep a full four-module quiet zone on every side.
  if(scale<1) { Serial.println("QR TOO LARGE");return; }
  int outer=(n+8)*scale,x0=(64-outer)/2,y0=(64-outer)/2;
  oled.clearBuffer();oled.setDrawColor(1);oled.drawBox(x0,y0,outer,outer);
  oled.setDrawColor(0);
  for(int y=0;y<n;++y)for(int x=0;x<n;++x)
    if(esp_qrcode_get_module(qr,x,y))oled.drawBox(x0+(x+4)*scale,y0+(y+4)*scale,scale,scale);
  oled.setDrawColor(1);oled.setFont(u8g2_font_5x8_tf);
  oled.drawStr(67,12,pageQr?"2. MO WEB":"1. WIFI");
  oled.drawStr(67,27,pageQr?"Da noi Bao?":"Ten: Bao");
  oled.drawStr(67,42,"Bam: doi QR");oled.drawStr(67,57,"TEST ONLY");oled.sendBuffer();
  Serial.printf("QR %s modules=%d scale=%d quiet=4\n",pageQr?"PAGE":"WIFI",n,scale);
}
void showQR() {
  esp_qrcode_config_t cfg=ESP_QRCODE_CONFIG_DEFAULT();
  cfg.display_func=drawQR;cfg.max_qrcode_version=3;
  if(esp_qrcode_generate(&cfg,pageQr?"http://10.0.0.1":"WIFI:S:Bao;;")!=ESP_OK)
    Serial.println("QR GENERATION ERROR");
}
void setup() {
  Serial.begin(115200);pinMode(18,INPUT_PULLUP);
  Wire.begin(8,9);Wire.setClock(400000);
  oled.setI2CAddress(0x3C<<1);oled.setBusClock(400000);oled.begin();
  WiFi.mode(WIFI_AP);
  if(!WiFi.softAPConfig(IPAddress(10,0,0,1),IPAddress(10,0,0,1),IPAddress(255,255,255,0)) || !WiFi.softAP("Bao")) {
    oled.clearBuffer();oled.setFont(u8g2_font_6x12_tf);oled.drawStr(0,24,"AP ERROR");oled.sendBuffer();return;
  }
  dns.start(53,"*",WiFi.softAPIP());
  auto captiveRequest=[](){
    Serial.printf("HTTP host=%s path=%s\n",web.hostHeader().c_str(),web.uri().c_str());
    if(!isPortalHome(web.hostHeader().c_str(),web.uri().c_str())) {
      web.sendHeader("Location","http://10.0.0.1/");
      web.sendHeader("Cache-Control","no-store, no-cache, must-revalidate");
      web.sendHeader("Connection","close");
      web.send(302,"text/plain","Open http://10.0.0.1/");
      return;
    }
    web.sendHeader("Cache-Control","no-store");
    web.send(200,"text/html; charset=utf-8","<!doctype html><html lang='vi'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Robot Bảo</title><body style='font:20px system-ui;padding:24px'><h1>Đã kết nối robot Bảo</h1><p>Quét QR và mở trang thành công.</p><p>Đây là bản kiểm tra màn hình. Chưa có chức năng chọn Wi-Fi hoặc hỏi đáp.</p></body></html>");
    Serial.println("PAGE_REQUEST_OK");
  };
  web.on("/",HTTP_GET,captiveRequest);
  web.onNotFound(captiveRequest);
  web.begin();showQR();
  Serial.println("QR_TEST_READY open AP Bao; button=toggle; serial q=toggle");
}
void loop() {
  dns.processNextRequest();web.handleClient();
  auto event=button.update(digitalRead(18)==LOW,millis());
  if(event==ButtonInput::Event::ShortPress || (Serial.available()&&Serial.read()=='q')) {
    pageQr=!pageQr;showQR();
  }else if(event==ButtonInput::Event::LongPress){pageQr=false;showQR();}
  delay(2);
}
