import sys,socket,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
class WifiTests(unittest.TestCase):
    def test_protocol_works_over_socket_and_eof_is_error(self):
        from wifi_transport import SocketPort
        from protocol import Link
        a,b=socket.socketpair()
        with a,b:
            port=SocketPort(a)
            b.sendall(b'READY 2\nMIC 4\n1234')
            link=Link(port)
            self.assertEqual(link.wait_for('READY'),b'2')
            self.assertEqual(link.receive(),('MIC',b'1234'))
            link.command('PING')
            self.assertEqual(b.recv(5),b'PING\n')
            b.close()
            with self.assertRaises(ConnectionError):port.read(1)
    def test_auth_rejects_wrong_or_oversized_token(self):
        from wifi_transport import authenticate
        for data in (b'AUTH wrong\n',b'x'*300+b'\n'):
            a,b=socket.socketpair()
            with a,b:
                b.sendall(data)
                with self.assertRaises(PermissionError):authenticate(a,'a'*32)
    def test_auth_accepts_without_eating_following_bytes(self):
        from wifi_transport import authenticate
        a,b=socket.socketpair()
        with a,b:
            b.sendall(b'AUTH '+b'a'*32+b'\nREADY 2\n')
            authenticate(a,'a'*32)
            self.assertEqual(a.recv(8),b'READY 2\n')
