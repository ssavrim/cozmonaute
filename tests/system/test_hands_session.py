"""Live hand pipeline with synthetic landmarks, without installed models."""
import socket
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch


from support.hands import hand as geometry_hand
from support.hands_session import hand


class HandSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.68', 41068))
        except OSError as exc:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def test_camera_worker_stop_reaches_wire_and_never_restarts(self):
        from cozmonaute.protocol_client import ProtocolClient
        from cozmonaute.simulator import SimulatedCozmo, close_session, connect_session, make_session, wait_until
        sim = SimulatedCozmo('127.0.0.68', port=41068, markers=False, cubes=()).start()
        self.addCleanup(sim.stop)
        # Under load the simulator's colour frame rate can fall below the fallback
        # threshold; the gray fallback is tested elsewhere and must not race the Stop.
        rate = patch('cozmonaute.session.hands.PROVISIONAL_COLOUR_MIN_CAMERA_FPS', 0.)
        rate.start()
        self.addCleanup(rate.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (sim.host, sim.port)
            return ProtocolClient(**kwargs)

        session = make_session(client_factory=factory)
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: not session.memory_opening))
        detector = SimpleNamespace(available=True, reason=None, skipped=False,
            detect=lambda image, at: (hand('open_palm', at=at, center=(.5, .35), scale=.05),))
        with session.lock:
            now = time.monotonic()
            session.hand_detector = detector
            session.mains_status['disponible'] = True
            session.newborn = False
            session.brain.start(now)
            session.companion_wanted = True
            session.camera_enabled = True
            session.last_face_seen_at = now
            session.client.enable_camera(True, color=True)
            session.client.drive_wheels(20., 20.)
            session.drive_deadline = now + .6
        self.assertTrue(wait_until(lambda: not session.brain.enabled, timeout=4.))
        self.assertFalse(session.companion_wanted)
        self.assertTrue(wait_until(lambda: abs(session.client.left_wheel_speed.mmps) < 1.))
        session.command('sign_confirm', {'yes': True})
        self.assertFalse(session.brain.enabled)
