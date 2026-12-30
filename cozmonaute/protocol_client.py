"""Application adapter for firmware 2381 state and explicit cube slots.

PyCozmo reports the lift position from RobotState.lift_angle_rad; this
adapter records the raw back touch sensor and corrects the cube command API.
"""
from pycozmo import Client
from pycozmo.window import SendWindow
import threading
import time
from .cube_slots import connect_cube, free_slot
from .pycozmo_ext.motion import MotionMixin
from .pycozmo_ext.objects import ObjectsMixin


class AcknowledgedWindow(SendWindow):
    """Expose receipts for selected commands without changing the transport."""

    def __init__(self, previous):
        super().__init__(16, size=previous.size, max_seq=previous.max_seq)
        self.receipts = {}

    def acknowledge(self, seq):
        pending = self.get()
        super().acknowledge(seq)
        remaining = {id(packet) for _, packet in self.get()}
        for _, packet in pending:
            if id(packet) not in remaining:
                receipt = self.receipts.pop(id(packet), None)
                if receipt is not None:
                    receipt.set()

    def reset(self):
        super().reset()
        self.receipts.clear()


def pace_blocked_sender(sender):
    """Make PyCozmo's send thread wait when it cannot take new packets.

    Its collect step returns at once while the window is full (a silent or slow
    robot) or after Disconnect, so the send loop spins and eats a whole core.
    Resends keep their own timing; the transport itself is unchanged.
    """
    collect = sender._collect_messages

    def collect_or_wait(*, wait=True):
        with sender.lock:
            blocked = sender.disconnected or sender.window.is_full()
            last_ack = sender.last_ack
        if blocked:
            # wait=False means resends are due: never delay them behind the pacing sleep.
            if wait:
                time.sleep(sender.COLLECT_INTERVAL)
            return [], last_ack
        return collect(wait=wait)

    sender._collect_messages = collect_or_wait


class ProtocolClient(ObjectsMixin, MotionMixin, Client):
    """PyCozmo client with motion checks, cube lights, back touch feedback and explicit cube slots.

    This adapts the pinned protocol layout; it does not negotiate other layouts
    or establish compatibility with untested firmware versions.
    """
    #: Raw back touch sensor of the last RobotState (unitless, uncalibrated).
    backpack_touch = None
    #: Front raw cliff sample, recorded before state callbacks are dispatched.
    cliff_raw = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sender = getattr(self.conn, 'send_thread', None)
        if sender is not None:
            sender.window = AcknowledgedWindow(sender.window)
            pace_blocked_sender(sender)

    def request_cliff_protection(self):
        """Return a receipt set only when the robot acknowledges the command."""
        from pycozmo.protocol_encoder import EnableStopOnCliff
        packet, receipt = EnableStopOnCliff(enable=True), threading.Event()
        sender = self.conn.send_thread
        with sender.lock:
            sender.window.receipts[id(packet)] = receipt
        self.conn.send(packet)
        return receipt

    def set_object_connection(self, factory_id, *, slot):
        """Require an explicit slot instead of PyCozmo's misleading boolean."""
        if factory_id == 0:
            free_slot(self, slot)
        else:
            connect_cube(self, factory_id, slot)

    def _on_robot_state(self, cli, packet):
        self.backpack_touch = getattr(packet, 'backpack_touch_sensor_raw', None)
        raw = getattr(packet, 'cliff_data_raw', None)
        self.cliff_raw = raw[0] if raw else None
        super()._on_robot_state(cli, packet)
