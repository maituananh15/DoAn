"""Independent IMA ADPCM blocks, decoded PCM-byte credit on the wire."""
import struct
STEP=(7,8,9,10,11,12,13,14,16,17,19,21,23,25,28,31,34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,724,796,876,963,1060,1166,1282,1411,1552,1707,1878,2066,2272,2499,2749,3024,3327,3660,4026,4428,4871,5358,5894,6484,7132,7845,8630,9493,10442,11487,12635,13899,15289,16818,18500,20350,22385,24623,27086,29794,32767)
INDEX=(-1,-1,-1,-1,2,4,6,8)
def advance(predictor,index,code):
    step=STEP[index];delta=step>>3
    for bit,part in ((4,step),(2,step>>1),(1,step>>2)):
        if code&bit:delta+=part
    predictor=max(-32768,min(32767,predictor+(-delta if code&8 else delta)))
    return predictor,max(0,min(88,index+INDEX[code&7]))
def encode(pcm):
    if not pcm or len(pcm)%2 or len(pcm)>4096:raise ValueError('Invalid PCM block')
    values=struct.unpack('<'+'h'*(len(pcm)//2),pcm)
    predictor=values[0];index=32
    out=bytearray(struct.pack('<HhBB',len(values),predictor,index,0));codes=[]
    for sample in values[1:]:
        step=STEP[index];difference=sample-predictor;code=8 if difference<0 else 0;difference=abs(difference)
        for bit,part in ((4,step),(2,step>>1),(1,step>>2)):
            if difference>=part:code|=bit;difference-=part
        predictor,index=advance(predictor,index,code);codes.append(code)
    for i in range(0,len(codes),2):out.append(codes[i]|((codes[i+1] if i+1<len(codes) else 0)<<4))
    return bytes(out)
def decode(block):
    if len(block)<6:raise ValueError('Short ADPCM block')
    count,predictor,index,reserved=struct.unpack('<HhBB',block[:6])
    if not 1<=count<=2048 or index>88 or reserved or len(block)!=6+count//2:raise ValueError('Invalid ADPCM block')
    out=[predictor]
    for i in range(count-1):
        code=(block[6+i//2]>>(4*(i%2)))&15
        predictor,index=advance(predictor,index,code);out.append(predictor)
    return struct.pack('<'+'h'*count,*out)
