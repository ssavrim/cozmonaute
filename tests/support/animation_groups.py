"""Members of animation groups, as PyCozmo's AnimationLibrary loads them from the resources."""
from pycozmo.anim import AnimationGroupMember


def member(name, weight=1.0, cooldown=60, mood='Default', head=None):
    """``head`` is a (min, max) head angle range in degrees, or None."""
    low, high = head or (0.0, 0.0)
    return AnimationGroupMember(name, weight, cooldown, mood, head is not None, low, high)
