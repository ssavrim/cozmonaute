"""Pyramid, gather, hiking and Sparks: pure planners, policy availability and session refusals."""

import json
import math
import os
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cozmonaute.engine import activities
from cozmonaute.engine.activities import CubeObservation, Sparks, plan_gather, plan_pyramid
from cozmonaute.engine.policy import FAMILIES, OPT_IN, Policy
from cozmonaute.robot import RobotSession
from test_robot import FakeRobot, place


def cubes(now, *points, age=0.0):
    return [CubeObservation(f'LIGHTCUBE{i + 1}', xy, now - age) for i, xy in enumerate(points)]


class PlannerTests(unittest.TestCase):
    def test_pyramid_plans_two_base_and_one_top(self):
        plan = plan_pyramid(cubes(10, (0, 0), (100, 0), (50, 200)), 10)
        self.assertEqual(plan.base, ('LIGHTCUBE1', 'LIGHTCUBE2'))
        self.assertEqual(plan.top, 'LIGHTCUBE3')

    def test_pyramid_refusals(self):
        self.assertEqual(plan_pyramid(cubes(10, (0, 0), (100, 0)), 10), 'pyramid_needs_3_seen_cubes')
        self.assertEqual(plan_pyramid(cubes(10, (0, 0), (100, 0), (50, 200), age=3.5), 10), 'pyramid_cubes_stale')
        self.assertEqual(plan_pyramid(cubes(10, (0, 0), (100, 0), (50, 30)), 10), 'pyramid_cubes_too_close')
        same = [CubeObservation('LIGHTCUBE1', xy, 10) for xy in ((0, 0), (100, 0), (200, 0))]
        self.assertEqual(plan_pyramid(same, 10), 'pyramid_needs_3_seen_cubes')

    def test_pyramid_ignores_one_stale_cube_only_when_three_remain_fresh(self):
        mixed = cubes(10, (0, 0), (100, 0), (50, 200), (300, 300))
        mixed[3] = CubeObservation('LIGHTCUBE4', (300, 300), 5)
        self.assertNotIsInstance(plan_pyramid(mixed, 10), str)
        self.assertEqual(plan_pyramid(mixed[:2] + [mixed[3]], 10), 'pyramid_cubes_stale')

    def test_gather_orders_fresh_cubes_outside_the_zone_nearest_first(self):
        observed = cubes(10, (300, 0), (50, 0), (150, 0))
        steps = plan_gather(observed, (0, 0), 10)
        self.assertEqual([step.name for step in steps], ['LIGHTCUBE3', 'LIGHTCUBE1'])
        self.assertEqual(steps[0].zone_xy, (0, 0))

    def test_gather_refusals(self):
        self.assertEqual(plan_gather(cubes(10, (300, 0)), (0, 0), 10), 'gather_needs_2_seen_cubes')
        self.assertEqual(plan_gather(cubes(10, (300, 0), (200, 0), age=4), (0, 0), 10), 'gather_cubes_stale')
        self.assertEqual(plan_gather(cubes(10, (10, 0), (0, 20)), (0, 0), 10), 'gather_already_gathered')

    def test_high_placement_is_refused_until_both_guarantees_exist(self):
        self.assertEqual(activities.high_placement_refusal(), activities.HIGH_PLACEMENT_REFUSAL)
        self.assertEqual(activities.high_placement_refusal(True, False), activities.HIGH_PLACEMENT_REFUSAL)
        self.assertEqual(activities.high_placement_refusal(False, True), activities.HIGH_PLACEMENT_REFUSAL)
        self.assertIsNone(activities.high_placement_refusal(True, True))


class SparksTests(unittest.TestCase):
    def test_earn_spend_cap_and_round_trip(self):
        sparks = Sparks(balance=Sparks.CAP - 1)
        self.assertTrue(sparks.earn('face'))
        self.assertEqual(sparks.balance, Sparks.CAP)
        self.assertFalse(sparks.earn('face'))
        self.assertFalse(sparks.earn('unknown'))
        self.assertTrue(sparks.spend('trick'))
        self.assertEqual(sparks.balance, Sparks.CAP - Sparks.COST['trick'])
        self.assertFalse(Sparks(balance=Sparks.COST['sing'] - 1).spend('sing'))
        self.assertFalse(sparks.spend('unknown'))
        restored = Sparks.from_dict(sparks.to_dict())
        self.assertEqual(restored.balance, sparks.balance)

    def test_disabled_is_a_no_op(self):
        sparks = Sparks(enabled=False, balance=50)
        self.assertFalse(sparks.earn('face'))
        self.assertFalse(sparks.spend('trick'))
        self.assertEqual(sparks.balance, 50)

    def test_bad_data_starts_at_zero(self):
        for data in (None, [], 'x', {}, {'balance': 'many'}, {'balance': None}, {'balance': True},
                     {'balance': float('nan')}, {'balance': -5}):
            self.assertEqual(Sparks.from_dict(data).balance, 0, data)
        self.assertEqual(Sparks.from_dict({'balance': 10 ** 6}).balance, Sparks.CAP)


class PolicyActivityTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.journal = []
        self.changes = []
        self.policy = Policy(lambda: self.now, random.Random(4),
                             lambda e, state, reason: self.journal.append((e.id, state, reason)),
                             on_sparks=lambda sparks, change: self.changes.append((change, sparks.balance)))
        p = self.policy
        p.next_hiccup = p.next_sing = p.next_peekaboo = p.next_trick = math.inf
        p.next_freeplay = 0

    def chosen_availability(self, **kwargs):
        with patch.object(self.policy.freeplay, 'choose', return_value=None) as choose:
            self.policy.background(False, True, **kwargs)
        return choose.call_args.kwargs['available']

    def test_availability_inputs_and_defaults(self):
        self.assertEqual(self.chosen_availability(), set())
        self.now += 5
        self.policy.next_freeplay = 0
        self.assertEqual(self.chosen_availability(localized_cubes=2, hiking=False), {'gather'})
        self.policy.next_freeplay = 0
        self.assertEqual(self.chosen_availability(localized_cubes=3, hiking=True), set(OPT_IN))

    def test_opt_in_families_are_never_chosen_by_default(self):
        freeplay = self.policy.freeplay
        others = tuple(set(FAMILIES) - set(OPT_IN))
        self.assertIsNone(freeplay.choose(False, True, unavailable=others))
        self.assertEqual(freeplay.choose(False, True, unavailable=others, available=('pyramid',)), 'pyramid')

    def test_routes_keep_pyramid_and_gather_on_cube_routes_and_hiking_on_exploration_routes(self):
        routes = self.policy.freeplay.routes
        for family in ('pyramid', 'gather'):
            self.assertEqual({r for r, families in routes.items() if family in families}, {'cube', 'both'})
        self.assertEqual({r for r, families in routes.items() if 'hiking' in families},
                         {'alone', 'face', 'cube', 'both'})
        self.assertNotIn('pyramid', routes['alone'])

    def test_low_energy_removes_the_wheel_families(self):
        from pycozmo.needs import NeedId

        self.policy.needs.model.levels[NeedId.ENERGY] = 10
        others = tuple(set(FAMILIES) - {'hiking', 'pyramid', 'gather'})
        self.assertIsNone(self.policy.freeplay.choose(
            False, True, unavailable=others, available=('hiking', 'pyramid', 'gather')))

    def test_structural_refusal_backs_the_family_off_but_a_plain_one_does_not(self):
        p = self.policy
        for reason, long in ((activities.HIGH_PLACEMENT_REFUSAL, True), ('pyramid_cubes_stale', False)):
            self.now += 1000
            event = p.receive('freeplay', family='pyramid', situation='pyramid', wheels=True)
            p.pending.remove(event)
            p.refuse(event, reason)
            self.now += 20
            self.assertEqual(p.freeplay.cooling_down('pyramid'), long, reason)

    def test_stop_cancels_pending_and_active_wheel_families(self):
        p = self.policy
        hiking = p.receive('freeplay', family='hiking', situation='hiking', wheels=True)
        self.assertIs(p.reserve(wheels=True), hiking)
        p.admit(hiking, self.now + 30)
        queued = p.receive('freeplay', family='gather', situation='gather', wheels=True)
        p.cancel('stop')
        self.assertIsNone(p.active)
        self.assertEqual(hiking.state, 'interrupted')
        self.assertEqual(queued.state, 'refused')
        self.assertFalse(p.pending)
        self.assertIsNone(p.freeplay.current)

    def test_sparks_move_at_admission_only(self):
        p = self.policy
        event = p.receive('freeplay', family='idle', situation='fun')
        refused = p.receive('face')
        p.pending.remove(refused)
        p.refuse(refused, 'not_ready')
        self.assertEqual(p.sparks.balance, 0)
        self.assertEqual(self.changes, [])
        p.pending.remove(event)
        p.admit(event, self.now + 1)
        self.assertEqual(self.changes, [('+1 freeplay', 1)])
        face = p.receive('face')
        p.pending.remove(face)
        p.admit(face, self.now + 1)
        moved = p.receive('cube_moved', source=1)
        p.pending.remove(moved)
        p.admit(moved, self.now + 1)
        self.assertEqual([c for c, _ in self.changes], ['+1 freeplay', '+2 face', '+1 cube'])

    def test_trick_needs_balance_and_cooldown_and_spends_at_admission(self):
        p = self.policy
        p.next_trick = 0
        p.background(False, False)
        self.assertFalse(any(e.kind == 'trick' for e in p.pending))
        p.sparks.balance = Sparks.COST['trick']
        p.pending.clear()
        p.next_freeplay = 0
        p.background(False, False)
        trick = next(e for e in p.pending if e.kind == 'trick')
        self.assertEqual((trick.situation, trick.family), ('fun', 'idle'))
        self.assertEqual(p.sparks.balance, Sparks.COST['trick'])
        self.assertGreater(p.next_trick, self.now)
        p.pending.remove(trick)
        p.admit(trick, self.now + 1)
        self.assertEqual(p.sparks.balance, 0)
        self.assertEqual(self.changes[-1], ('-10 trick', 0))

    def test_disabled_sparks_never_trick_or_earn(self):
        p = Policy(lambda: self.now, random.Random(4), lambda *args: None, sparks_enabled=False)
        p.sparks.balance = 99
        p.next_hiccup = p.next_sing = p.next_peekaboo = math.inf
        p.next_trick = p.next_freeplay = 0
        p.background(False, False)
        self.assertFalse(any(e.kind == 'trick' for e in p.pending))
        self.assertFalse(p.sparks.earn('face'))

    def test_silence_limit_holds_when_the_new_families_are_unavailable(self):
        p = self.policy
        p.next_freeplay = math.inf
        p.last_expression = 0
        self.now = 16
        p.background(False, True)
        self.assertTrue(any(e.kind == 'fallback' for e in p.pending))


class SessionActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict('os.environ', {'COZMONAUTE_MOTEUR': 'original', 'XDG_DATA_HOME': self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        self.c = c = FakeRobot()
        c.enable_animations = Mock()
        c.play_anim_ppclip = Mock()
        c.enable_procedural_face = Mock()
        c.enable_camera = Mock()
        s.lock.acquire()
        self.addCleanup(s.lock.release)
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        s.vocalizations_enabled = False
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = s.moteur.next_trick = math.inf
        s.companion_wheels = s.companion_explore = True
        place(c)
        self.pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)

    def tick(self):
        with patch.object(self.s, '_connect_available_cube'), \
                patch.object(self.s, '_navigation_pose', return_value=self.pose):
            self.s.state_at = self.now
            self.s._brain_tick(self.now)

    def see(self, *xs):
        from cozmonaute.cube_stacks import CubePosition

        s = self.s
        frame = (s.pose_reference, self.pose.origin_id)
        for index, x in enumerate(xs):
            name = f'LIGHTCUBE{index + 1}'
            s.world.seen(name, (x, 0), 1, x, self.now)
            s.world.camera_positions[name] = CubePosition(name, (x, 0, 0), 2, 0, self.now, frame)

    def messages(self, run):
        with patch.object(self.s, '_event') as event:
            run()
        return [str(call.args[0]) for call in event.call_args_list]

    def test_pyramid_is_refused_with_an_explicit_reason_and_nothing_moves(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280, 380)
        event = p.receive('freeplay', family='pyramid', situation='pyramid', wheels=True)
        with patch.object(s, '_start_explore') as explore, patch.object(s, '_start_cube_play') as play, \
                patch.object(s, '_start_fw_dock') as dock:
            messages = self.messages(self.tick)
        self.assertEqual(event.state, 'refused')
        self.assertTrue(any(activities.HIGH_PLACEMENT_REFUSAL in m for m in messages), messages)
        explore.assert_not_called()
        play.assert_not_called()
        dock.assert_not_called()
        self.assertIsNone(s.cube_play)
        self.assertIsNone(p.active)
        cooldown = p.freeplay.cooldowns['pyramid']
        self.assertGreater(cooldown.until - time.monotonic(), 250)

    def test_pyramid_and_gather_wait_without_enough_fresh_localized_cubes(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280)
        pyramid = p.receive('freeplay', family='pyramid', situation='pyramid', wheels=True)
        self.tick()
        self.assertEqual(pyramid.state, 'pending')
        p.pending.remove(pyramid)
        self.now += 5                      # sightings older than the freshness window
        gather = p.receive('freeplay', family='gather', situation='gather', wheels=True)
        self.tick()
        self.assertEqual(gather.state, 'pending')
        self.assertIsNone(s.cube_play)

    def test_gather_is_planned_then_refused_explicitly(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280)
        event = p.receive('freeplay', family='gather', situation='gather', wheels=True)
        with patch.object(s, '_start_cube_play') as play, patch.object(s, '_start_fw_dock') as dock:
            messages = self.messages(self.tick)
        self.assertEqual(event.state, 'refused')
        self.assertTrue(any(activities.GATHER_REFUSAL in m for m in messages), messages)
        play.assert_not_called()
        dock.assert_not_called()

    def test_hiking_starts_a_bounded_exploration_with_look_backs_and_stop_cancels_it(self):
        s, p = self.s, self.s.moteur
        event = p.receive('freeplay', family='hiking', situation='hiking', wheels=True)
        with patch.object(s, '_start_explore') as explore:
            self.tick()
        explore.assert_called_once()
        self.assertEqual(explore.call_args.kwargs, {'duration': FAMILIES['hiking'][3],
                                                    'look_back_s': s.MOTEUR_HIKING_LOOK_BACK_S})
        self.assertIs(s._moteur_exploration, event)
        self.assertEqual(event.state, 'reserved')
        s.command('stop', {})
        self.tick()
        self.assertIsNone(s._moteur_exploration)
        self.assertIsNone(p.active)
        self.assertEqual(event.state, 'refused')

    def test_hiking_waits_while_exploration_is_blocked(self):
        s, p = self.s, self.s.moteur
        s.companion_explore = False
        event = p.receive('freeplay', family='hiking', situation='hiking', wheels=True)
        with patch.object(s, '_start_explore') as explore:
            self.tick()
        explore.assert_not_called()
        self.assertEqual(event.state, 'pending')

    def test_stack_command_refusal_names_the_identity_guarantee(self):
        s = self.s
        self.see(180, 280)
        with patch.object(s, '_navigation_pose', return_value=self.pose), patch.object(s, '_start_fw_dock') as dock:
            messages = []
            with patch.object(s, '_event', side_effect=lambda m, **k: messages.append(m)):
                reason = s._start_cube_play(self.c, self.now, game='stack')
        self.assertIn('not guaranteed', reason)
        self.assertTrue(any(activities.HIGH_PLACEMENT_REFUSAL in m for m in messages))
        dock.assert_not_called()
        self.assertIsNone(s.cube_play)

    def test_sparks_persist_atomically_and_survive_a_corrupt_file(self):
        s = self.s
        path = s._sparks_path()
        self.assertEqual(path, Path(self.tmp.name) / 'cozmonaute' / 'sparks.json')
        s.moteur.sparks.balance = 7
        s._save_sparks(s.moteur.sparks, '+1 test')
        self.assertEqual(json.loads(path.read_text()), {'version': 1, 'balance': 7})
        self.assertFalse(path.with_name('sparks.json.tmp').exists())
        self.assertEqual(s._load_sparks(True).balance, 7)
        path.write_text('{not json')
        self.assertEqual(s._load_sparks(True).balance, 0)
        path.write_bytes(b'\xff\xfe')
        self.assertEqual(s._load_sparks(True).balance, 0)
        self.assertFalse(s._load_sparks(False).enabled)

    def test_sparks_environment_switch_disables_them(self):
        with patch.dict(os.environ, {'COZMONAUTE_SPARKS': '0'}):
            other = RobotSession()
            self.addCleanup(other.close)
        self.assertFalse(other.moteur.sparks.enabled)
        self.assertFalse(other.moteur.sparks.earn('face'))


if __name__ == '__main__':
    unittest.main()
