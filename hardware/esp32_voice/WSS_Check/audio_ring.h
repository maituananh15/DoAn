#pragma once
#include <cstdint>
#include <cstddef>
#include <cstring>
// Caller serializes access. Failed push leaves all queued bytes untouched.
class AudioRing {
 uint8_t* data_;size_t capacity_,head_=0,count_=0;
public:
 AudioRing(uint8_t* data,size_t capacity):data_(data),capacity_(capacity){}
 size_t used()const{return count_;}
 void clear(){head_=count_=0;}
 bool push(const uint8_t* data,size_t n){
  if(n>capacity_-count_)return false;
  size_t tail=(head_+count_)%capacity_,first=n<capacity_-tail?n:capacity_-tail;
  memcpy(data_+tail,data,first);memcpy(data_,data+first,n-first);count_+=n;return true;
 }
 size_t pop(uint8_t* out,size_t n){
  if(n>count_)n=count_;
  size_t first=n<capacity_-head_?n:capacity_-head_;
  memcpy(out,data_+head_,first);memcpy(out+first,data_,n-first);
  head_=(head_+n)%capacity_;count_-=n;return n;
 }
};
