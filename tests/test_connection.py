import time
import unittest
from unittest.mock import patch

from cozmonaute.robot import RobotSession
from pycozmo import event


class FastConnection:
    CONNECTED = 3
    state = 3
    def __init__(self): self.packets = []
    def send(self, packet): self.packets.append(packet)


class FastReadyClient:
    """Robot announces readiness synchronously while connect() is running."""
    def __init__(self, **_kwargs):
        self.conn = FastConnection()
        self.robot_status = 0
        self.handlers = {}
    def add_handler(self, kind, callback): self.handlers.setdefault(kind, []).append(callback)
    def start(self): pass
    def connect(self):
        for callback in self.handlers[event.EvtRobotReady]: callback(self)
    def stop_all_motors(self): pass
    def disconnect(self): pass
    def stop(self): pass


class ConnectionTests(unittest.TestCase):
    def test_early_ready_event_is_not_lost(self):
        session = RobotSession(client_factory=FastReadyClient)
        try:
            with patch.object(session, '_start_lifecycle'):
                session.connect()
                deadline = time.monotonic() + 2
                while session.phase == 'connecting' and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(session.phase, 'connected')
                self.assertTrue(session.client.conn.packets)
        finally:
            session.close()

if __name__ == '__main__': unittest.main()
