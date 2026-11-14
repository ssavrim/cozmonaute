"""Bounded, read-only access to a closed list of robot NV entries.

Only READ is implemented; no write, erase or wipe exists in this module. The
request value 1 follows the pinned PyCozmo example and was observed to yield a
single NV_OKAY reply for the camera entry on firmware 2381.
Replies carry no transaction ID, so one reader at a time is allowed per
connection, whatever the tag.
"""
from dataclasses import dataclass
import hashlib
import math
import struct
import threading
import weakref


CAMERA_TAG = 0x80000001
SAVED_CUBE_IDS_TAG = 0x197000
# User entries written by the original app. Factory entries other than the
# camera are deliberately absent: the app never reads them.
READABLE_TAGS = {CAMERA_TAG: 'Camera', SAVED_CUBE_IDS_TAG: 'Saved cube IDs',
                 0x180000: 'Game skill levels', 0x181000: 'Onboarding data',
                 0x182000: 'Game unlocks', 0x183000: 'Face enroll data',
                 0x184000: 'Face album data', 0x194000: 'Nurture game data',
                 0x195000: 'Inventory data', 0x196000: 'Lab assignments'}
MAX_REPLIES, MAX_REPLY_BYTES, MAX_TOTAL_BYTES = 32, 1024, 4096
_locks = weakref.WeakKeyDictionary()
_locks_guard = threading.Lock()


class NvReadError(RuntimeError):
    def __init__(self, message, records=()):
        super().__init__(message)
        self.records = tuple(records)


@dataclass(frozen=True)
class NvReadRecord:
    result: int
    length_field: int
    data: bytes

    def __post_init__(self):
        if (type(self.result) is not int or not -128 <= self.result <= 127
                or type(self.length_field) is not int or not -(2**31) <= self.length_field < 2**31
                or not isinstance(self.data,bytes) or len(self.data)>MAX_REPLY_BYTES):
            raise ValueError('Invalid bounded NV read record')

    def metadata(self):
        return {'result':self.result,'length_field':self.length_field,
                'data_length':len(self.data),'data_sha256':hashlib.sha256(self.data).hexdigest()}


FACTORY_DATA_BIT = 0x80000000
USER_READ_LENGTH = 0x400


def request_length(tag):
    """Length field of a READ request for one listed tag.

    User entries: 0x400, a byte bound; a request of 1 returns one byte.
    Factory entries: 1, from the pinned PyCozmo example, returned the full
    camera entry on firmware 2381.
    """
    if tag not in READABLE_TAGS:
        raise ValueError('NV tag is not in the read-only list')
    return 1 if tag & FACTORY_DATA_BIT else USER_READ_LENGTH


def read_packet(tag, length=None):
    from pycozmo.protocol_encoder import NvStorageOp
    default = request_length(tag)
    if length is None:
        length = default
    elif tag & FACTORY_DATA_BIT or type(length) is not int or not 16 <= length <= MAX_TOTAL_BYTES:
        raise ValueError('Explicit READ lengths are limited to user entries of 16..4096 bytes')
    return NvStorageOp(tag=tag, length=length, op=0, unknown=0, data=())


def read_nv_records(connection, tag, timeout=5, error=NvReadError, length=None):
    """Collect a bounded READ stream for one listed tag through NV_OKAY.

    Scheduled empty responses and NV_MORE are intermediate. The length field
    remains opaque; it is never treated as a payload size. Any other result
    ends the read with ``error`` carrying the records received so far.
    """
    from pycozmo.protocol_encoder import NvStorageOpResult
    label = READABLE_TAGS.get(tag)
    if label is None:
        raise ValueError('NV tag is not in the read-only list')
    packet = read_packet(tag, length)
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not .01 <= timeout <= 15:
        raise ValueError('Read timeout must be between .01 and 15 seconds')
    if connection.state != connection.CONNECTED:
        raise error('Transport is not connected')
    with _locks_guard:
        lock = _locks.setdefault(connection, threading.Lock())
    if not lock.acquire(blocking=False):
        raise error('An NV read is already pending' if tag != CAMERA_TAG else 'A camera read is already pending')
    done = threading.Event()
    guard = threading.Lock()
    outcome = {}
    records = []
    byte_count = 0
    handler = None

    def receive(sender, packet):
        nonlocal byte_count
        if sender is not connection or packet.tag.value != tag or packet.op.value != 0:
            return
        with guard:
            if done.is_set():
                return
            result = packet.result.value
            size = len(packet.data)
            if len(records) >= MAX_REPLIES or size > MAX_REPLY_BYTES or byte_count+size > MAX_TOTAL_BYTES:
                outcome['error'] = label + ' read response limit exceeded'
                done.set()
                return
            records.append(NvReadRecord(result, packet.length, bytes(packet.data)))
            byte_count += size
            if result == 3 or (result == 1 and not size):
                return
            if result != 0:
                outcome['error'] = label + ' read returned NV result ' + str(result)
            done.set()

    try:
        # Register first: the transport may deliver a response during send().
        handler = connection.add_handler(NvStorageOpResult, receive)
        connection.send(packet)
        if not done.wait(timeout):
            raise error(label + ' read timed out', records)
        if connection.state != connection.CONNECTED:
            raise error('Transport disconnected during ' + label.lower() + ' read', records)
        if 'error' in outcome:
            raise error(outcome['error'], records)
        return tuple(records)
    finally:
        with guard:
            done.set()
        try:
            if handler is not None:
                connection.del_handler(NvStorageOpResult, handler)
        finally:
            lock.release()


def single_record(records, size, error=NvReadError, label='NV'):
    """Return the only nonempty record of a stream ending with NV_OKAY."""
    if not isinstance(records,(tuple,list)) or len(records)>MAX_REPLIES:
        raise ValueError('Expected at most 32 NV read records')
    records = tuple(records)
    if any(not isinstance(r,NvReadRecord) for r in records):
        raise ValueError('Expected NV read records')
    if sum(len(r.data) for r in records)>MAX_TOTAL_BYTES:
        raise ValueError('NV read byte limit exceeded')
    nonempty = [r for r in records if r.data]
    if not records or records[-1].result != 0:
        raise error(label + ' read has no NV_OKAY terminator',records)
    if any(r.result != 3 and not (r.result == 1 and not r.data) for r in records[:-1]):
        raise error(label + ' read has an invalid intermediate reply',records)
    if len(nonempty) != 1 or len(nonempty[0].data) != size:
        raise error(f'{label} read has no unambiguous {size}-byte record',records)
    return nonempty[0].data


USER_HEADER = struct.Struct('<4sIIH')
USER_MAGIC = b'OMZC'


class NvEntryTruncated(ValueError):
    """The header announces more payload than the bytes read."""
    def __init__(self, payload_size):
        super().__init__('NV entry payload exceeds the bytes read')
        self.payload_size = payload_size


def parse_user_entry(data):
    """Return the payload of a user-area entry read from the robot.

    Header (16 bytes): magic OMZC, uint32 written as 0, uint32 payload size,
    uint16 written as 0, then two unused bytes.
    Bytes after the payload are not part of the entry (erased flash reads 0xff).
    """
    if not isinstance(data, (bytes, bytearray)) or len(data) < USER_HEADER.size:
        raise ValueError('NV user entry is shorter than its 16-byte header')
    magic, _zero, size, _zero16 = USER_HEADER.unpack_from(data)
    if magic != USER_MAGIC:
        raise ValueError('NV user entry has no OMZC header')
    if size > len(data) - 16:
        raise NvEntryTruncated(size)
    return bytes(data[16:16+size])


def read_user_entry(connection, tag, timeout=5):
    """Read one user entry: 1024 bytes, then size+16 if longer."""
    if tag & FACTORY_DATA_BIT:
        raise ValueError('Factory entries have no OMZC header')
    label = READABLE_TAGS.get(tag, 'NV')
    records = read_nv_records(connection, tag, timeout)
    data = single_record(records, USER_READ_LENGTH, label=label)
    try:
        return parse_user_entry(data)
    except NvEntryTruncated as truncated:
        if truncated.payload_size + 16 > MAX_TOTAL_BYTES:
            raise NvReadError(label + ' entry exceeds the 4096-byte reader bound') from None
        length = truncated.payload_size + 16
    records = read_nv_records(connection, tag, timeout, length=length)
    return parse_user_entry(b''.join(r.data for r in records if r.data))


CUBE_SLOTS = ('Block_LIGHTCUBE1', 'Block_LIGHTCUBE2', 'Block_LIGHTCUBE3')


def decode_saved_cube_ids(data):
    """Decode the app's three little-endian uint32 factory IDs.

    Slot i holds the cube of ObjectType i+1, as written by Robot.SaveCubeIDDataToRobot.
    Zero means no saved cube for that slot (C# array default).
    """
    if not isinstance(data,(bytes,bytearray)) or len(data) != 12:
        raise ValueError('Expected exactly 12 saved cube ID bytes')
    return {slot: value for slot, value in zip(CUBE_SLOTS, struct.unpack('<3I', data))}


def read_saved_cube_ids(connection, timeout=5):
    return decode_saved_cube_ids(read_user_entry(connection, SAVED_CUBE_IDS_TAG, timeout))
