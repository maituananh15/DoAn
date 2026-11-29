#pragma once
// OLED is owned by loop(); audio task only publishes an amplitude value.
uint32_t lastFaceDraw=0;
void drawFace(uint32_t now,bool speaking,uint16_t amplitude=0) {
 if(setupActive || !serverReady || uint32_t(now-lastFaceDraw)<50)return;
 lastFaceDraw=now;oled.clearBuffer();oled.setDrawColor(1);
 bool blink=now%4300<130;
 if(blink){oled.drawHLine(25,24,22);oled.drawHLine(81,24,22);}
 else{oled.drawRBox(27,13,18,23,7);oled.drawRBox(83,13,18,23,7);}
 if(speaking && amplitude>30){
  uint8_t height=4+min(15,(int)amplitude/45);
  oled.drawRBox(49,46-height/2,30,height,4);
 }else{
  oled.drawLine(49,44,55,49);oled.drawHLine(55,49,18);oled.drawLine(73,49,79,44);
 }
 oled.sendBuffer();
}
