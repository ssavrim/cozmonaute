"""Deterministic event and drive scenarios, without a physical robot."""
import os
import random
import time
import unittest
from unittest.mock import patch

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.reactions import REACTIONS
from cozmonaute.robot import RobotSession
from cozmonaute.secousses import ShakeDetector
from test_robot import FakeRobot, drive_path


class Coverage(unittest.TestCase):
    def test_p0_triggers(self):
        authored = {'first_face', 'reunion', 'reunion_known', 'stranger_shy', 'acquaintance_study',
                    'acquainted', 'called_by_name', 'gift_show', 'sing'}
        self.assertEqual({key for key, reaction in REACTIONS.items() if not reaction.triggers}, authored)

    def test_grades_and_isolated_knock(self):
        for spin, grade in ((1.5, 'soft'), (2.8, 'medium'), (5, 'hard')):
            d = ShakeDetector()
            d.update(0, (0, 0, 9810), (0, 0, 0))
            for i in range(1, 4):
                self.assertEqual(d.update(i * .03, (0, 0, 9810), (spin, 0, 0)), i == 3)
            self.assertEqual(d.grade, grade)
        d = ShakeDetector()
        for i in range(30):
            self.assertFalse(d.update(i * .03, (0, 0, 30000 if i == 2 else 9810), (0, 0, 0)))


class Scenarios(unittest.TestCase):
    def setUp(self):
        s = self.s = RobotSession()
        self.addCleanup(s.close)
        self.c = s.client = FakeRobot()
        s.phase, s.lifecycle = 'connected', 'awake'
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        drive_path(s, self.c, [(x, 0, 0) for x in range(-150, 1, 5)])

    def test_retry_expiry_and_stop(self):
        s, now = self.s, self.now
        with s.lock, patch('threading.Thread') as worker:
            s.companion_busy_until = now + 1
            s._companion_react('put_down', self.c, now)
            s.state_at = now + 1
            s._retry_reactions(now + 1)
            worker.assert_called_once()
            s._companion_react('put_down', self.c, now + 1)
            s.state_at = now + 3
            s._retry_reactions(now + 3)
            self.assertEqual(s.reactions.snapshot()['put_down']['expired'], 1)
            s.companion_busy_until = now + 6
            s._companion_react('poked', self.c, now + 3)
            s.command('stop', {})
            self.assertFalse(s.reactions.pending)
            self.assertEqual(s.reactions.snapshot()['poked']['refused'], 1)

    def test_stop_cancels_deferred_aftermath(self):
        s, c = self.s, self.c
        with s.lock, patch.object(s, '_play_companion_clip') as play:
            c.robot_status = 0x4000
            s._companion_react('robot_groggy', c, self.now)
            self.assertEqual(len(s.reactions.pending), 1)
            s.command('stop', {})
            c.robot_status = 0
            s._retry_reactions(self.now + .1)
            self.assertFalse(s.reactions.pending)
            play.assert_not_called()
            self.assertEqual(s.reactions.snapshot()['robot_groggy']['refused'], 1)

    def test_invitations(self):
        s = self.s
        with s.lock, patch.object(s, '_companion_react'):
            for name in s.INVITATIONS - {'invite_game'}:
                s.game_invitation = None
                with patch.object(s.brain, 'step', return_value=[('react', name)]):
                    s._brain_tick(self.now)
                self.assertEqual(s.game_invitation, ('feu_vert', self.now + 30))

    def test_blocked_pose_three_attempts_then_help(self):
        s, c = self.s, self.c
        clock = [self.now]
        with s.lock, patch.object(s.motion, 'clock', lambda: clock[0]), patch.object(s, '_companion_react') as react:
            s._start_escape(c, self.now)
            for tick in range(1, 51):
                clock[0] = s.state_at = self.now + tick / 10
                s._escape_tick(clock[0])
            self.assertTrue(s.escape.blocked, c.commands)
            self.assertEqual(c.commands.count(('drive', -100, -100)), 3)
            self.assertIn(('drive', 45, -45), c.commands)
            self.assertIn(('drive', -45, 45), c.commands)
            self.assertEqual(react.call_args.args[0], 'escape_help')
            self.assertLess(react.call_args.args[2] - self.now, 5)

    def test_escape_block_does_not_lock_gate_wheels(self):
        from cozmonaute.escape import Escape
        e = Escape()
        self.assertFalse(e.plan(0, room=10, safe=True))
        self.assertFalse(e.blocked)
        self.assertFalse(e.plan(0, room=500, safe=False))
        self.assertFalse(e.blocked)
        s = self.s
        with s.lock:
            s.escape.blocked = True
            self.assertTrue(s._motion_state()['companion_wheels'])
            self.assertTrue(s._migration_motion_state()['companion_wheels'])

    def test_freeplay_runtime_reports_effective_policy(self):
        for selector, alive, engine in (('', '0', 'historical'), ('', '1', 'alive'),
                                        ('original', '0', 'original'), ('original', '1', 'original')):
            with self.subTest(engine=engine, alive=alive), patch.dict(os.environ, {
                    'COZMONAUTE_MOTEUR': selector, 'COZMONAUTE_ALIVE_FREEPLAY': alive,
                    'COZMONAUTE_EPISODES': '1', 'COZMONAUTE_GOAL_BANDIT': '1', 'COZMONAUTE_CURIOSITY': '1'}):
                s = RobotSession(companion_wheels=False)
                try:
                    runtime = s.status()['freeplay']['runtime']
                    self.assertEqual(runtime['engine'], engine)
                    self.assertEqual(runtime['episodes'], 'unsupported')
                    self.assertEqual(runtime['bandit_active'], engine != 'original')
                    self.assertEqual(runtime['curiosity_active'], engine != 'original')
                    self.assertFalse(runtime['wheels'])
                    self.assertIsNone(runtime['motion_owner'])
                finally:
                    s.close()

    def test_escape_requires_wheels_and_safe_floor(self):
        s, c = self.s, self.c
        with s.lock, patch.object(s, '_companion_react'):
            for flags in (0x1000, 8, 0x4000, 0):
                c.robot_status = flags
                s.escape.blocked = False
                s.companion_wheels = bool(flags)
                s._start_escape(c, self.now)
                self.assertIsNone(s.escape_lease)
            self.assertFalse([x for x in c.commands if x[0] == 'drive' and any(x[1:])])

    def test_duplicate_tap_does_not_repeat_gesture_or_prepare_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.s
        with s.lock, patch.object(s, '_feed_cube_gestures') as feed, patch.object(s, '_prepare_game') as prepare:
            s.cube_connections = {7: {'type': 'Block_LIGHTCUBE2', 'factory_id': 123}}
            s.game_invitation = ('feu_vert', self.now + 30)
            packet = ObjectTapped(object_id=7, timestamp=123)
            s._on_cube_signal(self.c.conn, packet)
            s._on_cube_signal(self.c.conn, packet)
            feed.assert_called_once()
            prepare.assert_not_called()
            self.assertIsNone(s.game_preparation)

    def test_post_retreat_expression_once_and_no_early_pivot_expression(self):
        s, c = self.s, self.c
        with s.lock, patch.object(s, '_companion_react') as react:
            s.cliff_retreat = object()
            s._run_retreat_commands(c, [('react', 'cliff')], self.now)
            react.assert_not_called()
            s._run_retreat_commands(c, [('done', 'safe')], self.now)
            self.assertIsNone(s.cliff_retreat)
            s._run_retreat_commands(c, [('done', 'safe')], self.now)
            react.assert_called_once_with('cliff', c, self.now)

    def test_memory_suggestion_is_only_speech_context(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.s
        with s.lock, patch.object(s, '_companion_react'), patch.object(s, '_prepare_game') as prepare:
            s.cube_connections = {7: {'type': 'Block_LIGHTCUBE2', 'factory_id': 123}}
            s._social_reaction('face_known_replay', self.c, self.now, {'jeu': 'Mémoire'})
            self.assertEqual(s.game_invitation[0], 'memoire_cubes')
            s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
            prepare.assert_not_called()

    def test_escape_cancelled_by_stop(self):
        s = self.s
        with s.lock:
            s._start_escape(self.c, self.now)
            self.assertIsNotNone(s.escape_lease)
            s.command('stop', {})
            self.assertIsNone(s.escape_lease)
            self.assertFalse(s.escape.steps)
            self.assertTrue(s.motion.stop_latched)

    def test_ground_fallback_has_both_motor_tracks_and_no_wheels(self):
        s, c = self.s, self.c
        played = []
        c.enable_animations = lambda enabled: None
        c.play_anim_ppclip = played.append
        with s.lock:
            s._play_companion_clip(REACTIONS['put_down'].fallback, None, s.brain_generation,
                                   c, False, 'put_down')
            self.assertEqual(s.reactions.snapshot()['put_down']['played'], 1)
            self.assertFalse(s.motion.has_wheels(played[0]))
            names = {type(p).__name__ for packets in played[0].keyframes.values() for p in packets}
            self.assertTrue({'AnimHead', 'AnimLift'} <= names)

    def test_fast_latency(self):
        s, c = self.s, self.c
        c.enable_animations = lambda enabled: None
        c.play_anim_ppclip = lambda clip: None
        with s.lock:
            for _ in range(20):
                s.state_at = time.monotonic()
                s._companion_react('robot_shaken', c, s.state_at)
            row = s.reactions.snapshot()['robot_shaken']
            self.assertEqual(row['played'], 20)
            self.assertLess(row['p95_ms'], 300)

    def test_silent_saved_cube_reappears(self):
        from pycozmo.protocol_encoder import ObjectAvailable
        s = self.s
        with s.lock, patch.object(s, '_request_cube_connection') as request:
            s.saved_cubes = {123: 1}
            s.cube_attempts[123] = self.now - 9
            self.assertEqual(s._cube_states(self.now)[123], 'saved_silent')
            s._on_object_available(self.c.conn, ObjectAvailable(factory_id=123, object_type=1, rssi=-45))
            s._connect_available_cube(self.c, time.monotonic())
            request.assert_called_once()

    def test_cube_diagnostics(self):
        s = self.s
        with s.lock, patch('cozmonaute.perception.detect_markers', return_value={'observations': []}):
            for _ in range(22):
                s._watch_cubes(object(), (0, 0, 0), 0, False)
            self.assertEqual(s.look_counts['no_marker_candidate'], 22)
            self.assertEqual(len(s.look_recent), 20)
            s._watch_cubes(object(), (0, 0, 0), 0, False, observed_at=self.now - 40)
            self.assertEqual(s.look_recent[-1], 'stale_image')


class FreeplayTests(unittest.TestCase):
    def test_simulated_ten_minutes(self):
        from cozmonaute.simulateur import World
        for face, limit in ((True, 20), (False, 30)):
            world = World()
            world.place_robot(0, 0)
            brain = CompanionBrain(random.Random(4), alive=True)
            brain.start(0)
            times = [0]
            for tick in range(600):
                world.step(1.)
                obs = Observation(tick + 1, True, battery_voltage=world.battery_voltage(),
                                  face=face, wheels_allowed=False)
                actions = brain.step(obs)
                if any(a[0] == 'react' for a in actions):
                    times.append(obs.now)
            times.append(600)
            self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), limit)

    def test_feedback_and_scoring(self):
        from cozmonaute.freeplay import Freeplay
        play = Freeplay(0)
        play.update(Observation(108, True))
        self.assertEqual(play.boredom, .6)
        for t in range(4):
            play.outcome(t, 'explore', False)
            self.assertEqual(play.frustration(0), (t + 1) // 2)
        play.update(Observation(410, True))
        self.assertEqual(play.frustration(0), 0)
        play.rank({'fun': 1, 'notice': 1}, random.Random(1), continuing='fun')
        self.assertEqual(play.top[0]['activity'], 'fun')
        self.assertEqual(play.top[0]['continuation'], .3)

    def test_bandit_curiosity_choice_keeps_attribution(self):
        from cozmonaute.goal_bandit import GoalBandit
        from cozmonaute.curiosity import CubeCuriosity
        policy = GoalBandit(curiosity=CubeCuriosity())
        brain = CompanionBrain(random.Random(4), bandit=policy, alive=True)
        brain.start(0)
        obs = Observation(1000, True, camera_ok=True, connected_cube=True, day_phase='matin')
        choice = policy.choose(obs, 0, ['look_for_cube'])
        policy.observe(choice, 'success', 'cube_found')
        brain.next_idle_at = 2000
        brain.last_search_at = 1000
        self.assertIn(('look_for_cube',), brain.step(obs))
        self.assertEqual(brain.goal_choice.goal, 'look_for_cube')
        row = brain.freeplay.top[0]
        self.assertGreater(row['curiosity'], 0)
        self.assertEqual(row['bandit'], brain.goal_choice.scores['look_for_cube'])

    def test_mood_and_cooldown(self):
        from cozmonaute.humeurs import simple_mood
        from cozmonaute.reactions import TriggerLibrary
        self.assertEqual(simple_mood(dict(calme=.9), 'happy'), 'happy')
        self.assertEqual(simple_mood(dict(calme=-1, confiance=-1)), 'sad')
        library = TriggerLibrary('.', (), random.Random(1))
        library._groups = {'test': [{'Name': 'a'}, {'Name': 'b'}, {'Name': 'c', 'Mood': 'Sad'}]}
        library.alive = True
        self.assertEqual({library.pick('test'), library.pick('test')}, {'a', 'b'})
        library.mood = 'sad'
        self.assertEqual(library.pick('test'), 'c')
