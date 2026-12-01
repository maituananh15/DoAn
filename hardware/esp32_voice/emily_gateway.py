"""Protocol 2 gateway connecting a single Emily robot to a conversation."""
import argparse
import asyncio
import inspect
import json
import logging
from pathlib import Path
import secrets
import struct
from threading import Lock
import time

from websockets.exceptions import ConnectionClosed

from audio_codec import decode as decode_audio
from audio_stream import AudioStream
from history_log import HistoryLog
from wss_gateway import Gateway


HANDSHAKE_TIMEOUT = 5
RECEIVE_TIMEOUT = 25
TICK_INTERVAL = .05
PAIRING_TTL = 300


class MemoryPairing:
    def __init__(self):
        self.codes = {}
        self._lock = Lock()

    def new_code(self, device_id) -> str:
        with self._lock:
            now = time.monotonic()
            self.codes = {code: entry for code, entry in self.codes.items()
                          if entry[1] > now and entry[0] != device_id}
            while True:
                code = f'{secrets.randbelow(1000000):06d}'
                if code not in self.codes:
                    self.codes[code] = (device_id, now + PAIRING_TTL)
                    return code


class EmilyGateway(Gateway):
    def __init__(self, device_id, token, conversation_factory, pairing, presence=None):
        super().__init__(device_id, token)
        self.conversation_factory = conversation_factory
        self.pairing = pairing
        self.presence = presence

    async def handle(self, ws):
        # Only the authenticated robot reaches here. A reconnect usually means the
        # old link died silently (WiFi drop), so the new connection takes over
        # instead of waiting ~20 s for keepalive to notice.
        stale = self.active
        self.active = ws
        if stale is not None:
            await stale.close(1012, 'Replaced by new connection')
        session = self.session = secrets.token_hex(16)
        conversation = None
        tasks = []
        audio = audio_task = None
        mic_on = False
        mic_sequence = 0

        async def send(kind, **fields):
            await ws.send(json.dumps({'type': kind, 'session': session, **fields},
                                     separators=(',', ':')))

        async def touch_presence():
            if self.presence is not None:
                try:
                    await asyncio.to_thread(self.presence.touch_device, self.device_id)
                except Exception as exc:
                    logging.getLogger(__name__).warning('Presence update failed: %s', type(exc).__name__)

        def control(raw):
            if not isinstance(raw, str) or len(raw.encode('utf-8')) > 1024:
                raise ValueError('Invalid control size')
            message = json.loads(raw)
            if not isinstance(message, dict) or message.get('session') != session:
                raise ValueError('Invalid session')
            return message

        async def stop_audio():
            nonlocal audio, audio_task
            task = audio_task
            # Invalidate before awaiting cancellation so stale ACKs cannot finish it.
            audio = audio_task = None
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        async def stream_audio(stream):
            try:
                await stream.run()
            except (TimeoutError, ValueError):
                await ws.close(1008, 'Audio stream timeout or invalid credit')
            except ConnectionClosed:
                pass
            except Exception:
                await ws.close(1011, 'Audio stream failed')

        async def receive():
            nonlocal mic_sequence, audio, audio_task
            while True:
                raw = await asyncio.wait_for(ws.recv(), RECEIVE_TIMEOUT)
                if isinstance(raw, bytes):
                    if not mic_on:
                        continue
                    if not 30 <= len(raw) <= 286:
                        raise ValueError('Invalid microphone frame size')
                    turn, sequence = struct.unpack('!II', raw[16:24])
                    if raw[:16].hex() != session or turn != 0 or sequence != mic_sequence:
                        raise ValueError('Invalid microphone header')
                    pcm = decode_audio(raw[24:])
                    # 513 samples also fit in 262 encoded bytes; check decoded size.
                    if len(pcm) > 1024:
                        raise ValueError('Too many microphone samples')
                    mic_sequence += 1
                    conversation.feed(pcm)
                    continue

                message = control(raw)
                kind = message.get('type')
                if kind == 'ping':
                    sequence = message.get('seq')
                    if type(sequence) is not int or not 0 <= sequence <= 0xffffffff:
                        raise ValueError('Invalid ping sequence')
                    await touch_presence()
                    await send('pong', seq=sequence)
                elif kind in ('audio_ready', 'audio_progress', 'audio_done'):
                    turn = message.get('turn')
                    if type(turn) is not int or not 0 <= turn <= 0xffffffff:
                        raise ValueError('Invalid audio turn')
                    if audio is None or turn != audio.turn:
                        continue
                    stream, task = audio, audio_task
                    if kind == 'audio_ready':
                        stream.ready.set()
                    else:
                        stream.progress(message.get('consumed'))
                        if kind == 'audio_done':
                            if stream.consumed != len(stream.pcm):
                                raise ValueError('Audio tail missing')
                            await asyncio.gather(task, return_exceptions=True)
                            if audio is stream:
                                audio = audio_task = None
                                conversation.speech_done(turn)
                elif kind == 'pair_request':
                    try:
                        code = await asyncio.to_thread(self.pairing.new_code, self.device_id)
                    except Exception as exc:
                        logging.getLogger(__name__).warning('Pairing failed: %s', type(exc).__name__)
                        await send('pair_error')
                    else:
                        await send('pair_code', code=code, expires_in=PAIRING_TTL)
                else:
                    raise ValueError('Unsupported control')

        async def tick():
            nonlocal audio, audio_task, mic_on, mic_sequence
            while True:
                conversation.tick()
                for action in conversation.actions():
                    kind = action[0]
                    if kind == 'state':
                        logging.getLogger(__name__).info('Trạng thái robot: %s', action[1])
                        await send('state', state=action[1])
                    elif kind == 'mic':
                        await send('mic', on=action[1])
                        mic_on = action[1]
                        if mic_on:
                            mic_sequence = 0
                    elif kind == 'say':
                        await stop_audio()
                        audio = AudioStream(ws, session, action[2], action[1], codec='pcm16')
                        audio_task = asyncio.create_task(stream_audio(audio))
                    elif kind == 'cancel':
                        if audio is not None and audio.turn == action[1]:
                            await stop_audio()
                        await send('cancel', turn=action[1])
                    else:
                        raise ValueError('Unsupported conversation action')
                await asyncio.sleep(TICK_INTERVAL)

        try:
            await send('hello', protocol=2, heartbeat=10)
            message = control(await asyncio.wait_for(ws.recv(), HANDSHAKE_TIMEOUT))
            if message.get('type') != 'ready':
                raise ValueError('Expected ready')
            conversation = self.conversation_factory()
            await touch_presence()
            await send('ready')
            tasks = [asyncio.create_task(receive()), asyncio.create_task(tick())]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (ValueError, KeyError, TypeError, struct.error):
            await ws.close(1008, 'Invalid protocol')
        except TimeoutError:
            await ws.close(1008, 'Heartbeat or handshake timeout')
        except ConnectionClosed:
            pass
        except Exception:
            # Exception messages may contain AI input or credentials; never log them.
            await ws.close(1011, 'Conversation failed')
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await stop_audio()
            try:
                close = getattr(conversation, 'close', None)
                if close is not None:
                    result = close()
                    if inspect.isawaitable(result):
                        await result
            except Exception:
                logging.getLogger(__name__).warning('Conversation cleanup failed')
            finally:
                if self.active is ws:
                    self.active = self.session = None


async def main_async(args):
    from ai_client import AIClient
    from conversation import Conversation
    from wake_word import WakeWord

    ai = AIClient(args.ai_url)
    if args.store is None:
        history = HistoryLog(args.history)
        pairing = MemoryPairing()
        presence = None
    else:
        from store_bridge import StoreHistory, StorePairing, load_store

        presence = load_store(args.store)
        history = StoreHistory(presence)
        pairing = StorePairing(presence)

    def conversation_factory():
        wake = WakeWord(args.model_dir, threshold=args.wake_threshold,
                        keywords_file=args.keywords)
        return Conversation(ai, wake, history, args.device_id)

    gateway = EmilyGateway(args.device_id, args.token_file.read_text().strip(),
                           conversation_factory, pairing, presence=presence)
    server = await gateway.start(host='127.0.0.1', port=args.port)
    async with server:
        await server.serve_forever()


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Emily protocol 2 gateway')
    parser.add_argument('--device-id', default='emily-01')
    parser.add_argument('--token-file', type=Path, default=root / '.runtime/wifi-token')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--ai-url', default='http://127.0.0.1:8877')
    parser.add_argument('--history', type=Path, default=root / '.runtime/emily-history.jsonl')
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument('--store', type=Path, default=root.parents[1] / 'web_demo/emily.db')
    storage.add_argument('--no-store', dest='store', action='store_const', const=None)
    parser.add_argument('--model-dir', type=Path,
                        default=root / 'models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01')
    parser.add_argument('--keywords', default='emily-keywords.txt')
    parser.add_argument('--wake-threshold', type=float, default=.25)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    logging.getLogger('websockets').setLevel(logging.WARNING)
    asyncio.run(main_async(args))


if __name__ == '__main__':
    main()
