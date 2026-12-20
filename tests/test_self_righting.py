"""Bounded turtle recovery, without motors, sockets or original assets."""
import math
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pycozmo.anim import PreprocessedClip
from pycozmo.protocol_encoder import AnimBody, AnimHead
from cozmonaute.protection import Motion, MotionGate
from cozmonaute.self_righting import SelfRighting, SELF_RIGHT_CLIP, SELF_RIGHT_MAX_S
from support.docking import DockingFixture


def turtle_clip(duration=1200):
    return PreprocessedClip({0: [AnimHead(angle_deg=20, duration_ms=300),
                                AnimBody(speed=200, curvature_radius_mm=32767)],
                             duration: [AnimBody(speed=0, curvature_radius_mm=32767)]})


class SelfRightingPolicyTests(unittest.TestCase):
    def sample(self, controller, now, **overrides):
        values = dict(accel=[2000, 0, -9000], gyro=[0, 0, 0], pitch=math.pi,
                      permitted=True, wheels_still=True)
        values.update(overrides)
        return controller.update(now, **values)

    def test_requires_continuous_stillness_then_announces_before_attempt(self):
        controller = SelfRighting()
        for i in range(100):
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(self.sample(controller, 3), 'announce')
        self.assertIsNone(self.sample(controller, 3.3))
        self.assertEqual(self.sample(controller, 3.42), None)  # gap resets stillness
        for i in range(1, 102):
            action = self.sample(controller, 3.42 + i * .03)
        self.assertEqual(controller.phase, 'announcing')
        for i in range(102, 116):
            action = self.sample(controller, 3.42 + i * .03)
        self.assertEqual(action, 'attempt')

    def test_held_gyro_and_acceleration_noise_never_qualify(self):
        for kind in ('gyro', 'accel', 'missing', 'pitch'):
            controller = SelfRighting()
            for i in range(1000):
                overrides = {'gyro': [.2 if i % 4 == 0 else 0, 0, 0]} if kind == 'gyro' else (
                    {'accel': [2000 + (200 if i % 2 else -200), 0, -9000]} if kind == 'accel' else
                    {'gyro': None} if kind == 'missing' else {'pitch': .2})
                self.assertIsNone(self.sample(controller, i * .03, **overrides), kind)

    def test_upright_uses_three_distinct_samples_then_cancels(self):
        controller = SelfRighting()
        controller.started()
        self.assertIsNone(self.sample(controller, 0, accel=[0, 0, 8000]))
        self.assertIsNone(self.sample(controller, 0, accel=[0, 0, 8000]))
        self.assertIsNone(self.sample(controller, .03, accel=[0, 0, 8000]))
        self.assertEqual(self.sample(controller, .06, accel=[0, 0, 8000]), 'cancel')
        self.assertEqual(controller.attempts, 0)

    def test_interrupted_before_any_attempt_tries_after_lying_still(self):
        controller = SelfRighting()
        controller.interrupt()
        self.assertEqual(controller.phase, 'help')
        for i in range(190):                       # about 5.7 s of stillness: not enough yet
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(controller.phase, 'help')
        actions = [self.sample(controller, i * .03) for i in range(190, 260)]
        self.assertIn('announce', actions, 'lying still for 6 s earns a new announcement and attempt')
        # Being handled in between starts the wait again.
        controller = SelfRighting()
        controller.interrupt()
        for i in range(150):
            self.sample(controller, i * .03)
        self.sample(controller, 4.6, gyro=[.5, 0, 0])
        for i in range(1, 150):
            self.assertIsNone(self.sample(controller, 4.6 + i * .03))
        self.assertEqual(controller.phase, 'help')

    def test_two_failures_help_and_no_retry_before_upright(self):
        controller = SelfRighting()
        controller.started()
        self.assertIsNone(controller.finished())
        controller.started()
        self.assertEqual(controller.finished(), 'help')
        for i in range(300):
            self.assertIsNone(self.sample(controller, i * .03))
        self.assertEqual(controller.attempts, 2)
        for i in range(3):
            self.sample(controller, 9.03 + i * .03, accel=[0, 0, 10000])
        self.assertEqual(controller.attempts, 0)


class SelfRightingGateTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.state = dict(connected=True, state_at=self.now, falling=False,
                          picked_up=True, upside_down=True, cliff=True,
                          self_right_permitted=True, battery_critical=False, companion_wheels=True)
        self.client = Mock()
        self.gate = MotionGate(self.client, state=lambda: self.state, clock=lambda: self.now,
                               migration=True)
        self.clip = self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, turtle_clip())

    def test_the_real_clip_length_is_accepted_and_longer_ones_are_not(self):
        # Measured on the original clip: 12.54 s long, wheels rolling from 6.9 s on.
        real = PreprocessedClip({6864: [AnimBody(speed=200, curvature_radius_mm=32767)],
                                 12540: [AnimBody(speed=0, curvature_radius_mm=32767)]})
        self.assertIs(self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, real), real)
        too_long = PreprocessedClip({6864: [AnimBody(speed=200, curvature_radius_mm=32767)],
                                     SELF_RIGHT_MAX_S * 1000 + 1: [AnimBody(speed=0, curvature_radius_mm=32767)]})
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, too_long)

    def test_only_prepared_original_clip_gets_exception(self):
        for move in (Motion(left=20, right=20), Motion('head', value=.1),
                     Motion('animation', value=turtle_clip())):
            self.assertFalse(self.gate.request('redressement', move))
        self.assertEqual(self.gate.request('compagnon', Motion('animation', value=self.clip)).code, 'body_unsafe')
        lease = self.gate.play_clip('redressement', self.client, self.clip)
        self.assertTrue(lease)
        self.assertFalse(lease.migration)
        self.client.play_anim_ppclip.assert_called_once_with(self.clip, supervised=True)
        self.now += .7
        self.state['state_at'] = self.now
        self.gate.tick()
        self.assertTrue(lease.active)  # fixed clip deadline, not the wheel lease
        self.now = lease.deadline_at
        self.state['state_at'] = self.now
        self.gate.tick()
        self.assertFalse(lease.active)
        self.client.cancel_anim.assert_called()
        self.client.stop_all_motors.assert_called()

    def test_refusals_and_independent_monitor_revoke(self):
        for key, value in (('connected', False), ('falling', True), ('battery_critical', True),
                           ('self_right_permitted', False), ('state_at', 9), ('companion_wheels', False)):
            with self.subTest(key=key):
                original = self.state[key]
                self.state[key] = value
                self.assertFalse(self.gate.play_clip('redressement', self.client, self.clip))
                self.state[key] = original
                lease = self.gate.play_clip('redressement', self.client, self.clip)
                self.assertTrue(lease)
                self.state[key] = value
                self.gate.tick()
                self.assertFalse(lease.active)
                self.state[key] = original
        lease = self.gate.play_clip('redressement', self.client, self.clip)
        self.gate.stop()
        self.assertFalse(lease.active)
        self.assertFalse(self.gate.play_clip('redressement', self.client, self.clip))

    def test_other_names_missing_treads_and_unbounded_clips_refused(self):
        for name in ('anim_reacttocliff_turtleroll_01', 'anim_reacttocliff_turtleroll_03', 'other'):
            with self.assertRaises(ValueError):
                self.gate.prepare_self_right_clip(name, turtle_clip())
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, PreprocessedClip({0: [AnimHead()]}))
        with self.assertRaises(ValueError):
            self.gate.prepare_self_right_clip(SELF_RIGHT_CLIP, turtle_clip(SELF_RIGHT_MAX_S * 1000))

    def test_missing_wheel_consent_refuses_the_exception(self):
        del self.state['companion_wheels']
        self.assertEqual(self.gate.play_clip('redressement', self.client, self.clip).code,
                         'wheels_disabled')


class SelfRightingSessionTests(DockingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.session.close)
        self.session.motion.close()
        self.session.motion.clock = lambda: self.now
        # Lying on its back also sets the firmware's picked-up bit in the capture.
        self.client.robot_status = 0x4318
        self.client.accel = SimpleNamespace(x=2000, y=0, z=-9000)
        self.client.gyro = SimpleNamespace(x=0, y=0, z=0)
        self.client.pose_pitch = SimpleNamespace(radians=math.pi)
        self.played_phases = []
        self.client.play_anim_ppclip = Mock(side_effect=lambda clip, **_:
            self.played_phases.append((self.session.self_righting.phase, clip)))
        self.session.brain.start(self.now)
        self.catalog = Mock()
        self.catalog.clip.return_value = turtle_clip()
        self.catalog_patch = patch.object(self.session.media, 'originals', return_value=self.catalog)
        self.catalog_patch.start()
        self.addCleanup(self.catalog_patch.stop)

    def samples(self, count, *, wait_preparation=True):
        for _ in range(count):
            self.now += .03
            self.session.state_at = self.now
            self.session._self_right_tick(self.now)
            self.session.motion.tick()
            prepared = self.session._self_right_preparation
            if wait_preparation and prepared is not None:
                self.assertTrue(prepared['done'].wait(5))

    def attempt(self):
        self.samples(118)
        self.assertTrue(self.session.self_righting.active)
        self.assertEqual(self.session.motion.origin, 'redressement')

    def watchdog_samples(self, count):
        """Feed real callbacks and one complete watchdog iteration per state."""
        for _ in range(count):
            self.now += .03
            self.session._on_state(self.client)
            with patch.object(self.session.closed, 'wait', side_effect=(False, True)):
                self.session._watchdog()
            self.assertEqual(self.session.companion_errors, 0)
            prepared = self.session._self_right_preparation
            if prepared is not None:
                self.assertTrue(prepared['done'].wait(5))

    def assert_help_signal(self):
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.assertEqual(self.session.brain.reason, 'Turn me over please!')
        clip = self.session._self_right_help_clip
        self.assertIsNotNone(clip)
        self.assertTrue(any(call.args[0] is clip for call in self.client.play_anim_ppclip.call_args_list))
        self.assertEqual([played for phase, played in self.played_phases if phase == 'help'], [clip])
        names = {type(p).__name__ for packets in clip.keyframes.values() for p in packets}
        self.assertEqual(names, {'DisplayImage', 'OutputAudio'})
        self.assertLessEqual(max(clip.keyframes), 500)

    def test_still_back_plays_original_with_treads_and_upright_cancels_immediately(self):
        self.attempt()
        self.catalog.clip.assert_called_once_with(SELF_RIGHT_CLIP, motion=True, sound=False)
        self.assertEqual(self.session.self_righting.attempts, 1)
        self.client.accel.z = 10000
        self.samples(3)
        self.assertIsNone(self.session.motion.active)
        self.assertEqual(self.client.commands[-2:], [('cancel',), ('stop',)])
        self.assertEqual(self.session.self_righting.attempts, 0)

    def test_missing_originals_only_ask_help(self):
        self.catalog.has.return_value = False
        self.watchdog_samples(200)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.assertEqual(self.session.self_righting.attempts, 0)
        self.assert_help_signal()
        self.assertFalse(any(c[0] == 'drive' and any(c[1:]) for c in self.client.commands))

    def test_failed_preparation_is_retried_after_upright_and_resources_become_available(self):
        self.catalog.clip.side_effect = ValueError('transient decode failure')
        self.watchdog_samples(200)
        self.assert_help_signal()
        failed = self.session._self_right_preparation
        self.assertIsNone(failed['assets'])
        self.client.accel.z = 10000
        self.client.pose_pitch.radians = 0
        self.samples(2)
        self.assertIs(self.session._self_right_preparation, failed)
        self.samples(1)
        self.assertIsNone(self.session._self_right_preparation)
        self.catalog.clip.side_effect = None
        self.client.accel.z = -9000
        self.client.pose_pitch.radians = math.pi
        self.attempt()
        self.assertEqual(self.catalog.clip.call_count, 2)

    def test_slow_catalog_does_not_block_states_or_repeat_announcement(self):
        loading, release = threading.Event(), threading.Event()
        def slow_clip(*args, **kwargs):
            loading.set()
            if not release.wait(5):
                raise TimeoutError('test did not release asset worker')
            return turtle_clip()
        self.catalog.clip.side_effect = slow_clip
        try:
            self.samples(103, wait_preparation=False)
            self.assertTrue(loading.wait(5))
            still_since = self.session.self_righting.still_since
            # Telemetry keeps arriving for longer than the 100 ms gap limit
            # while the catalog is blocked, with no animation or motor start.
            with self.session.lock:
                self.samples(15, wait_preparation=False)
            self.assertEqual(self.session.self_righting.still_since, still_since)
            self.assertIsNone(self.session.self_righting.announced_at)
            self.client.play_anim_ppclip.assert_not_called()
        finally:
            release.set()
            self.assertTrue(self.session._self_right_preparation['done'].wait(5))
        self.samples(1)
        self.assertIsNotNone(self.session.self_righting.announced_at)
        self.assertFalse(self.session.self_righting.active)
        self.samples(14)
        self.assertTrue(self.session.self_righting.active)
        self.catalog.clip.assert_called_once()

    def test_stop_while_catalog_is_loading_never_starts_prepared_clip(self):
        prepared = {'done': threading.Event(), 'assets': (turtle_clip(), turtle_clip())}
        self.session._self_right_preparation = prepared
        self.samples(103, wait_preparation=False)
        self.session.command('stop', {})
        prepared['done'].set()
        self.session.command('resume', {})
        self.session.brain.start(self.now)
        self.samples(150)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.client.play_anim_ppclip.assert_not_called()

    def test_wheels_disabled_asks_help_without_attempt_or_asset_loading(self):
        self.session.companion_wheels = False
        self.watchdog_samples(200)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.assertEqual(self.session.self_righting.attempts, 0)
        self.assertIsNone(self.session.motion.active)
        self.catalog.clip.assert_not_called()
        self.assert_help_signal()

    def test_disabling_wheels_revokes_active_lease_without_state_callback(self):
        self.attempt()
        lease = self.session.self_right_lease
        self.session.companion_wheels = False
        self.session.motion.tick()
        self.assertFalse(lease.active)
        self.assertEqual(lease.stopped_by, 'wheels_disabled')
        self.samples(1)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.session.companion_wheels = True
        self.samples(150)
        self.assertEqual(self.session.self_righting.attempts, 1)

    def test_existing_activity_and_false_edge_do_not_interrupt_recovery(self):
        self.client.robot_status = 0x4310  # no picked-up bit, but inverted cliff flag
        self.session.searching = self.session.search_wheels_active = True
        self.session.explore = object()
        self.session.face_follow_until = self.now + 30
        self.attempt()
        self.assertFalse(self.session.searching)
        self.assertIsNone(self.session.explore)
        self.assertEqual(self.session.face_follow_until, 0)
        self.session._edge_tick(self.now)
        self.assertIsNone(self.session.cliff_retreat)
        self.assertFalse(self.session.table.edges)
        self.assertEqual(self.session.motion.origin, 'redressement')
        self.session._companion_react('cube_startle', self.client, self.now)
        self.assertEqual(self.session.motion.origin, 'redressement')

    def test_gate_requires_completed_stillness_and_announcement_before_start(self):
        clip = self.session.motion.prepare_self_right_clip(SELF_RIGHT_CLIP, turtle_clip())
        self.assertFalse(self.session.motion.play_clip('redressement', self.client, clip))
        self.samples(103)
        self.assertEqual(self.session.self_righting.phase, 'announcing')
        self.assertFalse(self.session.motion.play_clip('redressement', self.client,
                                                      self.session.motion._self_right_clip))
        self.samples(15)
        self.assertTrue(self.session.self_righting.active)

    def test_stop_during_announcement_prevents_attempt_even_after_resume(self):
        self.samples(103)
        self.assertEqual(self.session.self_righting.phase, 'announcing')
        self.session.command('stop', {})
        self.session.command('resume', {})
        self.session.brain.start(self.now)
        self.samples(150)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.assertEqual(self.session.self_righting.attempts, 0)
        self.assertIsNone(self.session.motion.active)

    def test_refusals_no_attempt_and_noisy_hand_never_qualifies(self):
        for kind in ('off', 'stop', 'battery', 'falling', 'link', 'gyro'):
            with self.subTest(kind=kind):
                attrs = dict(off=(self.session.brain, 'enabled', False),
                    stop=(self.session, 'companion_wanted', False),
                    battery=(self.client, 'battery_voltage', 3.2),
                    falling=(self.client, 'robot_status', 0x20),
                    link=(self.client.conn, 'state', 0),
                    gyro=(self.client.gyro, 'x', .2))
                obj, key, value = attrs[kind]
                with patch.object(obj, key, value):
                    self.samples(150)
                self.assertFalse(self.session.self_righting.active)
                self.assertEqual(self.session.self_righting.attempts, 0)

    def test_stop_link_falling_and_battery_interrupt_and_block_retry(self):
        for kind in ('stop', 'link', 'falling', 'battery'):
            with self.subTest(kind=kind):
                self.attempt()
                if kind == 'stop':
                    self.session.command('stop', {})
                elif kind == 'link':
                    self.client.conn.state = 0
                elif kind == 'falling':
                    self.client.robot_status |= 0x20
                else:
                    self.client.battery_voltage = 3.2
                self.samples(1)
                self.assertIsNone(self.session.motion.active)
                self.assertEqual(self.session.self_righting.phase, 'help')
                self.client.conn.state = 3
                self.client.robot_status = 0x4000
                self.client.gyro.x = 0
                self.client.battery_voltage = 4
                self.session.command('resume', {})
                self.session.brain.start(self.now)
                self.samples(150)
                self.assertEqual(self.session.self_righting.phase, 'help')
                self.client.accel.z = 10000
                self.samples(3)
                self.client.accel.z = -9000

    def test_two_timed_out_attempts_ask_help_and_cannot_restart(self):
        self.watchdog_samples(500)
        self.assertEqual(self.session.self_righting.attempts, 2)
        self.assertEqual(self.session.self_righting.phase, 'help')
        self.assert_help_signal()
        self.samples(200)
        self.assertEqual(self.session.self_righting.attempts, 2)

    def test_noisy_hand_keeps_brain_and_nonmotor_help_running_without_attempt(self):
        self.client.gyro.x = .2
        with patch.object(self.session, '_brain_tick', wraps=self.session._brain_tick) as tick:
            self.watchdog_samples(350)
            self.assertGreaterEqual(tick.call_count, 350)
        self.assertEqual(self.session.self_righting.attempts, 0)
        self.assertIsNone(self.session.motion.active)
        clips = [call.args[0] for call in self.client.play_anim_ppclip.call_args_list]
        self.assertGreaterEqual(len(clips), 1)  # stuck reminder, non-motor help clip only
        self.assertTrue(all(clip is self.session._self_right_help_clip for clip in clips))

    def test_orientation_and_blockers_truthful_under_stop(self):
        self.session.command('stop', {}, _stop_source='gesture')
        self.session.self_right_back = False
        self.session.companion_orientation = 'upright'
        self.samples(3)
        self.assertEqual(self.session.companion_orientation, 'on_back')
        status = self.session.status()
        blockers = status['companion']['redressement']['blockers']
        self.assertTrue(blockers, status['companion']['redressement'])

    def test_stop_source_is_journaled(self):
        self.session.command('stop', {}, _stop_source='gesture')
        messages = [r['message'] for r in self.session.event_journal.records()]
        self.assertTrue(any('source: gesture' in m or 'source : gesture' in m for m in messages), messages)

    def test_stop_suppresses_help_display_and_sound(self):
        self.session.command('stop', {})
        self.session.companion_wheels = False
        self.watchdog_samples(200)
        self.client.play_anim_ppclip.assert_not_called()

    def test_help_repeats_at_stuck_interval_without_restarting_attempt(self):
        self.session.companion_wheels = False
        self.watchdog_samples(200)
        self.assert_help_signal()
        self.watchdog_samples(100)
        clip = self.session._self_right_help_clip
        self.assertEqual([played for phase, played in self.played_phases if phase == 'help'],
                         [clip, clip])
        self.assertEqual(self.session.self_righting.attempts, 0)
        self.assertIsNone(self.session.motion.active)


class StillGyroCalibrationTests(unittest.TestCase):
    def test_measured_on_back_gyro_noise_still_qualifies(self):
        # Real robot, lying still on his back, 2026-12-18: gyro noise to 0.087.
        controller = SelfRighting()
        actions = []
        for i in range(140):
            gyro = [.11 if i % 3 == 0 else .015, .02, 0]
            actions.append(controller.update(i * .03, accel=[2951, 372, -8735],
                                             gyro=gyro, pitch=2.902, permitted=True))
        self.assertIn('announce', actions)

    def test_above_calibrated_gyro_never_qualifies(self):
        controller = SelfRighting()
        for i in range(300):
            self.assertIsNone(controller.update(i * .03, accel=[2951, 372, -8735],
                                                gyro=[.13, 0, 0], pitch=2.902, permitted=True))
