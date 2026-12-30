"""

Cube slots, cube lights and backpack lights.

"""

from threading import Lock
from typing import Any

from pycozmo import Client
from pycozmo import protocol_encoder

from . import lights


__all__ = [
    "CUBE_GAMMA",
    "ObjectsMixin",
]


#: Gamma of the cube LEDs, as set by the original application.
CUBE_GAMMA = 0x80


class ObjectsMixin(Client):
    """ Object slots, cube lights with their gamma and backpack side lights. """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._cube_light_lock = Lock()
        self._cube_gamma: dict[int, int] = dict()
        super().__init__(*args, **kwargs)

    def _on_object_connection_state(self, cli: Any, pkt: protocol_encoder.ObjectConnectionState) -> None:
        # A cube that connects again may have lost its gamma.
        with self._cube_light_lock:
            self._cube_gamma.pop(pkt.object_id, None)
        if not pkt.connected:
            current = self.connected_objects.get(pkt.object_id)
            if current and pkt.factory_id != 0 and current["factory_id"] != pkt.factory_id:
                # A late disconnection of an object whose slot has been reused by another one.
                return
        super()._on_object_connection_state(cli, pkt)

    def set_cube_lights(self, object_id: int, states: Any, *, rotation_period_frames: int = 0,
                        gamma: int | None = CUBE_GAMMA) -> None:
        """Set four cube lights by connected object ID.

        Calls to this method serialize selection and light packets. Direct sends
        of CubeId or CubeLights must also be coordinated by the application.

        The gamma of the cube LEDs is sent before the first lights of a cube (and again after the cube connects
        again), as the original application does; without it, white shows as yellow and red. Pass None to not send it.
        """
        select = protocol_encoder.CubeId(object_id=object_id, rotation_period_frames=rotation_period_frames)
        command = protocol_encoder.CubeLights(states=states)
        with self._cube_light_lock:
            if gamma is not None and self._cube_gamma.get(object_id) != gamma:
                self.conn.send(protocol_encoder.SetCubeGamma(gamma=gamma))
                self._cube_gamma[object_id] = gamma
            self.conn.send(select)
            self.conn.send(command)

    def set_object_accel_stream(self, object_id: int, enable: bool = True) -> None:
        """Enable or disable ObjectAccel packets for a connected object ID."""
        self.conn.send(protocol_encoder.StreamObjectAccel(object_id=object_id, enable=enable))

    def set_all_backpack_lights(self, light: protocol_encoder.LightState) -> None:
        """ Set the five backpack lights. The left and right LEDs are red only: they stay off for white and grey. """
        side = lights.side_light(light)
        self.set_backpack_lights(side, light, light, light, side)
