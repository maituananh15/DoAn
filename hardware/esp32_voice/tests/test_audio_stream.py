import asyncio
import json
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from audio_stream import AudioStream,diagnostic_pcm
from audio_codec import encode

class AudioTests(unittest.IsolatedAsyncioTestCase):
 async def test_window_and_tail(self):
  messages=[]
  class Socket:
   async def send(self,message):messages.append(message)
  pcm=bytes(range(256))*1500+b'\x01\x02'
  stream=AudioStream(Socket(),'12'*16,pcm)
  task=asyncio.create_task(stream.run());await asyncio.sleep(.01)
  self.assertEqual(json.loads(messages[0])['type'],'audio_begin')
  self.assertEqual(stream.sent,0)
  stream.ready.set();await asyncio.sleep(.01)
  self.assertEqual(stream.sent,AudioStream.WINDOW)
  while not task.done():
   stream.progress(stream.sent);await asyncio.sleep(.01)
  await task
  frames=[m for m in messages if isinstance(m,bytes)]
  self.assertEqual([m[24:] for m in frames],[encode(pcm[i:i+4096]) for i in range(0,len(pcm),4096)])
  self.assertEqual([struct.unpack('!II',m[16:24]) for m in frames],[(2,i) for i in range(len(frames))])
  self.assertEqual(json.loads(messages[-1])['type'],'audio_end')
  with self.assertRaises(ValueError):stream.progress(stream.sent+2)
  with self.assertRaises(ValueError):stream.progress(-2)
 def test_tone_bounds(self):
  pcm=diagnostic_pcm();samples=struct.unpack('<72000h',pcm)
  self.assertEqual(len(pcm),144000);self.assertLessEqual(max(map(abs,samples)),650)
  self.assertEqual(samples[0],0);self.assertEqual(samples[-1],0)

 async def test_short_stream_needs_no_progress_credit(self):
  messages=[]
  class Socket:
   async def send(self,message):messages.append(message)
  stream=AudioStream(Socket(),'12'*16,diagnostic_pcm())
  stream.ready.set()
  await asyncio.wait_for(stream.run(),2)
  self.assertEqual(stream.sent,144000)
  self.assertEqual(stream.consumed,0)
  self.assertEqual(json.loads(messages[-1])['type'],'audio_end')

 async def test_custom_turn_in_controls_and_frames(self):
  messages=[]
  class Socket:
   async def send(self,message):messages.append(message)
  stream=AudioStream(Socket(),'12'*16,b'\x01\x02'*3000,turn=7)
  stream.ready.set()
  await asyncio.wait_for(stream.run(),2)
  controls=[json.loads(m) for m in messages if isinstance(m,str)]
  self.assertEqual([(m['type'],m['turn']) for m in controls],
                   [('audio_begin',7),('audio_end',7)])
  frames=[m for m in messages if isinstance(m,bytes)]
  self.assertEqual([struct.unpack('!II',m[16:24]) for m in frames],[(7,0),(7,1)])
