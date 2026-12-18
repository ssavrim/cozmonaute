import random
import unittest

from cozmonaute import abilities, life

SKILLS = tuple(s for r in (*life.GAME_REQUIREMENTS.values(), *life.TRICK_REQUIREMENTS.values())
               for s in r['skills'])


class AbilityTests(unittest.TestCase):
    def draw(self, acquired=(), experience=None, now=10 * abilities.DAY, last_at=None, seed=1):
        return abilities.draw(acquired, {'play': 1} if experience is None else experience,
                           now=now, last_at=last_at, rng=random.Random(seed))

    def test_migration_keeps_everything_each_stage_allowed(self):
        for stage in life.STADES:
            with self.subTest(stage=stage):
                have = abilities.from_stage(stage)
                before = life.get_stage_behavior(stage, SKILLS)
                self.assertEqual(set(abilities.games(have)), set(before.unlocked_games))
                self.assertEqual(set(abilities.tricks(have)), set(before.unlocked_tricks))
                self.assertEqual('names' in have, before.can_speak_names)
                self.assertEqual('sentences' in have, before.can_speak_sentences)

    def test_prerequisites_come_first_and_everything_is_reachable(self):
        for seed in range(30):
            rng, have, now = random.Random(seed), set(), 0.0
            while len(have) < len(abilities.CATALOGUE):
                now += abilities.DAY
                ability = abilities.draw(have, {'talk': 2}, now=now, last_at=now - abilities.DAY, rng=rng)
                self.assertTrue(have.issuperset(ability.needs))
                self.assertNotIn(ability.key, have)
                have.add(ability.key)
            self.assertIsNone(abilities.draw(have, {'talk': 2}, now=now + abilities.DAY, last_at=now, rng=rng))

    def test_at_most_one_a_day_and_only_if_something_happened(self):
        self.assertIsNone(self.draw(last_at=10 * abilities.DAY - 60))
        self.assertIsNone(self.draw(experience={}))
        self.assertIsNone(self.draw(experience={'play': 0}))
        self.assertIsNotNone(self.draw(last_at=9 * abilities.DAY))

    def test_what_is_shared_weighs_the_draw_without_excluding(self):
        talk = [self.draw(experience={'talk': 8}, seed=s).affinity for s in range(300)]
        play = [self.draw(experience={'play': 8}, seed=s).affinity for s in range(300)]
        self.assertGreater(talk.count('talk'), 2 * play.count('talk'))
        self.assertIn('play', talk)
        self.assertIn('talk', play)

    def test_two_robots_do_not_grow_the_same_way(self):
        self.assertGreater(len({self.draw(seed=s).key for s in range(40)}), 2)


if __name__ == '__main__':
    unittest.main()
