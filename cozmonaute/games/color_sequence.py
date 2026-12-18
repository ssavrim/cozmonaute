"""F4: a growing colour sequence on a single cube.

After playback the cube cycles through a palette; tap the displayed colour to
submit it, or call input_color() for an explicit interface colour choice. Early
taps during playback are ignored. Each cue starts at the supplied tick time;
late ticks cannot skip unseen colours. A wrong answer or timeout ends the game
after gentle feedback and keeps all previously earned points.
"""

from cozmonaute.i18n import _
from ._base import Game

# These names match cube_lights.COLORS; avoid importing the hardware library.
COLORS = ('red', 'green', 'blue', 'white')
SHOW_SECONDS = 1.0
GAP_SECONDS = 0.35
CHOICE_SECONDS = 2.0
FEEDBACK_SECONDS = 1.5
LEVELS = {
    'bebe': {'colors': COLORS[:2], 'max_length': 3, 'input_seconds': 16.0},
    'enfant': {'colors': COLORS[:3], 'max_length': 5, 'input_seconds': 18.0},
    'adulte': {'colors': COLORS, 'max_length': 8, 'input_seconds': 20.0},
}


class SuiteCouleursGame(Game):
    """Score counts completed sequences; the maximum length depends on stage."""

    def __init__(self, rng=None):
        super().__init__(rng)
        self.sequence = []
        self.input_index = 0
        self.color = 'off'

    def start(self, object_id, now, stage='bebe'):
        self._start(object_id, stage)
        self.sequence = []
        self._next_sequence(now)

    def _next_sequence(self, now):
        self.sequence.append(self.rng.choice(LEVELS[self.stage]['colors']))
        self.show_index = 0
        self.input_index = 0
        self.state, self.phrase = 'showing', _('Watch the colors carefully…')
        self._light(self.sequence[0], SHOW_SECONDS)
        self.deadline = now + SHOW_SECONDS

    def _light(self, color, duration):
        self.color = color
        self._emit('light', color=color, duration_s=duration)

    def _input(self, now):
        self.state, self.phrase = 'input', _('Your turn! Tap when the right color lights up.')
        self.choice_index = 0
        self.cue_index = 0
        self.last_input_cue = None
        self.input_deadline = now + LEVELS[self.stage]['input_seconds']
        self.deadline = now + CHOICE_SECONDS
        self._light(LEVELS[self.stage]['colors'][0], CHOICE_SECONDS)

    def tap(self, object_id, now):
        """Submit the actually displayed colour, even if a cycling tick is late."""
        if self.state == 'input':
            self.input_color(object_id, self.color, now)

    def input_color(self, object_id, color, now):
        """Explicit choice, at most once per displayed cue (as with tapping).

        Unknown colours count as a wrong answer. Duplicate inputs in the same
        accepted cue are ignored, even after its scheduled end until tick sends
        a new cue. An explicit choice need not equal the displayed colour.
        """
        if self.state != 'input' or object_id != self.object_id:
            return
        if now >= self.input_deadline:
            self._result('timeout', now)
        elif self.last_input_cue == self.cue_index:
            return
        elif color != self.sequence[self.input_index]:
            self._result('wrong', now)
        else:
            self.last_input_cue = self.cue_index
            self.input_index += 1
            if self.input_index == len(self.sequence):
                self._result('success', now)
            else:
                # A fresh full window for every input, including long sequences.
                self.input_deadline = now + LEVELS[self.stage]['input_seconds']
                self._emit('input_accepted', index=self.input_index - 1)

    def _result(self, outcome, now):
        """Discard undrained playback/choice cues before switching lights off."""
        self.results.append({'round': self.round, 'outcome': outcome,
                             'length': len(self.sequence), 'matched': self.input_index,
                             'sequence': list(self.sequence)})
        self.score += int(outcome == 'success')
        self.state = 'feedback'
        self.phrase = _('Well done! One more color?') if outcome == 'success' else _('Good try! We can play together again.')
        self.deadline = now + FEEDBACK_SECONDS
        self._actions = []
        self._light('off', 0.0)
        self._emit('celebrate' if outcome == 'success' else 'encourage')

    def tick(self, now):
        if not self.active:
            return
        if self.state == 'input' and now >= self.input_deadline:
            self._result('timeout', now)
            return
        if now < self.deadline:
            return
        if self.state == 'showing':
            self.state = 'gap'
            self._light('off', GAP_SECONDS)
            self.deadline = now + GAP_SECONDS
        elif self.state == 'gap':
            self.show_index += 1
            if self.show_index == len(self.sequence):
                self._input(now)
            else:
                self.state = 'showing'
                self._light(self.sequence[self.show_index], SHOW_SECONDS)
                self.deadline = now + SHOW_SECONDS
        elif self.state == 'input':
            self.cue_index += 1
            self.choice_index = (self.choice_index + 1) % len(LEVELS[self.stage]['colors'])
            self._light(LEVELS[self.stage]['colors'][self.choice_index], CHOICE_SECONDS)
            self.deadline = now + CHOICE_SECONDS
        elif self.results[-1]['outcome'] != 'success' or len(self.sequence) >= LEVELS[self.stage]['max_length']:
            self.state, self.deadline = 'finished', None
            if self.results[-1]['outcome'] == 'success':
                self.phrase = _('What a lovely sequence! Thanks for playing!')
        else:
            self.round += 1
            self._next_sequence(now)

    def cancel(self, reason=None):
        was_active = self.active
        super().cancel(reason)
        if was_active:
            self._light('off', 0.0)

    def snapshot(self):
        return {**super().snapshot(), 'sequence': list(self.sequence),
                'color': self.color, 'input_index': self.input_index,
                'expected_input': self.sequence[self.input_index] if self.state == 'input' else None,
                'input_deadline': getattr(self, 'input_deadline', None) if self.state == 'input' else None,
                'total_rounds': LEVELS[self.stage]['max_length'],
                'colors': list(LEVELS[self.stage]['colors'])}
