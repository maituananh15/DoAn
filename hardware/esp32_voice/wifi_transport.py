"""Protocol2 trên TCP cho LAN/VPN tin cậy; không phải TLS."""
import socket
import secrets
import time
from contextlib import contextmanager

class SocketPort:
    def __init__(self, connection):
        self.connection=connection
        connection.settimeout(.2)
        if connection.family in (socket.AF_INET,socket.AF_INET6):
            connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    def read(self,n=1):
        try: data=self.connection.recv(n)
        except socket.timeout:return b''
        if not data:raise ConnectionError('ESP32 ngắt Wi-Fi')
        return data
    def write(self,data):
        self.connection.sendall(data)
        return len(data)
    def flush(self):pass

def authenticate(connection,token):
    connection.settimeout(1)
    line=bytearray()
    deadline=time.monotonic()+5
    while time.monotonic()<deadline and len(line)<256:
        try:char=connection.recv(1)
        except socket.timeout:continue
        if not char:raise PermissionError('Kết nối chưa xác thực đã đóng')
        if char==b'\n':
            if secrets.compare_digest(bytes(line),('AUTH '+token).encode('ascii')):return
            break
        line.extend(char)
    raise PermissionError('Sai xác thực Wi-Fi hoặc quá hạn')

@contextmanager
def accept_robot(host,port,token):
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind((host,port));listener.listen(2)
        while True:
            connection,_=listener.accept()
            try:authenticate(connection,token)
            except (PermissionError,OSError):
                connection.close();continue
            break
        with connection:
            yield SocketPort(connection)
