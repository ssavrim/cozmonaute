import unittest
from unittest.mock import Mock, patch

from pycozmo import protocol_encoder as protocol
from cozmonaute.protocol_client import ProtocolClient


class RawCliffAdapterTests(unittest.TestCase):
    def test_front_raw_is_available_before_state_dispatch_without_transport(self):
        client = ProtocolClient.__new__(ProtocolClient)
        observed = []
        with patch('cozmonaute.pycozmo_ext.robot_state.RobotStateMixin._on_robot_state', side_effect=lambda *args: observed.append(client.cliff_raw)):
            for value in (923, 153, 0):
                client._on_robot_state(None, protocol.RobotState(cliff_data_raw=[value, 1, 2, 3]))
            client._on_robot_state(None, Mock(cliff_data_raw=[]))
        self.assertEqual(observed, [923, 153, 0, None])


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
