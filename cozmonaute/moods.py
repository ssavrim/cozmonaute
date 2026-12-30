"""Character moods: confidence, wish to play, sociability and calm (docs/specs/character-states.md).

Built on the emotion model of PyCozmo (cozmonaute.pycozmo_ext.decision.emotions: decay along a graph since the
last strengthening, repetition penalty per event), with our own types and events: no
prepared resources are needed. RobotSession applies the events; brain.py only reads
the values, so that its decisions stay pure.
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from collections import deque
from datetime import datetime
import time

from cozmonaute.pycozmo_ext.decision.emotions import DecayGraph, EmotionEvent, EmotionType, Mood, Node


MOODS = ('confiance', 'envie_de_jouer', 'sociabilite', 'calme')
LABELS = {'confiance': N_('Confidence'), 'envie_de_jouer': N_('Wish to play'), 'sociabilite': N_('Sociability'),
          'calme': N_('Calm')}

# Decay graph of each mood: (age in s, factor). Initial values, to be tuned on the robot.
DECAY = {
    'confiance': ((0, 1), (600, 1), (3600, 0)),
    'envie_de_jouer': ((0, 1), (300, 1), (1800, 0)),
    'sociabilite': ((0, 1), (900, 1), (5400, 0)),
    'calme': ((0, 1), (30, 1), (240, 0)),
}
# A repeated event weighs nothing at once, fully after 30 s ...
DEFAULT_PENALTY = ((0, 0), (30, 1))
# ... except the ones that measure being over-solicited or failing, which must add up.
NO_PENALTY = ((0, 1), (1, 1))

# Event: (affectors, repetition penalized, (singular, plural) used to explain a mood).
EVENTS = {
    'cube_retrouve': ({'confiance': .2}, True, (N_('cube found'), N_('cubes found'))),
    'cube_perdu': ({'confiance': -.15}, False, (N_('failed cube search'), N_('failed cube searches'))),
    'recherche_visage_vaine': ({'confiance': -.05, 'sociabilite': .1}, False,
                               (N_('unsuccessful face search'), N_('unsuccessful face searches'))),
    'retour_chargeur_reussi': ({'confiance': .15}, False, (N_('successful return to charger'), N_('successful returns to charger'))),
    'retour_chargeur_rate': ({'confiance': -.2}, False, (N_('failed return to charger'), N_('failed returns to charger'))),
    'jeu_gagne': ({'envie_de_jouer': .3, 'confiance': .1}, True, (N_('successful game'), N_('successful games'))),
    'jeu_perdu': ({'envie_de_jouer': -.1, 'confiance': -.05}, True, (N_('lost game'), N_('lost games'))),
    'jeu_long': ({'envie_de_jouer': -.2}, True, (N_('long game'), N_('long games'))),
    'secoue_apres': ({'calme': -.1}, False, (N_('dizzy spell'), N_('dizzy spells'))),
    'secoue_fort': ({'calme': -.3}, False, (N_('severe dizzy spell'), N_('severe dizzy spells'))),
    'secoue': ({'calme': -.2}, False, (N_('Cozmo shake'), N_('Cozmo shakes'))),
    'touche': ({'calme': -.08}, False, (N_('tap'), N_('taps'))),
    'souleve': ({'calme': -.15}, False, (N_('pickup'), N_('pickups'))),
    'retourne': ({'calme': -.2}, False, (N_('turnover'), N_('turnovers'))),
    'cube_manipule': ({'calme': -.03, 'envie_de_jouer': .05}, True, (N_('cube handled'), N_('cubes handled'))),
    'visage_vu': ({'sociabilite': .2}, True, (N_('face found'), N_('faces found'))),
    'interaction_longue': ({'sociabilite': -.2}, True, (N_('long meeting'), N_('long meetings'))),
    'repos': ({'calme': .3}, True, (N_('nap'), N_('naps'))),
    'felicitation': ({'confiance': .2}, True, (N_('praise'), N_('praises'))),
    # Someone again after days without the robot: glad, and keen to play (never a reproach).
    'retrouvailles': ({'envie_de_jouer': .5, 'sociabilite': .3}, True, (N_('reunion'), N_('reunion'))),
}
# After this long without the robot, moods start again from neutral.
NEUTRAL_AFTER = 24 * 3600.0
# Window over which recent events explain a mood.
CAUSE_WINDOW = 3600.0


def _graph(points):
    return DecayGraph([Node(x, y) for x, y in points])


def _parse(text):
    """Seconds since the epoch of a memory timestamp (ISO 8601, UTC, ending in Z)."""
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


class Humeurs:
    def __init__(self, clock=time.monotonic, wall=time.time):
        self.clock = clock
        self.wall = wall
        self.recent = deque(maxlen=200)          # (monotonic time, event)
        self._build()

    def _build(self):
        default = _graph(DEFAULT_PENALTY)
        types = {name: EmotionType(name, _graph(DECAY[name]), default, clock=self.clock) for name in MOODS}
        events = {name: EmotionEvent(name, affectors, None if penalized else _graph(NO_PENALTY))
                  for name, (affectors, penalized, _unused) in EVENTS.items()}
        self.mood = Mood(types, events, default_repetition_penalty=default, clock=self.clock)

    def reset(self):
        self.recent.clear()
        self._build()

    def apply(self, event):
        """Apply an event; returns {mood: change} (empty for an unknown event)."""
        if event not in EVENTS:
            return {}
        before = self.values()
        self.mood.apply_event(event)
        self.recent.append((self.clock(), event))
        after = self.values()
        return {name: after[name] - before[name] for name in MOODS if after[name] != before[name]}

    def values(self):
        return {name: value for name, value in self.mood.values().items()}

    def cause(self, name, window=CAUSE_WINDOW):
        """A short explanation of a mood away from neutral, from recent events; None if none."""
        value = self.values()[name]
        if abs(value) < .05:
            return None
        since = self.clock() - window
        counts = {}
        for at, event in self.recent:
            effect = EVENTS[event][0].get(name, 0.0)
            if at >= since and effect and (effect > 0) == (value > 0):
                counts[event] = counts.get(event, 0) + 1
        if not counts:
            return None
        event = max(counts, key=lambda e: (counts[e] * abs(EVENTS[e][0][name]), e))
        singular, plural = EVENTS[event][2]
        return _('{count} {event}', count=counts[event], event=i18n._(plural if counts[event] > 1 else singular))

    # Persistence through the robot's memory

    def saved(self):
        """{mood: (value, age in s)} for Memoire.save_states."""
        self.mood.values()                       # decay up to now
        return {name: (emotion.value, emotion.age) for name, emotion in self.mood.emotion_types.items()}

    def restore(self, states):
        """Restore from Memoire.load_states: {mood: (value, age, saved_at)}. The time spent away decays the
        moods; after a day away, or with unreadable data, they start from neutral."""
        self.reset()
        now = self.wall()
        for name, emotion in self.mood.emotion_types.items():
            state = states.get(name)
            if state is None:
                continue
            try:
                value, age, saved_at = float(state[0]), float(state[1]), _parse(state[2])
            except (TypeError, ValueError, IndexError):
                continue
            away = now - saved_at
            if not (0 <= away <= NEUTRAL_AFTER and -1 <= value <= 1 and age >= 0):
                continue
            emotion.value, emotion.age = value, age
            emotion.last_update = self.clock() - away         # the next update decays over the time away
        self.mood.values()


def simple_mood(values, previous='default'):
    """Three catalog moods with a small dead band on the way back to neutral."""
    mean = sum(values.get(key, 0.) for key in ('confiance', 'envie_de_jouer', 'calme')) / 3
    if mean > (.25 if previous == 'happy' else .35):
        return 'happy'
    if mean < (-.25 if previous == 'sad' else -.35):
        return 'sad'
    return 'default'
