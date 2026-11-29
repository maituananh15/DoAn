#include <cassert>
#include <cstdint>
#include <cstring>
#include <deque>
#include <random>
#include "../WSS_Check/audio_ring.h"
int main(){
 uint8_t storage[8],out[8]; AudioRing ring(storage,8);
 uint8_t a[]={1,2,3,4,5,6}, b[]={7,8,9,10,11,12};
 assert(ring.push(a,6)); assert(!ring.push(b,4)); // No partial write on overflow.
 assert(ring.pop(out,4)==4 && !memcmp(out,a,4));
 assert(ring.push(b,6)); assert(ring.used()==8);
 uint8_t expected[]={5,6,7,8,9,10,11,12};
 assert(ring.pop(out,8)==8 && !memcmp(out,expected,8));
 assert(ring.pop(out,8)==0); ring.push(a,6);ring.clear();assert(ring.used()==0);
 assert(!ring.push(a,9));
 std::deque<uint8_t> reference;std::mt19937 random(42);
 for(int i=0;i<5000;++i){
  uint8_t block[8];for(auto& value:block)value=random();size_t n=random()%9;
  if(random()%2){
   bool expected=n<=8-reference.size();assert(ring.push(block,n)==expected);
   if(expected)for(size_t j=0;j<n;++j)reference.push_back(block[j]);
  }else{
   size_t expected=n<reference.size()?n:reference.size();assert(ring.pop(block,n)==expected);
   for(size_t j=0;j<expected;++j){assert(block[j]==reference.front());reference.pop_front();}
  }
  assert(ring.used()==reference.size());
 }

}
