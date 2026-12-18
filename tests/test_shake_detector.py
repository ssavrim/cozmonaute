"""Synthetic body IMU scenarios and session latency/safety checks without sockets."""
from contextlib import contextmanager
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute.shake_detector import ShakeDetector, MAX_SAMPLES
from cozmonaute.games import ReveilleMoiGame
from cozmonaute.sequences import shake_reaction
from cozmonaute.simulator import wait_until
from test_life_session import SessionFixture


# Deterministic IMU scenarios replace hardware recordings in the lean tree.
SHAKES = ((27, 31), (37.5, 39.5), (46.5, 48.5), (53.5, 56.5), (79.5, 81.5))


def samples_for(intervals, *, start=25, end=181, pauses=()):
    """Alternate acceleration with strong rotation; include calm and own-wheel controls."""
    samples = []
    for i in range(round((end - start) / .03) + 1):
        at = round(start + i * .03, 3)
        shaking = any(a <= at < b for a, b in intervals) and not any(a <= at < b for a, b in pauses)
        picked = any(a - .3 <= at < b + .3 for a, b in intervals)
        just_put_down = any(b + .3 <= at < b + .48 for _, b in intervals)
        flags = 0x300 | ((8 | 0x4000) if picked else (0x20 if just_put_down else 0))
        if at < intervals[0][0] and not picked:
            flags |= 0x4000  # Initial cliff flag before pickup must not look like a shake.
        samples.append(dict(t=at, a=[(-1)**i * 18000 if shaking else 0, 0, 9810],
                            g=[5 if shaking else 0, 0, 0], s=flags,
                            lw=10 if at >= 150 else 0, rw=10 if at >= 150 else 0))
    return samples


class DetectorTests(unittest.TestCase):

    def test_gyro_or_acceleration_can_trigger(self):
        for accel, gyro in (((0, 0, 9810), (4, 0, 0)), ((20000, 0, 9810), (0, 0, 0))):
            detector = ShakeDetector()
            detector.update(0, (0, 0, 9810), (0, 0, 0))
            self.assertTrue(any(detector.update(.03 * i, accel, gyro) for i in range(1, 25)))

    def test_three_samples_one_event_per_burst_and_quiet_rearm(self):
        detector = ShakeDetector()
        detector.update(0, (0, 0, 9810), (0, 0, 0))
        # Large enough to cross the window threshold at the first sample.
        self.assertFalse(detector.update(.03, (30000, 0, 9810), (4, 0, 0)))
        self.assertFalse(detector.update(.06, (-30000, 0, 9810), (4, 0, 0)))
        self.assertTrue(detector.update(.09, (30000, 0, 9810), (4, 0, 0)))
        for i in range(4, 100):
            self.assertFalse(detector.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0)))
        for i in range(100, 180):
            self.assertFalse(detector.update(i * .03, (0, 0, 9810), (0, 0, 0)))
        events = [detector.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                  for i in range(180, 190)]
        self.assertEqual(sum(events), 1)

    def test_gravity_follows_a_new_quiet_orientation(self):
        d = ShakeDetector()
        for i in range(10):
            d.update(i * .03, (0, 0, 9810), (0, 0, 0))
        for i in range(10, 200):
            self.assertFalse(d.update(i * .03, (9810, 0, 0), (0, 0, 0)))
        self.assertAlmostEqual(d.gravity[0], 9810, delta=1)
        self.assertAlmostEqual(d.gravity[2], 0, delta=1)

    def test_first_sample_spike_recovers_then_detects_another_shake(self):
        d = ShakeDetector()
        d.update(0, (0, 0, 18000), (4, 0, 0))
        self.assertIsNone(d.gravity)
        for i in range(1, 50):
            self.assertFalse(d.update(i * .03, (0, 0, 9810), (0, 0, 0)))
        self.assertAlmostEqual(d.gravity_norm, 9810, delta=1)
        # A gyro pulse at rest must not combine with the initial spike.
        for i in range(50, 60):
            self.assertFalse(d.update(i * .03, (0, 0, 9810), (1.3, 0, 0)))
        self.assertEqual(sum(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                             for i in range(60, 85)), 1)
        for i in range(85, 165):
            self.assertFalse(d.update(i * .03, (9810, 0, 0), (0, 0, 0)))
        self.assertFalse(d.latched)
        self.assertEqual(sum(d.update(i * .03, (9810, 0, (-1)**i * 30000), (4, 0, 0))
                             for i in range(165, 190)), 1)

    def test_gap_discards_gravity_and_accepts_a_new_orientation(self):
        d = ShakeDetector()
        d.update(0, (0, 0, 9810), (0, 0, 0))
        self.assertFalse(d.update(2, (9810, 0, 0), (0, 0, 0)))
        self.assertEqual(d.gravity, (9810, 0, 0))
        for i in range(1, 30):
            self.assertFalse(d.update(2 + .03 * i, (9810, 0, 0), (1.3, 0, 0)))

    def test_gaps_invalid_and_own_motion_reset_history(self):
        for reset in ('gap', 'invalid', 'own_motion'):
            with self.subTest(reset=reset):
                d = ShakeDetector()
                d.update(0, (0, 0, 9810), (0, 0, 0))
                d.update(.03, (30000, 0, 9810), (4, 0, 0))
                d.update(.06, (-30000, 0, 9810), (4, 0, 0))
                if reset == 'invalid':
                    d.update(.07, (float('nan'), 0, 0), (4, 0, 0))
                elif reset == 'own_motion':
                    d.update(.07, (0, 0, 9810), (4, 0, 0), own_motion=True)
                now = 2 if reset == 'gap' else .09
                self.assertFalse(d.update(now, (30000, 0, 9810), (4, 0, 0)))
                self.assertFalse(d.update(now, (-30000, 0, 9810), (4, 0, 0)))

    def test_excluded_motion_and_gaps_preserve_burst_latch_and_refractory(self):
        for interruption in ('own_motion', 'gap', 'invalid'):
            with self.subTest(interruption=interruption):
                d = ShakeDetector()
                d.update(0, (0, 0, 9810), (0, 0, 0))
                for i in range(1, 4):
                    detected = d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                self.assertTrue(detected)
                last_shake = d.last_shake
                if interruption == 'own_motion':
                    d.update(.12, (0, 0, 9810), (0, 0, 0), own_motion=True)
                elif interruption == 'invalid':
                    d.update(.12, (float('nan'), 0, 0), (0, 0, 0))
                # Even past the refractory time, an unbroken burst stays latched.
                for i in range(100, 160):
                    self.assertFalse(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0)))
                self.assertEqual(d.last_shake, last_shake)
                self.assertTrue(d.latched)
                for i in range(160, 245):
                    d.update(i * .03, (0, 0, 9810), (0, 0, 0))
                self.assertFalse(d.latched)
                self.assertTrue(any(d.update(i * .03, ((-1)**i * 30000, 0, 9810), (4, 0, 0))
                                    for i in range(245, 255)))


def head_track(start=0.0, seconds=3.0, low=3.0, high=34.0, swing=.375, axis=1, step=.03):
    """Head-mounted IMU during our own head track: gravity rotates in the x-z plane.

    Synthetic signature of the 2026-12-18 groggy loop (head 3<->34 deg every
    375 ms). ``axis`` carries the rotation rate: 1 is the head-pitch axis."""
    import math
    rows = []
    for i in range(round(seconds / step)):
        t = i * step
        phase = math.pi * t / swing
        angle = math.radians(low + (high - low) * (1 - math.cos(phase)) / 2)
        rate = math.radians(high - low) / 2 * math.sin(phase) * math.pi / swing
        gyro = [0.0, 0.0, 0.0]
        gyro[axis] = rate
        rows.append((round(start + t, 3), (-9810 * math.sin(angle), 0.0, 9810 * math.cos(angle)), tuple(gyro)))
    return rows


class OwnHeadTrackTests(unittest.TestCase):
    """Regression: our own groggy head track must never start a shake episode."""

    def replay(self, rows, **flags):
        detector = ShakeDetector()
        detector.update(-.03, (0, 0, 9810), (0, 0, 0))
        return detector, [at for at, accel, gyro in rows
                          if detector.update(at, accel, gyro, own_motion=True, reaction_motion=True, **flags)]

    def test_head_pitch_track_is_not_a_shake(self):
        detector, onsets = self.replay(head_track())
        self.assertEqual(onsets, [])
        self.assertFalse(detector.still_shaking)
        self.assertFalse(detector.shaking_now)

    def test_same_energy_off_the_pitch_axis_or_held_still_counts(self):
        # Control: the signal is strong enough to start an episode once the
        # rotation is outside head pitch, or a person holds the robot.
        self.assertTrue(self.replay(head_track(axis=0))[1])
        self.assertTrue(self.replay(head_track(), held=True)[1])


class RearmTests(unittest.TestCase):
    def test_a_new_shake_counts_after_the_episode_even_without_perfect_calm(self):
        detector, onsets = ShakeDetector(), []
        for i in range(600):
            at = round(i * .03, 3)
            shaking = 1 <= at < 3 or 8 <= at < 14
            recovery = 3 <= at < 7
            if detector.update(at, ((-1)**i * 18000 if shaking else 0, 0, 9810),
                               (5 if shaking else 0, 0, 0), own_motion=recovery,
                               reaction_motion=recovery):
                onsets.append(at)
        self.assertEqual(len(onsets), 2)
        self.assertTrue(1 <= onsets[0] <= 1.3)
        self.assertTrue(8 <= onsets[1] <= 8.3)


class ShakeSessionTests(SessionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.born(stage='enfant')
        self.c = self.s.client
        self.c.robot_status = 0x300 | 0x8 | 0x4000
        self.played = []
        self.c.enable_animations = lambda enabled: None
        self.c.play_anim_ppclip = self.played.append
        self.s.brain.start(0)
        # Policy clock follows the replay clock (patched time.monotonic).
        self.s.moteur.clock = lambda: time.monotonic()
        # Body/shake arbitration only: no free-play background in replays.
        self.s.moteur.background = lambda *a, **k: None
        self.s.companion_explore = False

    @contextmanager
    def synchronous_reactions(self):
        # Execute real reaction workers at the replay clock, without scheduling
        # races or replacing any competing reaction implementation.
        original_thread = threading.Thread
        session = self.s
        class InlineReaction:
            def __init__(self, target, args=(), kwargs=None, **unused):
                self.target, self.args, self.kwargs = target, args, kwargs or {}
            def start(self):
                self.target(*self.args, **self.kwargs)
        def thread(*args, **kwargs):
            if kwargs.get('target') in (session._play_companion_clip, session._moteur_play):
                return InlineReaction(*args, **kwargs)
            return original_thread(*args, **kwargs)
        with patch('cozmonaute.robot.threading.Thread', side_effect=thread):
            yield

    def feed_sample(self, sample, *, through_state=False):
        now = sample['t']
        self.c.accel = SimpleNamespace(**dict(zip(('x', 'y', 'z'), sample['a'])))
        self.c.gyro = SimpleNamespace(**dict(zip(('x', 'y', 'z'), sample['g'])))
        self.c.robot_status = sample['s']
        self.c.left_wheel_speed.mmps = sample.get('lw', 0)
        self.c.right_wheel_speed.mmps = sample.get('rw', 0)
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            if through_state:
                self.s._on_state(self.c)
            else:
                self.s.state_at = now
                self.s._detect_robot_shake(self.c, now)

    def test_synthetic_nine_onsets_and_shake_arbitration(self):
        starts = (11.3, 22.15, 28.55, 32.45, 36.34, 65.12, 80.47, 95.55, 112.55)
        intervals = [(at, at + (.45 if i < 4 else 3)) for i, at in enumerate(starts)]
        intervals[4] = (36.34, 44.8)
        samples = samples_for(intervals, start=10, end=125, pauses=((41.8, 43.5),))
        reactions, clips = [], []
        original = self.s._play_fast_reaction
        def play(situation, client, now, **kw):
            if situation in ('robot_dizzy', 'robot_annoyed'):
                # Shake may wait behind the pickup clip; still episode-fresh.
                self.assertLessEqual(now - self.s.shake_detector.last_strong_sample, 2.5)
            accepted = original(situation, client, now, **kw)
            if accepted:
                reactions.append((now, situation))
                clips.append(self.played[-1])
            return accepted
        # Exhaustion and maintenance must not suppress handling reactions.
        self.s.besoins.needs.update(repos=0, entretien=0)
        with self.synchronous_reactions(), \
                patch.object(self.s, '_play_fast_reaction', side_effect=play):
            for sample in samples:
                now = sample['t']
                self.feed_sample(sample, through_state=True)
                with patch('cozmonaute.robot.time.monotonic', return_value=now):
                    if self.s._shake_priority(now):
                        self.s._on_poked(self.c, None)
                        self.s._note_touch(now)
                    self.s._brain_tick(now)
        detected = list(self.s.robot_shake_times)
        self.assertEqual(len(detected), 9, detected)
        starts = (11.3, 22.15, 28.55, 32.45, 36.34, 65.12, 80.47, 95.55, 112.55)
        for index, (at, start) in enumerate(zip(detected, starts)):
            self.assertGreaterEqual(at - start, 0)
            self.assertLessEqual(at - start, 1.3 if index == 1 else .45)
        # Engine arbitration: hard shakes play as robot_annoyed, repeated
        # shakes within the window merge into the groggy aftermath instead
        # of renewing forever (groggy cap applies in this dense replay).
        annoyed = [at for at, kind in reactions if kind == 'robot_annoyed']
        self.assertGreaterEqual(len(annoyed), 5, reactions)
        self.assertGreaterEqual(
            sum(kind == 'robot_groggy_strong' for _, kind in reactions), 2, reactions)
        long = [(at, kind) for at, kind in reactions if 36.3 <= at <= 44.8
                and kind in ('robot_shaken', 'robot_dizzy', 'robot_annoyed')]
        # Calm pause inside the long handling episode: no renewal there.
        self.assertFalse([at for at, _ in long if 41.8 <= at <= 43.5], long)
        # Every accepted clip includes both bounded actuators; there are no treads.
        for clip in clips:
            names = {type(p).__name__ for ps in clip.keyframes.values() for p in ps}
            self.assertTrue({'AnimHead', 'AnimLift'} <= names)
            self.assertFalse(names & {'AnimBody', 'AnimTreads', 'DriveWheels'})

    def test_shake_priority_blocks_tap_count_mood_and_slow_reactions(self):
        self.s.state_at = 10
        self.s._shake_hold_until = 12
        before = self.s.humeurs.values()
        with patch('cozmonaute.robot.time.monotonic', return_value=10), \
                patch.object(self.s, '_mood_event') as mood, \
                patch('cozmonaute.robot.threading.Thread') as thread:
            self.s._note_touch(10)
            self.s._on_poked(self.c, None)
            self.s._detect_tap(self.c, 10)
            for kind in ('touch_happy', 'touch_annoyed', 'picked_up', 'put_down', 'on_left', 'battery_low', 'maintenance'):
                self.s._companion_react(kind, self.c, 10)
            mood.assert_not_called()
            thread.assert_not_called()
        self.assertEqual(list(self.s.touch_times), [])
        self.assertEqual(self.s.poked_at, 0)
        self.assertEqual(self.s.humeurs.values(), before)
        # An earlier touch worker cannot enqueue after the onset invalidates it.
        generation = self.s.brain_generation
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
            self.assertGreater(self.s.brain_generation, generation)
            with patch.object(self.s, '_build_expression_clip') as build:
                self.assertFalse(self.s._try_play_companion_clip('rea:ravi', None, generation,
                                                               self.c, False, 'touch_happy'))
                build.assert_not_called()

    def test_reaction_noise_cannot_renew_forever_or_create_another_episode(self):
        # Own-motion envelope is synthetic, intentionally above a quiet desk.
        # A real shake stays detectable while the same reaction track is running.
        d = ShakeDetector()
        d.update(0, (0, 0, 9810), (0, 0, 0))
        onsets = 0
        for i in range(1, 50):
            onsets += d.update(i * .03, ((-1)**i * 1600, 0, 9810), (.6, 0, 0),
                               own_motion=True, reaction_motion=True)
        self.assertEqual(onsets, 0)
        for i in range(50, 200):
            onsets += d.update(i * .03, ((-1)**i * 18000, 0, 9810), (5, 0, 0),
                               own_motion=True, reaction_motion=True)
        self.assertEqual(onsets, 1)
        self.assertTrue(d.still_shaking)
        for i in range(200, 400):
            self.assertFalse(d.update(i * .03, ((-1)**i * 1600, 0, 9810), (1, 0, 0),
                                      own_motion=True, reaction_motion=True))
        self.assertFalse(d.still_shaking)

    def test_short_shake_recovers_without_renewal_after_quiet_or_own_noise(self):
        for noise in (False, True):
            with self.subTest(noise=noise):
                self.s.shake_detector.reset()
                self.s.brain.start(0)
                self.s.moteur.shakes.clear()
                self.s.moteur.groggy = 0
                self.s.moteur.pending.clear()
                self.s.moteur.cooldowns.clear()
                self.s.moteur.groggy_times.clear()
                self.s.moteur.active = None
                self.s._moteur_build = None
                self.s.companion_busy_until = self.s._shake_hold_until = 0
                self.s.motion.halt(self.c)
                self.s.motion.body_until = -float('inf')
                self.s._companion_body_until = self.s._shake_motion_until = 0
                reactions = []
                original = self.s._play_fast_reaction
                def play(kind, client, now, **kw):
                    result = original(kind, client, now, **kw)
                    if result:
                        reactions.append(kind)
                    return result
                with self.synchronous_reactions(), patch.object(self.s, '_play_fast_reaction', side_effect=play):
                    for i in range(300):
                        now = 10 + i * .03
                        shaking = 10 <= i < 20
                        x = (-1)**i * (18000 if shaking else 1600 if noise and i >= 20 else 0)
                        spin = 5 if shaking else 1 if noise and i >= 20 else 0
                        self.feed_sample(dict(t=now, a=[x, 0, 9810], g=[spin, 0, 0],
                                              s=0x308, lw=0, rw=0), through_state=True)
                        with patch('cozmonaute.robot.time.monotonic', return_value=now):
                            self.s._brain_tick(now)
                # Single hard shake: one annoyed reaction, no renewal from
                # quiet/own noise; groggy aftermath needs repeated shakes.
                self.assertEqual(reactions, ['robot_annoyed'])
                self.assertFalse(self.s.shake_detector.shaking_now)

    def test_moving_touch_is_cancelled_by_shake_with_normal_onset_delay(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimHead, AnimLift
        clip = PreprocessedClip({0: [AnimHead(duration_ms=800, angle_deg=20),
                                    AnimLift(duration_ms=800, height_mm=40)], 800: []})
        self.c.robot_status = 0x300
        self.s.state_at = 10
        with patch('cozmonaute.robot.time.monotonic', return_value=10), \
                patch.object(self.s, '_build_expression_clip', return_value=clip):
            self.assertTrue(self.s._try_play_companion_clip('rea:ravi', None, self.s.brain_generation,
                                                           self.c, False, 'touch_happy'))
        self.assertGreater(self.s._companion_body_until, 10.8)
        self.assertTrue(any(type(p).__name__ == 'AnimHead' for ps in self.played[-1].keyframes.values() for p in ps))
        cancels_before = self.c.commands.count(('cancel',))
        for i in range(20):
            now = 10 + i * .03
            shaking = i >= 3
            self.feed_sample(dict(t=now, a=[(-1)**i * 18000 if shaking else 0, 0, 9810],
                                  g=[5 if shaking else 0, 0, 0], s=0x300, lw=0, rw=0), through_state=True)
        self.assertEqual(len(self.s.robot_shake_times), 1)
        self.assertLessEqual(self.s.robot_shake_times[0] - 10.09, .4)
        self.assertGreater(self.c.commands.count(('cancel',)), cancels_before)
        self.assertEqual(self.s.motion.origin, 'secousse')

    def test_non_body_startles_and_cube_game_wake_never_move_motors(self):
        for situation in ('cube_startle', 'startle', 'game_wake'):
            with self.subTest(situation=situation):
                if situation == 'game_wake':
                    self.s.game, self.s.game_name = ReveilleMoiGame(), 'reveille_moi'
                    self.s.game.start(7, 10, 'enfant')
                    self.s.game.drain_actions()
                    self.s.game.gesture(7, 'secoue', 10)
                self.s.state_at = 10
                self.c.robot_status = 0x8 | 0x20 | 0x4000
                with patch('cozmonaute.robot.time.monotonic', return_value=10):
                    if situation == 'game_wake':
                        self.s._dispatch_game_actions(10)
                    else:
                        self.s._companion_react(situation, self.c, 10)
                names = {type(p).__name__ for ps in self.played[-1].keyframes.values() for p in ps}
                self.assertFalse(names & {'AnimHead', 'AnimLift', 'AnimBody', 'AnimTreads', 'DriveWheels'})
                self.assertIsNone(self.s.motion.active)

    def test_session_migration_keeps_body_shake_allowance_monitored(self):
        self.assertTrue(self.s.motion.migration)
        self.s.state_at = 10
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
            lease = self.s.motion.active
            self.assertFalse(lease.migration)
            self.c.robot_status |= 0x20
            self.s.motion.state_updated()
            self.assertEqual(lease.stopped_by, 'body_unsafe')
            self.assertFalse(self.s._play_fast_reaction('robot_shaken', self.c, 10))
        self.assertIn(('stop',), self.c.commands)

    def test_explicit_commands_end_shake_lease_and_manual_drive_is_accepted(self):
        for action, data in (('drive', {'left': 20, 'right': 20}),
                             ('head', {'degrees': 10}), ('volume', {'percent': 30})):
            with self.subTest(action=action):
                self.s.brain.start(0)
                self.s.state_at = 10
                self.c.robot_status = 0x300
                with patch('cozmonaute.robot.time.monotonic', return_value=10):
                    self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
                    lease = self.s.motion.active
                    self.s.command(action, data)
                self.assertFalse(lease.active)
                self.assertNotEqual(self.s.motion.origin, 'secousse')
                if action == 'drive':
                    self.assertIn(('drive', 20, 20), self.c.commands)
                self.s.motion.halt(self.c)

    def test_handling_uses_strict_prepared_tracks_only_while_held(self):
        with patch('cozmonaute.robot.time.monotonic', return_value=25):
            self.s.state_at = 25
            for situation in ('picked_up', 'held'):
                self.s._companion_react(situation, self.c, 25)
                self.assertEqual(self.s.motion.origin, 'secousse')
                names = {type(p).__name__ for packets in self.played[-1].keyframes.values() for p in packets}
                self.assertTrue({'AnimHead', 'AnimLift', 'DisplayImage'} <= names)
            self.c.robot_status = 0x300
            self.assertFalse(self.s._play_fast_reaction('held', self.c, 25))
            self.s.command('stop', {})
            self.assertIsNone(self.s.motion.active)

    def test_own_wheels_head_lift_and_animation_inhibit_but_held_does_not(self):
        for moving in ('wheels', 'head', 'lift', 'animation'):
            with self.subTest(moving=moving):
                self.s.shake_detector.reset()
                self.c.robot_status = 0x300
                self.s.motion.body_until = -float('inf')
                self.c.set_lift_height = lambda value: None
                with patch('cozmonaute.robot.time.monotonic', return_value=10):
                    self.s.state_at = 10
                    if moving == 'wheels':
                        self.assertTrue(self.s.motion.wheels('interface', self.c, 10, 10))
                    elif moving == 'head':
                        self.s.motion.head('interface', self.c, .3)
                    elif moving == 'lift':
                        self.s.motion.lift('interface', self.c, 40)
                    else:
                        from pycozmo.anim import PreprocessedClip
                        from pycozmo.protocol_encoder import AnimHead
                        clip = PreprocessedClip({0: [AnimHead(duration_ms=400, angle_deg=10)], 400: []})
                        self.s.motion.play_clip('compagnon', self.c, clip)
                self.played.clear()
                for i, x in enumerate((0, 30000, -30000, 30000, -30000, 30000)):
                    now = 10 + i * .03
                    self.c.accel = SimpleNamespace(x=x, y=0, z=9810)
                    self.c.gyro = SimpleNamespace(x=4, y=0, z=0)
                    self.c.robot_status = 0x8 | (0x100 if moving == 'head' else
                                                 0x200 if moving == 'lift' else 0x300)
                    self.s.state_at = now
                    with patch('cozmonaute.robot.time.monotonic', return_value=now):
                        self.s._detect_robot_shake(self.c, now)
                self.assertEqual(self.played, [])
                with patch('cozmonaute.robot.time.monotonic', return_value=10.2):
                    self.s.motion.halt(self.c)

    def test_in_position_ends_head_and_lift_exclusion_early(self):
        for kind, flag in (('head', 0x200), ('lift', 0x100), ('lift_speed', 0x100)):
            with self.subTest(kind=kind):
                self.s.motion.position_moves.clear()
                self.c.set_lift_height = lambda value: None
                self.c.move_lift = lambda value: None
                self.c.robot_status = 0x300
                with patch('cozmonaute.robot.time.monotonic', return_value=10):
                    self.s.state_at = 10
                    getattr(self.s.motion, kind)('interface', self.c, .1)
                # Do not trust the in-position bit from before the command.
                self.assertTrue(self.s.motion.own_body_motion(self.c, 10.01))
                self.c.robot_status &= ~flag
                self.assertTrue(self.s.motion.own_body_motion(self.c, 10.06))
                self.c.robot_status |= flag
                self.assertFalse(self.s.motion.own_body_motion(self.c, 10.09))

    def test_face_following_nudges_do_not_hide_a_table_shake(self):
        if True:
            for i in range(50):
                now = 10 + i * .03
                with patch('cozmonaute.robot.time.monotonic', return_value=now):
                    self.s.state_at = now
                    self.c.robot_status = 0x300
                    if i % 12 == 0:
                        self.s.motion.head('compagnon', self.c, .05)
                    self.c.accel = SimpleNamespace(x=(-1)**i * 30000 if i >= 12 else 0, y=0, z=9810)
                    self.c.gyro = SimpleNamespace(x=4 if i >= 12 else 0, y=0, z=0)
                    self.s._detect_robot_shake(self.c, now)
        self.assertEqual(len(self.s.robot_shake_times), 1)
        self.assertLess(self.s.robot_shake_times[0], 10.6)
        messages = [r['message'] for r in self.s.event_journal.records()]
        self.assertTrue(any('shake/' in m for m in messages), messages[-8:])

    def test_wheel_stop_has_a_short_settle_interval(self):
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            self.c.robot_status = 0x300
            self.s.state_at = 10
            self.s.motion.wheels('interface', self.c, 10, 10)
            self.s.motion.wheels('interface', self.c, 0, 0)
        self.assertTrue(self.s.motion.own_body_motion(self.c, 10.1))
        self.assertFalse(self.s.motion.own_body_motion(self.c, 10.3))

    def test_cache_waits_for_wake_and_prepares_another_stage_lazily(self):
        from cozmonaute import vocalizations
        original = vocalizations.synthesize
        waiting = threading.Event()
        stop = self.s._fast_reaction_stop
        original_wait = stop.wait
        def wait(timeout):
            waiting.set()
            return original_wait(timeout)
        self.s.closed.clear()
        self.s.lifecycle = 'waking'
        try:
            with patch.object(stop, 'wait', side_effect=wait), \
                    patch('cozmonaute.robot.vocalizations.synthesize', wraps=original) as synth:
                self.s._warm_fast_reactions(self.c, self.s.connection_generation)
                worker = self.s._fast_reaction_worker
                self.assertTrue(waiting.wait(2))
                synth.assert_not_called()
                with self.s.lock:
                    self.s.lifecycle = 'awake'
                self.assertTrue(wait_until(lambda: len(self.s._fast_reaction_cache) == 5, 5))
                self.assertEqual([call.kwargs['stage'] for call in synth.call_args_list], ['enfant'] * 3)
                with self.s.lock:
                    self.s.life['stade'] = 'adulte'
                self.assertTrue(wait_until(lambda: set(self.s._fast_reaction_cache) == {
                    ('adulte', self.s.voice_personality, kind) for kind in ('startle', 'dizzy', 'annoyed', 'groggy', 'groggy_strong')}, 5))
                self.assertEqual([call.kwargs['stage'] for call in synth.call_args_list],
                                 ['enfant'] * 3 + ['adulte'] * 3)
                self.assertIs(self.s._fast_reaction_worker, worker)
                self.s._stop_fast_reactions()
                self.assertFalse(worker.is_alive())
        finally:
            self.s.closed.set()
            self.s._stop_fast_reactions()

    def test_disconnect_cancels_and_joins_a_build_in_progress(self):
        self._check_worker_joined(self.s._disconnect_now)

    def test_personality_change_discards_old_build_and_rewarms_current_voice(self):
        from cozmonaute import vocalizations
        old = self.s.voice_personality
        new = vocalizations.Personality(510, 1.1)
        building, release = threading.Event(), threading.Event()
        original = vocalizations.synthesize
        def synthesize(*args, **kwargs):
            if kwargs['personality'] == old:
                building.set()
                self.assertTrue(release.wait(5))
            return original(*args, **kwargs)
        self.s.closed.clear()
        try:
            with patch('cozmonaute.robot.vocalizations.synthesize', side_effect=synthesize) as synth:
                self.s._warm_fast_reactions(self.c, self.s.connection_generation)
                self.assertTrue(building.wait(2))
                with self.s.lock:
                    self.s._fast_reaction_cache[('enfant', old, 'startle')] = (
                        shake_reaction('startle'), shake_reaction('startle'), ())
                    self.s.voice_personality = new
                    self.s.state_at = 10
                    with patch('cozmonaute.robot.time.monotonic', return_value=10):
                        self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
                    self.assertIs(self.played[-1], self.s._fast_reaction_fallback)
                self.assertEqual(synth.call_count, 1)
                release.set()
                self.assertTrue(wait_until(lambda: set(self.s._fast_reaction_cache) == {
                    ('enfant', new, kind) for kind in ('startle', 'dizzy', 'annoyed', 'groggy', 'groggy_strong')}, 5))
                self.assertEqual([call.kwargs['personality'] for call in synth.call_args_list], [old] + [new] * 3)
                with patch('cozmonaute.robot.time.monotonic', return_value=10):
                    self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
                self.assertIs(self.played[-1], self.s._fast_reaction_cache[('enfant', new, 'startle')][1])
        finally:
            release.set()
            self.s.closed.set()
            self.s._stop_fast_reactions()

    def test_close_cancels_and_joins_a_build_in_progress(self):
        self.s.state_at = None
        self._check_worker_joined(self.s.close)

    def _check_worker_joined(self, close):
        from cozmonaute import vocalizations
        original = vocalizations.synthesize
        building, release, disconnected = threading.Event(), threading.Event(), threading.Event()
        def synthesize(*args, **kwargs):
            building.set()
            self.assertTrue(release.wait(5))
            return original(*args, **kwargs)
        def disconnect():
            close()
            disconnected.set()
        self.s.closed.clear()
        try:
            with patch('cozmonaute.robot.vocalizations.synthesize', side_effect=synthesize) as synth:
                self.s._warm_fast_reactions(self.c, self.s.connection_generation)
                worker = self.s._fast_reaction_worker
                self.assertTrue(building.wait(2))
                closer = threading.Thread(target=disconnect)
                closer.start()
                self.assertTrue(self.s._fast_reaction_stop.wait(2))
                self.assertFalse(disconnected.is_set())
                release.set()
                closer.join(5)
                self.assertTrue(disconnected.is_set())
                self.assertFalse(worker.is_alive())
                self.assertEqual(synth.call_count, 1)
                self.assertEqual(self.s._fast_reaction_cache, {})
                # A late memory refresh cannot start work after teardown.
                self.s._warm_fast_reactions(self.c, self.s.connection_generation)
                self.assertIsNone(self.s._fast_reaction_worker)
        finally:
            release.set()
            self.s.closed.set()

    def test_stop_during_gate_does_not_send_the_immediate_face(self):
        self.s.state_at = 10
        with patch.object(self.s.motion, 'play_clip', side_effect=lambda *a: self.s.command('stop', {})), \
                patch('cozmonaute.robot.time.monotonic', return_value=10):
            self.assertFalse(self.s._play_fast_reaction('robot_shaken', self.c, 10))
        self.assertEqual(self.c.conn.sent, [])

    def test_detection_to_first_packet_with_fake_clock_and_client(self):
        clock = [10.0]
        sends = []
        self.s.state_at = clock[0]
        self.s._fast_reaction_cache[('enfant', self.s.voice_personality, 'startle')] = (
            shake_reaction('startle'), shake_reaction('startle'), ())
        def cancel():
            clock[0] += .002
        def send(packet):
            sends.append((clock[0], packet))
        self.c.cancel_anim = cancel
        self.c.conn.send = send
        with patch('cozmonaute.robot.time.monotonic', side_effect=lambda: clock[0]):
            for i, x in enumerate((0, 30000, -30000, 30000)):
                clock[0] = 10.0 + .03 * i
                self.s.state_at = clock[0]
                self.c.accel = SimpleNamespace(x=x, y=0, z=9810)
                self.c.gyro = SimpleNamespace(x=4 if i else 0, y=0, z=0)
                self.s._detect_robot_shake(self.c, clock[0])
        self.assertEqual(type(sends[0][1]).__name__, 'DisplayImage')
        self.assertAlmostEqual(sends[0][0] - 10.09, .002)
        self.assertTrue(any('first packet 2.0 ms' in r['message']
                            for r in self.s.event_journal.records()))
        self.s.command('stop', {})
        count = len(sends)
        self.assertFalse(self.s._play_fast_reaction('robot_shaken', self.c, 10.0))
        self.assertEqual(len(sends), count)


class MemoryOpeningTests(SessionFixture, unittest.TestCase):
    def test_disconnect_drains_the_final_needs_write_before_returning(self):
        self.born(days=4, stage='enfant')
        self.s.start_holidays()
        self.s.memoire.flush()
        queue = self.s.memoire._queue
        original_get = queue.get
        pause, blocked, release, finished = (threading.Event() for _ in range(4))
        def delayed_get():
            item = original_get()
            # Delay disk work before the memory's database lock is acquired.
            if item is not None and pause.is_set():
                blocked.set()
                self.assertTrue(release.wait(5))
            return item
        def disconnect():
            self.s._disconnect_now()
            finished.set()
        try:
            with patch.object(queue, 'get', side_effect=delayed_get):
                self.s.memoire.flush()
                with self.s.lock:
                    self.s.besoins.needs['jeu'] = .42
                pause.set()
                closer = threading.Thread(target=disconnect)
                closer.start()
                self.assertTrue(blocked.wait(2))
                self.assertFalse(finished.wait(.1))
                release.set()
                closer.join(2)
                self.assertTrue(finished.is_set())
            restored = self.new_session()
            self.assertEqual(restored.status()['besoins']['jeu']['valeur'], .42)
        finally:
            release.set()

    def test_holidays_and_close_save_needs_while_initial_view_refresh_is_blocked(self):
        self.born(days=4, stage='enfant')
        self.s._save_moods(force=True)
        self.s.memoire.flush()
        refreshing, release = threading.Event(), threading.Event()
        def refresh():
            refreshing.set()
            self.assertTrue(release.wait(5))
        self.s.memory_opening = True
        self.s.life_info = None
        try:
            with patch.object(self.s, '_refresh_memory_safely', side_effect=refresh):
                opener = threading.Thread(target=self.s._open_memory,
                                          args=(self.s.client, self.s.connection_generation))
                opener.start()
                self.assertTrue(refreshing.wait(2))
                self.assertIsNotNone(self.s.status()['vie'])
                with self.s.lock:
                    self.s.besoins.needs['jeu'] = .42
                self.s.start_holidays()
                expected = self.s.besoins.values()
                self.s._disconnect_now()
                self.s.close()
                release.set()
                opener.join(2)
                self.assertFalse(opener.is_alive())
            restored = self.new_session()
            self.assertEqual(restored.status()['besoins']['jeu']['valeur'], .42)
            self.assertEqual(restored.besoins.values(), expected)
            self.assertTrue(restored.status()['vie']['vacances'])
        finally:
            release.set()


if __name__ == '__main__':
    unittest.main()
