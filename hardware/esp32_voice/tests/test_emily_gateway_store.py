import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

import emily_gateway
from emily_gateway import EmilyGateway
from store_bridge import StoreHistory, StorePairing, load_store
from tests.test_emily_gateway import FakeConversation, TOKEN


class StoreFixture:
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'emily.db'
        self.store = load_store(self.path)
        # Pairing needs an owner, but gateway tests do not need password hashing.
        with sqlite3.connect(self.path) as conn:
            self.owner = conn.execute(
                'INSERT INTO accounts(username, display_name, password_hash, created_at) '
                'VALUES (?, ?, ?, ?)', ('alice', 'Alice', 'unused-in-gateway-tests', 0),
            ).lastrowid

    def link(self, device_id):
        code = self.store.new_pair_code(device_id)
        self.store.redeem_pair_code(self.owner, code)

    def entry(self, question, *, device_id='emily-01', session_start=False, sources=None):
        return {'device_id': device_id, 'question': question, 'answer': 'Answer',
                'sources': sources, 'session_start': session_start,
                'time': '2026-11-26T10:00:00+07:00'}


class StoreHistoryTests(StoreFixture, unittest.TestCase):
    def conversations(self):
        """Các cuộc trò chuyện của robot, mỗi cuộc là danh sách câu hỏi theo thứ tự."""
        rows, _ = self.store.list_turns(limit=1000)
        ids = sorted({row['conversation_id'] for row in rows})
        return [self.store.get_conversation(conversation_id) for conversation_id in ids]

    def questions(self, device_id='emily-01'):
        return [[m['question'] for m in c['messages']] for c in self.conversations() if c['device_id'] == device_id]

    def test_robot_turns_grouped(self):
        history = StoreHistory(self.store)
        history.append(self.entry('First', session_start=True, sources=[{'title': 'Law'}]))
        history.append(self.entry('Other first', device_id='emily-02'))
        history.append(self.entry('Follow-up', sources='invalid'))
        history.append(self.entry('New wake', session_start=True))
        history.append(self.entry('Other follow-up', device_id='emily-02'))
        self.assertEqual(self.questions(), [['First', 'Follow-up'], ['New wake']])
        self.assertEqual(self.questions('emily-02'), [['Other first', 'Other follow-up']])
        self.assertEqual([m['sources'] for m in self.conversations()[0]['messages']], [[{'title': 'Law'}], []])

    def test_turn_keeps_duration_and_outcome(self):
        history = StoreHistory(self.store)
        history.append({**self.entry('Answered'), 'duration_ms': 4200})
        refusal = {**self.entry('Refused'), 'answer': 'Tôi chưa tìm thấy đủ thông tin trong tài liệu.'}
        history.append(refusal)
        rows, _ = self.store.list_turns()
        self.assertEqual({r['question']: (r['status'], r['duration_ms']) for r in rows},
                         {'Answered': ('tra_loi', 4200), 'Refused': ('tu_choi', None)})

    def test_failed_turn_is_recorded_outside_conversations(self):
        history = StoreHistory(self.store)
        history.append(self.entry('First', session_start=True))
        history.failed({'device_id': 'emily-01', 'question': 'Broken', 'reason': 'Quá hạn'})
        history.append(self.entry('Second'))
        self.assertEqual([r['question'] for r in self.store.list_turns(status='loi')[0]], ['Broken'])
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM conversations').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM messages').fetchone()[0], 2)

    def test_failure_log_error_does_not_crash(self):
        store = Mock()
        store.record_robot_error.side_effect = sqlite3.OperationalError('private-question')
        with self.assertLogs('store_bridge', level='WARNING') as logs:
            StoreHistory(store).failed({'device_id': 'emily-01', 'question': 'private-question', 'reason': 'x'})
        self.assertNotIn('private-question', '\n'.join(logs.output))

    def test_old_turns_get_an_outcome(self):
        self.store.record_robot_turn('emily-01', None, 'Old', 'Không tìm thấy quy định này.', [])
        with sqlite3.connect(self.path) as conn:
            conn.execute('UPDATE messages SET status = NULL')
        StoreHistory(self.store)
        self.assertEqual(self.store.list_turns()[0][0]['status'], 'tu_choi')

    def test_deleted_conversation_opens_new_one(self):
        history = StoreHistory(self.store)
        history.append(self.entry('Deleted', session_start=True))
        with sqlite3.connect(self.path) as conn:
            conn.execute('DELETE FROM messages')
            conn.execute('DELETE FROM conversations')
        history.append(self.entry('After deletion'))
        history.append(self.entry('Next'))
        self.assertEqual(self.questions(), [['After deletion', 'Next']])

    def test_concurrent_turns_share_one_conversation_per_robot(self):
        history = StoreHistory(self.store)
        entries = [self.entry(str(i), device_id=f'emily-{i % 2 + 1:02d}') for i in range(24)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(history.append, entries))
        for device_id in ('emily-01', 'emily-02'):
            found = self.questions(device_id)
            self.assertEqual(len(found), 1)
            self.assertCountEqual(found[0], [e['question'] for e in entries if e['device_id'] == device_id])

    def test_history_store_error_does_not_crash(self):
        entry = self.entry('private-question', session_start=True)
        entry['answer'] = 'private-answer'
        store = Mock()
        store.record_robot_turn.side_effect = sqlite3.OperationalError(
            'private-question private-answer')
        with self.assertLogs('store_bridge', level='WARNING') as logs:
            StoreHistory(store).append(entry)
        output = '\n'.join(logs.output)
        self.assertIn('OperationalError', output)
        self.assertNotIn('private-question', output)
        self.assertNotIn('private-answer', output)
        self.assertTrue(all(record.exc_info is None for record in logs.records))

    def test_failed_session_start_does_not_reuse_previous_conversation(self):
        history = StoreHistory(self.store)
        history.append(self.entry('Old wake', session_start=True))
        with patch.object(self.store, 'record_robot_turn', side_effect=sqlite3.OperationalError), \
                self.assertLogs('store_bridge', level='WARNING'):
            history.append(self.entry('Lost new wake', session_start=True))
        history.append(self.entry('New follow-up'))
        self.assertEqual(self.questions(), [['Old wake'], ['New follow-up']])


class GatewayStoreTests(StoreFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = EmilyGateway('emily-01', TOKEN, FakeConversation,
                                    StorePairing(self.store), presence=self.store)
        server = await self.gateway.start(port=0)
        self.addAsyncCleanup(self.close_server, server)
        port = server.sockets[0].getsockname()[1]
        self.url = f'ws://127.0.0.1:{port}/device'

    async def close_server(self, server):
        server.close()
        await server.wait_closed()

    def client(self):
        return connect(self.url, additional_headers={
            'Authorization': 'Bearer ' + TOKEN, 'X-Device-ID': 'emily-01',
        }, proxy=None)

    async def receive(self, ws):
        return json.loads(await asyncio.wait_for(ws.recv(), 2))

    async def send(self, ws, session, kind, **fields):
        await ws.send(json.dumps({'type': kind, 'session': session, **fields}))

    async def ready(self, ws):
        hello = await self.receive(ws)
        await self.send(ws, hello['session'], 'ready')
        self.assertEqual(await self.receive(ws), {'type': 'ready', 'session': hello['session']})
        return hello['session']

    async def ping(self, ws, session):
        await self.send(ws, session, 'ping', seq=17)
        self.assertEqual(await self.receive(ws), {'type': 'pong', 'session': session, 'seq': 17})

    async def test_pair_code_from_store(self):
        async with self.client() as ws:
            session = await self.ready(ws)
            await self.send(ws, session, 'pair_request')
            reply = await self.receive(ws)
            self.assertEqual(reply['type'], 'pair_code')
            self.assertEqual(reply['session'], session)
            self.assertRegex(reply['code'], r'^[0-9]{6}$')
            self.assertEqual(reply['expires_in'], 300)
            self.assertEqual(self.store.redeem_pair_code(self.owner, reply['code']), 'emily-01')
            await self.ping(ws, session)

    async def test_device_last_seen_updates(self):
        self.link('emily-01')
        self.store.touch_device('emily-01', now=1)
        async with self.client() as ws:
            session = await self.ready(ws)
            self.assertGreater(self.store.list_robots()[0]['last_seen'], 1)
            self.store.touch_device('emily-01', now=2)
            await self.ping(ws, session)
            self.assertGreater(self.store.list_robots()[0]['last_seen'], 2)
            self.store.touch_device('emily-01', now=3)
            await self.send(ws, session, 'ping', seq=True)
            with self.assertRaises(ConnectionClosed):
                await self.receive(ws)
            self.assertEqual(self.store.list_robots()[0]['last_seen'], 3)

    async def test_presence_error_keeps_connection(self):
        presence = Mock()
        presence.touch_device.side_effect = sqlite3.OperationalError('private-presence')
        self.gateway.presence = presence
        with self.assertLogs('emily_gateway', level='WARNING') as logs:
            async with self.client() as ws:
                session = await self.ready(ws)
                await self.ping(ws, session)
                await self.ping(ws, session)
        self.assertIn('OperationalError', '\n'.join(logs.output))
        self.assertNotIn('private-presence', '\n'.join(logs.output))

    async def test_pair_error_message(self):
        pairing = Mock()
        pairing.new_code.side_effect = sqlite3.OperationalError('private-pairing')
        self.gateway.pairing = pairing
        with self.assertLogs('emily_gateway', level='WARNING') as logs:
            async with self.client() as ws:
                session = await self.ready(ws)
                await self.send(ws, session, 'pair_request')
                self.assertEqual(await self.receive(ws), {'type': 'pair_error', 'session': session})
                await self.ping(ws, session)
        self.assertIn('OperationalError', '\n'.join(logs.output))
        self.assertNotIn('private-pairing', '\n'.join(logs.output))

    async def test_store_calls_run_off_event_loop(self):
        loop_thread = threading.get_ident()
        threads = {'presence': [], 'pairing': []}
        original_touch = self.store.touch_device
        original_code = self.store.new_pair_code

        def touch(device_id):
            threads['presence'].append(threading.get_ident())
            original_touch(device_id)

        def code(device_id):
            threads['pairing'].append(threading.get_ident())
            return original_code(device_id)

        with patch.object(self.store, 'touch_device', side_effect=touch), \
                patch.object(self.store, 'new_pair_code', side_effect=code):
            async with self.client() as ws:
                session = await self.ready(ws)
                await self.ping(ws, session)
                await self.send(ws, session, 'pair_request')
                self.assertEqual((await self.receive(ws))['type'], 'pair_code')
        self.assertEqual(len(threads['presence']), 2)
        self.assertEqual(len(threads['pairing']), 1)
        self.assertTrue(all(thread != loop_thread for values in threads.values() for thread in values))


class GatewayStoreArgumentsTests(unittest.TestCase):
    def setUp(self):
        config = patch.object(emily_gateway.logging, 'basicConfig')
        config.start()
        self.addCleanup(config.stop)
        logger = logging.getLogger('websockets')
        self.addCleanup(logger.setLevel, logger.level)

    def test_store_default_and_override(self):
        default = Path(emily_gateway.__file__).resolve().parents[2] / 'web_demo/emily.db'
        for options, expected in (([], default), (['--store', '/tmp/custom.db'], Path('/tmp/custom.db'))):
            with self.subTest(options=options), patch.object(sys, 'argv', ['gateway', *options]), \
                    patch.object(emily_gateway, 'main_async', new_callable=AsyncMock) as run:
                emily_gateway.main()
                self.assertEqual(run.await_args.args[0].store, expected)

    def test_no_store_keeps_history_option(self):
        with patch.object(sys, 'argv', ['gateway', '--no-store', '--history', '/tmp/history.jsonl']), \
                patch.object(emily_gateway, 'main_async', new_callable=AsyncMock) as run:
            emily_gateway.main()
        self.assertIsNone(run.await_args.args[0].store)
        self.assertEqual(run.await_args.args[0].history, Path('/tmp/history.jsonl'))
