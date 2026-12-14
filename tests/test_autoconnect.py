"""Automatic reconnection: robot powered on again, lost link, deliberate disconnection."""
import unittest
import threading
from unittest.mock import patch
from cozmonaute.robot import RobotSession

from cozmonaute.autoconnect import AutoConnector


class FakeSession:
    def __init__(self):
        self.phase = 'disconnected'
        self.calls = []

    def status(self):
        return {'phase': self.phase}

    def connect(self, ip):
        self.calls.append(('connect', ip))
        self.phase = 'connecting'

    def disconnect(self):
        self.calls.append(('disconnect',))
        self.phase = 'disconnected'


class AutoConnectTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.up = False
        self.session = FakeSession()
        self.auto = AutoConnector(self.session, reachable=lambda ip: self.up, clock=lambda: self.now)

    def advance(self, seconds):
        self.now += seconds
        self.auto.tick()

    def test_connects_once_the_robot_answers(self):
        self.advance(1)
        self.assertEqual(self.session.calls, [])
        self.up = True
        self.advance(6)
        self.assertEqual(self.session.calls, [('connect', '172.31.1.1')])
        self.session.phase = 'connected'
        self.advance(60)
        self.assertEqual(len(self.session.calls), 1)

    def test_lost_link_gets_a_grace_period_then_is_reconnected(self):
        self.up = True
        self.session.phase = 'lost'
        self.advance(1)
        self.advance(5)
        self.assertEqual(self.session.calls, [])            # may recover by itself
        self.session.phase = 'connected'
        self.advance(1)
        self.session.phase = 'lost'
        self.advance(1)
        self.advance(9.5)
        self.assertEqual(self.session.calls, [])            # grace restarts after a recovery
        self.advance(1)
        self.assertEqual(self.session.calls, [('disconnect',), ('connect', '172.31.1.1')])

    def test_failed_attempts_back_off(self):
        self.up = True
        times = []
        for _ in range(60):
            self.advance(1)
            if self.session.phase == 'connecting':
                times.append(self.now)
                self.session.phase = 'error'
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertEqual(gaps[:3], [5.0, 10.0, 20.0])
        self.assertTrue(all(g <= 30 for g in gaps))

    def test_user_disconnect_pauses_until_manual_connect(self):
        self.up = True
        self.auto.user_disconnected()
        self.advance(60)
        self.assertEqual(self.session.calls, [])
        self.assertTrue(self.auto.snapshot()['paused'])
        self.auto.user_connected()
        self.advance(1)
        self.assertEqual(self.session.calls, [('connect', '172.31.1.1')])

    def test_manual_connect_waits_for_automatic_attempt_without_duplicate_worker(self):
        session = RobotSession(); session.closed.set(); session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        checking, release, manual_done = threading.Event(), threading.Event(), threading.Event()
        errors = []
        def reachable(_ip):
            checking.set(); release.wait(3)
            return True
        auto = AutoConnector(session, reachable=reachable)
        def manual_connect():
            try: auto.connect()
            except Exception as exc: errors.append(exc)
            finally: manual_done.set()
        with patch.object(session, '_connect') as worker:
            automatic = threading.Thread(target=auto.tick, daemon=True)
            manual = threading.Thread(target=manual_connect, daemon=True)
            automatic.start(); self.assertTrue(checking.wait(2))
            manual.start()
            try: self.assertFalse(manual_done.wait(.05))
            finally:
                release.set(); automatic.join(3); manual.join(3)
        self.assertTrue(manual_done.is_set())
        self.assertEqual(errors, [])
        worker.assert_called_once()
        self.assertEqual(session.phase, 'connecting')

    def test_manual_disconnect_pauses_automatic_retries(self):
        self.auto.connect()
        self.auto.disconnect()
        self.up = True
        self.advance(60)
        self.assertEqual(self.session.calls, [('connect', '172.31.1.1'), ('disconnect',)])
        self.assertTrue(self.auto.paused)


if __name__ == '__main__':
    unittest.main()
