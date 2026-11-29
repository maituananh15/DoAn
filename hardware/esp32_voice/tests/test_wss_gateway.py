import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import asyncio
import json
import struct
import unittest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosed
from wss_gateway import Gateway

TOKEN = 'a'*64

class GatewayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = Gateway('bao-01',TOKEN)
        self.server = await self.gateway.start(port=0)
        self.url = f'ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/device'
    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
    def client(self, token=TOKEN, device='bao-01'):
        return connect(self.url,additional_headers={'Authorization':'Bearer '+token,'X-Device-ID':device},proxy=None)
    async def ready(self, ws):
        hello=json.loads(await ws.recv())
        await ws.send(json.dumps({'type':'ready','session':hello['session']}))
        self.assertEqual(json.loads(await ws.recv())['type'],'ready')
        return hello['session']
    async def test_rejects_wrong_key_and_device_before_upgrade(self):
        for token,device in [('b'*64,'bao-01'),(TOKEN,'other')]:
            with self.assertRaises(InvalidStatus) as failure:
                async with self.client(token,device):pass
            self.assertEqual(failure.exception.response.status_code,401)
    async def test_unknown_path_is_not_exposed(self):
        with self.assertRaises(InvalidStatus) as failure:
            async with connect(self.url.replace('/device','/admin'),proxy=None):pass
        self.assertEqual(failure.exception.response.status_code,404)
    async def test_heartbeat_and_binary_roundtrip(self):
        async with self.client() as ws:
            session=await self.ready(ws)
            await ws.send(json.dumps({'type':'ping','session':session,'seq':1}))
            self.assertEqual(json.loads(await ws.recv()),{'type':'pong','session':session,'seq':1})
            await ws.send(json.dumps({'type':'begin','session':session,'turn':1}))
            self.assertEqual(json.loads(await ws.recv())['type'],'begin')
            frame=bytes.fromhex(session)+struct.pack('!II',1,0)+b'\x01\x02'*512
            await ws.send(frame)
            self.assertEqual(await ws.recv(),frame)
    async def test_rejects_stale_session_and_out_of_order_frames(self):
        for stale in [True,False]:
            async with self.client() as ws:
                session=await self.ready(ws)
                await ws.send(json.dumps({'type':'begin','session':session,'turn':1}))
                await ws.recv()
                header=bytes.fromhex('0'*32 if stale else session)+struct.pack('!II',1,0 if stale else 5)
                await ws.send(header+b'payload')
                with self.assertRaises(ConnectionClosed) as failure:await ws.recv()
                self.assertEqual(failure.exception.rcvd.code,1008)
            await asyncio.sleep(.02)
    async def test_reconnect_gets_new_session(self):
        async with self.client() as ws: first=await self.ready(ws)
        await asyncio.sleep(.02)
        async with self.client() as ws:self.assertNotEqual(await self.ready(ws),first)
    async def test_second_client_cannot_replace_active_robot(self):
        async with self.client() as first:
            await self.ready(first)
            async with self.client() as second:
                with self.assertRaises(ConnectionClosed):await second.recv()
            await first.send(json.dumps({'type':'ping','session':self.gateway.session,'seq':9}))
            self.assertEqual(json.loads(await first.recv())['seq'],9)

    async def test_audio_stream_preserves_tail_and_keeps_heartbeat(self):
        from audio_stream import diagnostic_pcm
        from audio_codec import encode,decode
        async with self.client() as ws:
            session=await self.ready(ws)
            async def send(kind,**fields):
                await ws.send(json.dumps({'type':kind,'session':session,**fields}))
            await send('audio_test')
            begin=json.loads(await ws.recv())
            self.assertEqual(begin['type'],'audio_begin')
            await send('audio_ready',turn=2)
            chunks=[];sequence=0;consumed=0
            while True:
                message=await asyncio.wait_for(ws.recv(),3)
                if isinstance(message,str):
                    self.assertEqual(json.loads(message)['type'],'audio_end');break
                self.assertEqual(message[:16].hex(),session)
                self.assertEqual(struct.unpack('!II',message[16:24]),(2,sequence))
                decoded=decode(message[24:]);chunks.append(decoded);sequence+=1;consumed+=len(decoded)
                await send('audio_progress',turn=2,consumed=consumed)
            source=diagnostic_pcm()
            self.assertEqual(b''.join(chunks),b''.join(decode(encode(source[i:i+4096])) for i in range(0,len(source),4096)))
            await send('audio_done',turn=2,consumed=consumed)
            await send('ping',seq=17)
            self.assertEqual(json.loads(await ws.recv())['seq'],17)
