#pragma once
#include <ESP_I2S.h>
#include <esp_heap_caps.h>
#include "audio_ring.h"
#include "audio_codec.h"
int16_t decodedAudio[2048];
constexpr size_t AUDIO_WINDOW=262144;
I2SClass speaker;
AudioRing* audioRing=nullptr;
SemaphoreHandle_t audioMutex=nullptr;
bool audioActive=false,audioEnded=false,audioComplete=false,audioFailed=false,audioHardware=false,audioResetPending=false;
uint32_t audioConsumed=0,audioReceived=0,audioTotal=0,audioSequence=0,audioGeneration=0,audioLastData=0,audioUnderruns=0,audioStartedAt=0,audioBeginAt=0,audioFinishedAt=0;
uint16_t mouthLevel=0;
void audioAbort(){
 if(!audioMutex)return;
 xSemaphoreTake(audioMutex,portMAX_DELAY);++audioGeneration;audioActive=false;audioComplete=false;audioResetPending=true;
 audioRing->clear();mouthLevel=0;xSemaphoreGive(audioMutex);
}
void audioWorker(void*){
 speaker.setPins(4,5,6);
 bool hardware=speaker.begin(I2S_MODE_STD,24000,I2S_DATA_BIT_WIDTH_16BIT,I2S_SLOT_MODE_STEREO);
 xSemaphoreTake(audioMutex,portMAX_DELAY);audioHardware=hardware;xSemaphoreGive(audioMutex);
 if(!hardware){Serial.println("AUDIO I2S ERROR");vTaskDelete(nullptr);return;}
 int16_t mono[512],stereo[1024];bool primed=false;uint32_t generation=0;
 for(;;){
  size_t n=0;bool finish=false,reset=false;uint32_t current;
  xSemaphoreTake(audioMutex,portMAX_DELAY);current=audioGeneration;
  if(current!=generation){generation=current;primed=false;}
  reset=audioResetPending;
  if(audioActive){
   if(audioRing->used()>=min((size_t)audioTotal,AUDIO_WINDOW/2) || audioEnded)primed=true;
   if(primed){n=audioRing->pop((uint8_t*)mono,sizeof(mono));if(!n && !audioEnded && audioConsumed<audioTotal)++audioUnderruns;}
   finish=audioEnded && audioConsumed==audioTotal && !audioRing->used();
  }
  xSemaphoreGive(audioMutex);
  if(reset){
   // Only this task owns I2S. Drop queued DMA before accepting any new stream.
   speaker.end();
   bool hardware=speaker.begin(I2S_MODE_STD,24000,I2S_DATA_BIT_WIDTH_16BIT,I2S_SLOT_MODE_STEREO);
   xSemaphoreTake(audioMutex,portMAX_DELAY);audioHardware=hardware;
   if(generation==audioGeneration)audioResetPending=false;
   if(!hardware)audioFailed=true;
   xSemaphoreGive(audioMutex);
   if(!hardware){Serial.println("AUDIO RESET ERROR");vTaskDelete(nullptr);return;}
   continue;
  }
  if(finish){
   memset(stereo,0,sizeof(stereo));speaker.write((uint8_t*)stereo,sizeof(stereo));vTaskDelay(pdMS_TO_TICKS(150));
   xSemaphoreTake(audioMutex,portMAX_DELAY);
   if(generation==audioGeneration && audioActive){audioActive=false;audioComplete=true;audioFinishedAt=millis();mouthLevel=0;}
   xSemaphoreGive(audioMutex);continue;
  }
  uint32_t level=0;
  for(size_t i=0;i<n/2;++i){int v=constrain((int)mono[i],-1200,1200);stereo[i*2]=stereo[i*2+1]=v;level+=abs(v);}
  if(n){
   size_t written=speaker.write((uint8_t*)stereo,n*2);
   xSemaphoreTake(audioMutex,portMAX_DELAY);
   if(generation==audioGeneration){
    if(written!=n*2){audioFailed=true;audioActive=false;}
    else{if(!audioStartedAt)audioStartedAt=millis();audioConsumed+=n;mouthLevel=level/(n/2);}
   }
   xSemaphoreGive(audioMutex);
  }else{
   memset(stereo,0,sizeof(stereo));speaker.write((uint8_t*)stereo,sizeof(stereo));
   xSemaphoreTake(audioMutex,portMAX_DELAY);mouthLevel=0;xSemaphoreGive(audioMutex);
  }
 }
}
void initAudio(){
 auto* memory=(uint8_t*)heap_caps_malloc(AUDIO_WINDOW,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
 if(!memory){Serial.println("AUDIO PSRAM ERROR");return;}
 audioRing=new AudioRing(memory,AUDIO_WINDOW);audioMutex=xSemaphoreCreateMutex();
 if(!audioMutex){Serial.println("AUDIO MUTEX ERROR");return;}
 if(xTaskCreatePinnedToCore(audioWorker,"audio-play",6144,nullptr,2,nullptr,1)!=pdPASS)Serial.println("AUDIO TASK ERROR");
}
bool audioBegin(uint32_t total){
 if(!audioMutex || !total || total%2 || total>24000*2*60)return false;
 xSemaphoreTake(audioMutex,portMAX_DELAY);
 bool ok=audioHardware && !audioResetPending && !audioActive;
 if(ok){++audioGeneration;audioRing->clear();audioConsumed=audioReceived=audioSequence=audioUnderruns=audioStartedAt=0,audioBeginAt=0,audioFinishedAt=0;audioTotal=total;
  audioEnded=audioComplete=audioFailed=false;audioActive=true;audioLastData=audioBeginAt=millis();}
 xSemaphoreGive(audioMutex);return ok;
}
bool audioPush(const uint8_t* bytes,size_t n,uint32_t seq){
 if(!audioMutex)return false;
 size_t samples=decodeADPCM(bytes,n,decodedAudio,2048);if(!samples)return false;
 bytes=(const uint8_t*)decodedAudio;n=samples*2;
 xSemaphoreTake(audioMutex,portMAX_DELAY);
 bool ok=audioActive && !audioEnded && seq==audioSequence && n<=audioTotal-audioReceived && audioRing->push(bytes,n);
 if(ok){++audioSequence;audioReceived+=n;audioLastData=millis();}
 xSemaphoreGive(audioMutex);return ok;
}
bool audioEnd(){
 if(!audioMutex)return false;
 xSemaphoreTake(audioMutex,portMAX_DELAY);bool ok=audioActive && audioReceived==audioTotal;
 if(ok)audioEnded=true;xSemaphoreGive(audioMutex);return ok;
}

struct AudioStatus {bool active,complete,failed;uint32_t consumed,total,lastData,underruns,startedAt,beginAt,finishedAt;bool ended;uint16_t level;};
AudioStatus audioStatus(){
 if(!audioMutex)return {};
 xSemaphoreTake(audioMutex,portMAX_DELAY);
 AudioStatus state{audioActive,audioComplete,audioFailed,audioConsumed,audioTotal,audioLastData,audioUnderruns,audioStartedAt,audioBeginAt,audioFinishedAt,audioEnded,mouthLevel};
 audioComplete=false;audioFailed=false;xSemaphoreGive(audioMutex);return state;
}
