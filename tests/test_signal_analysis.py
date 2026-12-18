"""Shared cube classifiers, on synthetic signals without recordings."""
import math
import random
import unittest

from cozmonaute import signal_analysis
from cozmonaute.signal_analysis import classify_accel, classify_events, decide

G = 9.81
STEP = .03


class Trial:
    """Signals of one synthetic trial, at the ≈ 33 samples per second of the cube stream."""
    def __init__(self, rng):
        self.t, self.signals, self.rng = 0.0, [], rng

    def accel(self, v):
        noise = [self.rng.gauss(0, .01 * G) for _ in range(3)]
        self.signals.append({'t': round(self.t, 4), 'type': 'ObjectAccel', 'object_id': 1,
                             'timestamp': int(self.t * 1000),
                             **{'accel_' + a: v[i] + noise[i] for i, a in enumerate('xyz')}})
        self.t += STEP

    def event(self, kind, **data):
        self.signals.append({'t': round(self.t, 4), 'type': kind, 'object_id': 1, 'timestamp': int(self.t * 1000),
                             **data})

    def rest(self, seconds, up=(0, 0, 1)):
        for _ in range(int(seconds / STEP)):
            self.accel(tuple(G * c for c in up))

    def move(self, seconds, dynamic, up=(0, 0, 1)):
        """`dynamic(fraction)` = acceleration in g added to gravity."""
        n = int(seconds / STEP)
        for i in range(n):
            d = dynamic(i / n)
            self.accel(tuple(G * (up[k] + d[k]) for k in range(3)))


def gesture(name, rng):
    trial = Trial(rng)
    trial.rest(.6 + rng.random() * .3)
    if name == 'immobile':
        trial.rest(1.4)
    elif name == 'tape':
        trial.event('ObjectTapped', num_taps=1, tap_time=3, tap_neg=-20, tap_pos=30)
        trial.event('ObjectTapFiltered', time=3, intensity=40)
    elif name == 'secoue':
        trial.event('ObjectMoved', active_accel_x=1.0, active_accel_y=0.0, active_accel_z=0.0, axis_of_accel='ZPositive')
        amplitude = 1.5 + rng.random()
        trial.move(1.0, lambda f: (amplitude * math.sin(2 * math.pi * 5 * f), 0, 0))
        trial.event('ObjectStoppedMoving')
    elif name == 'lache':
        trial.event('ObjectMoved', active_accel_x=0.0, active_accel_y=0.0, active_accel_z=1.0, axis_of_accel='ZPositive')
        trial.move(.06, lambda f: (0, 0, -.97))
        trial.move(.03, lambda f: (0, 0, 2.5))
        trial.event('ObjectStoppedMoving')
    elif name == 'retourne':
        trial.event('ObjectMoved', active_accel_x=0.0, active_accel_y=0.0, active_accel_z=0.5, axis_of_accel='ZPositive')
        trial.move(.6, lambda f: (math.sin(math.pi * f), 0, math.cos(math.pi * f) - 1))
        trial.event('ObjectUpAxisChanged', axis='ZNegative')
        trial.event('ObjectStoppedMoving')
        trial.rest(.6, up=(0, 0, -1))
        return trial.signals
    elif name in ('souleve', 'glisse'):
        trial.event('ObjectMoved', active_accel_x=0.2, active_accel_y=0.0, active_accel_z=0.2, axis_of_accel='ZPositive')
        a = .3 + rng.random() * .2
        shape = (lambda f: (0, 0, a if f < .5 else -a)) if name == 'souleve' else (lambda f: (a if f < .5 else -a, 0, 0))
        trial.move(.6, shape)
        trial.event('ObjectStoppedMoving')
    trial.rest(.6)
    return trial.signals


class ClassifierTests(unittest.TestCase):
    def test_each_synthetic_gesture_is_recognised_from_the_stream(self):
        rng = random.Random(1)
        for name in signal_analysis.SITUATIONS:
            with self.subTest(name):
                self.assertEqual(decide(*classify_accel(gesture(name, rng), G)), name)
        self.assertEqual(decide(*classify_accel(gesture('immobile', rng), G)), 'immobile')

    def test_events_alone_tell_taps_and_turns_and_nothing_else(self):
        rng = random.Random(2)
        self.assertEqual(decide(*classify_events(gesture('tape', rng))), 'tape')
        self.assertEqual(decide(*classify_events(gesture('retourne', rng))), 'retourne')
        self.assertEqual(decide(*classify_events(gesture('secoue', rng))), 'indetermine')
        self.assertEqual(decide([], False), 'immobile')

    def test_a_tap_inside_a_stronger_movement_belongs_to_it(self):
        signals = gesture('lache', random.Random(3))
        fall = next(s['t'] for s in signals if s['type'] == 'ObjectAccel' and s['accel_z'] < G / 2)
        signals.append({'t': fall + .03, 'type': 'ObjectTapped', 'num_taps': 1})
        signals.sort(key=lambda s: s['t'])
        self.assertEqual([label for _, label in classify_accel(signals, G)[0]], ['lache'])
