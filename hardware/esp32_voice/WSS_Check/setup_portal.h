#pragma once
// Bootstrap only: enter Wi-Fi locally, never put SSID/password into source.
bool setupActive=false,pendingWifi=false,wifiSaved=false;
uint32_t applyAt=0;
String setupPassword,nonce,nextSSID,nextPassword;
IPAddress setupIP(10,0,0,1);
String setupURL="http://10.0.0.1/";
void drawSetupQR(esp_qrcode_handle_t qr) {
 int n=esp_qrcode_get_size(qr),scale=64/(n+8),outer=(n+8)*scale;
 if(!scale){screen("QR TOO LARGE");return;}
 int x=(64-outer)/2,y=(64-outer)/2;
 oled.clearBuffer();oled.setDrawColor(1);oled.drawBox(x,y,outer,outer);oled.setDrawColor(0);
 for(int row=0;row<n;++row)for(int col=0;col<n;++col)
  if(esp_qrcode_get_module(qr,col,row))oled.drawBox(x+(col+4)*scale,y+(row+4)*scale,scale,scale);
 oled.setDrawColor(1);oled.setFont(u8g2_font_5x8_tf);
 oled.drawStr(66,10,"QUET NOI WIFI");oled.drawStr(66,24,"Bao-Link");
 oled.drawStr(66,36,setupPassword.c_str());oled.drawStr(66,50,"Tu mo trang");oled.drawStr(66,62,"Giu 2s: huy");oled.sendBuffer();
 Serial.printf("SETUP QR modules=%d scale=%d\n",n,scale);
}
void showSetupQR() {
 String data="WIFI:T:WPA;S:Bao-Link;P:"+setupPassword+";;";
 esp_qrcode_config_t cfg=ESP_QRCODE_CONFIG_DEFAULT();cfg.display_func=drawSetupQR;cfg.max_qrcode_version=5;
 if(esp_qrcode_generate(&cfg,data.c_str())!=ESP_OK)screen("QR ERROR");
}
bool localRequest() {
 Serial.printf("SETUP HTTP path=%s host=%s\n",web.uri().c_str(),web.hostHeader().c_str());
 if(web.client().localIP()!=WiFi.softAPIP()){web.send(403,"text/plain","Local setup only");return false;}
 web.sendHeader("Cache-Control","no-store");return true;
}
void closeSetup() {
 web.stop();dns.stop();WiFi.softAPdisconnect(true);setupActive=false;
 screen(serverReady?"SERVER ONLINE":"Mat ket noi");
}
void openSetup() {
 if(setupActive)return;
 char password[11],nonceBuffer[33];snprintf(password,sizeof(password),"%08lx%02lx",(unsigned long)esp_random(),(unsigned long)(esp_random()&255));
 snprintf(nonceBuffer,sizeof(nonceBuffer),"%08lx%08lx%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random(),(unsigned long)esp_random(),(unsigned long)esp_random());
 setupPassword=password;nonce=nonceBuffer;
 if(WiFi.status()==WL_CONNECTED && WiFi.localIP()[0]==10 && WiFi.localIP()[1]==0 && WiFi.localIP()[2]==0)
  setupIP=IPAddress(172,16,0,1);
 else setupIP=IPAddress(10,0,0,1);
 setupURL="http://"+setupIP.toString()+"/";
 WiFi.mode(WIFI_AP_STA);
 if(!WiFi.softAPConfig(setupIP,setupIP,IPAddress(255,255,255,0)) || !WiFi.softAP("Bao-Link",setupPassword.c_str())){screen("SETUP AP ERROR");return;}
 dns.start(53,"*",WiFi.softAPIP());
 auto serveSetupPage=[](){
  if(!localRequest())return;
  String html=R"HTML(<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Wi-Fi Bảo</title><style>body{background:#fff;color:#17212b;font:18px system-ui;max-width:500px;margin:24px auto;padding:16px}select,input,button{box-sizing:border-box;width:100%;padding:12px;margin:8px 0;font:inherit}</style><h1>Kết nối Wi-Fi cho Bảo</h1><p>Chọn mạng 2,4 GHz có Internet.</p><button onclick="scan()">Quét lại Wi-Fi</button><form method="post" action="/save"><select id="nets" name="ssid" required></select><input name="password" type="password" maxlength="63" placeholder="Mật khẩu Wi-Fi"><label><input style="width:auto" type="checkbox" name="open" value="1">Mạng không mật khẩu</label><input type="hidden" name="nonce" value=")HTML";
  html+=nonce;
  html+=R"HTML("><button>Kết nối</button></form><p id="msg"></p><script>async function scan(){let m=document.getElementById('msg');m.textContent='Đang quét…';try{let r=await fetch('/scan');if(r.status===202){setTimeout(scan,1500);return}if(!r.ok)throw 0;let a=await r.json(),s=document.getElementById('nets');s.replaceChildren();for(let n of a){let o=document.createElement('option');o.value=n.ssid;o.textContent=n.ssid+' ('+n.rssi+' dBm)';s.append(o)}m.textContent=a.length?'Chọn mạng rồi nhập mật khẩu.':'Không tìm thấy mạng.'}catch(e){m.textContent='Không quét được, bấm quét lại.'}}scan();</script></html>)HTML";
  web.send(200,"text/html; charset=utf-8",html);
 };
 web.on("/",HTTP_GET,serveSetupPage);
 // Return a real portal page, never Apple's Internet-success marker.
 web.on("/hotspot-detect.html",HTTP_GET,serveSetupPage);
 web.on("/library/test/success.html",HTTP_GET,serveSetupPage);
 web.on("/scan",HTTP_GET,[](){
  if(!localRequest())return;
  int n=WiFi.scanComplete();
  if(n==WIFI_SCAN_FAILED){WiFi.scanNetworks(true,false);web.send(202,"text/plain","");return;}
  if(n==WIFI_SCAN_RUNNING){web.send(202,"text/plain","");return;}
  JsonDocument d;JsonArray a=d.to<JsonArray>();
  for(int i=0;i<n && a.size()<20;++i){String name=WiFi.SSID(i);if(name.isEmpty())continue;JsonObject o=a.add<JsonObject>();o["ssid"]=name;o["rssi"]=WiFi.RSSI(i);}
  String body;serializeJson(d,body);WiFi.scanDelete();web.send(200,"application/json",body);
 });
 web.on("/save",HTTP_POST,[](){
  if(!localRequest())return;
  if(web.arg("nonce")!=nonce){web.send(403,"text/plain","Invalid request");return;}
  String name=web.arg("ssid"),password=web.arg("password");bool open=web.arg("open")=="1";
  if(name.isEmpty() || name.length()>32 || password.length()>63 || (!open && password.length()<8) || (open && !password.isEmpty())){
   web.send(400,"text/plain; charset=utf-8","Kiểm tra tên mạng/mật khẩu. Mạng mở cần đánh dấu và để trống mật khẩu.");return;
  }
  nextSSID=name;nextPassword=password;applyAt=millis()+500;
  web.send(200,"text/html; charset=utf-8","<meta charset=utf-8><meta name='viewport' content='width=device-width,initial-scale=1'><h2>Đang kết nối…</h2><p>Xem màn hình robot. Chỉ hiện SERVER ONLINE khi đã tới được server.</p><p>Nếu sai mật khẩu, nối lại Bao-Link và mở trang để thử lại.</p>");
 });
 web.onNotFound([](){if(!localRequest())return;web.sendHeader("Location",setupURL);web.send(302,"text/plain","");});
 web.begin();setupActive=true;showSetupQR();
}
void handleSetup() {
 if(setupActive){dns.processNextRequest();web.handleClient();}
 if(applyAt && int32_t(millis()-applyAt)>=0){
  applyAt=0;if(wssStarted)ws.disconnect();wssStarted=serverReady=turnReady=false;
  WiFi.disconnect(false,false);savedSSID=nextSSID;savedPassword=nextPassword;
  WiFi.begin(savedSSID.c_str(),savedPassword.c_str());pendingWifi=true;wifiSaved=false;connectAt=millis();
  Serial.println("WIFI CONNECT REQUESTED");
 }
}
