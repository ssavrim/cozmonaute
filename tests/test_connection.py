import time
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.robot import RobotSession, RobotError
from test_robot import FakeRobot, place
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

    def test_unconfirmed_protection_times_out_without_waking_or_moving(self):
        for missing in ('receipt', 'telemetry'):
            with self.subTest(missing=missing):
                session = RobotSession()
                session.closed.set()
                session.watchdog.join(1)
                self.addCleanup(session.close)
                client = FastReadyClient()
                receipt = threading.Event()
                if missing == 'telemetry':
                    receipt.set()
                client.request_cliff_protection = lambda: receipt
                session.phase = 'connecting'
                clock = [1000.]

                def wait(_seconds):
                    self.assertFalse(session.lock._is_owned())
                    self.assertEqual(session.phase, 'connecting')
                    clock[0] += 6.
                    if missing == 'receipt':
                        session._on_state(client)

                with patch.object(session, 'client_factory', return_value=client), \
                        patch.object(session, '_start_lifecycle') as wake, \
                        patch('cozmonaute.robot.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('cozmonaute.robot.time.sleep', side_effect=wait):
                    session._connect('127.0.0.1', session.connection_generation)
                self.assertEqual(session.phase, 'error')
                self.assertIn('Protection de bord non confirmée', session.error)
                self.assertIsNone(session.client)
                self.assertFalse(session.motion.stop_latched)
                self.assertFalse(session.brain.enabled)
                wake.assert_not_called()
                self.assertEqual(client.conn.packets, [])
                self.assertEqual(client.commands, [])

class ConnectionRequestTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.session.closed.set(); self.session.watchdog.join(timeout=1)
        self.addCleanup(self.session.close)

    def test_duplicate_connect_requests_start_only_one_worker(self):
        with patch.object(self.session, '_connect') as worker:
            self.session.connect()
            generation = self.session.connection_generation
            self.session.connect()
            deadline = time.monotonic() + 1
            while not worker.called and time.monotonic() < deadline: time.sleep(.01)
        worker.assert_called_once_with('172.31.1.1', generation)
        self.assertEqual(self.session.connection_generation, generation)
        self.assertEqual(self.session.phase, 'connecting')

    def test_simultaneous_requests_are_idempotent(self):
        gate = threading.Barrier(7)
        errors = []
        def connect():
            gate.wait()
            try: self.session.connect()
            except Exception as exc: errors.append(exc)
        with patch.object(self.session, '_connect') as worker:
            threads = [threading.Thread(target=connect) for _ in range(6)]
            for thread in threads: thread.start()
            gate.wait()
            for thread in threads: thread.join(2)
            deadline = time.monotonic() + 1
            while not worker.called and time.monotonic() < deadline: time.sleep(.01)
        self.assertEqual(errors, [])
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        worker.assert_called_once()

    def test_healthy_connection_is_preserved_without_robot_commands(self):
        client = FakeRobot()
        self.session.client = client; self.session.phase = 'connected'; self.session.state_at = time.monotonic()
        self.session.connection_ip = '172.31.1.1'
        with patch.object(self.session, '_connect') as worker:
            self.session.connect()
            worker.assert_not_called()
        self.assertIs(self.session.client, client)
        self.assertEqual(client.commands, [])

    def test_manual_retry_closes_lost_transport_before_starting_new_connection(self):
        for transport_lost in (False, True):
            client = FakeRobot()
            self.session.client = client; self.session.phase = 'connected'
            self.session.state_at = time.monotonic() - 10 if not transport_lost else time.monotonic()
            if transport_lost: client.conn.state = 1
            self.assertEqual(self.session.status()['phase'], 'lost')
            with patch.object(self.session, '_connect') as worker, patch('cozmonaute.robot.time.sleep'):
                self.session.connect()
                deadline = time.monotonic() + 1
                while not worker.called and time.monotonic() < deadline: time.sleep(.001)
            self.assertEqual(self.session.phase, 'connecting')
            self.assertIsNone(self.session.client)
            self.assertIn(('close',), client.commands)
            worker.assert_called_once()
            self.session.disconnect()

    def test_different_address_and_disconnect_in_progress_have_actionable_errors(self):
        with patch.object(self.session, '_connect'):
            self.session.connect()
        with self.assertRaisesRegex(RobotError, 'autre adresse'): self.session.connect('172.31.1.2')
        self.session.phase = 'disconnecting'
        with self.assertRaisesRegex(RobotError, 'Déconnexion en cours'): self.session.connect()
        self.session.phase = 'disconnected'

    def test_worker_from_cancelled_attempt_cannot_adopt_new_attempt(self):
        original_worker = self.session._connect
        with patch.object(self.session, '_connect'):
            self.session.connect()
            old_generation = self.session.connection_generation
            self.session.disconnect()
            self.session.connect()
        current_generation = self.session.connection_generation
        client = FastReadyClient()
        with patch.object(client, 'start') as start, patch.object(self.session, 'client_factory', return_value=client):
            original_worker('172.31.1.1', old_generation)
            start.assert_not_called()
        self.assertEqual(self.session.connection_generation, current_generation)
        self.assertEqual(self.session.phase, 'connecting')
        self.assertIsNone(self.session.client)


if __name__ == '__main__': unittest.main()
