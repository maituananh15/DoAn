"""USB protocol v2: ASCII header + exact binary length, no binary delimiter."""
import time
from collections import deque


class ProtocolError(RuntimeError):
    pass


def read_exact(port, size, timeout=10):
    data = bytearray()
    deadline = time.monotonic() + timeout
    while len(data) < size:
        chunk = port.read(size - len(data))
        if chunk:
            data.extend(chunk)
        elif time.monotonic() >= deadline:
            raise TimeoutError('USB thiếu dữ liệu; cần kết nối lại')
    return bytes(data)


class Link:
    def __init__(self, port):
        self.port = port
        self.pending = deque()

    def command(self, line):
        self.port.write((line + '\n').encode('ascii'))
        self.port.flush()

    def binary(self, name, data):
        self.command(f'{name} {len(data)}')
        self.port.write(data)
        self.port.flush()

    def _read(self, timeout=15):
        deadline = time.monotonic() + timeout
        header = bytearray()
        while True:
            char = self.port.read(1)
            if char == b'\n':
                break
            if char:
                header.extend(char)
                if len(header) > 100:
                    raise ProtocolError('Header USB quá dài; sai firmware/giao thức')
            if time.monotonic() >= deadline:
                raise TimeoutError('Không nhận được phản hồi từ ESP32')
        try:
            fields = header.decode('ascii').strip().split()
        except UnicodeDecodeError as exc:
            raise ProtocolError('Sai giao thức USB') from exc
        if not fields:
            return ('', b'')
        name = fields[0]
        if name in ('MIC', 'AUDIO'):
            try:
                size = int(fields[1]) if len(fields) == 2 else 0
            except ValueError:
                size = 0
            limit = 1024 if name == 'MIC' else 16000 * 8 * 2
            if size <= 0 or size > limit or size % 2:
                raise ProtocolError('Kích thước PCM USB không hợp lệ')
            return name, read_exact(self.port, size)
        if name == 'ERROR':
            raise ProtocolError(header.decode('ascii'))
        return name, ' '.join(fields[1:]).encode('ascii')

    def receive(self, timeout=15):
        return self.pending.popleft() if self.pending else self._read(timeout)

    def wait_for(self, expected, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            name, data = self._read(max(0.01, deadline - time.monotonic()))
            if name == expected:
                return data
            # Idle mic blocks already in flight are disposable; never lose a recording.
            if name not in ('MIC', ''):
                self.pending.append((name, data))
        raise TimeoutError(f'ESP32 chưa xác nhận {expected}')
