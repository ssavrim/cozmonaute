"""World v1: factual changes, charger relocalisation and travelled-distance uncertainty."""
import math
import unittest

from cozmonaute.monde import CHANGE_COOLDOWN, CHANGE_HISTORY_SIZE, CUBES, CubeWorld

CUBE, OTHER = CUBES[:2]


class WorldV1Tests(unittest.TestCase):
    def setUp(self):
        self.world = CubeWorld()

    def see(self, now=0, xy=(200, 0), origin=1, name=CUBE, home=None):
        self.world.seen(name, xy, origin, 200, now, home=home)

    def changes(self):
        return self.world.snapshot(100)['changements']

    def test_appearance_and_position_change_are_camera_facts(self):
        self.see()
        first = self.changes()[0]
        self.assertEqual((first['type'], first['position'], first['phrase']),
                         ('apparition', (200, 0), 'Tiens, je vois le cube 1.'))
        self.see(CHANGE_COOLDOWN, (300, 0))
        changed = self.changes()[-1]
        self.assertEqual((changed['type'], changed['avant'], changed['position']),
                         ('deplacement', (200, 0), (300, 0)))
        self.assertIn('dernier endroit vu', changed['phrase'])
        self.see(2 * CHANGE_COOLDOWN, (310, 0))
        self.assertEqual(len(self.changes()), 2)  # pose noise is not a move

    def test_absence_does_not_invent_a_new_position(self):
        self.see(name=OTHER)
        for now in (10, 12, 14, 16):
            self.world.looked(set(), (0, 0, 0), 1, -5, now)
        event = self.changes()[-1]
        self.assertEqual(event['type'], 'disparition')
        self.assertEqual(event['derniere_position'], (200, 0))
        self.assertNotIn('position', event)
        self.assertEqual(event['phrase'], 'Tiens, le cube 2 n’est plus là où je l’avais vu.')
        for now in (30, 32, 34, 36):
            self.world.looked(set(), (0, 0, 0), 1, -5, now)
        self.assertEqual(len(self.changes()), 2)

    def test_radio_face_change_is_factual_and_unknown_axes_are_ignored(self):
        self.world.up_axis(CUBE, 'ZPositive', 0)
        self.world.up_axis(CUBE, 'XPositive', 1)
        self.assertEqual(self.changes(), [])  # unseen cube
        self.see(2)
        self.world.stopped(CUBE, 3)
        self.world.up_axis(CUBE, 'invalid', 20)
        self.world.up_axis(CUBE, 'XPositive', 20)
        self.assertEqual(len(self.changes()), 1)
        self.world.up_axis(CUBE, 'ZPositive', 21)
        event = self.changes()[-1]
        self.assertEqual((event['face_avant'], event['face_haut']), ('XPositive', 'ZPositive'))
        self.assertEqual(event['phrase'], 'Le cube 1 a été retourné.')
        self.assertNotIn('position', event)
        self.assertTrue(self.world.snapshot(21)['cubes'][CUBE]['au_repos'])
        self.assertTrue(self.world.snapshot(21)['cubes'][CUBE]['retourne'])

    def test_cooldown_is_per_cube_and_does_not_prevent_state_updates(self):
        self.see()
        self.see(1, (300, 0))
        self.assertEqual(len(self.changes()), 1)
        self.assertEqual(self.world.where(CUBE, 1)['position'], (300, 0))
        self.see(1, name=OTHER)
        self.assertEqual(len(self.changes()), 2)
        self.see(CHANGE_COOLDOWN, (400, 0))
        self.assertEqual(len(self.changes()), 3)
        self.see(2 * CHANGE_COOLDOWN, (400, 0))
        self.assertEqual(len(self.changes()), 3)  # no delayed suppressed event

    def test_radio_movement_only_reports_a_fact_once_and_ignores_own_movement(self):
        self.see()
        self.world.moved(CUBE, CHANGE_COOLDOWN, own=True)
        self.assertEqual(len(self.changes()), 1)
        self.see(2 * CHANGE_COOLDOWN)
        self.world.moved(CUBE, 3 * CHANGE_COOLDOWN)
        self.world.moved(CUBE, 4 * CHANGE_COOLDOWN)
        self.assertEqual(self.changes()[-1]['type'], 'mouvement')
        self.assertNotIn('position', self.changes()[-1])
        self.assertEqual(len(self.changes()), 2)

    def test_lost_frame_is_memory_until_charger_is_seen(self):
        self.see(home=(0, 0, 0))
        self.see(name=OTHER)
        self.world.frame_lost(now=1)
        self.world.frame_lost(now=2)
        self.assertEqual(self.world.relocalisation(3), {'etat': 'perdu', 'perdu_a': 1, 'depuis_s': 2})
        self.world.start_relocalisation()
        self.assertEqual(self.world.relocalisation(4)['etat'], 'en cours')
        self.assertFalse(self.world.where(CUBE, 4)['repere_valide'])
        self.world.charger((100, 50, math.pi / 2), 2)
        answer = self.world.where(CUBE, 2)
        self.assertEqual(answer['etat'], 'connu')  # charger is not a cube sighting
        self.assertTrue(answer['repere_valide'])
        self.assertAlmostEqual(answer['position'][0], 100)
        self.assertAlmostEqual(answer['position'][1], 250)
        self.assertFalse(self.world.where(OTHER, 2)['repere_valide'])
        self.assertEqual(self.world.relocalisation(4)['etat'], 'retrouvé')
        self.world.frame_lost(now=10)
        self.assertEqual(self.world.relocalisation(12)['depuis_s'], 2)

    def test_no_cross_frame_position_comparison_or_change_on_charger_revalidation(self):
        self.see(home=(0, 0, 0))
        self.world.frame_lost(1)
        self.see(20, (1000, 0), origin=2)
        self.assertEqual(len(self.changes()), 1)
        self.world.charger((800, 0, 0), 2)
        self.world.frame_lost(21)
        self.world.charger((0, 0, 0), 3)
        self.assertEqual(len(self.changes()), 1)

    def test_old_frame_lost_api_preserves_unknown_age(self):
        self.world.frame_lost()
        self.world.start_relocalisation()
        self.assertEqual(self.world.relocalisation(100)['etat'], 'en cours')
        self.assertIsNone(self.world.relocalisation(100)['depuis_s'])
        self.world.frame_lost()
        self.assertIsNone(self.world.relocalisation(100)['depuis_s'])

    def test_charger_estimate_is_never_a_camera_baseline(self):
        for offset in (25, 100):
            with self.subTest(offset=offset):
                self.world = CubeWorld()
                self.see(home=(0, 0, 0))
                self.world.frame_lost(1)
                self.world.charger((0, 0, 0), 2)
                self.see(20, (200 + offset, 0), origin=2)
                self.assertEqual(len(self.changes()), 1)
                self.see(30, (400 + offset, 0), origin=2)
                event = self.changes()[-1]
                self.assertEqual(event['type'], 'deplacement')
                self.assertEqual(event['avant'], (200 + offset, 0))

    def test_charger_estimate_cannot_prove_disappearance(self):
        self.see(home=(0, 0, 0))
        self.world.frame_lost(1)
        self.world.charger((0, 0, 0), 2)
        for now in (10, 12, 14, 16):
            self.assertEqual(self.world.looked(set(), (0, 0, 0), 2, -5, now), [])
        self.assertEqual(len(self.changes()), 1)
        self.assertEqual(self.world.state(CUBE, 16), 'connu')
        self.see(20, (225, 0), origin=2)
        for now in (30, 32, 34, 36):
            self.world.looked(set(), (0, 0, 0), 2, -5, now)
        self.assertEqual(self.changes()[-1]['derniere_position'], (225, 0))
        self.assertEqual(self.changes()[-1]['repere'], 2)

    def test_second_frame_loss_stops_search_and_clears_even_reused_frame_baseline(self):
        self.see(home=(0, 0, 0))
        self.world.frame_lost(1)
        self.world.start_relocalisation()
        self.world.frame_lost(3)
        self.assertEqual(self.world.relocalisation(4), {'etat': 'perdu', 'perdu_a': 1, 'depuis_s': 3})
        self.world.charger((0, 0, 0), 1)
        self.see(20, (400, 0), origin=1)
        self.assertEqual(len(self.changes()), 1)

    def test_restored_uncertainty_is_unknown_until_new_camera_sighting(self):
        self.world.odometry(1000)
        fact = {'x': 200, 'y': 0, 'deplace': False, 'vu_a': 100}
        self.assertTrue(self.world.restore(CUBE, fact, now=10, wall=200))
        self.assertIsNone(self.world.where(CUBE, 10)['incertitude_mm'])
        self.world.charger((0, 0, 0), 1)
        self.world.odometry(2000)
        self.assertIsNone(self.world.snapshot(20)['cubes'][CUBE]['incertitude_mm'])
        self.see(30)
        self.assertEqual(self.world.where(CUBE, 30)['incertitude_mm'], 20)
        self.world.odometry(2200)
        self.assertEqual(self.world.where(CUBE, 40)['incertitude_mm'], 30)

    def test_uncertainty_grows_with_driven_path_and_resets_on_sighting(self):
        self.world.odometry(100)
        self.see()
        self.assertEqual(self.world.where(CUBE, 0)['incertitude_mm'], 20)
        self.world.odometry(500)
        self.assertEqual(self.world.where(CUBE, 0)['incertitude_mm'], 40)
        self.assertEqual(self.world.where(CUBE, 10000)['incertitude_mm'], 40)
        self.world.odometry(0)  # a reset must not shrink existing uncertainty
        self.world.odometry(100)
        self.assertEqual(self.world.where(CUBE, 10000)['incertitude_mm'], 45)
        self.see(10001)
        self.assertEqual(self.world.where(CUBE, 10001)['incertitude_mm'], 20)
        self.assertIsNone(self.world.where(OTHER, 0)['incertitude_mm'])
        for bad in (-1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                self.world.odometry(bad)

    def test_snapshot_contains_all_cubes_and_copies_bounded_event_history(self):
        self.see()
        for i in range(1, CHANGE_HISTORY_SIZE + 5):
            self.see(i * CHANGE_COOLDOWN, (200 + i * 100, 0))
        snapshot = self.world.snapshot(1000)
        self.assertEqual(set(snapshot['cubes']), set(CUBES))
        self.assertEqual(len(snapshot['changements']), CHANGE_HISTORY_SIZE)
        snapshot['changements'][-1]['phrase'] = 'modified'
        snapshot['cubes'][CUBE]['position'] = None
        self.assertNotEqual(self.changes()[-1]['phrase'], 'modified')
        self.assertIsNotNone(self.world.snapshot(1000)['cubes'][CUBE]['position'])


if __name__ == '__main__':
    unittest.main()
