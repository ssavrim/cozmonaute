"""F3: pretend to sleep and wake on a shake, never on a single tap.

Prefer a classified 'secoue' gesture from the session. The ObjectMoved fallback
is provisional until measured on hardware; it is not a physical classifier.
Stronger classified shakes shorten the expression delay, never drive the robot.
"""

from cozmonaute.i18n import _
from collections import deque
import math

from ._base import Game

ROUNDS = 3
MOVED_COUNT_PROVISIONAL = 3
MOVED_WINDOW_SECONDS_PROVISIONAL = 1.0
WAKE_DELAY_SECONDS = 0.25
MAX_SHAKE_STRENGTH = 3.0
FEEDBACK_SECONDS = 1.5
RAPID_WAKE_SECONDS = 8.0
SLEEP_SECONDS_BY_STAGE = {'bebe': 45.0, 'enfant': 35.0, 'adulte': 30.0}


class ReveilleMoiGame(Game):
    """Three gentle rounds; timeouts advance with encouragement, without penalty."""

    def start(self, object_id, now, stage='bebe'):
        self._start(object_id, stage)
        self.last_wake = None
        self._moves = deque()
        self._sleep(now)

    def _sleep(self, now):
        self.state, self.phrase = 'sleeping', _("I'm pretending to sleep… Shake Cozmo or the cube!")
        self.sleep_started = now
        self.deadline = now + SLEEP_SECONDS_BY_STAGE[self.stage]
        self._moves.clear()
        self._emit('sleep')
        self._emit('snore')

    def tap(self, object_id, now):
        """A tap is deliberately ignored; it cannot accumulate toward a wake."""

    def gesture(self, object_id, gesture, now, strength=1.0):
        """Accept only a classified secoue for this cube; strength is relative 1–3."""
        if object_id != self.object_id or gesture != 'secoue' or self.state != 'sleeping':
            return
        if not math.isfinite(strength) or strength <= 0:
            return
        if self._expired(now):
            return
        self._wake(now, min(MAX_SHAKE_STRENGTH, max(1.0, strength)))

    def robot_shaken(self, now):
        """The session's body IMU classifier is another classified wake input."""
        if self.state == 'sleeping' and not self._expired(now):
            self._wake(now, 1.0)

    def object_moved(self, object_id, now):
        """Provisional fallback: several movement notifications within one window."""
        if object_id != self.object_id or self.state != 'sleeping' or self._expired(now):
            return
        while self._moves and now - self._moves[0] > MOVED_WINDOW_SECONDS_PROVISIONAL:
            self._moves.popleft()
        self._moves.append(now)
        if len(self._moves) >= MOVED_COUNT_PROVISIONAL:
            self._wake(now, 1.0)

    def object_at_rest(self, object_id, now):
        """A confirmed rest breaks a movement burst."""
        if object_id == self.object_id and self.state == 'sleeping':
            self._moves.clear()

    def _expired(self, now):
        if now >= self.deadline:
            self._result(False, now)
            return True
        return False

    def _wake(self, now, strength):
        """Replace pending sleep/snore cues with the wake reaction."""
        self.state, self.phrase = 'waking', _("Oh! I'm waking up…")
        self.wake_at = now
        self.wake_seconds = round(now - self.sleep_started, 3)
        self.deadline = now + WAKE_DELAY_SECONDS / strength
        self._actions = []
        self._emit('wake', strength=strength)
        if self.last_wake is not None and now - self.last_wake <= RAPID_WAKE_SECONDS:
            self._emit('playful_grumble')
        self.last_wake = now
        self._moves.clear()

    def _result(self, woke, now):
        """Replace pending cues with feedback; end simulated sleep on timeout."""
        self.results.append({'round': self.round, 'outcome': 'woke' if woke else 'timeout',
                             'wake_seconds': self.wake_seconds if woke else None})
        self.score += int(woke)
        self.state = 'feedback'
        self.phrase = _('Wide awake! Well done!') if woke else _("Let's take a short break, then try again?")
        self.deadline = now + FEEDBACK_SECONDS
        self._actions = []
        if not woke:
            self._emit('reset_expression')
        self._emit('celebrate' if woke else 'encourage')

    def cancel(self, reason=None):
        """Stop, then cancel snoring and restore the normal awake expression.

        reset_expression is cleanup only, without a wake reaction or motion.
        """
        was_active = self.active
        super().cancel(reason)
        if was_active:
            self._emit('reset_expression')

    def tick(self, now):
        if not self.active or now < self.deadline:
            return
        if self.state == 'sleeping':
            self._result(False, now)
        elif self.state == 'waking':
            self._result(True, now)
        elif self.round == ROUNDS:
            self.state, self.deadline = 'finished', None
            self.phrase = _('Thanks for waking me gently!')
        else:
            self.round += 1
            self._sleep(now)

    def snapshot(self):
        return {**super().snapshot(), 'total_rounds': ROUNDS,
                'expected_input': 'secoue' if self.state == 'sleeping' else None}
