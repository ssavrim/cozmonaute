"""Helpers shared by the unit, integration and system parts of test_realtime."""
import base64
import struct
import threading
from cozmonaute.robot import RobotError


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

    def command(self, action, data, **_kwargs):
        if action == 'drive':
            if not -80 <= data['left'] <= 80:
                raise RobotError('Out of range.')
            self.drive_started.set()
            if self.hold_drive:
                self.hold_drive.wait(10)
        self.actions.append((action, data))
        if action == 'stop':
            self.stopped.set()
