from pathlib import Path
import random
import tempfile
import time
import unittest
from unittest.mock import patch

from cozmonaute.moods import EVENTS, MOODS, NEUTRAL_AFTER, Humeurs
from cozmonaute.memory import Memoire, iso


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def neutral(*names):
    return {name: 0.0 for name in (names or MOODS)}


class HumeursTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.wall = Clock(), Clock(1_800_000_000.0)
        self.h = Humeurs(clock=self.clock, wall=self.wall)

    def test_neutral_at_start_and_unknown_events(self):
        self.assertEqual(self.h.values(), neutral())
        self.assertEqual(self.h.apply('inconnu'), {})
        self.assertEqual(self.h.cause('calme'), None)

    def test_over_solicitation_adds_up(self):
        for _ in range(8):
            self.clock.now += 1
            self.h.apply('touche')
        self.assertAlmostEqual(self.h.values()['calme'], -.64)
        self.assertEqual(self.h.cause('calme'), '8 taps')

    def test_a_repeated_reward_weighs_nothing_at_once(self):
        self.assertEqual(self.h.apply('cube_retrouve'), {'confiance': .2})
        self.assertEqual(self.h.apply('cube_retrouve'), {})
        self.clock.now += 30
        self.assertAlmostEqual(self.h.apply('cube_retrouve')['confiance'], .2)

    def test_decay(self):
        self.h.apply('souleve')
        self.clock.now += 60
        self.assertAlmostEqual(self.h.values()['calme'], -.15 * 180 / 210)
        self.clock.now += 75                        # 135 s: halfway down from 30 to 240 s
        self.assertAlmostEqual(self.h.values()['calme'], -.075)
        self.clock.now += 300
        self.assertAlmostEqual(self.h.values()['calme'], 0.0)

    def test_cause_names_the_main_recent_event(self):
        for _ in range(3):
            self.h.apply('cube_perdu')
        self.h.apply('retour_chargeur_rate')
        self.assertEqual(self.h.cause('confiance'), '3 failed cube searches')
        self.clock.now += 3601
        self.assertEqual(self.h.cause('confiance'), None)     # outside the window (the value has decayed too)

    def test_every_event_is_valid(self):
        for name, (affectors, penalized, (one, many)) in EVENTS.items():
            self.assertTrue(set(affectors) <= set(MOODS), name)
            self.assertTrue(all(-1 < v < 1 and v for v in affectors.values()), name)
            self.assertIsInstance(penalized, bool)
            self.assertTrue(one and many)

    def saved_states(self, ago):
        self.h.apply('cube_perdu')
        self.h.apply('cube_perdu')
        self.clock.now += 100
        return {name: (value, age, iso(self.wall.now - ago)) for name, (value, age) in self.h.saved().items()}

    def test_restore_decays_over_the_time_away(self):
        states = self.saved_states(ago=0)
        self.assertAlmostEqual(states['confiance'][0], -.3)
        other = Humeurs(clock=Clock(5.0), wall=self.wall)
        other.restore(states)
        self.assertAlmostEqual(other.values()['confiance'], -.3)
        self.wall.now += 1250                                 # age 1350 s: (3600 - 1350) / 3000 of the value
        other.restore(states)
        self.assertAlmostEqual(other.values()['confiance'], -.3 * 2250 / 3000, places=3)

    def test_restore_after_a_day_or_from_bad_data_is_neutral(self):
        states = self.saved_states(ago=NEUTRAL_AFTER + 1)
        other = Humeurs(clock=self.clock, wall=self.wall)
        other.restore(states)
        self.assertEqual(other.values(), neutral())
        for bad in ({'calme': (5.0, 0.0, iso(self.wall.now))}, {'calme': ('x', 0, 'y')},
                    {'calme': (-.5, 0.0, iso(self.wall.now + 60))}, {'calme': (-.5,)}):
            other.restore(bad)
            self.assertEqual(other.values(), neutral())

    def test_saved_through_the_memory(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        memory = Memoire(Path(tmp.name), clock=self.wall)
        memory.open(7)
        self.addCleanup(memory.close)
        self.h.apply('retourne')
        memory.save_states(self.h.saved())
        memory.flush()
        other = Humeurs(clock=Clock(0.0), wall=self.wall)
        other.restore(memory.load_states())
        self.assertAlmostEqual(other.values()['calme'], -.2)


class SessionMoodTests(unittest.TestCase):
    def session(self, **kw):
        from cozmonaute.robot import RobotSession
        session = RobotSession(**kw)
        self.addCleanup(session.close)
        return session

    def test_a_touch_lowers_calm(self):
        session = self.session()
        with patch.object(session, '_owns_packet_source', return_value=True):
            session._on_poked(None, None)
        self.assertLess(session.humeurs.values()['calme'], 0)
        self.assertLess(session.status()['companion']['mood']['calme'], 0)
        self.assertEqual(session.status()['companion']['mood_cause']['calme'], '1 tap')

    def test_reactions_that_are_mood_events(self):
        session = self.session()
        session._mood_event(session.REACTION_MOODS['picked_up'])
        session._mood_event(session.REACTION_MOODS['upside_down'])
        self.assertAlmostEqual(session.humeurs.values()['calme'], -.35)

    def test_presence_of_a_face(self):
        session = self.session()
        session._mood_presence(True, 0.0)
        self.assertAlmostEqual(session.humeurs.values()['sociabilite'], .2)
        for t in range(1, 200, 2):
            session._mood_presence(True, float(t))
        self.assertAlmostEqual(session.humeurs.values()['sociabilite'], 0.0, places=6)   # long presence: satisfied
        session._mood_presence(True, 300.0)                      # back within 10 min: no new rise
        self.assertAlmostEqual(session.humeurs.values()['sociabilite'], 0.0, places=6)

    def test_saved_on_disconnection_and_restored_on_connection(self):
        from test_connection import FastReadyClient

        class SerialClient(FastReadyClient):
            serial_number = 0x1234

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        session = self.session(client_factory=SerialClient, memoire=Memoire(Path(tmp.name)))

        def connect():
            with patch.object(session, '_start_lifecycle'):
                session.connect()
                deadline = time.monotonic() + 3
                restored = False
                while time.monotonic() < deadline:
                    with session.lock:
                        restored = session.memoire.is_open and not session.memory_opening
                    if restored:
                        break
                    time.sleep(.01)
            self.assertTrue(restored, 'The connection must finish restoring memory before changing moods.')

        connect()
        session._mood_event('retourne')
        session._disconnect_now()
        session.memoire.flush()
        deadline = time.monotonic() + 3
        while session.memoire.is_open and time.monotonic() < deadline:
            time.sleep(.01)
        session.humeurs.reset()
        connect()
        self.assertAlmostEqual(session.humeurs.values()['calme'], -.2, places=2)


class MoodLanguageTests(unittest.TestCase):
    def test_marked_event_labels_translate_when_read(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        moods = Humeurs(clock=lambda: 0., wall=lambda: 0.)
        moods.apply('cube_perdu')
        i18n.set_language('en')
        self.assertEqual(moods.cause('confiance'), '1 failed cube search')
        i18n.set_language('fr')
        self.assertEqual(moods.cause('confiance'), '1 recherche de cube ratée')


if __name__ == '__main__':
    unittest.main()
