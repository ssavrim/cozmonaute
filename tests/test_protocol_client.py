import math
import time
import unittest
from unittest.mock import Mock, patch

from pycozmo import event, protocol_encoder as protocol
from cozmonaute.protocol_client import ProtocolClient
from cozmonaute.robot import RobotSession


class RawCliffAdapterTests(unittest.TestCase):
    def test_front_raw_is_available_before_state_dispatch_without_transport(self):
        client = ProtocolClient.__new__(ProtocolClient)
        observed = []
        with patch('pycozmo.Client._on_robot_state', side_effect=lambda *args: observed.append(client.cliff_raw)):
            for value in (923, 153, 0):
                client._on_robot_state(None, protocol.RobotState(cliff_data_raw=[value, 1, 2, 3]))
            client._on_robot_state(None, Mock(cliff_data_raw=[]))
        self.assertEqual(observed, [923, 153, 0, None])


class ProtocolClientTests(unittest.TestCase):
    def setUp(self):
        self.client = ProtocolClient(auto_initialize=False, enable_animations=False,
                                     enable_procedural_face=False)

    def tearDown(self):
        self.client.conn.sock.close()

    def test_lift_feedback_in_radians_reported_in_millimeters(self):
        observed = []
        self.client.add_handler(event.EvtRobotStateUpdated,
                                lambda c: observed.append(c.lift_position.height.mm))
        # Three readings from the 2026-11-11 firmware-2381 hardware trace.
        for raw, expected in [(-.07094676792621613, 40.321440500698884),
                              (.08365528285503387, 50.51481111516331),
                              (-.19826610386371613, 31.999999842591627)]:
            packet = protocol.RobotState(lift_height_rad=raw, cliff_data_raw=[0]*4)
            self.client._on_robot_state(None, packet)
            self.assertEqual(packet.lift_height_rad, raw)
            self.assertAlmostEqual(observed[-1], expected)
            self.assertAlmostEqual(self.client.lift_position.angle.radians, raw)

    def test_outgoing_target_still_uses_millimeters(self):
        self.client.conn.send = Mock()
        self.client.set_lift_height(50)
        packet = self.client.conn.send.call_args.args[0]
        self.assertIsInstance(packet, protocol.SetLiftHeight)
        self.assertEqual(packet.height_mm, 50)

    def test_real_state_dispatch_reaches_status_and_program_position_wait(self):
        session = RobotSession()
        session.closed.set(); session.watchdog.join(timeout=1)
        session.client = self.client; session.phase = 'connected'
        self.client.conn.state = self.client.conn.CONNECTED
        self.client.conn.send = Mock()
        self.client.stop_all_motors = Mock(); self.client.cancel_anim = Mock()
        self.client.add_handler(event.EvtRobotStateUpdated, session._on_state)
        def receive(height):
            self.client._on_robot_state(None, protocol.RobotState(
                lift_height_rad=math.asin((height-45)/66), battery_voltage=4,
                status=0x310, cliff_data_raw=[0]*4))
        try:
            receive(32)
            document = {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Lift feedback',
                        'steps': [{'op': 'lift', 'mm': 50}]}
            session.command('program_start', {'program': document})
            receive(50)
            session._program_tick(time.monotonic())
            self.assertEqual(session.program.state, 'finished')
            self.assertEqual(session.program.results[0]['evidence'], 'position_observed')
            self.assertAlmostEqual(session.status()['telemetry']['lift_mm'], 50)
            conditional = {'format': 'cozmo-rea.program', 'version': 2,
                           'name': 'Lift condition', 'variables': {'matched': 0},
                           'steps': [{'op': 'if', 'condition': {
                               'left': {'sensor': 'lift_mm'}, 'test': 'ge', 'right': 49},
                               'then': [{'op': 'set', 'variable': 'matched', 'value': 1}],
                               'else': [{'op': 'set', 'variable': 'matched', 'value': -1}]}]}
            session.command('program_start', {'program': conditional})
            for _ in range(4):
                session._program_tick(time.monotonic())
            self.assertEqual(session.program.state, 'finished')
            self.assertEqual(session.program.variables['matched'], 1)
        finally:
            session.client = None; session.close()



class BlockedSenderTests(unittest.TestCase):
    """A silent robot must not make the send thread spin (4 December 2026: one core lost)."""

    def sender(self):
        from pycozmo.conn import SendThread
        from cozmonaute.protocol_client import AcknowledgedWindow, pace_blocked_sender
        from pycozmo.window import SendWindow
        sender = SendThread(None, None)
        sender.server = False
        sender.window = AcknowledgedWindow(SendWindow(16, size=4, max_seq=65536))
        pace_blocked_sender(sender)
        return sender

    def calls_in(self, sender, seconds=.3):
        import time
        count, end = 0, time.monotonic() + seconds
        while time.monotonic() < end:
            self.assertEqual(sender._collect_messages()[0], [])
            count += 1
        return count

    def test_full_window_and_disconnect_wait_instead_of_spinning(self):
        full = self.sender()
        for value in range(4):
            full.window.put(value)
        self.assertTrue(full.window.is_full())
        self.assertLess(self.calls_in(full), 60)
        gone = self.sender()
        gone.disconnected = True
        self.assertLess(self.calls_in(gone), 60)

    def test_blocked_sender_does_not_delay_due_resends(self):
        import time
        full = self.sender()
        for value in range(4):
            full.window.put(value)
        start = time.monotonic()
        for _ in range(20):
            self.assertEqual(full._collect_messages(wait=False)[0], [])
        self.assertLess(time.monotonic() - start, full.COLLECT_INTERVAL)

    def test_free_window_still_collects_queued_packets(self):
        from pycozmo.protocol_encoder import OutputSilence
        sender = self.sender()
        packet = OutputSilence()
        sender.send(packet)
        self.assertEqual([p for _, p in sender._collect_messages(wait=False)[0]], [packet])

if __name__ == '__main__':
    unittest.main()
