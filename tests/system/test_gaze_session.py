"""Live gaze decisions, animation ownership and protected handoffs."""
import socket
import time
import unittest
from unittest.mock import Mock




class SimulatorGazeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(('127.0.0.48', 41068))
        except OSError as exc:
            raise unittest.SkipTest('UDP local indisponible : ' + str(exc))
        # bind() alone succeeds in sandboxes that forbid sending; probe a real datagram round trip.
        from cozmonaute.simulator import loopback_available
        ok, reason = loopback_available()
        if not ok:
            raise unittest.SkipTest('Local UDP unavailable: ' + str(reason))

    def test_camera_motion_reaches_reactive_face_without_driving(self):
        from cozmonaute.protocol_client import ProtocolClient
        from cozmonaute.simulator import SimulatedCozmo, make_session, connect_session, close_session, wait_until
        sim = SimulatedCozmo('127.0.0.48', port=41068, markers=False, cubes=(1,)).start()
        self.addCleanup(sim.stop)

        def factory(**kwargs):
            kwargs['robot_addr'] = (sim.host, sim.port)
            return ProtocolClient(**kwargs)

        session = make_session(client_factory=factory)
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=False, companion=False)
        sim.place_cube(1, 220, -35)
        with session.lock:
            session.brain.start(time.monotonic())
            session.companion_wheels = False
            session.client.enable_camera(True)
            session.camera_enabled = True
            session._companion_react = Mock()
            session._cube_watch_tick = Mock()
            session._connect_available_cube = Mock()
            session.humeurs.values = Mock(return_value={'confiance': 0, 'calme': 0,
                                                        'sociabilite': 0, 'envie_de_jouer': 0})
        self.assertTrue(wait_until(lambda: session.raw_image is not None))
        for y in (-20, -5, 10, 25):
            sim.place_cube(1, 220, y)
            if wait_until(lambda: session.regard_status['target_kind'] == 'motion', timeout=.5):
                break
        self.assertEqual(session.regard_status['target_kind'], 'motion')
        self.assertTrue(wait_until(lambda: session.reactive_face is not None and bool(session.reactive_face.samples)))
        self.assertFalse(session.drive_deadline)


if __name__ == '__main__':
    unittest.main()
