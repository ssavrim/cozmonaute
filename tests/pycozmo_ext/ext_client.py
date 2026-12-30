"""PyCozmo's client with Cozmonaute's additions, without the application's own ProtocolClient."""

import pycozmo

from cozmonaute.pycozmo_ext.motion import MotionMixin
from cozmonaute.pycozmo_ext.objects import ObjectsMixin


class Client(ObjectsMixin, MotionMixin, pycozmo.Client):
    pass
