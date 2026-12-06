"""The robot's SetPropSlot command and pure cube slot bookkeeping.

PyCozmo calls packet 0x05 ObjectConnect, but its last byte is a slot,
not a boolean. Keep the subclass so its transport accepts the packet unchanged.
"""
from pycozmo.protocol_encoder import ObjectConnect


def _integer(value, name, maximum):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise ValueError(f'{name} must be an integer in 0..{maximum}')
    return value


def _slot(value):
    return _integer(value, 'slot', 2)


class SetPropSlot(ObjectConnect):
    """Packet 0x05: little-endian uint32 factory id, then uint8 slot."""

    __slots__ = ('_slot',)

    def __init__(self, factory_id=0, slot=0):
        super().__init__(factory_id=_integer(factory_id, 'factory_id', 0xffffffff))
        self.slot = slot

    @property
    def slot(self):
        return self._slot

    @slot.setter
    def slot(self, value):
        self._slot = _integer(value, 'slot', 255)

    def to_writer(self, writer):
        writer.write(self.factory_id, 'L')
        writer.write(self.slot, 'B')

    @classmethod
    def from_reader(cls, reader):
        return cls(factory_id=reader.read('L'), slot=reader.read('B'))

    def __repr__(self):
        return f'SetPropSlot(factory_id={self.factory_id}, slot={self.slot})'


def connect_cube(client, factory_id, slot):
    """Request a cube connection; confirmation comes from ObjectConnectionState."""
    _integer(factory_id, 'factory_id', 0xffffffff)
    if not factory_id:
        raise ValueError('factory_id 0 is reserved for freeing a slot')
    client.conn.send(SetPropSlot(factory_id=factory_id, slot=_slot(slot)))


def free_slot(client, slot):
    """Free a slot using factory id zero, never the old boolean command."""
    client.conn.send(SetPropSlot(factory_id=0, slot=_slot(slot)))


class SlotAllocator:
    """Reserve slots until a matching disconnect report or an unused release.

    Physical identities retain a preferred slot across disconnections. A pending
    request reserves its slot too; connected reports always take precedence.
    """

    def __init__(self):
        self.connected = {}
        self.reserved = {}
        self.preferred = {}
        self.types = {}

    def allocate(self, factory_id, cube_type=None, *, one_per_type=True, preferred_slot=None):
        _integer(factory_id, 'factory_id', 0xffffffff)
        if not factory_id:
            raise ValueError('factory_id must be nonzero')
        if preferred_slot is not None:
            _slot(preferred_slot)
        for slot, factory in self.reserved.items():
            if factory == factory_id:
                return slot
        if one_per_type and cube_type is not None and any(
                self.types.get(factory) == cube_type for factory in self.reserved.values()):
            raise ValueError('A cube of this type already has a slot')
        choices = [self.preferred.get(factory_id), preferred_slot, 0, 1, 2]
        slot = next((s for s in choices if s is not None and s not in self.reserved
                     and s not in self.connected), None)
        if slot is None:
            raise ValueError('No free cube slot')
        self.reserved[slot] = factory_id
        self.preferred[factory_id] = slot
        self.types[factory_id] = cube_type
        return slot

    def observe(self, slot, factory_id, connected, cube_type=None):
        """Apply a report; a late disconnect must not evict a replacement."""
        _slot(slot)
        if connected:
            for pending_slot, factory in list(self.reserved.items()):
                if factory == factory_id and pending_slot != slot and pending_slot not in self.connected:
                    self.reserved.pop(pending_slot)
            self.connected[slot] = self.reserved[slot] = factory_id
            self.preferred[factory_id] = slot
            self.types[factory_id] = cube_type
        elif self.connected.get(slot) in (factory_id, None) or factory_id == 0:
            self.connected.pop(slot, None)
            if self.reserved.get(slot) == factory_id or factory_id == 0:
                self.reserved.pop(slot, None)

    def free(self, slot):
        """Release an unused reservation; a connected slot needs its report first."""
        _slot(slot)
        if slot in self.connected:
            raise ValueError('Slot is still reported connected')
        self.reserved.pop(slot, None)
