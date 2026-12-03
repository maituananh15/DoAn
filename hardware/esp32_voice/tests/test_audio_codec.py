import sys,struct,math,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from audio_codec import encode,decode
class CodecTests(unittest.TestCase):
 def test_tone_quality_compression_and_independent_blocks(self):
  values=[int(650*math.sin(2*math.pi*440*i/24000)) for i in range(2048)]
  pcm=struct.pack('<2048h',*values);block=encode(pcm)
  self.assertLess(len(block),len(pcm)/3.9)
  result=struct.unpack('<2048h',decode(block))
  error=sum((a-b)**2 for a,b in zip(values,result))
  signal=sum(a*a for a in values)
  self.assertGreater(10*math.log10(signal/error),25)
  self.assertEqual(result[0],values[0])
 def test_tail_extremes_and_malformed(self):
  for values in ([0],[32767],[-32768],[0,1,2],[-32768,32767]*50):
   raw=struct.pack('<'+'h'*len(values),*values)
   self.assertEqual(len(decode(encode(raw))),len(raw))
  for raw in (b'',b'\0'*5,b'\0'*6,b'\1\0\0\0\xff\0'):
   with self.assertRaises(ValueError):decode(raw)
  for raw in (b'',b'\0',b'\0'*4098):
   with self.assertRaises(ValueError):encode(raw)
