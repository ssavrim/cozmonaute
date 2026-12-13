"""Realtime channel between the browser and the console: one WebSocket, standard library only.

The channel is transport. It pushes the status and the camera frames to the page and carries the
drive and Stop messages back. Every command goes through the same ``robot.command`` entry point as
the HTTP API, so the motion gate, its priorities and the 600 ms wheel timeout apply unchanged and
the channel grants no authority of its own. The HTTP routes stay available: they are the polling
fallback of the page and a second, independent path for Stop.

Messages are JSON text frames, apart from the camera, which is a binary frame holding one JPEG.

Server to page::

    {"type": "hello", "version": 1, "status_ms": 500, "camera_ms": 250}
    {"type": "status", "data": {...}}                 light status view: GET /api/status minus the heavy fields
    {"type": "stop", "ok": true}                      Stop was executed
    {"type": "error", "for": "drive", "message": "…"}  a refused message or command

Page to server::

    {"type": "drive", "left": 40, "right": 40}        same fields and limits as POST /api/command/drive
    {"type": "stop"}                                  same effect as POST /api/command/stop
    {"type": "camera", "enabled": true}               start or stop the camera frames

Nothing here waits for a slow page: the outgoing messages live in latest-wins slots, so a stale
camera frame or status is replaced rather than queued, and a page that cannot take a frame within
``SEND_TIMEOUT`` is disconnected and falls back to polling.
"""
import base64
import collections
import hashlib
import json
import select
import socket
import struct
import threading
import time

from .i18n import _

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
VERSION = 1
STATUS_INTERVAL = 0.5          # seconds between status pushes
CAMERA_INTERVAL = 0.25         # seconds between camera frames, at most
PING_INTERVAL = 15.0
IDLE_TIMEOUT = 45.0            # a page that sends nothing, not even a pong, is gone
SEND_TIMEOUT = 5.0             # a page that cannot take a frame in this time is dropped
MAX_CLIENT_PAYLOAD = 2048      # drive, Stop and camera messages are tiny
CONTROL_LIMIT = 16             # queued replies and pongs per connection
MAX_CONNECTIONS = 8

TEXT, BINARY, CLOSE, PING, PONG = 0x1, 0x2, 0x8, 0x9, 0xA


class ProtocolError(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode('ascii')).digest()).decode('ascii')


def handshake_problem(headers):
    """(status, message) when the request is not a WebSocket upgrade this server accepts, else None."""
    tokens = {token.strip().lower() for token in headers.get('Connection', '').split(',')}
    key = headers.get('Sec-WebSocket-Key', '')
    try:
        valid_key = len(base64.b64decode(key, validate=True)) == 16
    except ValueError:
        valid_key = False
    if headers.get('Upgrade', '').lower() != 'websocket' or 'upgrade' not in tokens or not valid_key:
        return 400, _('WebSocket upgrade required.')
    if headers.get('Sec-WebSocket-Version') != '13':
        return 426, _('WebSocket version 13 required.')
    return None


def encode_frame(opcode, payload=b''):
    """A server frame: final, unmasked."""
    size = len(payload)
    if size < 126:
        head = struct.pack('!BB', 0x80 | opcode, size)
    elif size < 1 << 16:
        head = struct.pack('!BBH', 0x80 | opcode, 126, size)
    else:
        head = struct.pack('!BBQ', 0x80 | opcode, 127, size)
    return head + payload


def close_frame(code, reason=''):
    return encode_frame(CLOSE, struct.pack('!H', code) + reason.encode('utf-8')[:100])


class FrameReader:
    """Incremental parser of the page's frames. Only small, whole, masked frames are accepted."""

    def __init__(self, limit=MAX_CLIENT_PAYLOAD):
        self.limit = limit
        self.buffer = bytearray()

    def feed(self, data):
        """The (opcode, payload) of every frame completed by ``data``; ProtocolError on a violation."""
        self.buffer += data
        frames = []
        while len(self.buffer) >= 2:
            first, second = self.buffer[0], self.buffer[1]
            opcode = first & 0x0F
            if first & 0x70:
                raise ProtocolError(1002, 'reserved bits')
            if not second & 0x80:
                raise ProtocolError(1002, 'unmasked frame')
            size, offset = second & 0x7F, 2
            if size >= 126:
                width = 2 if size == 126 else 8
                if len(self.buffer) < offset + width:
                    break
                size = int.from_bytes(self.buffer[offset:offset + width], 'big')
                offset += width
            if size > self.limit:
                raise ProtocolError(1009, 'message too big')
            if opcode in (CLOSE, PING, PONG):
                if size > 125 or not first & 0x80:
                    raise ProtocolError(1002, 'invalid control frame')
            elif opcode == TEXT:
                if not first & 0x80:
                    raise ProtocolError(1003, 'fragmented messages are not accepted')
            else:
                raise ProtocolError(1003, 'text messages only')
            if len(self.buffer) < offset + 4 + size:
                break
            mask = self.buffer[offset:offset + 4]
            body = bytes(byte ^ mask[index % 4] for index, byte in enumerate(self.buffer[offset + 4:offset + 4 + size]))
            del self.buffer[:offset + 4 + size]
            frames.append((opcode, body))
        return frames


class Outbox:
    """What waits to be sent to one page, bounded by construction.

    Status and camera each have a single slot: a newer value replaces the one still waiting, so a
    slow page sees fresh data late rather than old data in order, and memory stays at one frame.
    Replies, pongs and pings share a short queue that drops its oldest entry when full.
    """

    def __init__(self, control_limit=CONTROL_LIMIT):
        self._ready = threading.Condition()
        self._control = collections.deque()
        self._limit = control_limit
        self._status = None
        self._camera = None
        self._closed = False
        self.dropped = {'control': 0, 'status': 0, 'camera': 0}

    def put_control(self, opcode, payload=b''):
        with self._ready:
            if len(self._control) >= self._limit:
                self._control.popleft()
                self.dropped['control'] += 1
            self._control.append((opcode, payload))
            self._ready.notify()

    def put_status(self, text):
        with self._ready:
            if self._status is not None:
                self.dropped['status'] += 1
            self._status = text.encode('utf-8')
            self._ready.notify()

    def put_camera(self, jpeg):
        with self._ready:
            if self._camera is not None:
                self.dropped['camera'] += 1
            self._camera = jpeg
            self._ready.notify()

    @property
    def status_waiting(self):
        with self._ready:
            return self._status is not None

    def clear_camera(self):
        with self._ready:
            self._camera = None

    def close(self):
        with self._ready:
            self._closed = True
            self._ready.notify_all()

    def take(self, timeout=None):
        """The next (opcode, payload): replies first, then the status, then the camera; None on timeout or close."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._ready:
            while not self._closed:
                if self._control:
                    return self._control.popleft()
                if self._status is not None:
                    item, self._status = (TEXT, self._status), None
                    return item
                if self._camera is not None:
                    item, self._camera = (BINARY, self._camera), None
                    return item
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return None
                self._ready.wait(remaining)
        return None


class DriveSlot:
    """The latest drive message not yet executed. Stop empties it and invalidates the one in flight."""

    def __init__(self):
        self._ready = threading.Condition()
        self._pending = None
        self._epoch = 0
        self._closed = False

    def put(self, left, right):
        with self._ready:
            self._pending = (self._epoch, left, right)
            self._ready.notify()

    def cancel(self):
        with self._ready:
            self._epoch += 1
            self._pending = None

    def current(self, epoch):
        with self._ready:
            return epoch == self._epoch

    def close(self):
        with self._ready:
            self._closed = True
            self._epoch += 1            # a drive already taken must not run after the channel is gone
            self._pending = None
            self._ready.notify_all()

    def take(self):
        with self._ready:
            while self._pending is None and not self._closed:
                self._ready.wait()
            item, self._pending = self._pending, None
            return item


class LiveChannel:
    """One upgraded connection. ``run()`` serves it on the calling thread until it closes.

    ``status_view()`` returns the status object, ``camera_frame()`` the latest JPEG or None,
    ``drive(left, right)`` and ``stop()`` execute the command exactly as the HTTP API does.
    """

    def __init__(self, sock, *, status_view, camera_frame, drive, stop):
        self.sock = sock
        self.status_view = status_view
        self.camera_frame = camera_frame
        self.drive = drive
        self.stop = stop
        self.outbox = Outbox()
        self.drives = DriveSlot()
        self.closed = threading.Event()
        self.camera_enabled = threading.Event()
        self._send_lock = threading.Lock()
        self._closing = threading.Lock()
        self._reader = FrameReader()
        self._last_heard = time.monotonic()

    # Serving ----------------------------------------------------------------------------------

    def run(self):
        self.sock.settimeout(SEND_TIMEOUT)
        self.say({'type': 'hello', 'version': VERSION, 'status_ms': int(STATUS_INTERVAL * 1000),
                  'camera_ms': int(CAMERA_INTERVAL * 1000)})
        workers = [threading.Thread(target=target, daemon=True, name=f'live-{target.__name__}')
                   for target in (self._publish, self._send, self._drive)]
        for worker in workers:
            worker.start()
        try:
            self._listen()
        finally:
            self.shutdown()
            # The workers see ``closed`` within a tick and the shutdown above freed any blocked send; once they
            # are gone nothing can touch the descriptor, so it can be released rather than only shut down.
            for worker in workers:
                worker.join(1.0)
            if not any(worker.is_alive() for worker in workers):
                self.sock.close()

    def shutdown(self, code=1000, reason=''):
        with self._closing:             # two threads can end the channel at once: only the first acts
            if self.closed.is_set():
                return
            self.closed.set()
        self.outbox.close()
        self.drives.close()
        # A sender stuck on a slow page keeps the lock: do not wait for it, the shutdown below frees it.
        if self._send_lock.acquire(timeout=0.2):
            try:
                self.sock.sendall(close_frame(code, reason))
            except OSError:
                pass
            finally:
                self._send_lock.release()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def say(self, message):
        self.outbox.put_control(TEXT, json.dumps(message, allow_nan=False).encode('utf-8'))

    # Page to server: this thread reads and never writes, so Stop never waits behind a send ----

    def _listen(self):
        try:
            while not self.closed.is_set():
                if time.monotonic() - self._last_heard > IDLE_TIMEOUT:
                    return self.shutdown(1001, 'idle')
                if not select.select([self.sock], [], [], 1.0)[0]:
                    continue
                data = self.sock.recv(4096)
                if not data:
                    return
                self._last_heard = time.monotonic()
                for opcode, payload in self._reader.feed(data):
                    if opcode == CLOSE:
                        return
                    if opcode == PING:
                        self.outbox.put_control(PONG, payload)
                    elif opcode == TEXT:
                        self.receive(payload)
        except ProtocolError as problem:
            self.shutdown(problem.code, problem.reason)
        except (OSError, ValueError):
            pass

    def receive(self, payload):
        try:
            message = json.loads(payload.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return self.fail('message', _('Invalid live message.'))
        kind = message.get('type') if isinstance(message, dict) else None
        if kind == 'stop':
            # Stop first: it empties the drive slot, then runs on this thread, ahead of anything else.
            self.drives.cancel()
            try:
                self.stop()
            except Exception as exc:
                return self.fail('stop', self.describe(exc))
            self.say({'type': 'stop', 'ok': True})
        elif kind == 'drive':
            self.drives.put(message.get('left'), message.get('right'))
        elif kind == 'camera':
            enabled = message.get('enabled')
            if type(enabled) is not bool:
                return self.fail('camera', _('Invalid live message.'))
            if enabled:
                self.camera_enabled.set()
            else:
                self.camera_enabled.clear()
                self.outbox.clear_camera()
        else:
            self.fail('message', _('Unknown live message.'))

    def fail(self, source, message):
        self.say({'type': 'error', 'for': source, 'message': message})

    @staticmethod
    def describe(exc):
        return str(exc) or _('Internal error.')

    def _drive(self):
        """Executes drive messages one at a time, newest first; a Stop in between voids the stale ones."""
        while not self.closed.is_set():
            item = self.drives.take()
            if item is None:
                return
            epoch, left, right = item
            if not self.drives.current(epoch):
                continue
            try:
                self.drive(left, right)
            except Exception as exc:
                self.fail('drive', self.describe(exc))

    # Server to page ---------------------------------------------------------------------------

    def _publish(self):
        """Fills the slots at a fixed cadence; nothing accumulates when the page is slow."""
        next_status = next_camera = next_ping = time.monotonic()
        last_frame = None
        while not self.closed.wait(0.05):
            now = time.monotonic()
            if now >= next_status and not self.outbox.status_waiting:
                next_status = now + STATUS_INTERVAL
                try:
                    self.outbox.put_status(json.dumps({'type': 'status', 'data': self.status_view()}, allow_nan=False))
                except Exception:
                    pass        # the next tick tries again; the page falls back to polling if this persists
            if now >= next_camera and self.camera_enabled.is_set():
                next_camera = now + CAMERA_INTERVAL
                try:
                    frame = self.camera_frame()
                except Exception:
                    frame = None
                if frame is not None and frame is not last_frame:
                    last_frame = frame
                    self.outbox.put_camera(frame)
            elif not self.camera_enabled.is_set():
                last_frame = None
            if now >= next_ping:
                next_ping = now + PING_INTERVAL
                self.outbox.put_control(PING)

    def _send(self):
        while not self.closed.is_set():
            item = self.outbox.take(1.0)
            if item is None:
                continue
            try:
                with self._send_lock:
                    self.sock.sendall(encode_frame(*item))
            except OSError:
                # Too slow or gone: closing here is the backpressure. The page polls meanwhile.
                self.shutdown(1013, 'too slow')
                return
