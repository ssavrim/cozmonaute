"""Test helpers shared by several test files (first written for test_connection)."""
import threading
from types import SimpleNamespace
from support.robot import FakeRobot, place
from pycozmo import event


class FastConnection:
    CONNECTED = 3
    state = 3
    def __init__(self): self.packets = []
    def send(self, packet): self.packets.append(packet)

class FastReadyClient(FakeRobot):
    """Robot announces readiness synchronously while connect() is running."""
    def __init__(self, **_kwargs):
        super().__init__()
        self.conn = FastConnection()
        place(self)
        self.head_angle = SimpleNamespace(radians=0.)
        self.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.))
        self.handlers = {}
    def add_handler(self, kind, callback): self.handlers.setdefault(kind, []).append(callback)
    def start(self): pass
    def connect(self):
        for callback in self.handlers[event.EvtRobotReady]: callback(self)
    def request_cliff_protection(self):
        from pycozmo.protocol_encoder import EnableStopOnCliff
        self.conn.send(EnableStopOnCliff(enable=True))
        receipt = threading.Event()
        receipt.set()
        for callback in self.handlers[event.EvtRobotStateUpdated]: callback(self)
        return receipt
    def stop_all_motors(self): pass
    def enable_camera(self, enabled, **_kwargs): pass
    def disconnect(self): pass
    def stop(self): pass
