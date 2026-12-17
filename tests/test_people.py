"""People: someone known, a stranger tamed within the visit, making acquaintance, several people
(docs/use-cases/b-people.md, B1, B2, B3, B6)."""
import random
import threading
import time
from types import SimpleNamespace
import unittest

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.robot import RobotError, RobotSession
from test_robot import FakeRobot, place

LEA = ('Léa', 3, None)


def obs(now, **kw):
    return Observation(now=now, link_ok=True, **kw)


def reactions(actions):
    return [a[1] for a in actions if a[0] == 'react']


class KnownFaceBrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def test_without_anyone_recorded_faces_are_met_exactly_as_before(self):
        plain, counted = CompanionBrain(random.Random(4)), CompanionBrain(random.Random(4))
        for brain in (plain, counted):
            brain.start(0)
        for t in range(1, 400, 3):
            face, close = t % 90 < 60, t % 47 == 0
            before = plain.step(obs(t, face=face, face_close=close, camera_ok=True))
            after = counted.step(obs(t, face=face, face_close=close, camera_ok=True, faces=int(face)))
            self.assertEqual(before, after, t)
            self.assertEqual(plain.reason, counted.reason)

    def test_someone_known_is_greeted_by_name_once_per_visit(self):
        actions = self.brain.step(obs(1, face=True, known_people=1, people=(LEA,)))
        self.assertEqual(actions[0], ('turn_to_face',))
        self.assertIn(actions[1][1], ('face_known', 'face_known_play'))
        self.assertEqual(actions[1][2], {'nom': 'Léa'})
        self.assertTrue(self.brain.reason.startswith('I know Léa: '), self.brain.reason)
        # Later in the visit: met as any face, never by name again.
        for t in range(2, 200, 5):
            for reaction in reactions(self.brain.step(obs(t, face=True, known_people=1, people=(LEA,)))):
                self.assertFalse(reaction.startswith('face_known'), t)
        # After a minute without anyone, a new visit: greeted by name again.
        self.brain.step(obs(260, known_people=1))
        self.assertIn('face_known', reactions(self.brain.step(obs(330, face=True, known_people=1, people=(LEA,))))[0])

    def test_the_last_game_played_together_is_proposed_again(self):
        self.brain.play_wish = True
        actions = self.brain.step(obs(1, face=True, known_people=1, people=(('Léa', 7, 'Feu vert'),)))
        self.assertEqual(actions[-1], ('react', 'face_known_replay', {'nom': 'Léa', 'jeu': 'Feu vert'}))
        self.assertEqual(self.brain.reason, 'I know Léa well: shall we play Green Light again?')

    def test_more_playful_with_the_wish_to_play_and_someone_well_known(self):
        def plays(mood, visits):
            count = 0
            for seed in range(200):
                brain = CompanionBrain(random.Random(seed))
                brain.start(0)
                actions = brain.step(obs(1, face=True, known_people=1, people=(('Léa', visits, None),), mood=mood))
                count += reactions(actions)[0] == 'face_known_play'
            return count
        neutral = plays({}, 0)
        self.assertTrue(60 < neutral < 140, neutral)
        self.assertGreater(plays({'envie_de_jouer': 1.0}, 0), neutral + 10)
        self.assertGreater(plays({}, 9), neutral + 10)
        self.assertGreater(plays({'envie_de_jouer': 1.0}, 9), plays({'envie_de_jouer': 1.0}, 0) + 10)

    def test_reserved_when_calm_is_low(self):
        actions = self.brain.step(obs(1, face=True, known_people=1, people=(LEA,), mood={'calme': -.6}))
        self.assertEqual(reactions(actions), ['face_known_calm'])
        self.assertIn('need quiet', self.brain.reason)

    def test_several_people_are_each_greeted_once_the_best_known_first(self):
        people = (('Léa', 9, None), ('Tom', 1, None))
        first = self.brain.step(obs(1, face=True, faces=2, known_people=2, people=people))
        self.assertEqual(first[-1][2]['nom'], 'Léa')
        second = self.brain.step(obs(2, face=True, faces=2, known_people=2, people=people))
        self.assertEqual(second[-1][2]['nom'], 'Tom')
        self.assertFalse(any(len(a) > 2 for a in self.brain.step(obs(3, face=True, faces=2, known_people=2,
                                                                          people=people))))
        # When it just watches, it lingers on the best known.
        self.brain.last_face_mode = 'greet'
        for t in range(50, 400, 46):
            actions = self.brain.step(obs(t, face=True, faces=2, known_people=2, people=people))
            if 'face_track' in reactions(actions):
                self.assertEqual(self.brain.reason, 'Watching everyone, with more time for Léa')
                break
        else:
            self.fail('never tracked')

    def test_a_reunion_or_a_first_face_is_the_greeting_of_the_visit(self):
        actions = self.brain.step(obs(1, face=True, known_people=1, people=(LEA,), reunion_days=3, reunion_known=True))
        self.assertEqual(reactions(actions), ['reunion_known'])
        later = self.brain.step(obs(1 + CompanionBrain.REUNION_PLAY_AFTER, face=True, known_people=1, people=(LEA,)))
        self.assertEqual(reactions(later), ['face_play'])

    def test_making_acquaintance_counts_as_the_greeting(self):
        self.brain.acquainted(1, 'Léa')
        self.assertIn('Nice to meet you, Léa', self.brain.reason)
        self.assertEqual(self.brain.step(obs(2, face=True, known_people=1, people=(LEA,))), [])


class StrangerBrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def meet(self, t, **kw):
        kw.setdefault('known_people', 1)
        return self.brain.step(obs(t, face=True, camera_ok=True, **kw))

    def test_a_stranger_is_met_shyly_then_trusted_after_calm_glances(self):
        self.assertEqual(self.meet(1), [])                    # a moment to recognize who it is
        self.assertEqual(self.meet(2), [])
        shy = self.meet(2.6)
        self.assertEqual(shy, [('react', 'stranger_shy')])
        self.assertEqual(self.brain.reason, "I don't know you yet…")
        # Between glances: still, no greeting, no cube game, no wandering.
        self.assertEqual(self.meet(5, cube_seen=True, can_explore=True), [])
        self.assertEqual(self.meet(17.6), [('react', 'stranger_shy')])
        self.assertEqual(self.meet(32.6), [('react', 'stranger_shy')])
        self.assertEqual(self.brain.reason, "I'm getting used to you…")
        trusted = self.meet(47.6)
        self.assertEqual(trusted, [('turn_to_face',), ('react', 'face_greet')])
        self.assertEqual(self.brain.reason, "I'm starting to trust you")
        # From then on a friendly face: a cube in view is played with.
        self.assertIn(('play_cube',), self.meet(50, cube_seen=True))

    def glances_before_trust(self, **kw):
        t, glances = 0.0, 0
        while t < 600:
            t += 1
            actions = self.meet(t, **kw)
            if ('react', 'face_greet') in actions:
                return glances
            glances += ('react', 'stranger_shy') in actions
        self.fail('never trusted')

    def test_more_wary_when_confidence_or_calm_are_low(self):
        self.assertEqual(self.glances_before_trust(), CompanionBrain.TAME_AFTER)
        self.brain.start(0)
        self.assertEqual(self.glances_before_trust(mood={'confiance': -.5}), CompanionBrain.TAME_AFTER + 1)
        self.brain.start(0)
        self.assertEqual(self.glances_before_trust(mood={'confiance': -.5, 'calme': -.5}),
                         CompanionBrain.TAME_AFTER + 2)

    def test_coming_too_close_sets_the_trust_back_and_scares_rather_than_annoys(self):
        self.meet(1)
        self.meet(2.6)
        self.meet(17.6)
        self.assertEqual(self.brain.visit['calm'], 2)
        actions = self.meet(20, face_close=True, wheels_allowed=True)
        self.assertEqual(self.brain.visit['calm'], 1)
        self.assertIn("I don't know you yet", self.brain.reason)
        self.assertTrue(reactions(actions)[0].startswith('too_close_'))
        counts = {'scared': 0, 'annoyed': 0}
        for seed in range(300):
            brain = CompanionBrain(random.Random(seed))
            brain.start(0)
            brain.step(obs(1, face=True, known_people=1))
            mode = reactions(brain.step(obs(3, face=True, face_close=True, known_people=1)))[0][len('too_close_'):]
            counts[mode] = counts.get(mode, 0) + 1
        self.assertGreater(counts['scared'], 2 * counts['annoyed'])

    def test_trust_is_forgotten_when_the_visit_ends(self):
        self.glances_before_trust()
        self.assertTrue(self.brain.visit['tamed'])
        self.brain.step(obs(700, known_people=1))
        self.assertIsNone(self.brain.visit)
        self.assertEqual(self.meet(701), [])
        self.assertEqual(self.meet(703), [('react', 'stranger_shy')])

    def test_a_stranger_who_left_is_not_called_back(self):
        self.meet(1)
        self.meet(2.6)
        for t in range(10, 160, 5):
            self.assertNotIn(('react', 'attention'), self.brain.step(obs(t, known_people=1, camera_ok=True)))

    def test_someone_known_just_recognized_makes_an_unrecognized_face_theirs(self):
        self.meet(1, people=(LEA,))
        for t in (4, 8, 20):
            self.assertNotIn(('react', 'stranger_shy'), self.meet(t))
        self.assertIn(('react', 'stranger_shy'), self.meet(40))


class Vision:
    """A camera with a face in view; samples come a little apart."""
    def __init__(self, labels=None):
        self.registry = SimpleNamespace(labels=labels if labels is not None else {0: 'Tom'})
        self.closed = threading.Event()
        self.enrolled = []
        self.count = 0

    def latest_face(self, max_age=2.0):
        self.count += 1
        return 'crop{}'.format(self.count), time.monotonic() + self.count

    def enroll(self, name, crops=None):
        self.enrolled.append((name, crops))
        self.registry.labels[len(self.registry.labels)] = name


class PeopleSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        # Enrolment scenarios inject their own vision and companion state.
        self.session.companion_wanted = False
        self.client = FakeRobot()
        self.client.serial_number = 0x1234
        self.client.head_angle = SimpleNamespace(radians=.2)
        s = self.session
        s.client, s.phase, s.state_at = self.client, 'connected', time.monotonic()
        s.memoire.open(0x1234)
        place(self.client)
        self.played = []
        s._play_companion_clip = lambda *args, **kw: self.played.append((args[5], args[1]))
        self.addCleanup(s.close)

    def events(self):
        self.session.memoire.flush()
        return [(e['type'], e['sujet'], e['donnees']) for e in reversed(self.session.memoire.events(limit=50))]

    def see(self, name, now):
        s = self.session
        s.face_name, s.face_time, s.last_face_seen_at = name, now, now

    def test_what_it_remembers_of_someone_is_read_once_per_visit_before_the_visit_is_written(self):
        s, m = self.session, self.session.memoire
        for _ in range(3):
            m.record('visage_vu', subject='personne:Léa')
        m.record('jeu_fini', subject='personne:Léa', data={'jeu': 'feu_vert', 'score': 5})
        m.record('jeu_fini', subject='personne:Tom', data={'jeu': 'feu_vert', 'score': 2})
        m.flush()
        s.vision = Vision()
        now = time.monotonic()
        self.see('Léa', now)
        s._memory_presence(True, now)
        observation = s._brain_observation(self.client, now)
        self.assertEqual(observation.people, (('Léa', 3, 'Feu vert'),))
        self.assertEqual(observation.known_people, 1)
        self.assertEqual(self.events()[-1][:2], ('visage_vu', 'personne:Léa'))
        s._memory_presence(True, now + 1)
        self.assertEqual(m.count('visage_vu', subject='personne:Léa'), 4, 'one visit')

    def test_a_stranger_leaves_only_an_event_without_subject(self):
        s = self.session
        s.vision = Vision()
        now = time.monotonic()
        self.see(None, now)
        s._memory_presence(True, now)
        observation = s._brain_observation(self.client, now)
        self.assertEqual((observation.people, observation.known_people), ((), 1))
        s._memory_presence(False, now + 100)
        self.assertEqual([e[:2] for e in self.events()], [('visage_vu', None), ('personne_partie', None)])

    def test_every_face_is_recognized_and_the_best_known_is_followed(self):
        s = self.session
        s.vision = Vision()
        now = time.monotonic()
        faces = [[10, 10, 40, 40], [60, 10, 20, 20]]
        s._on_detection(faces, 100, 100, now, 'Léa', 0.0, ['Léa', 'Tom'])
        s._memory_presence(True, now)
        s.presence['familiar']['Tom']['visits'] = 8
        observation = s._brain_observation(self.client, now)
        self.assertEqual(observation.faces, 2)
        self.assertEqual([p[0] for p in observation.people], ['Tom', 'Léa'])
        self.assertEqual(s._focus_face(faces, ['Léa', 'Tom']), faces[1])
        self.assertEqual(s._focus_face(faces, [None, None]), faces[0])
        self.assertEqual({e[1] for e in self.events()}, {'personne:Léa', 'personne:Tom'})

    def test_the_game_played_is_remembered_with_who_played(self):
        s = self.session
        game = SimpleNamespace(active=True, state='waiting', ROUNDS=6, results=[{}] * 6, level=1, automatic=False,
                               snapshot=lambda: {'score': 5})
        game.tick = lambda now: setattr(game, 'state', 'finished')
        real_game = s.game
        self.addCleanup(setattr, s, 'game', real_game)
        s.game, s._game_problem, s._apply_game_light = game, lambda now: None, lambda: None
        s.progress = SimpleNamespace(record=lambda *args: None, close=lambda: None)
        now = time.monotonic()
        self.see('Léa', now)
        s._memory_presence(True, now)
        with s.lock:
            s._game_tick(now)
        self.assertEqual(self.events()[-1], ('jeu_fini', 'personne:Léa', {'jeu': 'feu_vert', 'score': 5,
                                                                           'manches': 6, 'niveau': 1, 'gagne': True,
                                                                           'personnes_reconnues': 1}))
        game.state = 'waiting'
        s.game_people = {'personne:Tom'}
        with s.lock:
            s._game_tick(now)
        self.assertEqual(self.events()[-1][1:], (None, {'jeu': 'feu_vert', 'score': 5, 'manches': 6, 'niveau': 1,
                                                        'gagne': True, 'personnes_reconnues': 2}))

    def test_the_greeting_says_the_name_and_the_game(self):
        s = self.session
        s.brain.start(time.monotonic())
        s._companion_react('face_known_replay', self.client, time.monotonic(), {'nom': 'Léa', 'jeu': 'Feu vert'})
        self.assertIn(self.played[-1], [('face_known_replay', 'Léa, on rejoue au Feu vert ?'),
                                         ('face_known_replay', 'On rejoue au Feu vert, Léa ?')])
        s._companion_react('face_known', self.client, time.monotonic() + 2)
        self.assertEqual(self.played[-1], ('face_known', 'Coucou !'), 'no name: the plain phrase')

    def test_making_acquaintance_is_staged_in_companion_mode(self):
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY = 0.0, .2
        s.brain.start(time.monotonic())
        s.command('enroll_face', {'name': ' Léa '})
        self.assertEqual(s.vision.enrolled, [('Léa', ['crop1', 'crop2', 'crop3'])])
        self.assertEqual([p[0] for p in self.played], ['acquaintance_study', 'acquainted'])
        self.assertIn('Léa', self.played[-1][1])
        heads = [c for c in self.client.commands if c[0] == 'head']
        self.assertEqual(len(heads), 2)
        self.assertTrue(all(abs(angle - .2) < .06 for _, angle in heads), 'small movements around its gaze')
        self.assertIn('Nice to meet you, Léa', s.brain.reason)
        self.assertFalse(s.enrolling)
        self.assertEqual(self.events()[-1][:2], ('personne_connue', 'personne:Léa'))
        # Then she is greeted as a friend, not by name a second time.
        now = time.monotonic()
        self.see('Léa', now)
        s.companion_busy_until = 0
        observation = s._brain_observation(self.client, now)
        self.assertFalse(any(a[1].startswith('face_known') for a in s.brain.step(observation) if a[0] == 'react'))

    def test_making_acquaintance_without_companion_mode_only_learns(self):
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY = 0.0, .2
        s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(len(s.vision.enrolled[0][1]), 3)
        self.assertEqual(self.played, [])
        self.assertFalse(any(c[0] == 'head' for c in self.client.commands))
        for bad in ('', 'x' * 41, None):
            with self.assertRaises(ValueError):
                s.command('enroll_face', {'name': bad})

    def test_no_head_movement_near_an_edge(self):
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY = 0.0, .2
        s.brain.start(time.monotonic())
        s._turn_safe = lambda now: False
        s.command('enroll_face', {'name': 'Léa'})
        self.assertFalse(any(c[0] == 'head' for c in self.client.commands))
        self.assertEqual([p[0] for p in self.played], ['acquaintance_study', 'acquainted'])

    def test_stop_during_the_study_wins(self):
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY = 0.0, .2
        s.brain.start(time.monotonic())
        latest = s.vision.latest_face

        def stop_then_look(max_age=2.0):
            if s.vision.count == 0:
                s.command('stop', {})
            return latest(max_age)
        s.vision.latest_face = stop_then_look
        s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(len(s.vision.enrolled), 1, 'the face asked for is still learned')
        self.assertFalse(any(c[0] == 'head' for c in self.client.commands))
        self.assertEqual([p[0] for p in self.played], ['acquaintance_study'])
        self.assertFalse(s.brain.enabled)

    def test_clearing_faces_during_enrollment_does_not_restore_them(self):
        s = self.session
        s.ENROLL_SPACING = 0.0
        for sample in (0, 2):
            with self.subTest(sample=sample):
                vision = s.vision = Vision()
                vision.registry.clear = lambda: vision.registry.labels.clear()
                latest = vision.latest_face

                def clear_then_look(max_age=2.0):
                    if vision.count == sample:
                        s.command('clear_faces', {})
                    return latest(max_age)

                vision.latest_face = clear_then_look
                with self.assertRaisesRegex(RobotError, 'cancelled'):
                    s.command('enroll_face', {'name': 'Léa'})
                self.assertEqual(vision.enrolled, [])
                self.assertEqual(vision.registry.labels, {})
                self.assertEqual(self.events(), [])
                self.assertEqual(s.memoire.milestones(), [])
                self.assertFalse(s.enrolling)

    def test_replacing_vision_during_enrollment_does_not_save_old_samples(self):
        s = self.session
        old = s.vision = Vision()
        replacement = Vision()
        s.ENROLL_SPACING = 0.0
        latest = old.latest_face

        def replace_then_look(max_age=2.0):
            s.vision = replacement
            return latest(max_age)

        old.latest_face = replace_then_look
        with self.assertRaisesRegex(RobotError, 'cancelled'):
            s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(old.enrolled, [])
        self.assertEqual(replacement.enrolled, [])
        self.assertEqual(self.events(), [])
        self.assertFalse(s.enrolling)

    def test_reconnecting_during_enrollment_does_not_write_to_the_new_memory(self):
        s = self.session
        vision = s.vision = Vision()
        s.ENROLL_SPACING = 0.0
        latest = vision.latest_face

        def reconnect_then_look(max_age=2.0):
            if vision.count == 0:
                s.memoire.close()
                s.memoire.open(0x5678)
                s.connection_generation += 1
            return latest(max_age)

        vision.latest_face = reconnect_then_look
        with self.assertRaisesRegex(RobotError, 'cancelled'):
            s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(vision.enrolled, [])
        self.assertEqual(self.events(), [])
        self.assertEqual(s.memoire.milestones(), [])
        self.assertFalse(s.enrolling)

    def test_no_head_movement_while_held(self):
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY = 0.0, .2
        s.brain.start(time.monotonic())
        self.client.robot_status = 0x8
        s.command('enroll_face', {'name': 'Léa'})
        self.assertFalse(any(c[0] == 'head' for c in self.client.commands))

    def prepare_enrollment(self, visible=None, companion=True):
        """Companion enrollment; ``visible`` limits how many looks find the face."""
        s = self.session
        s.vision = Vision()
        s.ENROLL_SPACING, s.ENROLL_STUDY, s.ENROLL_SAMPLE_TIMEOUT = 0.0, .2, .3
        if visible is not None:
            latest = s.vision.latest_face
            s.vision.latest_face = lambda max_age=2.0: latest(max_age) if s.vision.count < visible else None
        if companion:
            s.brain.start(time.monotonic())
        else:
            s.brain.stop('test')
        return s

    def head_angles(self):
        return [c[1] for c in self.client.commands if c[0] == 'head']

    def test_a_face_seen_only_once_is_refused(self):
        for companion in (True, False):
            with self.subTest(companion=companion):
                self.played.clear()
                self.client.commands.clear()
                s = self.prepare_enrollment(visible=1, companion=companion)
                with self.assertRaisesRegex(ValueError, 'I did not see your face well'):
                    s.command('enroll_face', {'name': 'Léa'})
                self.assertEqual(s.vision.enrolled, [])
                self.assertNotIn('Léa', s.vision.registry.labels.values())
                self.assertNotIn('personne_connue', [e[0] for e in self.events()])
                self.assertEqual(s.memoire.milestones(), [])
                self.assertNotIn('Léa', s.people_seen)
                self.assertEqual([p[0] for p in self.played], ['acquaintance_study'] if companion else [])
                self.assertFalse(any('Enchanté' in (p[1] or '') for p in self.played))
                self.assertNotIn('Nice to meet you', s.brain.reason or '')
                self.assertFalse(s.enrolling)
                heads = self.head_angles()
                if companion:
                    self.assertEqual(len(heads), 2, 'one nudge, then back once the face is lost')
                    self.assertAlmostEqual(heads[-1], .2)
                else:
                    self.assertEqual(heads, [])

    def test_no_face_at_all_is_refused_without_moving(self):
        s = self.prepare_enrollment(visible=0)
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError, 'start again'):
            s.command('enroll_face', {'name': 'Léa'})
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(s.vision.enrolled, [])
        self.assertEqual(self.head_angles(), [])

    def test_the_same_image_is_not_counted_twice(self):
        s = self.prepare_enrollment(companion=False)
        seen = time.monotonic()
        s.vision.latest_face = lambda max_age=2.0: ('crop', seen)
        with self.assertRaisesRegex(ValueError, 'start again'):
            s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(s.vision.enrolled, [])

    def test_each_sample_waits_for_the_face_to_come_back(self):
        s = self.prepare_enrollment()
        latest, looks = s.vision.latest_face, []

        def now_and_then(max_age=2.0):
            looks.append(1)
            return latest(max_age) if len(looks) % 4 == 0 else None

        s.vision.latest_face = now_and_then
        # Three waits of .15 s each: longer in total than one sample's .3 s.
        s.command('enroll_face', {'name': 'Léa'})
        self.assertEqual(len(s.vision.enrolled[0][1]), s.ENROLL_SAMPLES)
        self.assertEqual(self.head_angles(), [], 'the face was lost before the first sample')
        self.assertEqual(self.played[-1][0], 'acquainted')

    def test_the_head_returns_to_where_it_looked(self):
        s = self.prepare_enrollment()
        s.command('enroll_face', {'name': 'Léa'})
        heads = self.head_angles()
        self.assertEqual(len(heads), 2)
        self.assertAlmostEqual(heads[-1], .2)

    def test_nothing_else_moves_cozmo_during_an_enrollment(self):
        s = self.prepare_enrollment()
        s.autonomy, s.companion_wheels = True, True
        latest, checked = s.vision.latest_face, []

        def meanwhile(max_age=2.0):
            if not checked:
                checked.append(True)
                with s.lock:
                    self.assertTrue(s.enrolling)
                    now = time.monotonic()
                    before = list(self.client.commands)
                    # A cube watch due, a face low and aside, and the companion's own turn.
                    s.camera_enabled, s.raw_image, s.cube_seen = True, object(), None
                    s.cube_glance_next = s.cube_watch_next = 0.0
                    self.client.head_angle = SimpleNamespace(radians=.4)
                    s._marker_catalog_loaded = lambda: object()
                    s._cube_watch_tick(now)
                    s.state_at, s.last_auto_move, s.face_follow_until = now, 0.0, now + 5
                    s._on_detection([[80, 80, 20, 20]], 100, 100, now, None)
                    s.brain.step = lambda observation: self.fail('companion acted during an enrollment')
                    s._brain_tick(now)
                    self.assertEqual(self.client.commands, before)
                    self.client.head_angle = SimpleNamespace(radians=.2)
                    del s.brain.step
                for action, data in (('search', {'enabled': True}), ('cube_play', {})):
                    with self.assertRaisesRegex(RobotError, 'learning a face'):
                        s.command(action, data)
            return latest(max_age)

        s.vision.latest_face = meanwhile
        s.command('enroll_face', {'name': 'Léa'})
        self.assertTrue(checked)
        self.assertEqual(len(s.vision.enrolled), 1)
        self.assertTrue(all(abs(angle - .2) < .06 for angle in self.head_angles()))
        self.assertGreater(s.cube_glance_next, time.monotonic() + 5, 'no glance right after')

    def test_an_enrollment_lifts_the_head_back_from_a_cube_glance(self):
        s = self.prepare_enrollment()
        s.cube_glance_from, s.cube_glance_until = .5, time.monotonic() + 2
        self.client.head_angle = SimpleNamespace(radians=-.09)
        s.command('enroll_face', {'name': 'Léa'})
        heads = self.head_angles()
        self.assertEqual(heads[0], .5)
        self.assertTrue(all(abs(angle - .5) < .06 for angle in heads))
        self.assertEqual(s.cube_glance_until, 0.0)

    def test_the_study_clip_keeps_head_and_lift_still(self):
        s = self.prepare_enrollment()
        still = {}
        s._play_companion_clip = lambda *args: still.__setitem__(args[5], args[6])
        s._turn_safe = lambda now: True
        s.command('enroll_face', {'name': 'Léa'})
        deadline = time.monotonic() + 1
        while len(still) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(still, {'acquaintance_study': True, 'acquainted': False})

    def test_clearing_the_faces_forgets_who_was_seen(self):
        s = self.session
        s.vision = Vision()
        s.vision.registry.clear = lambda: s.vision.registry.labels.clear()
        now = time.monotonic()
        s._on_detection([[1, 1, 20, 20]], 100, 100, now, 'Léa', 0.0, ['Léa'])
        s.command('clear_faces', {})
        self.assertEqual(s.people_seen, {})
        self.assertEqual(s._known_people(), 0)


class RegistryTests(unittest.TestCase):
    def test_several_samples_are_one_person(self):
        import os
        import tempfile
        from unittest.mock import patch
        import numpy as np
        try:
            import cv2
            cv2.face
        except (ImportError, AttributeError):
            self.skipTest('OpenCV face module unavailable')
        from cozmonaute.face_registry import FaceRegistry
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'COZMO_FACE_DIR': tmp}):
            registry = FaceRegistry(cv2)
            rng = np.random.default_rng(1)
            crops = [rng.integers(0, 255, (128, 128), dtype=np.uint8) for _ in range(3)]
            registry.enroll('Léa', crops)
            folder = os.path.join(tmp, os.listdir(tmp)[0])
            self.assertEqual(sorted(os.listdir(folder)), ['face-1.png', 'face-2.png', 'face.png', 'name.txt'])
            self.assertEqual(FaceRegistry(cv2).labels, {0: 'Léa'})
            self.assertEqual(registry.identify(crops[1]), 'Léa')


if __name__ == '__main__':
    unittest.main()
