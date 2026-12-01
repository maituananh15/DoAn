"""Bounded PCM diagnostic stream; independent of model/TTS and never echoes mic data."""
import asyncio
import json
import math
import struct
from audio_codec import encode

class AudioStream:
    TURN = 2
    WINDOW = 262144
    def __init__(self,ws,session,pcm,turn=2,codec='ima-adpcm'):
        if codec not in ('ima-adpcm','pcm16'):raise ValueError('Invalid codec')
        self.codec=codec
        if not pcm or len(pcm)%2:raise ValueError('Invalid PCM')
        self.ws,self.session,self.pcm=ws,session,pcm
        self.turn=turn
        self.sent=self.consumed=0
        self.ready=asyncio.Event();self.changed=asyncio.Event()
    def progress(self,consumed):
        if type(consumed) is not int or not self.consumed<=consumed<=self.sent or consumed%2:
            raise ValueError('Invalid audio credit')
        self.consumed=consumed;self.changed.set()
    async def control(self,kind,**fields):
        await self.ws.send(json.dumps({'type':kind,'session':self.session,'turn':self.turn,**fields}))
    async def run(self):
        await self.control('audio_begin',rate=24000,total=len(self.pcm),window=self.WINDOW,codec=self.codec)
        await asyncio.wait_for(self.ready.wait(),5)
        sequence=0
        while self.sent<len(self.pcm):
            block=self.pcm[self.sent:self.sent+4096]
            while self.sent-self.consumed+len(block)>self.WINDOW:
                self.changed.clear();await asyncio.wait_for(self.changed.wait(),10)
            # Emily dùng PCM 16 bit không nén: ADPCM 4 bit làm giọng rè (SNR ~26 dB) trên loa robot.
            payload=block if self.codec=='pcm16' else encode(block)
            frame=bytes.fromhex(self.session)+struct.pack('!II',self.turn,sequence)+payload
            self.sent+=len(block);sequence+=1
            await self.ws.send(frame)
        await self.control('audio_end')

def diagnostic_pcm():
    # Three seconds, quiet 440Hz with smooth 20ms edges; no model/voice changes.
    count=24000*3
    return b''.join(struct.pack('<h',int(650*min(1,i/480,(count-1-i)/480)*math.sin(2*math.pi*440*i/24000))) for i in range(count))
