import base64
import io
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute import realtime
from cozmonaute.__main__ import make_handler
from cozmonaute.access import AccessKey
from cozmonaute.llm import SequencePlanner
from cozmonaute.realtime import (BINARY, CLOSE, PING, PONG, TEXT, DriveSlot, FrameReader, Outbox, ProtocolError,
                                 accept_key, encode_frame)
from cozmonaute.robot import RobotError
from cozmonaute.settings import ConnectionSettings

KEY = base64.b64encode(b'0123456789abcdef').decode()


def client_frame(opcode, payload=b'', *, mask=True, fin=True):
    """A frame as a browser sends it: masked."""
    size = len(payload)
    head = bytes([(0x80 if fin else 0) | opcode])
    flag = 0x80 if mask else 0
    head += bytes([flag | size]) if size < 126 else bytes([flag | 126]) + struct.pack('!H', size)
    if not mask:
        return head + payload
    masking = b'\x01\x02\x03\x04'
    return head + masking + bytes(byte ^ masking[index % 4] for index, byte in enumerate(payload))


def text(message):
    return client_frame(TEXT, json.dumps(message).encode())


class Robot:
    """Fake robot: records commands, can hold a drive to show that Stop does not wait for it."""

    def __init__(self):
        self.actions = []
        self.lock = threading.RLock()
        self.image = None
        self.camera_viewed_at = None
        self.hold_drive = None
        self.drive_started = threading.Event()
        self.stopped = threading.Event()
        self.frame = None
        self.extra_status = {}

    def status(self):
        return {'phase': 'connected', 'marker': 'live', **self.extra_status}

    def command(self, action, data):
        if action == 'drive':
            if not -80 <= data['left'] <= 80:
                raise RobotError('Out of range.')
            self.drive_started.set()
            if self.hold_drive:
                self.hold_drive.wait(10)
        self.actions.append((action, data))
        if action == 'stop':
            self.stopped.set()


class Peer:
    """A raw WebSocket client."""

    def __init__(self, port, *, origin='same', host=None, headers=None, rcvbuf=None):
        self.sock = socket.socket()
        if rcvbuf:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.sock.settimeout(5)
        self.sock.connect(('127.0.0.1', port))
        host = host or f'127.0.0.1:{port}'
        lines = ['GET /api/live HTTP/1.1', f'Host: {host}', 'Upgrade: websocket', 'Connection: keep-alive, Upgrade',
                 f'Sec-WebSocket-Key: {KEY}', 'Sec-WebSocket-Version: 13']
        if origin == 'same':
            lines.append(f'Origin: http://{host}')
        elif origin:
            lines.append(f'Origin: {origin}')
        lines += [f'{key}: {value}' for key, value in (headers or {}).items()]
        self.sock.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode())
        self.buffer = b''
        head = self.until(b'\r\n\r\n')
        self.status = int(head.split()[1])
        self.head = head.decode()

    def until(self, marker):
        while marker not in self.buffer:
            data = self.sock.recv(65536)
            if not data:
                break
            self.buffer += data
        head, _, self.buffer = self.buffer.partition(marker)
        return head

    def need(self, count):
        while len(self.buffer) < count:
            data = self.sock.recv(1 << 20)
            if not data:
                raise EOFError
            self.buffer += data
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data

    def frame(self):
        first, second = self.need(2)
        size = second & 0x7F
        if size == 126:
            size = struct.unpack('!H', self.need(2))[0]
        elif size == 127:
            size = struct.unpack('!Q', self.need(8))[0]
        return first & 0x0F, self.need(size)

    def message(self, kind=None, limit=40):
        """The next JSON message (of ``kind``); pings, pongs and camera frames are skipped."""
        for _ in range(limit):
            opcode, payload = self.frame()
            if opcode == TEXT:
                message = json.loads(payload)
                if kind is None or message['type'] == kind:
                    return message
        raise AssertionError(f'no {kind} message')

    def send(self, data):
        self.sock.sendall(data)

    def closes(self):
        """The close code if the server ends the connection, skipping what was already in flight."""
        try:
            while True:
                opcode, payload = self.frame()
                if opcode == CLOSE:
                    return struct.unpack('!H', payload[:2])[0] if payload else None
        except (EOFError, OSError):
            return 'eof'

    def close(self):
        self.sock.close()


class LiveServerTests(unittest.TestCase):
    def setUp(self):
        self.robot = Robot()
        self.start()

    def start(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        handler = make_handler(self.robot, planner=SequencePlanner(directory / 'llm.json'),
                               settings=ConnectionSettings(directory / 'connection.json'))
        self.handler = handler
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))

    def channels(self):
        return self.handler.open_channels()

    def peer(self, **options):
        peer = Peer(self.port, **options)
        self.addCleanup(peer.close)
        return peer

    def wait(self, condition, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.01)
        return False

    def test_handshake_upgrades_and_greets(self):
        peer = self.peer()
        self.assertEqual(peer.status, 101)
        self.assertIn(accept_key(KEY), peer.head)
        hello = peer.message('hello')
        self.assertEqual(hello['version'], 1)

    def test_status_is_pushed_without_asking(self):
        peer = self.peer()
        first = peer.message('status')
        self.assertEqual(first['data']['marker'], 'live')
        self.assertEqual(first['data']['language'], 'en')       # same object as GET /api/status
        self.assertEqual(peer.message('status')['data']['phase'], 'connected')

    def test_a_page_of_another_origin_is_refused(self):
        for origin in ('http://evil.example', 'http://127.0.0.1:1', 'https://127.0.0.1:%d' % self.port, 'null'):
            with self.subTest(origin=origin):
                peer = self.peer(origin=origin)
                self.assertEqual(peer.status, 403)
        self.assertEqual(self.robot.actions, [])

    def test_host_and_origin_are_compared_without_regard_to_case(self):
        peer = Peer(self.port, host='LOCALHOST:%d' % self.port, origin='http://localhost:%d' % self.port)
        self.addCleanup(peer.close)
        self.assertEqual(peer.status, 101)
        self.assertEqual(self.peer(origin='http://LOCALHOST:%d' % self.port, host='localhost:%d' % self.port).status, 403)

    def test_stopping_the_server_closes_open_channels_at_once(self):
        peer = self.peer()
        peer.message('hello')
        started = time.monotonic()
        self.server.shutdown()
        self.handler.close_live()
        self.server.server_close()
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(peer.closes(), 1001)
        self.assertTrue(self.wait(lambda: not any(t.name.startswith('live-') for t in threading.enumerate())))

    def test_a_channel_closes_once_under_concurrent_shutdowns(self):
        peer = self.peer()
        peer.message('hello')
        self.assertTrue(self.wait(lambda: self.channels()))
        channel = self.channels()[0]
        sent = []

        class Recording:
            def __init__(self, sock):
                self.sock = sock

            def sendall(self, data):
                sent.append(data)
                self.sock.sendall(data)

            def __getattr__(self, name):
                return getattr(self.sock, name)

        channel.sock = Recording(channel.sock)
        threads = [threading.Thread(target=channel.shutdown) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(1 for data in sent if data[0] & 0x0F == CLOSE), 1)

    def test_a_foreign_host_name_is_refused(self):
        self.assertEqual(self.peer(host='rebind.example:%d' % self.port, origin=None).status, 403)

    def test_a_request_without_websocket_headers_is_refused(self):
        sock = socket.create_connection(('127.0.0.1', self.port))
        self.addCleanup(sock.close)
        sock.sendall(f'GET /api/live HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n'.encode())
        self.assertIn(b' 400 ', sock.recv(4096).split(b'\r\n')[0])

    def test_an_unsupported_version_is_refused(self):
        sock = socket.create_connection(('127.0.0.1', self.port))
        self.addCleanup(sock.close)
        sock.sendall((f'GET /api/live HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\n'
                      f'Connection: Upgrade\r\nSec-WebSocket-Key: {KEY}\r\nSec-WebSocket-Version: 8\r\n\r\n').encode())
        self.assertIn(b' 426 ', sock.recv(4096).split(b'\r\n')[0])

    def test_drive_messages_use_the_ordinary_command(self):
        peer = self.peer()
        peer.send(text({'type': 'drive', 'left': 40, 'right': -40}))
        self.assertTrue(self.wait(lambda: ('drive', {'left': 40, 'right': -40}) in self.robot.actions))

    def test_a_refused_drive_is_reported_and_the_channel_stays_open(self):
        peer = self.peer()
        peer.send(text({'type': 'drive', 'left': 500, 'right': 0}))
        error = peer.message('error')
        self.assertEqual((error['for'], error['message']), ('drive', 'Out of range.'))
        peer.send(text({'type': 'drive', 'left': 10, 'right': 10}))
        self.assertTrue(self.wait(lambda: ('drive', {'left': 10, 'right': 10}) in self.robot.actions))

    def test_unknown_and_malformed_messages_are_answered_not_obeyed(self):
        peer = self.peer()
        for payload in (b'not json', b'[1]', b'{"type": "evil"}', b'{"type": "camera", "enabled": "yes"}'):
            with self.subTest(payload=payload):
                peer.send(client_frame(TEXT, payload))
                self.assertEqual(peer.message('error')['type'], 'error')
        self.assertEqual(self.robot.actions, [])

    def test_stop_runs_at_once_while_a_drive_is_still_executing(self):
        self.robot.hold_drive = threading.Event()
        self.addCleanup(self.robot.hold_drive.set)
        peer = self.peer()
        peer.send(text({'type': 'drive', 'left': 40, 'right': 40}))
        self.assertTrue(self.robot.drive_started.wait(3))
        peer.send(text({'type': 'stop'}))
        self.assertTrue(self.robot.stopped.wait(2), 'Stop waited behind the drive')
        self.assertEqual(peer.message('stop'), {'type': 'stop', 'ok': True})
        self.assertNotIn(('drive', {'left': 40, 'right': 40}), self.robot.actions)   # still held

    def test_a_stop_voids_the_drive_messages_queued_before_it(self):
        self.robot.hold_drive = threading.Event()
        peer = self.peer()
        peer.send(text({'type': 'drive', 'left': 10, 'right': 10}))
        self.assertTrue(self.robot.drive_started.wait(3))
        peer.send(text({'type': 'drive', 'left': 20, 'right': 20}))     # waits for the first one
        peer.send(text({'type': 'stop'}))
        peer.message('stop')
        self.robot.hold_drive.set()
        time.sleep(0.2)
        self.assertNotIn(('drive', {'left': 20, 'right': 20}), self.robot.actions)
        self.assertEqual(self.robot.actions[0], ('stop', {}))

    def test_stop_is_not_delayed_by_a_page_that_stopped_reading(self):
        # Large, constantly renewed frames to a page that never reads fill the socket buffers.
        sizes = iter(range(10 ** 9))
        self.robot.image = b'x' * (1 << 20)
        peer = self.peer(rcvbuf=4096)
        with patch.object(realtime, 'CAMERA_INTERVAL', 0.01), patch.object(realtime, 'SEND_TIMEOUT', 3.0):
            def renew():
                with self.robot.lock:
                    self.robot.image = b'x' * (1 << 20) + bytes([next(sizes) % 256])
            renewing = threading.Event()

            def keep_renewing():
                while not renewing.is_set():
                    renew()
                    time.sleep(0.005)
            thread = threading.Thread(target=keep_renewing, daemon=True)
            thread.start()
            self.addCleanup(renewing.set)
            peer.send(text({'type': 'camera', 'enabled': True}))
            time.sleep(1.0)                      # the sender is now blocked on a full buffer
            started = time.monotonic()
            peer.send(text({'type': 'stop'}))
            self.assertTrue(self.robot.stopped.wait(1.0))
            self.assertLess(time.monotonic() - started, 1.0)
            renewing.set()

    def test_a_page_too_slow_to_read_is_disconnected(self):
        self.robot.image = b'x' * (1 << 20)
        sizes = iter(range(10 ** 9))
        renewing = threading.Event()
        self.addCleanup(renewing.set)

        def keep_renewing():
            while not renewing.is_set():
                with self.robot.lock:
                    self.robot.image = b'x' * (1 << 20) + bytes([next(sizes) % 256])
                time.sleep(0.005)
        with patch.object(realtime, 'CAMERA_INTERVAL', 0.01), patch.object(realtime, 'SEND_TIMEOUT', 0.5):
            peer = self.peer(rcvbuf=4096)       # the timeout is read when the connection starts
            threading.Thread(target=keep_renewing, daemon=True).start()
            peer.send(text({'type': 'camera', 'enabled': True}))
            time.sleep(2.0)                      # longer than SEND_TIMEOUT: the sender gives up
            peer.sock.settimeout(8)
            # Reading resumes only now: the server closed on its own, whatever was queued is bounded.
            received = 0
            try:
                while True:
                    data = peer.sock.recv(1 << 20)
                    if not data:
                        break
                    received += len(data)
            except (OSError, TimeoutError):
                self.fail('the connection stayed open')
            self.assertLess(received, 64 << 20)
            renewing.set()

    def test_camera_frames_flow_only_when_asked_and_are_not_repeated(self):
        self.robot.image = b'\xff\xd8first\xff\xd9'
        peer = self.peer()
        peer.message('status')
        with patch.object(realtime, 'CAMERA_INTERVAL', 0.02):
            peer.send(text({'type': 'camera', 'enabled': True}))
            for _ in range(20):
                opcode, payload = peer.frame()
                if opcode == BINARY:
                    break
            self.assertEqual(payload, b'\xff\xd8first\xff\xd9')
            self.assertIsNotNone(self.robot.camera_viewed_at)
            self.robot.image = b'\xff\xd8second\xff\xd9'
            for _ in range(20):
                opcode, payload = peer.frame()
                if opcode == BINARY:
                    break
            self.assertEqual(payload, b'\xff\xd8second\xff\xd9')       # the first one was not sent twice
            peer.send(text({'type': 'camera', 'enabled': False}))
            peer.message('status')
            self.robot.image = b'\xff\xd8third\xff\xd9'
            deadline = time.monotonic() + 1.0
            peer.sock.settimeout(0.3)
            seen = []
            try:
                while time.monotonic() < deadline:
                    opcode, payload = peer.frame()
                    if opcode == BINARY:
                        seen.append(payload)
            except (TimeoutError, OSError):
                pass
            self.assertNotIn(b'\xff\xd8third\xff\xd9', seen)

    def test_ping_is_answered_and_close_is_confirmed(self):
        peer = self.peer()
        peer.send(client_frame(PING, b'hi'))
        for _ in range(10):
            opcode, payload = peer.frame()
            if opcode == PONG:
                self.assertEqual(payload, b'hi')
                break
        else:
            self.fail('no pong')
        peer.send(client_frame(CLOSE, struct.pack('!H', 1000)))
        self.assertEqual(peer.closes(), 1000)

    def test_protocol_violations_close_the_connection(self):
        cases = {'unmasked': (client_frame(TEXT, b'{}', mask=False), 1002),
                 'oversized': (client_frame(TEXT, b'x' * 3000), 1009),
                 'fragmented': (client_frame(TEXT, b'{}', fin=False), 1003),
                 'binary': (client_frame(BINARY, b'{}'), 1003)}
        for name, (frame, code) in cases.items():
            with self.subTest(name):
                peer = self.peer()
                peer.send(frame)
                self.assertEqual(peer.closes(), code)

    def test_the_number_of_live_connections_is_bounded(self):
        self.server.shutdown()
        self.server.server_close()
        with patch('cozmonaute.__main__.MAX_CONNECTIONS', 2):
            self.start()
        first, second = self.peer(), self.peer()
        self.assertEqual((first.status, second.status), (101, 101))
        self.assertEqual(self.peer().status, 503)
        first.close()

        def admitted():
            third = Peer(self.port)
            third.close()
            return third.status == 101
        self.assertTrue(self.wait(admitted, 5))

    def test_http_stays_available_beside_the_channel(self):
        peer = self.peer()
        peer.message('status')
        import http.client
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        connection.request('POST', '/api/command/stop', b'{}', {'Content-Type': 'application/json'})
        self.assertEqual(connection.getresponse().status, 200)
        self.assertIn(('stop', {}), self.robot.actions)
        connection.request('GET', '/api/status')
        self.assertEqual(connection.getresponse().status, 200)

    def heavy_status(self):
        # Shaped like the real robot's status: the fields the page never reads dominate its size.
        self.robot.extra_status = {
            'memory': {'facts': [{'sujet': f'personne:{n}', 'valeur': 'x' * 60} for n in range(180)]},
            'world': {name: {'seen': True, 'x': 12.5, 'y': 3.25} for name in ('cube1', 'cube2', 'cube3')},
            'saved_cubes': {'state': 'ready', 'count': 3},
            'cube_diagnostics': [{'object_id': n, 'rssi': -60} for n in range(6)],
            'events': [{'message': f'event {n}', 'at': 1000 + n} for n in range(40)],
            'telemetry': {'battery_percent': 80, 'status': 0}, 'companion': {'stopped': False}}

    def test_pushed_status_is_light_and_http_status_stays_complete(self):
        import http.client
        self.heavy_status()
        peer = self.peer()
        light = peer.message('status')['data']
        for key in ('memory', 'world', 'saved_cubes', 'cube_diagnostics'):
            self.assertNotIn(key, light)
        self.assertEqual([event['message'] for event in light['events']], [f'event {n}' for n in range(28, 40)])
        self.assertEqual(light['telemetry'], {'battery_percent': 80, 'status': 0})   # everything else is untouched
        self.assertEqual(light['companion'], {'stopped': False})
        self.assertEqual(light['language'], 'en')
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        connection.request('GET', '/api/status')
        raw = connection.getresponse().read()
        full = json.loads(raw)
        for key in ('memory', 'world', 'saved_cubes', 'cube_diagnostics'):
            self.assertIn(key, full)
        self.assertEqual(len(full['events']), 40)
        self.assertEqual(set(full) - set(light), {'memory', 'world', 'saved_cubes', 'cube_diagnostics'})
        pushed = len(json.dumps(light, allow_nan=False))
        self.assertLess(pushed, len(raw) / 3)
        print(f'\nstatus size: full {len(raw)} bytes, light {pushed} bytes')

    def test_a_short_event_list_is_pushed_whole(self):
        self.robot.extra_status = {'events': [{'message': 'one'}]}
        self.assertEqual(self.peer().message('status')['data']['events'], [{'message': 'one'}])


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
    PHONE = '192.168.1.50'

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.key = AccessKey(self.directory / 'config/access-key')
        self.robot = Robot()

    def handshake(self, cookie=None, origin=None, client=None):
        host = f'192.168.1.41:{self.PORT}'
        lines = ['GET /api/live HTTP/1.1', f'Host: {host}', 'Upgrade: websocket', 'Connection: Upgrade',
                 f'Sec-WebSocket-Key: {KEY}', 'Sec-WebSocket-Version: 13']
        if cookie:
            lines.append(f'Cookie: {cookie}')
        if origin:
            lines.append(f'Origin: {origin}')
        wire = Wire(('\r\n'.join(lines) + '\r\n\r\n').encode())
        handler = make_handler(self.robot, {'127.0.0.1', 'localhost', '192.168.1.41'},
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
        host = f'192.168.1.41:{self.PORT}'
        wire = Wire((f'GET /api/live?access={self.key.value} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n'
                     f'Connection: Upgrade\r\nSec-WebSocket-Key: {KEY}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        handler = make_handler(self.robot, {'192.168.1.41'}, planner=SequencePlanner(self.directory / 'llm.json'),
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
        code, channel = self.handshake(cookie=cookie, origin=f'http://192.168.1.41:{self.PORT}')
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


class BackpressureTests(unittest.TestCase):
    def test_a_newer_camera_frame_replaces_the_waiting_one(self):
        outbox = Outbox()
        for index in range(100):
            outbox.put_camera(b'frame%d' % index)
        self.assertEqual(outbox.take(0), (BINARY, b'frame99'))
        self.assertIsNone(outbox.take(0))
        self.assertEqual(outbox.dropped['camera'], 99)

    def test_a_newer_status_replaces_the_waiting_one(self):
        outbox = Outbox()
        outbox.put_status('{"a": 1}')
        outbox.put_status('{"a": 2}')
        self.assertEqual(outbox.take(0), (TEXT, b'{"a": 2}'))
        self.assertEqual(outbox.dropped['status'], 1)

    def test_replies_come_first_and_their_queue_is_bounded(self):
        outbox = Outbox(control_limit=3)
        outbox.put_camera(b'frame')
        outbox.put_status('{}')
        for index in range(10):
            outbox.put_control(TEXT, b'%d' % index)
        self.assertEqual([outbox.take(0)[1] for _ in range(3)], [b'7', b'8', b'9'])
        self.assertEqual(outbox.take(0), (TEXT, b'{}'))
        self.assertEqual(outbox.take(0), (BINARY, b'frame'))
        self.assertEqual(outbox.dropped['control'], 7)

    def test_unsubscribing_discards_the_waiting_frame(self):
        outbox = Outbox()
        outbox.put_camera(b'frame')
        outbox.clear_camera()
        self.assertIsNone(outbox.take(0))

    def test_closing_wakes_a_waiting_sender(self):
        outbox = Outbox()
        result = []
        thread = threading.Thread(target=lambda: result.append(outbox.take()))
        thread.start()
        outbox.close()
        thread.join(2)
        self.assertEqual(result, [None])

    def test_only_the_latest_drive_waits_and_a_stop_empties_the_slot(self):
        slot = DriveSlot()
        slot.put(1, 1)
        slot.put(2, 2)
        epoch, left, right = slot.take()
        self.assertEqual((left, right), (2, 2))
        slot.put(3, 3)
        slot.cancel()
        self.assertFalse(slot.current(epoch))
        slot.close()
        self.assertIsNone(slot.take())

    def test_close_drops_the_pending_drive_and_invalidates_the_one_in_flight(self):
        slot = DriveSlot()
        slot.put(1, 1)
        slot.close()
        self.assertIsNone(slot.take())
        slot = DriveSlot()
        slot.put(2, 2)
        epoch, _left, _right = slot.take()
        slot.close()
        self.assertFalse(slot.current(epoch))
        slot.put(3, 3)
        slot.close()
        self.assertIsNone(slot.take())


if __name__ == '__main__':
    unittest.main()
