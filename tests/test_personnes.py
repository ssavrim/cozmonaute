"""People: someone known, a stranger tamed within the visit, making acquaintance, several people
(docs/use_cases/b-personnes.md, B1, B2, B3, B6)."""
import random
import unittest

from cozmonaute.brain import CompanionBrain, Observation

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
        self.assertTrue(self.brain.reason.startswith('Je connais Léa : '), self.brain.reason)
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
        self.assertEqual(self.brain.reason, 'Je connais bien Léa : on rejoue au Feu vert ?')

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
        self.assertIn('besoin de calme', self.brain.reason)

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
                self.assertEqual(self.brain.reason, 'Je regarde surtout Léa')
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
        self.assertIn('Enchanté, Léa', self.brain.reason)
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
        self.assertEqual(self.brain.reason, 'Je ne te connais pas encore…')
        # Between glances: still, no greeting, no cube game, no wandering.
        self.assertEqual(self.meet(5, cube_seen=True, can_explore=True), [])
        self.assertEqual(self.meet(17.6), [('react', 'stranger_shy')])
        self.assertEqual(self.meet(32.6), [('react', 'stranger_shy')])
        self.assertEqual(self.brain.reason, 'Je m’habitue à toi…')
        trusted = self.meet(47.6)
        self.assertEqual(trusted, [('turn_to_face',), ('react', 'face_greet')])
        self.assertEqual(self.brain.reason, 'Je commence à te faire confiance')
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
        self.assertIn('Je ne te connais pas encore', self.brain.reason)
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


if __name__ == '__main__':
    unittest.main()
