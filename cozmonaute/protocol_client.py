"""Application adapter for the RobotState schema exercised on firmware 2381.

PyCozmo reports the lift position from RobotState.lift_height_rad; this
adapter only records the raw back touch sensor.
"""
from pycozmo import Client


class ProtocolClient(Client):
    """PyCozmo transport with the back touch sensor exposed.

    This adapts the pinned protocol layout; it does not negotiate other layouts
    or establish compatibility with untested firmware versions.
    """
    #: Raw back touch sensor of the last RobotState (unitless, uncalibrated).
    backpack_touch = None

    def _on_robot_state(self, cli, packet):
        self.backpack_touch = getattr(packet, 'backpack_touch_sensor_raw', None)
        super()._on_robot_state(cli, packet)
