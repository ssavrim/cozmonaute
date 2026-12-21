import io
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.__main__ import make_handler
from cozmonaute.access import AccessKey
from cozmonaute.llm import SequencePlanner
from cozmonaute.realtime import BINARY, CLOSE, PING, TEXT, FrameReader, ProtocolError, accept_key, encode_frame
from cozmonaute.settings import ConnectionSettings
from support.realtime import KEY, Robot, client_frame

class Wire:
    def __init__(self, data):
        self.input, self.output = io.BytesIO(data), bytearray()

    def makefile(self, mode, buffering=None):
        return self.input

    def sendall(self, data):
        self.output.extend(data)


class LiveAccessTests(unittest.TestCase):
    """The handshake asks for the access key like the rest of the API, before anything is upgraded."""

    PORT = 41000
    PHONE = '192.0.2.20'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.key = AccessKey(self.directory / 'config/access-key')
        self.robot = Robot()

    def handshake(self, cookie=None, origin=None, client=None):
        host = f'192.0.2.10:{self.PORT}'
        lines = ['GET /api/live HTTP/1.1', f'Host: {host}', 'Upgrade: websocket', 'Connection: Upgrade',
                 f'Sec-WebSocket-Key: {KEY}', 'Sec-WebSocket-Version: 13']
        if cookie:
            lines.append(f'Cookie: {cookie}')
        if origin:
            lines.append(f'Origin: {origin}')
        wire = Wire(('\r\n'.join(lines) + '\r\n\r\n').encode())
        handler = make_handler(self.robot, {'127.0.0.1', 'localhost', '192.0.2.10'},
                               planner=SequencePlanner(self.directory / 'llm.json'),
                               settings=ConnectionSettings(self.directory / 'connection.json'), access=self.key)
        with patch('cozmonaute.__main__.LiveChannel') as channel:
            handler(wire, (client or self.PHONE, 50000), SimpleNamespace(server_address=('0.0.0.0', self.PORT)))
        return int(bytes(wire.output).split()[1]), channel

    def test_no_key_no_socket(self):
        code, channel = self.handshake()
        self.assertEqual(code, 401)
        channel.assert_not_called()

    def test_a_wrong_cookie_is_refused(self):
        code, channel = self.handshake(cookie=AccessKey.cookie_name(self.PORT) + '=wrong')
        self.assertEqual(code, 401)
        channel.assert_not_called()

    def test_the_key_in_the_address_is_not_a_credential_for_the_socket(self):
        host = f'192.0.2.10:{self.PORT}'
        wire = Wire((f'GET /api/live?access={self.key.value} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n'
                     f'Connection: Upgrade\r\nSec-WebSocket-Key: {KEY}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        handler = make_handler(self.robot, {'192.0.2.10'}, planner=SequencePlanner(self.directory / 'llm.json'),
                               settings=ConnectionSettings(self.directory / 'connection.json'), access=self.key)
        handler(wire, (self.PHONE, 50000), SimpleNamespace(server_address=('0.0.0.0', self.PORT)))
        self.assertEqual(int(bytes(wire.output).split()[1]), 401)

    def test_the_key_does_not_excuse_a_foreign_origin(self):
        cookie = self.key.cookie(self.PORT).split(';')[0]
        code, channel = self.handshake(cookie=cookie, origin='http://evil.example')
        self.assertEqual(code, 403)
        channel.assert_not_called()

    def test_the_key_and_the_page_origin_open_the_channel(self):
        cookie = self.key.cookie(self.PORT).split(';')[0]
        code, channel = self.handshake(cookie=cookie, origin=f'http://192.0.2.10:{self.PORT}')
        self.assertEqual(code, 101)
        channel.assert_called_once()
        channel.return_value.run.assert_called_once()


class FrameTests(unittest.TestCase):
    def test_accept_key_matches_the_rfc_example(self):
        self.assertEqual(accept_key('dGhlIHNhbXBsZSBub25jZQ=='), 's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')

    def test_server_frames_have_the_three_length_forms(self):
        self.assertEqual(encode_frame(TEXT, b'ab'), b'\x81\x02ab')
        self.assertEqual(encode_frame(BINARY, b'x' * 300)[:4], b'\x82\x7e\x01\x2c')
        self.assertEqual(encode_frame(BINARY, b'x' * 70000)[:10], b'\x82\x7f' + struct.pack('!Q', 70000))

    def test_frames_are_reassembled_from_pieces(self):
        reader = FrameReader()
        data = client_frame(TEXT, b'{"type": "stop"}') + client_frame(PING, b'p')
        frames = []
        for index in range(len(data)):
            frames += reader.feed(data[index:index + 1])
        self.assertEqual(frames, [(TEXT, b'{"type": "stop"}'), (PING, b'p')])

    def test_medium_messages_use_the_sixteen_bit_length(self):
        self.assertEqual(FrameReader().feed(client_frame(TEXT, b'x' * 200)), [(TEXT, b'x' * 200)])

    def test_violations(self):
        for data, code in ((client_frame(TEXT, b'a', mask=False), 1002), (bytes([0xC1, 0x80, 0, 0, 0, 0]), 1002),
                           (client_frame(PING, b'x' * 126), 1002), (client_frame(TEXT, b'x' * 3000), 1009), (client_frame(0x3, b'a'), 1003),
                           (client_frame(CLOSE, b'a', fin=False), 1002)):
            with self.subTest(code=code, data=data[:4]), self.assertRaises(ProtocolError) as caught:
                FrameReader().feed(data)
            self.assertEqual(caught.exception.code, code)


if __name__ == '__main__':
    unittest.main()
