"""Pure cube games; the session owns clocks, event routing and safe execution.

All event methods accept the selected object_id and explicit monotonic seconds.
Call start(), then drain_actions() after every tick/event. Read snapshot() for UI
state. No robot libraries are imported. See _base.Game for the adapter contract.
"""

from .hide_and_seek import CacheCacheGame
from .wake_me import ReveilleMoiGame
from .color_sequence import SuiteCouleursGame
from .cube_memory import MemoireCubesGame

__all__ = ['CacheCacheGame', 'ReveilleMoiGame', 'SuiteCouleursGame', 'MemoireCubesGame']
