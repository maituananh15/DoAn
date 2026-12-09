"""Cổng WebSocket của robot: xác thực thiết bị và chế độ kiểm tra đường truyền.

``Gateway.authenticate`` (Bearer token và X-Device-ID) được ``emily_gateway.EmilyGateway`` kế thừa.
Chạy tệp này trực tiếp chỉ để kiểm tra kết nối: trả lời ping, dội lại khung âm thanh và phát một
đoạn PCM thử. Chế độ này không nối micro, AI hay TTS.
"""
import argparse
import asyncio
import contextlib
import json
import logging
import re
import secrets
import struct
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from audio_stream import AudioStream, diagnostic_pcm

LOG = logging.getLogger('robot-gateway')


class Gateway:
    def __init__(self, device_id, token):
        if not re.fullmatch(r'[a-z0-9-]{1,32}', device_id):
            raise ValueError('Device ID không hợp lệ')
        if not re.fullmatch(r'[a-f0-9]{64}', token):
            raise ValueError('Token phải có 64 ký tự hex')
        self.device_id, self.token = device_id, token
        self.active = None
        self.session = None

    def authenticate(self, connection, request):
        if request.path != '/device':
            return connection.respond(HTTPStatus.NOT_FOUND, 'Not found\n')
        try:
            token = request.headers.get('Authorization', '')
            device = request.headers.get('X-Device-ID', '')
        except Exception:
            return connection.respond(HTTPStatus.BAD_REQUEST, 'Invalid headers\n')
        expected = ('Bearer ' + self.token).encode('ascii')
        if not (secrets.compare_digest(token.encode('utf-8'), expected) and device == self.device_id):
            return connection.respond(HTTPStatus.UNAUTHORIZED, 'Unauthorized\n')

    async def start(self, host='127.0.0.1', port=8766):
        return await serve(self.handle, host, port, process_request=self.authenticate,
                           compression=None, max_size=8192, max_queue=4, write_limit=16384,
                           open_timeout=5, ping_interval=10, ping_timeout=10, close_timeout=2,
                           server_header=None)

    async def handle(self, ws):
        if self.active is not None:
            await ws.close(1008, 'Device already connected')
            return
        self.active = ws
        session = secrets.token_hex(16)
        self.session = session
        audio = None
        audio_task = None

        async def stream_audio(stream):
            try:
                await stream.run()
            except (asyncio.TimeoutError, ValueError):
                await ws.close(1008, 'Audio stream timeout')
            except ConnectionClosed:
                pass

        async def send(kind, **fields):
            await ws.send(json.dumps({'type': kind, 'session': session, **fields}, separators=(',', ':')))

        def decode(raw):
            if not isinstance(raw, str) or len(raw) > 1024:
                raise ValueError('Invalid control')
            obj = json.loads(raw)
            if not isinstance(obj, dict) or obj.get('session') != session:
                raise ValueError('Invalid session')
            return obj

        try:
            await send('hello', protocol=1, mode='transport-test', heartbeat=10)
            message = decode(await asyncio.wait_for(ws.recv(), 5))
            if message.get('type') != 'ready':
                raise ValueError('Expected ready')
            await send('ready')
            LOG.info('Robot %s kết nối, phiên mới', self.device_id)
            turn = 0
            sequence = 0
            while True:
                raw = await asyncio.wait_for(ws.recv(), 25)
                if isinstance(raw, bytes):
                    if not 25 <= len(raw) <= 4120:
                        raise ValueError('Invalid binary size')
                    frame_session = raw[:16].hex()
                    frame_turn, frame_sequence = struct.unpack('!II', raw[16:24])
                    if (frame_session != session or not turn or frame_turn != turn
                            or frame_sequence != sequence):
                        raise ValueError('Stale or out-of-order frame')
                    sequence += 1
                    # Chỉ dội lại để kiểm tra đường truyền, không bao giờ đưa ra loa.
                    await ws.send(raw)
                    continue
                obj = decode(raw)
                kind = obj.get('type')
                if kind == 'ping':
                    seq = obj.get('seq')
                    if type(seq) is not int or not 0 <= seq <= 0xffffffff:
                        raise ValueError('Invalid sequence')
                    await send('pong', seq=seq)
                elif kind == 'audio_test':
                    if audio is not None:
                        raise ValueError('Audio already active')
                    audio = AudioStream(ws, session, diagnostic_pcm())
                    audio_task = asyncio.create_task(stream_audio(audio))
                elif kind == 'audio_ready':
                    if audio is None or obj.get('turn') != 2:
                        raise ValueError('No audio stream')
                    audio.ready.set()
                elif kind in ('audio_progress', 'audio_done'):
                    if audio is None or obj.get('turn') != 2:
                        raise ValueError('No matching audio stream')
                    audio.progress(obj.get('consumed'))
                    if kind == 'audio_done':
                        if audio.consumed != len(audio.pcm):
                            raise ValueError('Audio tail missing')
                        if audio_task is not None:
                            await audio_task
                        audio = audio_task = None
                        LOG.info('Audio completed: all PCM consumed')
                elif kind == 'begin':
                    new_turn = obj.get('turn')
                    if type(new_turn) is not int or not turn < new_turn <= 0xffffffff:
                        raise ValueError('Invalid turn')
                    turn = new_turn
                    sequence = 0
                    await send('begin', turn=turn)
                else:
                    raise ValueError('Unsupported control')
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            LOG.warning('Protocol rejected: %s', type(error).__name__)
            await ws.close(1008, 'Invalid protocol')
        except asyncio.TimeoutError:
            LOG.warning('Handshake/heartbeat timed out')
            await ws.close(1008, 'Heartbeat or handshake timeout')
        except ConnectionClosed as error:
            LOG.info('Transport closed: received=%s sent=%s', error.rcvd, error.sent)
        finally:
            if audio_task is not None:
                audio_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await audio_task
            if self.active is ws:
                self.active = None
                self.session = None
            LOG.info('Robot %s ngắt kết nối', self.device_id)


async def main_async(args):
    gateway = Gateway(args.device_id, args.token_file.read_text().strip())
    server = await gateway.start(port=args.port)
    LOG.info('Gateway chỉ nghe loopback:%d; chế độ kiểm tra truyền dữ liệu', args.port)
    async with server:
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--device-id', default='bao-01')
    parser.add_argument('--token-file', type=Path,
                        default=Path(__file__).resolve().parent / '.runtime/wifi-token')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    logging.getLogger('websockets').setLevel(logging.WARNING)
    asyncio.run(main_async(args))


if __name__ == '__main__':
    main()
