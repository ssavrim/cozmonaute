"""RobotSession, split by domain: one mixin class per module (docs/plans/robot-split.md).

cozmonaute.robot.RobotSession inherits from every mixin here and keeps the core: construction, the motion gate
glue, connection and telemetry, the command pipeline (command/_command), the watchdog and teardown. A mixin is
only a slice of RobotSession: its methods run on the session itself, with the session's state and locks.

Lock discipline (unchanged by the split): one re-entrant self.lock guards the session state; connection_lock,
hand_worker_lock, gaze_motion_lock and life_refresh_lock guard their own resources. Unless a module's docstring
says otherwise, its methods expect the caller to hold self.lock; worker threads take it themselves.

Conventions, enforced by tests/integration/test_session_layout.py and scripts/split_session.py check:
- A mixin has no __init__, no super() and no __slots__; state is created by RobotSession.__init__, which first
  calls each mixin's _init_<domain>_state() (plain assignments without side effects), then does the rest.
- A member name lives in exactly one class of RobotSession's MRO.
- Imports are relative to the package, like robot.py's with one more dot (from .. import vocalizations,
  from ..i18n import _, N_), with plain `import time` / `import threading` (never `from time import monotonic`:
  tests patch cozmonaute.robot.time.monotonic, which is the shared module object).
- Session modules import each other only for names they re-export from robot.py (.common, .limits, a few
  module-level helpers) and never import cozmonaute.robot (no cycles).
- No logging.getLogger(__name__): use the literal 'cozmonaute.robot' so logger names stay stable.
- Members stay in robot.py's original order with their comments, so `git diff --color-moved` shows moves.
"""
