"""Companion state adapter: no decisions live here.

The only free-play decision engine is the original clean-room engine (``cozmonaute/engine/``, driven by
``session/engine.py``): it receives every event, scores the families and plays the winner.
This object is the thin session-facing state the rest of the application reads:

- ``enabled`` / ``state`` / ``reason``: whether the companion runs, and the one-line status shown by the interface;
- ``battery_low`` / ``battery_critical``: the adjustable thresholds (``companion_settings``);
- a few shared timing constants for session-owned controllers (cube shake cooldown, touch window, mood limit).

It never chooses an action, never filters an event and never holds a second planner
(docs/specs/single-engine-companion.md).
"""
from cozmonaute.i18n import _


class CompanionBrain:
    CUBE_COOLDOWN = 8.0            # a cube shaken this recently is still being handled
    TOUCH_WINDOW_S = 20.0          # touches counted for repeated-touch reactions
    AGITATED_BELOW = -.5           # calm mood under which the robot refuses optional wheel work
    STUCK_REPEAT = 8.0             # between two calls for help while stuck
    BATTERY_LOW = 3.7
    BATTERY_CRITICAL = 3.6

    def __init__(self, battery_low=None, battery_critical=None):
        # Adjustable per robot (companion_settings); kept across start/stop.
        self.battery_low = self.BATTERY_LOW if battery_low is None else battery_low
        self.battery_critical = self.BATTERY_CRITICAL if battery_critical is None else battery_critical
        self.enabled = False
        self.state = 'off'
        self.reason = _('Companion mode disabled')

    def start(self, now):
        self.enabled = True
        self.state, self.reason = 'observing', _('Watching the surroundings')

    def stop(self, reason=None):
        self.enabled = False
        self.state, self.reason = 'off', reason if reason is not None else _('Companion mode stopped')
