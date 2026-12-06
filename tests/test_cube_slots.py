"""Byte-exact SetPropSlot encoding and asynchronous slot allocation."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from pycozmo.frame import Frame
from pycozmo.protocol_ast import FrameType
from pycozmo.protocol_encoder import ObjectConnect

from cozmonaute.cube_slots import SetPropSlot, SlotAllocator, connect_cube, free_slot
from cozmonaute.protocol_client import ProtocolClient
from cozmonaute.simulateur.transport import SlotFrame


class SetPropSlotTests(unittest.TestCase):
    def test_exact_bytes_for_all_cube_slots(self):
        for slot in range(3):
            packet = SetPropSlot(factory_id=0x12345678, slot=slot)
            self.assertIsInstance(packet, ObjectConnect)
            self.assertEqual(packet.id, 0x05)
            self.assertEqual(len(packet), 5)
            self.assertEqual(packet.to_bytes(), b'\x78\x56\x34\x12' + bytes([slot]))
            decoded = SetPropSlot.from_bytes(packet.to_bytes())
            self.assertEqual((decoded.factory_id, decoded.slot), (0x12345678, slot))

    def test_slot_is_uint8_not_boolean(self):
        self.assertEqual(SetPropSlot(0xffffffff, 255).to_bytes(), b'\xff' * 5)
        for slot in (-1, 256, True, 1.5):
            with self.assertRaises(ValueError):
                SetPropSlot(slot=slot)

    def test_helpers_connect_and_free_each_slot(self):
        client = SimpleNamespace(conn=Mock())
        for slot in range(3):
            connect_cube(client, 0x12345678, slot)
            self.assertEqual(client.conn.send.call_args.args[0].to_bytes(),
                             b'\x78\x56\x34\x12' + bytes([slot]))
            free_slot(client, slot)
            self.assertEqual(client.conn.send.call_args.args[0].to_bytes(), b'\0' * 4 + bytes([slot]))
        for slot in (-1, 3, True):
            with self.assertRaises(ValueError):
                free_slot(client, slot)
        with self.assertRaises(ValueError):
            connect_cube(client, 0, 0)

    def test_local_frame_decoder_preserves_slot_two_and_registry(self):
        frame = Frame(FrameType.ENGINE, 1, 2, 0, [SetPropSlot(101, 2), SetPropSlot(202, 0)])
        decoded = SlotFrame.from_bytes(frame.to_bytes())
        self.assertEqual([(p.factory_id, p.slot, p.seq) for p in decoded.pkts], [(101, 2, 1), (202, 0, 2)])
        # The client library's registry remains unchanged for other sessions.
        self.assertIs(type(Frame.from_bytes(frame.to_bytes()).pkts[0]), ObjectConnect)

    def test_protocol_client_requires_explicit_slot(self):
        client = SimpleNamespace(conn=Mock())
        ProtocolClient.set_object_connection(client, 123, slot=2)
        self.assertEqual(client.conn.send.call_args.args[0].to_bytes(), b'\x7b\0\0\0\2')
        ProtocolClient.set_object_connection(client, 0, slot=2)
        self.assertEqual(client.conn.send.call_args.args[0].to_bytes(), b'\0\0\0\0\2')
        with self.assertRaises(TypeError):
            ProtocolClient.set_object_connection(client, 123, connect=False)


class SlotAllocatorTests(unittest.TestCase):
    def test_three_distinct_cubes_and_no_fourth_slot(self):
        slots = SlotAllocator()
        self.assertEqual([slots.allocate(n * 101, n) for n in (1, 2, 3)], [0, 1, 2])
        with self.assertRaises(ValueError):
            slots.allocate(404, 4)

    def test_identity_keeps_slot_even_when_call_order_changes(self):
        slots = SlotAllocator()
        slots.allocate(101, 1)
        slots.allocate(202, 2)
        slots.observe(0, 101, True, 1)
        slots.observe(0, 101, False, 1)
        self.assertEqual(slots.allocate(202, 2), 1)
        self.assertEqual(slots.allocate(101, 1), 0)

    def test_one_cube_per_type_by_default(self):
        slots = SlotAllocator()
        slots.allocate(101, 1)
        with self.assertRaises(ValueError):
            slots.allocate(102, 1)
        self.assertEqual(slots.allocate(102, 1, one_per_type=False), 1)

    def test_connected_slot_needs_disconnect_report_before_reuse(self):
        slots = SlotAllocator()
        slots.observe(0, 101, True, 1)
        with self.assertRaises(ValueError):
            slots.free(0)
        self.assertEqual(slots.allocate(202, 2), 1)
        slots.observe(0, 101, False, 1)
        slots.free(0)
        self.assertEqual(slots.allocate(303, 3), 0)

    def test_stale_disconnect_cannot_free_a_replacement(self):
        slots = SlotAllocator()
        slots.observe(0, 101, True, 1)
        slots.observe(0, 202, True, 2)
        slots.observe(0, 101, False, 1)
        self.assertEqual(slots.connected, {0: 202})
        self.assertEqual(slots.allocate(303, 3), 1)

    def test_free_unused_reservation_and_keep_identity_preference(self):
        slots = SlotAllocator()
        self.assertEqual(slots.allocate(101, 1, preferred_slot=2), 2)
        slots.free(2)
        self.assertEqual(slots.allocate(101, 1), 2)


if __name__ == '__main__':
    unittest.main()
