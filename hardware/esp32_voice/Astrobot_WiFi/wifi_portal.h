#pragma once
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#if __has_include("pairing.h")
#include "pairing.h"
#else
constexpr char PAIRING_TOKEN[]="";
#endif
Preferences settings;
WebServer portal(80);
DNSServer dns;
String wifiName,wifiPassword,serverHost,robotToken,portalPassword,portalNonce;
uint16_t serverPort=8765;
bool portalActive=false,portalManual=false;
uint32_t wifiSince=0,serverSince=0,buttonSince=0,restartAt=0;

String htmlEscape(String value) {
  value.replace("&","&amp;");value.replace("<","&lt;");value.replace(">","&gt;");
  value.replace("\"","&quot;");value.replace("'","&#39;");return value;
}
bool validToken(const String &value) {
  if(value.length()!=64)return false;
  for(char c:value)if(!isxdigit((unsigned char)c) || (c>='A'&&c<='F'))return false;
  return true;
}
bool portalRequest() {
  if(portal.client().localIP()!=WiFi.softAPIP()) { portal.send(403,"text/plain","Chi cau hinh qua Wi-Fi rieng cua robot");return false; }
  portal.sendHeader("Cache-Control","no-store");return true;
}
void portalPage() {
  if(!portalRequest())return;
  String page=R"HTML(<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Wi-Fi robot</title><style>body{font:17px system-ui;max-width:520px;margin:24px auto;padding:0 18px;background:#f4f7fa;color:#172d40}label{display:block;margin-top:16px}input,button{box-sizing:border-box;width:100%;padding:12px;font:inherit;margin-top:6px}button{background:#176c80;color:white;border:0;border-radius:6px}small{display:block;margin-top:8px}</style><h1>Kết nối robot</h1><p>Chọn mạng Wi-Fi 2,4 GHz. Robot tự nhớ mạng sau khi lưu.</p><button type="button" onclick="scan()">Tìm mạng Wi-Fi</button><p id="status"></p><datalist id="networks"></datalist><form method="post" action="/save"><label>Tên Wi-Fi<input name="ssid" list="networks" maxlength="32" required value=")HTML";
  page+=htmlEscape(wifiName);
  page+=R"HTML("></label><label>Mật khẩu Wi-Fi<input type="password" name="password" maxlength="63" autocomplete="new-password"></label><small>Để trống để giữ mật khẩu nếu tên mạng không đổi.</small><label><input type="checkbox" name="open" value="1" style="width:auto"> Đây là mạng không có mật khẩu</label><label>Địa chỉ PC chạy AI<input name="host" required maxlength="120" placeholder="Ví dụ: 192.168.0.188" value=")HTML";
  page+=htmlEscape(serverHost);
  page+=R"HTML("></label><label>Cổng kết nối<input name="port" type="number" min="1" max="65535" value=")HTML";
  page+=String(serverPort);
  page+=R"HTML("></label><label>Mã ghép nối PC<input name="token" type="password" maxlength="64" autocomplete="new-password"></label><small>Để trống để giữ mã đã nạp. Chỉ nhập khi đổi PC hoặc mã ghép nối.</small><input type="hidden" name="nonce" value=")HTML";
  page+=portalNonce;
  page+=R"HTML("><button>Lưu và kết nối</button></form><p>Wi-Fi trường có trang đăng nhập hoặc mạng 5 GHz không được hỗ trợ. PC và robot cần truy cập được nhau.</p><script>async function scan(){let s=document.getElementById('status');s.textContent='Đang tìm mạng…';try{let r=await fetch('/scan');s.textContent=await r.text();if(r.status===202)setTimeout(scan,1500)}catch(e){s.textContent='Mất kết nối với robot. Hãy nối lại Wi-Fi của robot.'}}</script></html>)HTML";
  // Scans return HTML-escaped option labels; populate by fetching a separate safe text list.
  page.replace("s.textContent=await r.text();", "let t=await r.text();if(r.ok&&r.status!==202){let d=document.getElementById('networks');d.innerHTML='';t.split('\\n').filter(Boolean).forEach(n=>{let o=document.createElement('option');o.value=n;d.appendChild(o)});s.textContent='Đã tìm mạng. Chạm ô Tên Wi-Fi để chọn.'}else{s.textContent=t}");
  portal.send(200,"text/html; charset=utf-8",page);
}
void startPortal(bool manual=false) {
  if(portalActive)return;
  portalManual=manual;channel.stop();disconnected();
  WiFi.mode(WIFI_AP_STA);
  char pass[13],nonce[17];snprintf(pass,sizeof(pass),"%08lx%04x",(unsigned long)esp_random(),(unsigned)(esp_random()&0xffff));
  snprintf(nonce,sizeof(nonce),"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());
  portalPassword=pass;portalNonce=nonce;
  String name="Robot-"+String((uint32_t)ESP.getEfuseMac()&0xffff,HEX);
  if(!WiFi.softAP(name.c_str(),portalPassword.c_str())) { screen("Loi Wi-Fi AP","Hay khoi dong lai");return; }
  dns.start(53,"*",WiFi.softAPIP());
  portal.on("/",HTTP_GET,portalPage);
  portal.on("/scan",HTTP_GET,[](){
    if(!portalRequest())return;
    int count=WiFi.scanComplete();
    if(count==WIFI_SCAN_FAILED){WiFi.scanNetworks(true);portal.send(202,"text/plain; charset=utf-8","Đang tìm mạng…");return;}
    if(count==WIFI_SCAN_RUNNING){portal.send(202,"text/plain; charset=utf-8","Đang tìm mạng…");return;}
    String result;
    for(int i=0;i<count;i++){String name=WiFi.SSID(i);name.replace("\n","");name.replace("\r","");result+=name+"\n";}
    WiFi.scanDelete();portal.send(200,"text/plain; charset=utf-8",result);
  });
  portal.on("/save",HTTP_POST,[](){
    if(!portalRequest())return;
    if(portal.arg("nonce")!=portalNonce){portal.send(403,"text/plain","Phien da het han");return;}
    String name=portal.arg("ssid"),password=portal.arg("password"),host=portal.arg("host"),token=portal.arg("token");
    host.trim();token.trim();String portText=portal.arg("port");
    bool numeric=portText.length()>0;for(char c:portText)numeric &= isdigit((unsigned char)c);
    long port=portText.toInt();
    if(password.isEmpty()&&name==wifiName)password=wifiPassword;
    if(portal.arg("open")=="1")password="";
    if(token.isEmpty())token=robotToken;
    bool hostOk=host.length()>0&&host.length()<=120;
    for(char c:host)hostOk &= isalnum((unsigned char)c)||c=='.'||c=='-';
    if(name.isEmpty()||name.length()>32||(!password.isEmpty()&&(password.length()<8||password.length()>63))||
       (password.isEmpty()&&portal.arg("open")!="1")||!hostOk||!numeric||port<1||port>65535||!validToken(token)) {
      portal.send(400,"text/plain; charset=utf-8","Kiểm tra tên mạng, mật khẩu (8–63 ký tự), địa chỉ PC, cổng và mã ghép nối (64 ký tự hex). Mạng mở cần đánh dấu xác nhận.");return;
    }
    settings.putString("ssid",name);settings.putString("password",password);
    settings.putString("host",host);settings.putUShort("port",port);settings.putString("token",token);
    portal.send(200,"text/html; charset=utf-8","<meta charset=utf-8><h2>Đã lưu. Robot đang khởi động lại để kết nối.</h2><p>Nếu kết nối thất bại, mạng cấu hình sẽ xuất hiện lại sau khoảng 30 giây. Mật khẩu mạng cấu hình mới hiện trên OLED.</p>");
    restartAt=millis()+1500;
  });
  portal.onNotFound([](){if(!portalRequest())return;portal.sendHeader("Location","http://192.168.4.1/");portal.send(302,"text/plain","");});
  portal.begin();portalActive=true;
  if(!wifiName.isEmpty()&&WiFi.status()!=WL_CONNECTED)WiFi.begin(wifiName.c_str(),wifiPassword.c_str());
  oled.clearBuffer();oled.setFont(u8g2_font_6x12_tf);
  oled.drawStr(0,12,name.c_str());oled.drawStr(0,27,portalPassword.c_str());
  oled.drawStr(0,43,"192.168.4.1");oled.drawStr(0,59,"Mo web de cai WiFi");oled.sendBuffer();
}
void beginWifi() {
  pinMode(0,INPUT_PULLUP);
  settings.begin("robot-wifi",false);
  wifiName=settings.getString("ssid","");wifiPassword=settings.getString("password","");
  serverHost=settings.getString("host","");serverPort=settings.getUShort("port",8765);
  robotToken=settings.getString("token",PAIRING_TOKEN);
  WiFi.mode(WIFI_STA);WiFi.setSleep(false);WiFi.setAutoReconnect(true);
  wifiSince=serverSince=millis();
  if(wifiName.isEmpty()||serverHost.isEmpty()||!validToken(robotToken)){startPortal(true);return;}
  WiFi.begin(wifiName.c_str(),wifiPassword.c_str());
}
bool handleWifiPortal() {
  if(restartAt && (int32_t)(millis()-restartAt)>=0)ESP.restart();
  if(digitalRead(0)==LOW){if(!buttonSince)buttonSince=millis();if(millis()-buttonSince>=3000)startPortal(true);}
  else buttonSince=0;
  if(portalActive){
    dns.processNextRequest();portal.handleClient();
    if(portalManual||WiFi.softAPgetStationNum()>0||WiFi.status()!=WL_CONNECTED||serverHost.isEmpty()||!validToken(robotToken)){delay(2);return true;}
    if(channel.connected()&&mode!=DISCONNECTED){portal.stop();dns.stop();WiFi.softAPdisconnect(true);portalActive=false;}
    else return false; // Tiếp tục thử PC trong nền khi chưa có điện thoại cấu hình.
  }
  if(channel.connected()&&mode!=DISCONNECTED)serverSince=millis();
  if(WiFi.status()==WL_CONNECTED && (!channel.connected()||mode==DISCONNECTED) && millis()-serverSince>=45000){startPortal();return true;}
  if(WiFi.status()==WL_CONNECTED)wifiSince=millis();
  else if(millis()-wifiSince>=30000){startPortal();return true;}
  return false;
}
