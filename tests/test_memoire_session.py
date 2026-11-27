"""What the session writes into the memory of the robot (docs/specs/memoire.md)."""
import threading
import time
from types import SimpleNamespace
import unittest

from cozmonaute.robot import RobotSession
from test_robot import FakeRobot, place


class SessionMemoryTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.client = FakeRobot()
        self.client.serial_number = 0x1234
        self.session.client, self.session.phase = self.client, 'connected'
        self.session.state_at = time.monotonic()
        self.session.memoire.open(0x1234)
        place(self.client)
        self.addCleanup(self.session.close)

    def events(self):
        self.session.memoire.flush()
        return [(e['type'], e['sujet']) for e in reversed(self.session.memoire.events(limit=50))]

    def test_touches_lifts_flips_and_returns_to_the_charger_are_remembered(self):
        s = self.session
        for event in ('touche', 'souleve', 'retourne', 'retour_chargeur_reussi', 'cube_manipule', 'repos'):
            s._mood_event(event)
        self.assertEqual(self.events(), [('touche', None), ('souleve', None), ('retourne', None),
                                         ('retour_chargeur', None)])

    def test_a_visit_is_one_event_per_person_and_ends_after_a_minute_without_faces(self):
        s, now = self.session, 1000.0
        s._memory_presence(True, now)
        s.face_name = 'Alice'
        for t in range(1, 30):
            s._memory_presence(True, now + t)
        s.face_name = None
        s._memory_presence(False, now + 60)
        self.assertEqual(self.events(), [('visage_vu', None), ('visage_vu', 'personne:Alice')])
        s._memory_presence(False, now + 90)
        self.assertEqual(self.events()[-1], ('personne_partie', 'personne:Alice'))
        self.assertEqual(s.memoire.events(limit=1)[0]['donnees'], {'duree_s': 29, 'personnes_reconnues': 1})
        # A face again later is a new visit, already recognized.
        s.face_name = 'Alice'
        s._memory_presence(True, now + 200)
        s._memory_presence(True, now + 201)
        self.assertEqual(self.events()[-1], ('visage_vu', 'personne:Alice'))
        self.assertEqual(len(self.events()), 4)

    def test_a_short_absence_does_not_end_the_visit(self):
        s = self.session
        s._memory_presence(True, 0.0)
        s._memory_presence(False, 30.0)
        s._memory_presence(True, 50.0)
        s._memory_presence(False, 100.0)
        self.assertEqual(self.events(), [('visage_vu', None)])

    def test_a_finished_game_is_remembered_with_its_score(self):
        s = self.session
        game = SimpleNamespace(active=True, state='waiting', ROUNDS=6, results=[{}] * 6, level=1, automatic=False,
                               snapshot=lambda: {'score': 5})
        game.tick = lambda now: setattr(game, 'state', 'finished')
        real_game = s.game
        self.addCleanup(setattr, s, 'game', real_game)
        s.game, s._game_problem, s._apply_game_light = game, lambda now: None, lambda: None
        s.progress = SimpleNamespace(record=lambda *args: None, close=lambda: None)
        with s.lock:
            s._game_tick(time.monotonic())
        self.assertEqual(self.events(), [('jeu_fini', None)])
        self.assertEqual(s.memoire.events(limit=1)[0]['donnees'], {'jeu': 'feu_vert', 'score': 5, 'manches': 6,
                                                                   'niveau': 1})

    def test_clearing_the_faces_forgets_the_people_only(self):
        s = self.session
        s._remember('visage_vu', subject='personne:Alice')
        s._remember('objet_deplace_hors_vue', subject='cube1')
        s.vision = SimpleNamespace(registry=SimpleNamespace(clear=lambda: None), closed=threading.Event())
        s.command('clear_faces', {})
        self.assertEqual(self.events(), [('objet_deplace_hors_vue', 'cube1')])


if __name__ == '__main__':
    unittest.main()
