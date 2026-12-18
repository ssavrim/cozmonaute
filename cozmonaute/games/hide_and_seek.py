"""F2: count with closed eyes, wait for ready, then look for one cube.

Radio movement/rest never establishes visual presence. Each search request is
only a look or a turn in place, first toward the last sighting, then around.
The adapter supplies fresh cube_seen events and confirms search_step_done.
"""

from cozmonaute.i18n import _
import math

from ._base import Game

COUNT_SECONDS = 3.0
HIDING_TIMEOUT_SECONDS = 120.0
SEARCH_TIMEOUT_SECONDS = 120.0
HINT_AFTER_SECONDS = 30.0
FEEDBACK_SECONDS = 1.5
SEARCH_SECONDS_BY_STAGE = {'bebe': 45.0, 'enfant': 90.0, 'adulte': 120.0}


class CacheCacheGame(Game):
    """A single search is one round; only a fresh visual observation wins.

    close_eyes.hide_in_view is an adapter instruction: at the baby stage the
    interface asks the person to keep the cube in the camera field of view.
    The game cannot verify visibility while pretending to close its eyes.
    Baby searches request looking only; older stages allow protected turns.
    """

    def start(self, object_id, now, stage='bebe', last_distance_mm=None):
        if last_distance_mm is not None and (
                not math.isfinite(last_distance_mm) or last_distance_mm < 0):
            raise ValueError(_('Invalid distance.'))
        self._start(object_id, stage)
        self.state = 'counting'
        self.phrase = _("I'm closing my eyes… Hide the cube!")
        self.count_started = now
        self.deadline = now + COUNT_SECONDS
        self.hiding_deadline = now + HIDING_TIMEOUT_SECONDS
        self.ready_received = False
        self.count = int(COUNT_SECONDS)
        self.search_started = None
        self.found_seconds = None
        self.distance_mm = last_distance_mm
        self.moving = False
        self.steps = 0
        self.hint_sent = False
        self._emit('close_eyes', hide_in_view=self.stage == 'bebe')
        self._emit('count', number=self.count)

    def ready(self, now):
        """Interface confirmation; an early confirmation still waits for counting."""
        if self.state not in ('counting', 'waiting_ready'):
            return
        if now >= self.hiding_deadline:
            self._finish(False, now, 'hiding_timeout')
            return
        self.ready_received = True
        if now >= self.count_started + COUNT_SECONDS:
            self._search(now)

    def _search(self, now):
        self.state = 'searching'
        self.phrase = _("I'm looking for the cube… A little hint if you like!")
        self.search_started = now
        self.deadline = now + min(SEARCH_TIMEOUT_SECONDS, SEARCH_SECONDS_BY_STAGE[self.stage])
        self._emit('open_eyes')
        self._search_action()

    def _search_action(self):
        self._emit('search', mode='look' if self.stage == 'bebe' else 'turn_in_place',
                   target='last_seen' if self.steps == 0 else 'around',
                   distance_mm=self.distance_mm if self.steps == 0 else None)

    def search_step_done(self, now):
        """Acknowledge a protected look/turn; no translation is ever requested."""
        if self.state != 'searching' or self._expired(now):
            return
        self.steps += 1
        self._search_action()

    def cube_seen(self, object_id, distance_mm, now):
        if object_id != self.object_id or self.state != 'searching' or self._expired(now):
            return
        if not math.isfinite(distance_mm) or distance_mm < 0 or self.moving:
            return
        self.distance_mm = distance_mm
        self._finish(True, now, 'found')

    def cube_moved(self, object_id, now):
        if object_id == self.object_id and self.state in ('counting', 'waiting_ready', 'searching'):
            if self.state == 'searching' and self._expired(now):
                return
            self.moving = True

    def cube_at_rest(self, object_id, now):
        if object_id == self.object_id and self.state in ('counting', 'waiting_ready', 'searching'):
            if self.state == 'searching' and self._expired(now):
                return
            self.moving = False

    def _expired(self, now):
        if now >= self.deadline:
            self._finish(False, now, 'timeout')
            return True
        return False

    def timeout(self, now):
        """Session abort of a search (for example an exhausted search plan)."""
        if self.state == 'searching':
            self._finish(False, now, 'timeout')

    def _finish(self, found, now, outcome):
        """Replace stale search/count cues with terminal feedback and cleanup."""
        eyes_closed = self.state in ('counting', 'waiting_ready')
        self._actions = []
        self.state = 'celebrating' if found else 'giving_up'
        self.score = int(found)
        self.found_seconds = round(now - self.search_started, 3) if found else None
        self.results.append({'round': self.round, 'outcome': outcome,
                             'found_seconds': self.found_seconds})
        self.phrase = _('Found it! Great teamwork!') if found else _('Well hidden! We can try again together.')
        self.deadline = now + FEEDBACK_SECONDS
        self._emit('stop_search')
        if eyes_closed:
            self._emit('open_eyes')
        self._emit('celebrate' if found else 'give_up_kindly')

    def cancel(self, reason=None):
        """Stop first, then reopen eyes even if a prior open cue was undrained."""
        was_active = self.active
        super().cancel(reason)
        if was_active:
            self._emit('open_eyes')

    def tick(self, now):
        if self.state in ('counting', 'waiting_ready'):
            if now >= self.hiding_deadline:
                self._finish(False, now, 'hiding_timeout')
            elif now >= self.count_started + COUNT_SECONDS:
                if self.ready_received:
                    self._search(now)
                else:
                    # spoken (French voice): the ready cue stays in the learned vocabulary.
                    self.state, self.phrase = 'waiting_ready', _('Say "c’est bon" when the cube is hidden.')
                    self.deadline = self.hiding_deadline
            elif self.state == 'counting':
                number = max(1, math.ceil(COUNT_SECONDS - (now - self.count_started)))
                if number != self.count:
                    self.count = number
                    self._emit('count', number=number)
        elif self.state == 'searching':
            if not self._expired(now) and not self.hint_sent and now >= self.search_started + HINT_AFTER_SECONDS:
                self.hint_sent = True
                self._emit('hint_request')
        elif self.state in ('celebrating', 'giving_up') and now >= self.deadline:
            self.state, self.deadline = 'finished', None

    def snapshot(self):
        return {**super().snapshot(), 'total_rounds': 1,
                'hide_in_view': self.stage == 'bebe',
                'found_seconds': getattr(self, 'found_seconds', None),
                'distance_mm': getattr(self, 'distance_mm', None)}
