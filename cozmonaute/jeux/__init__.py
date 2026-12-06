"""Pure cube games; the session owns clocks, event routing and safe execution.

All event methods accept the selected object_id and explicit monotonic seconds.
Call start(), then drain_actions() after every tick/event. Read snapshot() for UI
state. No robot libraries are imported. See _base.Game for the adapter contract.
"""

from .cache_cache import CacheCacheGame
from .reveille_moi import ReveilleMoiGame
from .suite_couleurs import SuiteCouleursGame
from .memoire_cubes import MemoireCubesGame

__all__ = ['CacheCacheGame', 'ReveilleMoiGame', 'SuiteCouleursGame', 'MemoireCubesGame']
