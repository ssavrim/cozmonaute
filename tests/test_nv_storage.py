import struct
import unittest

from pycozmo import event, protocol_encoder as protocol
from cozmonaute.nv_storage import (CAMERA_TAG, SAVED_CUBE_IDS_TAG, USER_READ_LENGTH, NvEntryTruncated,
                                  NvReadError, decode_saved_cube_ids, parse_user_entry, read_packet,
                                  read_saved_cube_ids, read_user_entry, request_length)

UNLOCKS_TAG = 0x182000


def entry(payload, total=USER_READ_LENGTH, size=None):
    """Synthetic user entry: OMZC header, payload, erased-flash padding."""
    header = struct.pack('<4sIIH', b'OMZC', 0, len(payload) if size is None else size, 0) + b'\x3f\x2b'
    data = header + payload
    return data + b'\xff' * max(0, total - len(data))


class Robot(event.Dispatcher):
    CONNECTED = state = 3

    def __init__(self, replies):
        super().__init__(); self.replies = replies; self.sent = []

    def send(self, packet):
        self.sent.append(packet)
        for result, index, data in self.replies[len(self.sent)-1]:
            self.dispatch(protocol.NvStorageOpResult, self, protocol.NvStorageOpResult(
                tag=packet.tag.value, result=result, length=index, data=data))


class NvStorageTests(unittest.TestCase):
    def test_request_lengths_follow_area_and_closed_list(self):
        self.assertEqual(request_length(CAMERA_TAG), 1)
        self.assertEqual(request_length(SAVED_CUBE_IDS_TAG), 0x400)
        for tag in (0x80000006, 0x80000000, 0x198000, 0):
            with self.assertRaises(ValueError):request_length(tag)
        self.assertEqual(read_packet(UNLOCKS_TAG, 2064).length, 2064)
        for tag, length in ((CAMERA_TAG, 56), (UNLOCKS_TAG, 15), (UNLOCKS_TAG, 4097), (UNLOCKS_TAG, 20.)):
            with self.assertRaises(ValueError):read_packet(tag, length)
        packet = read_packet(SAVED_CUBE_IDS_TAG)
        self.assertEqual((packet.op.value, packet.unknown, len(packet.data)), (0, 0, 0))

    def test_header_payload_ignores_unwritten_bytes_and_padding(self):
        self.assertEqual(parse_user_entry(entry(b'\x01\0\0\0')), b'\x01\0\0\0')
        self.assertEqual(parse_user_entry(entry(b'', total=16)), b'')
        for bad in (b'OMZ', b'XMZC' + entry(b'')[4:], entry(b'')[:15]):
            with self.assertRaises(ValueError):parse_user_entry(bad)
        with self.assertRaises(NvEntryTruncated) as caught:parse_user_entry(entry(b'', size=1500))
        self.assertEqual(caught.exception.payload_size, 1500)

    def test_saved_cube_ids_slots(self):
        data = struct.pack('<3I', 0x11111111, 0, 0x33333333)
        self.assertEqual(decode_saved_cube_ids(data), {'Block_LIGHTCUBE1': 0x11111111,
                                                       'Block_LIGHTCUBE2': 0, 'Block_LIGHTCUBE3': 0x33333333})
        for bad in (data[:-1], data + b'\0', '0' * 12):
            with self.assertRaises(ValueError):decode_saved_cube_ids(bad)
        robot = Robot([[(0, 0, entry(data))]])
        self.assertEqual(read_saved_cube_ids(robot)['Block_LIGHTCUBE3'], 0x33333333)
        self.assertEqual([p.length for p in robot.sent], [0x400])

    def test_long_entry_is_reread_with_size_plus_header_across_blocks(self):
        payload = bytes(range(256)) * 6
        full = entry(payload, total=0)
        robot = Robot([[(0, 0, full[:1024])], [(3, 0, full[:1024]), (3, 1, full[1024:]), (0, 2, b'')]])
        self.assertEqual(read_user_entry(robot, UNLOCKS_TAG), payload)
        self.assertEqual([p.length for p in robot.sent], [1024, len(payload) + 16])

    def test_loop_result_and_oversized_entry_fail_without_guessing(self):
        first = entry(b'\0' * 1008, size=0x800)[:1024]
        robot = Robot([[(0, 0, first)], [(3, 0, first), (-8, 1, b'')]])
        with self.assertRaises(NvReadError) as caught:read_user_entry(robot, UNLOCKS_TAG)
        self.assertIn('-8', str(caught.exception))
        self.assertEqual([r.result for r in caught.exception.records], [3, -8])
        robot = Robot([[(0, 0, entry(b'', size=5000)[:1024])]])
        with self.assertRaisesRegex(NvReadError, '4096'):read_user_entry(robot, UNLOCKS_TAG)
        self.assertEqual(len(robot.sent), 1)
        with self.assertRaises(ValueError):read_user_entry(robot, CAMERA_TAG)


if __name__ == '__main__':
    unittest.main()
