"""Memory across three physical cube identities, without hardware dependencies.

Cube ids are factory ids, never the temporary radio slots. The adapter reserves
their slots and translates light requests and taps. Delayed ticks advance one
visible cue only. Each distinct radio tap is one answer (including repetitions).
"""

from cozmonaute.i18n import _
from ._base import Game


LEVELS = {
    'bebe': {'max_length': 3, 'show_seconds': 1.2, 'gap_seconds': .35, 'input_seconds': 16.0},
    'enfant': {'max_length': 5, 'show_seconds': .9, 'gap_seconds': .3, 'input_seconds': 18.0},
    'adulte': {'max_length': 8, 'show_seconds': .65, 'gap_seconds': .25, 'input_seconds': 20.0},
}
FEEDBACK_SECONDS = 1.5
COLORS = ('red', 'green', 'blue', 'white', 'off')


class MemoireCubesGame(Game):
    def __init__(self, rng=None):
        super().__init__(rng)
        self.cube_ids = ()
        self.sequence = []
        self.input_index = self.show_index = 0
        self.colors = {}
        self.saved_colors = {}

    def start(self, cube_ids, now, stage='bebe', colors=None):
        if (not isinstance(cube_ids, (list, tuple)) or len(cube_ids) != 3
                or any(type(cube) is not int or cube <= 0 for cube in cube_ids)
                or len(set(cube_ids)) != 3):
            raise ValueError(_('Choose three distinct cubes.'))
        saved = {cube: (colors or {}).get(cube, 'off') for cube in cube_ids}
        if any(color not in COLORS for color in saved.values()):
            raise ValueError(_('Unknown color.'))
        self._start(None, stage)
        self.cube_ids = tuple(cube_ids)
        self.saved_colors = saved
        self.colors = dict(saved)
        self.sequence = []
        self._all_off()
        self._next_sequence(now)

    def _light(self, cube, color):
        self.colors[cube] = color
        self._emit('light', cube_id=cube, color=color)

    def _all_off(self):
        for cube in self.cube_ids:
            self._light(cube, 'off')

    def _restore(self):
        for cube, color in self.saved_colors.items():
            self._light(cube, color)

    def _next_sequence(self, now):
        self.sequence.append(self.rng.choice(self.cube_ids))
        self.show_index = self.input_index = 0
        self.state, self.phrase = 'showing', _('Watch the cubes carefully…')
        self._light(self.sequence[0], 'white')
        self.deadline = now + LEVELS[self.stage]['show_seconds']

    def tap(self, cube_id, now):
        if self.state != 'input' or cube_id not in self.cube_ids:
            return
        if now >= self.deadline:
            self._result('timeout', now)
        elif cube_id != self.sequence[self.input_index]:
            self._result('wrong', now)
        else:
            self.input_index += 1
            if self.input_index == len(self.sequence):
                self._result('success', now)
            else:
                self.deadline = now + LEVELS[self.stage]['input_seconds']
                self._emit('input_accepted', index=self.input_index - 1, cube_id=cube_id)

    def _result(self, outcome, now):
        self.results.append({'round': self.round, 'outcome': outcome,
                             'length': len(self.sequence), 'matched': self.input_index,
                             'sequence': list(self.sequence)})
        self.score += int(outcome == 'success')
        self.state = 'feedback'
        self.phrase = (_('Well done! One more cube in the sequence?') if outcome == 'success'
                       else _('Good try! We can play together again.'))
        self.deadline = now + FEEDBACK_SECONDS
        self._actions = []
        self._all_off()
        self._emit('celebrate' if outcome == 'success' else 'encourage')

    def tick(self, now):
        if not self.active or now < self.deadline:
            return
        if self.state == 'showing':
            self.state = 'gap'
            self._light(self.sequence[self.show_index], 'off')
            self.deadline = now + LEVELS[self.stage]['gap_seconds']
        elif self.state == 'gap':
            self.show_index += 1
            if self.show_index == len(self.sequence):
                self.state, self.phrase = 'input', _('Your turn! Tap the cubes in the same order.')
                self.deadline = now + LEVELS[self.stage]['input_seconds']
            else:
                self.state = 'showing'
                self._light(self.sequence[self.show_index], 'white')
                self.deadline = now + LEVELS[self.stage]['show_seconds']
        elif self.state == 'input':
            self._result('timeout', now)
        elif self.results[-1]['outcome'] != 'success' or len(self.sequence) >= LEVELS[self.stage]['max_length']:
            self.state, self.deadline = 'finished', None
            self._actions = []
            self._restore()
            if self.results[-1]['outcome'] == 'success':
                self.phrase = _('What a great memory! Thanks for playing!')
        else:
            self.round += 1
            self._next_sequence(now)

    def cancel(self, reason=None):
        was_active = self.active
        super().cancel(reason)
        if was_active:
            self._restore()

    def snapshot(self):
        return {**super().snapshot(), 'cube_ids': list(self.cube_ids),
                'sequence': list(self.sequence), 'sequence_length': len(self.sequence),
                'current_step': self.show_index if self.state in ('showing', 'gap') else self.input_index,
                'input_index': self.input_index,
                'input_deadline': self.deadline if self.state == 'input' else None,
                'total_rounds': LEVELS[self.stage]['max_length'],
                'max_length': LEVELS[self.stage]['max_length'],
                'cubes': [{'factory_id': cube, 'color': self.colors[cube],
                           'state': 'showing' if self.state == 'showing' and cube == self.sequence[self.show_index]
                           else 'waiting' if self.state == 'input' else 'idle'} for cube in self.cube_ids]}
