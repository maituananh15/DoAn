import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from audio_codec import decode, encode
from emily_gateway import EmilyGateway, MemoryPairing
from history_log import HistoryLog


TOKEN = 'a' * 64


class FakeConversation:
    def __init__(self):
        self.pending = []
        self.fed = []
        self.completed = []
        self.ticks = 0

    def feed(self, pcm):
        self.fed.append(pcm)

    def tick(self):
        self.ticks += 1

    def speech_done(self, turn):
        self.completed.append(turn)

    def actions(self):
        actions, self.pending = self.pending, []
        return actions


class EmilyGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conversations = []

        def factory():
            conversation = FakeConversation()
            self.conversations.append(conversation)
            return conversation

        self.pairing = MemoryPairing()
        self.gateway = EmilyGateway('emily-01', TOKEN, factory, self.pairing)
        self.server = await self.gateway.start(port=0)
        port = self.server.sockets[0].getsockname()[1]
        self.url = f'ws://127.0.0.1:{port}/device'

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    def client(self, token=TOKEN):
        return connect(self.url, additional_headers={
            'Authorization': 'Bearer ' + token, 'X-Device-ID': 'emily-01',
        }, proxy=None)

    async def receive(self, ws):
        return await asyncio.wait_for(ws.recv(), 2)

    async def control(self, ws):
        return json.loads(await self.receive(ws))

    async def send(self, ws, session, kind, **fields):
        await ws.send(json.dumps({'type': kind, 'session': session, **fields}))

    async def ready(self, ws):
        hello = await self.control(ws)
        await self.send(ws, hello['session'], 'ready')
        self.assertEqual(await self.control(ws), {
            'type': 'ready', 'session': hello['session'],
        })
        return hello

    async def ping(self, ws, session):
        await self.send(ws, session, 'ping', seq=17)
        self.assertEqual(await self.control(ws), {
            'type': 'pong', 'session': session, 'seq': 17,
        })

    async def wait_until(self, predicate):
        async with asyncio.timeout(2):
            while not predicate():
                await asyncio.sleep(.005)

    async def set_mic(self, ws, enabled):
        self.conversations[-1].pending.append(('mic', enabled))
        message = await self.control(ws)
        self.assertEqual((message['type'], message['on']), ('mic', enabled))

    def mic_frame(self, session, seq=0, turn=0, pcm=None):
        # Index zero and zero nibbles decode to exact silence (no quantization).
        block = (struct.pack('<HhBB', 512, 0, 0, 0) + b'\0' * 256
                 if pcm is None else encode(pcm))
        return bytes.fromhex(session) + struct.pack('!II', turn, seq) + block

    async def assert_policy_close(self, ws):
        with self.assertRaises(ConnectionClosed) as failure:
            await self.receive(ws)
        self.assertEqual(failure.exception.rcvd.code, 1008)

    async def test_protocol2_handshake(self):
        async with self.client() as ws:
            hello = await self.ready(ws)
            self.assertEqual(hello['protocol'], 2)
            self.assertEqual(hello['heartbeat'], 10)
            self.assertEqual(len(bytes.fromhex(hello['session'])), 16)
            conversation = self.conversations[-1]
            conversation.pending.append(('state', 'listening'))
            self.assertEqual(await self.control(ws), {
                'type': 'state', 'session': hello['session'], 'state': 'listening',
            })
            await self.ping(ws, hello['session'])
            self.assertGreater(conversation.ticks, 0)

    async def test_mic_frames_reach_conversation(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            await self.set_mic(ws, True)
            await ws.send(self.mic_frame(session))
            await ws.send(self.mic_frame(session, seq=1, pcm=b'\xe8\x03'))
            await self.ping(ws, session)
            self.assertEqual(self.conversations[-1].fed, [b'\0' * 1024, b'\xe8\x03'])

        await self.wait_until(lambda: self.gateway.active is None)
        for bad in ('session', 'sequence', 'turn', 'block', 'samples', 'size'):
            with self.subTest(bad=bad):
                async with self.client() as ws:
                    session = (await self.ready(ws))['session']
                    await self.set_mic(ws, True)
                    frame = self.mic_frame(
                        '00' * 16 if bad == 'session' else session,
                        seq=1 if bad == 'sequence' else 0,
                        turn=1 if bad == 'turn' else 0,
                        pcm=b'\0\0' * (513 if bad == 'samples' else 512),
                    )
                    if bad == 'block':
                        frame = frame[:29] + b'\x01' + frame[30:]
                    elif bad == 'size':
                        frame = frame[:23]
                    await ws.send(frame)
                    await self.assert_policy_close(ws)
                    self.assertEqual(self.conversations[-1].fed, [])
                await self.wait_until(lambda: self.gateway.active is None)

    async def test_mic_ignored_when_off(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            await ws.send(b'in-flight invalid frame')
            await self.ping(ws, session)
            self.assertEqual(self.conversations[-1].fed, [])
            await self.set_mic(ws, True)
            await ws.send(self.mic_frame(session))
            await self.ping(ws, session)
            await self.set_mic(ws, False)
            await ws.send(self.mic_frame(session, seq=1))
            await self.ping(ws, session)
            await self.set_mic(ws, True)
            await ws.send(self.mic_frame(session))
            await self.ping(ws, session)
            self.assertEqual(self.conversations[-1].fed, [b'\0' * 1024] * 2)

    async def test_answer_audio_flow(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            conversation = self.conversations[-1]
            pcm = b'\0\0' * 140001
            conversation.pending.append(('say', 3, pcm))
            begin = await self.control(ws)
            self.assertEqual(begin, {
                'type': 'audio_begin', 'session': session, 'turn': 3,
                'rate': 24000, 'total': len(pcm), 'window': 262144,
                'codec': 'pcm16',
            })
            await self.ping(ws, session)
            await self.send(ws, session, 'audio_ready', turn=3)
            sequence = consumed = 0
            while True:
                raw = await self.receive(ws)
                if isinstance(raw, str):
                    self.assertEqual(json.loads(raw), {
                        'type': 'audio_end', 'session': session, 'turn': 3,
                    })
                    break
                self.assertEqual(raw[:16].hex(), session)
                self.assertEqual(struct.unpack('!II', raw[16:24]), (3, sequence))
                # PCM 16 bit không nén: ADPCM làm giọng rè (SNR ~26 dB) trên loa robot.
                block = raw[24:]
                self.assertEqual(block, pcm[consumed:consumed + 4096])
                sequence += 1
                consumed += len(block)
                await self.send(ws, session, 'audio_progress', turn=3, consumed=consumed)
            self.assertEqual(consumed, len(pcm))
            self.assertEqual(conversation.completed, [])
            await self.send(ws, session, 'audio_done', turn=3, consumed=consumed)
            await self.ping(ws, session)
            self.assertEqual(conversation.completed, [3])
            await self.send(ws, session, 'audio_done', turn=3, consumed=consumed)
            await self.ping(ws, session)
            self.assertEqual(conversation.completed, [3])

    async def test_cancel_on_timeout(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            conversation = self.conversations[-1]
            conversation.pending.append(('say', 3, b'\0\0' * 150000))
            self.assertEqual((await self.control(ws))['turn'], 3)
            await self.send(ws, session, 'audio_ready', turn=3)
            consumed = 0
            while consumed < 262144:
                consumed += len((await self.receive(ws))[24:])
            conversation.pending.append(('cancel', 3))
            self.assertEqual(await self.control(ws), {
                'type': 'cancel', 'session': session, 'turn': 3,
            })
            await self.send(ws, session, 'audio_progress', turn=3, consumed=consumed)
            await self.ping(ws, session)
            self.assertEqual(conversation.completed, [])

    async def test_stale_audio_done_ignored(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            conversation = self.conversations[-1]
            conversation.pending.append(('say', 3, b'\0\0'))
            self.assertEqual((await self.control(ws))['turn'], 3)
            conversation.pending.append(('say', 4, b'\0\0'))
            self.assertEqual((await self.control(ws))['turn'], 4)
            for kind in ('audio_ready', 'audio_progress', 'audio_done'):
                await self.send(ws, session, kind, turn=3, consumed=2)
            await self.ping(ws, session)
            self.assertEqual(conversation.completed, [])
            await self.send(ws, session, 'audio_ready', turn=4)
            self.assertEqual(struct.unpack('!II', (await self.receive(ws))[16:24]), (4, 0))
            self.assertEqual((await self.control(ws))['type'], 'audio_end')
            await self.send(ws, session, 'audio_done', turn=4, consumed=2)
            await self.ping(ws, session)
            self.assertEqual(conversation.completed, [4])

    async def test_audio_done_rejects_missing_tail(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            self.conversations[-1].pending.append(('say', 3, b'\0\0'))
            await self.control(ws)
            await self.send(ws, session, 'audio_ready', turn=3)
            await self.receive(ws)
            await self.control(ws)
            await self.send(ws, session, 'audio_done', turn=3, consumed=0)
            await self.assert_policy_close(ws)
            self.assertEqual(self.conversations[-1].completed, [])

    async def test_wrong_token_401(self):
        with self.assertRaises(InvalidStatus) as failure:
            async with self.client('b' * 64):
                pass
        self.assertEqual(failure.exception.response.status_code, 401)
        self.assertEqual(self.conversations, [])

    async def test_pair_request_returns_code(self):
        async with self.client() as ws:
            session = (await self.ready(ws))['session']
            await self.send(ws, session, 'pair_request')
            reply = await self.control(ws)
            self.assertEqual(reply['type'], 'pair_code')
            self.assertEqual(reply['session'], session)
            self.assertRegex(reply['code'], r'^[0-9]{6}$')
            self.assertEqual(reply['expires_in'], 300)

    async def test_reconnect_has_fresh_conversation_and_session(self):
        async with self.client() as ws:
            first = await self.ready(ws)
            conversation = self.conversations[-1]
            closed = []
            conversation.close = lambda: closed.append(True)
            conversation.pending.append(('say', 3, b'\0\0'))
            await self.control(ws)
        await self.wait_until(lambda: self.gateway.active is None)
        self.assertEqual(closed, [True])
        async with self.client() as ws:
            self.assertNotEqual((await self.ready(ws))['session'], first['session'])
            self.assertEqual(len(self.conversations), 2)
            self.assertIsNot(self.conversations[-1], conversation)
            await self.ping(ws, self.gateway.session)

    async def test_reconnect_replaces_stale_connection(self):
        # Robot mất WiFi rồi kết nối lại trước khi server phát hiện kết nối cũ
        # đã chết: kết nối mới (đã xác thực) phải thay kết nối cũ, không bị từ chối.
        async with self.client() as first:
            await self.ready(first)
            old = self.conversations[-1]
            closed = []
            old.close = lambda: closed.append(True)
            async with self.client() as second:
                session = (await self.ready(second))['session']
                with self.assertRaises(ConnectionClosed) as failure:
                    await self.receive(first)
                self.assertEqual(failure.exception.rcvd.code, 1012)
                self.assertEqual(len(self.conversations), 2)
                await self.ping(second, session)
                await self.wait_until(lambda: closed == [True])
                self.assertEqual(self.gateway.session, session)
            await self.wait_until(lambda: self.gateway.active is None)

    async def test_cleanup_error_does_not_log_conversation_details(self):
        def close():
            raise RuntimeError('private-conversation-test-marker')

        with self.assertNoLogs('websockets.server', level='ERROR'), \
                self.assertLogs('emily_gateway', level='WARNING') as logs:
            async with self.client() as ws:
                await self.ready(ws)
                self.conversations[-1].close = close
            self.server.close()
            await self.server.wait_closed()
        self.assertNotIn('private-conversation-test-marker', '\n'.join(logs.output))
        self.assertIsNone(self.gateway.active)

    async def test_invalid_control_rejected(self):
        for bad in ('json', 'session', 'unknown', 'seq', 'utf8_size'):
            with self.subTest(bad=bad):
                async with self.client() as ws:
                    session = (await self.ready(ws))['session']
                    message = {'type': 'ping', 'session': session, 'seq': 0}
                    if bad == 'session':
                        message['session'] = '00' * 16
                    elif bad == 'unknown':
                        message['type'] = 'audio_test'
                    elif bad == 'seq':
                        message['seq'] = True
                    elif bad == 'utf8_size':
                        message['padding'] = '\u1ec7' * 400
                    raw = '[' if bad == 'json' else json.dumps(message, ensure_ascii=False)
                    await ws.send(raw)
                    await self.assert_policy_close(ws)
                await self.wait_until(lambda: self.gateway.active is None)

    async def test_receive_timeout_releases_robot(self):
        with patch('emily_gateway.RECEIVE_TIMEOUT', .05):
            async with self.client() as ws:
                await self.ready(ws)
                await self.assert_policy_close(ws)
        await self.wait_until(lambda: self.gateway.active is None)

    async def test_handshake_requires_ready(self):
        async with self.client() as ws:
            session = (await self.control(ws))['session']
            await self.send(ws, session, 'ping', seq=0)
            await self.assert_policy_close(ws)


class HistoryLogTests(unittest.TestCase):
    def test_history_written_0600(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nested' / 'history.jsonl'
            history = HistoryLog(path)
            entries = [{'device_id': 'emily-01', 'question': '\u0110\u00f3ng BHXH?\nBao l\u00e2u?',
                        'answer': '\u0110\u01b0\u1ee3c', 'time': str(i), 'sources': []}
                       for i in range(40)]
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(history.append, entries))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            contents = path.read_text(encoding='utf-8')
            self.assertIn('\u0110\u00f3ng BHXH?', contents)
            self.assertNotIn('\\u0110', contents)
            actual = [json.loads(line) for line in contents.splitlines()]
            self.assertCountEqual(actual, entries)
            self.assertTrue(contents.endswith('\n'))


class MemoryPairingTests(unittest.TestCase):
    def test_codes_expire_and_avoid_live_collisions(self):
        pairing = MemoryPairing()
        with patch('emily_gateway.time.monotonic', return_value=10), \
                patch('emily_gateway.secrets.randbelow', side_effect=[7, 7, 8]):
            self.assertEqual(pairing.new_code('emily-01'), '000007')
            self.assertEqual(pairing.new_code('emily-02'), '000008')
        self.assertEqual(pairing.codes['000007'], ('emily-01', 310))
        with patch('emily_gateway.time.monotonic', return_value=310), \
                patch('emily_gateway.secrets.randbelow', return_value=7):
            self.assertEqual(pairing.new_code('emily-03'), '000007')
        self.assertEqual(pairing.codes, {'000007': ('emily-03', 610)})
