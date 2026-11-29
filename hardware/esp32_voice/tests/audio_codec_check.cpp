#include <cassert>
#include <fstream>
#include <vector>
#include "../WSS_Check/audio_codec.h"
int main(int argc,char** argv){
 int16_t out[2048];uint8_t bad[6]={1,0,0,0,255,0};
 assert(decodeADPCM(bad,6,out,2048)==0);
 bad[4]=32;assert(decodeADPCM(bad,6,out,0)==0);
 assert(decodeADPCM(bad,5,out,2048)==0);
 assert(decodeADPCM(bad,6,out,2048)==1 && out[0]==0);
 if(argc!=3)return 0;
 std::ifstream input(argv[1],std::ios::binary);std::ofstream output(argv[2],std::ios::binary);
 while(input.peek()!=EOF){
  uint8_t sizes[2];input.read((char*)sizes,2);assert(input.gcount()==2);
  size_t size=sizes[0]|(uint16_t(sizes[1])<<8);assert(size<=1030);
  std::vector<uint8_t> frame(size);input.read((char*)frame.data(),size);assert((size_t)input.gcount()==size);
  size_t count=decodeADPCM(frame.data(),frame.size(),out,2048);assert(count);
  output.write((char*)out,count*2);
 }
}
