"""Automatic companion pauses and charger readiness, without sockets or a robot."""
import threading
import unittest

from cozmonaute.protocol_client import AcknowledgedWindow
from pycozmo.window import SendWindow


class ProtectionReceiptTests(unittest.TestCase):
    def test_only_acknowledgement_of_the_protection_packet_sets_receipt(self):
        window = AcknowledgedWindow(SendWindow(16, size=62, max_seq=65534))
        packet, other, receipt = object(), object(), threading.Event()
        first = window.put(other)
        window.receipts[id(packet)] = receipt
        protection = window.put(packet)
        window.acknowledge(first)
        self.assertFalse(receipt.is_set())
        window.acknowledge(protection)
        self.assertTrue(receipt.is_set())

    def test_reset_never_confirms_an_unacknowledged_command(self):
        window = AcknowledgedWindow(SendWindow(16, size=62, max_seq=65534))
        packet, receipt = object(), threading.Event()
        window.receipts[id(packet)] = receipt
        seq = window.put(packet)
        window.reset()
        window.acknowledge(seq)
        self.assertFalse(receipt.is_set())
