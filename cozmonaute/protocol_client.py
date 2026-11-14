"""Application adapter for the RobotState schema exercised on firmware 2381.

The wire field named lift_height_mm by PyCozmo carries radians. Convert only
the view consumed by its state handler, before state-update observers run.
The received packet and outgoing SetLiftHeight units remain unchanged.
"""
from pycozmo import Client, robot, util


class _StateInMillimeters:
    def __init__(self, packet):
        self._packet = packet
        self.lift_height_mm = robot.LiftPosition(
            angle=util.Angle(radians=packet.lift_height_mm)).height.mm

    def __getattr__(self, name):
        return getattr(self._packet, name)


class ProtocolClient(Client):
    """PyCozmo transport with the independently verified lift interpretation.

    This adapts the pinned protocol layout; it does not negotiate other layouts
    or establish compatibility with untested firmware versions.
    """
    #: Raw back touch sensor of the last RobotState (unitless, uncalibrated).
    backpack_touch = None

    def _on_robot_state(self, cli, packet):
        self.backpack_touch = getattr(packet, 'backpack_touch_sensor_raw', None)
        super()._on_robot_state(cli, _StateInMillimeters(packet))
