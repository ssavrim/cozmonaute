"""Shake story: complete IMU/session replay through the single engine, without sockets."""
from dataclasses import replace
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute import gaze_decisions
from cozmonaute.reactive_face import ReactiveFace
from cozmonaute.pycozmo_ext.anim_controller import AnimationController
from cozmonaute.protocol_client import ProtocolClient as Client
from pycozmo.protocol_encoder import DisplayImage
from integration import test_shake_detector as recorded


class StorySessionTests(recorded.SessionFixture, unittest.TestCase):
    synchronous_reactions = recorded.ShakeSessionTests.synchronous_reactions
    feed_sample = recorded.ShakeSessionTests.feed_sample

    def setUp(self):
        super().setUp()
        self.born(stage='enfant')
        self.c = self.s.client
        self.c.enable_animations = lambda enabled: None
        self.played = []
        self.c.play_anim_ppclip = self.played.append
        self.s.brain.start(0)
        self.s.moteur.clock = lambda: time.monotonic()
        self.s.moteur.background = lambda *a, **k: None
        self.s.companion_wheels = False
        # Replays exercise expression arbitration; voice waveform is checked in
        # the prepared-cache tests, without synthesizing unrelated idle babble.
        self.s.vocalizations_enabled = False

    def replay(self, *, progress=None, samples):
        """Run synthetic transport flags through the real decisions and clips."""
        onsets, reactions, decisions = [], [], []
        play, react = self.s._try_play_companion_clip, self.s._companion_react
        def fast(name, phrase, generation, client, urgent, situation, **kw):
            accepted = play(name, phrase, generation, client, urgent, situation, **kw)
            if accepted is True:
                reactions.append((round(clock[0], 3), situation))
            return accepted
        def decision(kind, client, now=None, **kw):
            decisions.append((round(now, 3), kind))
            return react(kind, client, now, **kw)
        clock, own = [0.0], [None]
        own_motion = self.s.motion.own_body_motion
        def measured_motion(client, now):
            return own_motion(client, now) if own[0] is None else own[0]
        with self.synchronous_reactions(), patch.object(self.s, '_try_play_companion_clip', new=fast), \
                patch.object(self.s, '_companion_react', new=decision), \
                patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]), \
                patch.object(self.s.motion, 'own_body_motion', new=measured_motion):
            for index, sample in enumerate(samples):
                now, previous = sample['t'], self.s.shake_detector.last_shake
                if progress and index % 1000 == 0:
                    progress(now)
                clock[0] = now
                own[0] = sample.get('own')
                if 'own' in sample:
                    self.s._companion_body_until = now + .001 if sample['comp'] else 0
                    self.s._shake_motion_until = now + .001 if sample['shk'] else 0
                self.c.accel = SimpleNamespace(**dict(zip(('x', 'y', 'z'), sample['a'])))
                self.c.gyro = SimpleNamespace(**dict(zip(('x', 'y', 'z'), sample['g'])))
                self.c.robot_status = sample['s']
                self.c.left_wheel_speed.mmps = sample.get('lw', 0)
                self.c.right_wheel_speed.mmps = sample.get('rw', 0)
                self.s._on_state(self.c)
                self.s._brain_tick(now)
                if self.s.shake_detector.last_shake != previous:
                    onsets.append(round(now, 3))
        return dict(onsets=onsets, reactions=reactions, decisions=decisions)

    def test_synthetic_long_shake_and_put_down_controls(self):
        samples = recorded.samples_for(((10, 10.45), (30, 32), (88, 100)), start=9, end=165)
        # Calm put-downs and contact flicker must never become shake episodes.
        for row in samples:
            if 41 <= row['t'] < 43 or 152 <= row['t'] < 155:
                row['s'] &= ~8
            if 90 <= row['t'] < 90.06 or 95 <= row['t'] < 95.06:
                row['s'] &= ~8
        result = self.replay(samples=samples)
        onsets, reactions = result['onsets'], result['reactions']
        self.assertEqual(len(onsets), 3)
        self.assertGreaterEqual(
            sum(kind == 'robot_groggy_strong' for _, kind in reactions), 1, reactions)
        for onset, start in zip(onsets, (10, 30, 88)):
            self.assertTrue(start <= onset <= start + .3)
        self.assertFalse([at for at in onsets if 41 < at < 43 or 152 < at < 155])
        long = [(at, kind) for at, kind in reactions if 88 <= at < 120]
        self.assertIn('robot_annoyed', [kind for _, kind in long])
        self.assertEqual(sum(kind == 'robot_groggy_strong' for _, kind in long), 1)
        self.assertFalse([(at, kind) for at, kind in reactions
                          if 88 <= at < 100 and kind == 'put_down'])

    def test_session_put_down_without_shake_uses_the_existing_quiet_reaction(self):
        samples = [dict(t=10 + i * .03, a=[0, 0, 9810], g=[0, 0, 0],
                        s=0x300 | (8 if 10 <= i < 50 else 0)) for i in range(100)]
        result = self.replay(samples=samples)
        self.assertEqual(result['onsets'], [])
        self.assertEqual([kind for _, kind in result['reactions']], ['picked_up', 'put_down'])

    def test_session_put_down_then_new_shake_reacts_again(self):
        samples = []
        for i in range(500):
            shaken = 20 <= i < 45 or 160 <= i < 185
            flags = 0x300 | (8 if i < 80 else 0) | (32 if 80 <= i < 86 else 0)
            samples.append(dict(t=10 + i * .03, a=[(-1)**i * 18000 if shaken else 0, 0, 9810],
                                g=[5 if shaken else 0, 0, 0], s=flags))
        result = self.replay(samples=samples)
        self.assertEqual(len(result['onsets']), 2)
        kinds = [kind for _, kind in result['reactions']]
        self.assertEqual(kinds.count('robot_annoyed'), 2)
        self.assertEqual(kinds.count('put_down'), 1)
        second = result['onsets'][1]
        self.assertEqual([kind for at, kind in result['reactions'] if abs(at - second) < .001],
                         ['robot_annoyed'])
        self.assertFalse([kind for at, kind in result['reactions'] if at >= result['onsets'][0]
                          and kind in ('bored', 'too_close_annoyed')])

    def test_graded_held_shake_uses_full_head_and_lift_sweeps(self):
        self.s.state_at = 10
        self.c.robot_status = 0x300 | 8 | 0x4000
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            for score, end, heights in ((2, 1100, [34, 42, 34]), (4, 1300, [44, 34, 44])):
                self.s.shake_detector.gyro_peak = score * 1.5
                self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
                frames = self.played[-1].keyframes
                self.assertEqual(max(frames), end)
                packets = [p for at in sorted(frames) for p in frames[at]]
                self.assertEqual([p.height_mm for p in packets if type(p).__name__ == 'AnimLift'], heights)
                self.assertEqual({p.angle_deg for p in packets if type(p).__name__ == 'AnimHead'}, {12, 26})

    def test_landing_retries_transient_flags_then_plays_once(self):
        s, c = self.s, self.c
        clock = [10]
        with self.synchronous_reactions(), patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]):
            for start, kind in ((10, 'put_down'), (15, 'robot_groggy'), (20, 'robot_groggy_strong'),
                                (30, 'placed_on_charger')):
                clock[0] = s.state_at = start
                s._shake_hold_until = start
                c.robot_status = 0x308
                s._companion_react(kind, c, start)
                before = len(self.played)
                for offset, flags in ((.1, 32), (.2, 0x4000), (.4, 0)):
                    clock[0] = s.state_at = start + offset
                    c.robot_status = 0x300 | flags
                    s._retry_reactions(clock[0])
                    self.assertEqual(len(self.played), before + int(not flags))
                counts = s.reactions.snapshot()[kind]
                self.assertEqual((counts['deferred'], counts['played']), (1, 1))
                self.assertFalse(s.reactions.pending)
                if kind.startswith('robot_groggy'):
                    self.assertGreaterEqual(s._shake_hold_until, s.companion_busy_until)

    def test_slow_catalog_build_holds_recovery_until_playback_finishes(self):
        s, c = self.s, self.c
        clock = [10]
        s.state_at = 10
        c.robot_status = 0x300
        s._shake_hold_until = 13.5
        clip = s._fast_reaction_silent['groggy']

        def build(name, still):
            clock[0] = s.state_at = 11.6
            s._brain_tick(11.6)
            self.assertGreater(s._shake_hold_until, 11.6)
            return clip

        with self.synchronous_reactions(), patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]), \
                patch('cozmonaute.reactions.choose', return_value=('catalog-dizzy', None, None)), \
                patch.object(s, '_build_expression_clip', side_effect=build):
            s._companion_react('robot_groggy', c, 10)
            self.assertEqual(self.played, [clip])
            self.assertGreater(s._shake_hold_until, 13)
            clock[0] = s.state_at = s._shake_hold_until
            s._companion_react('robot_recovery', c, clock[0])
            self.assertEqual(s.reactions.snapshot()['robot_recovery']['played'], 1)

    def test_falling_flicker_preserves_one_pending_landing_and_deadline(self):
        s, c = self.s, self.c
        clock = [10]
        with self.synchronous_reactions(), patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]):
            # Keep the fall expression shorter than the physical retry window.
            with patch.object(s, '_build_expression_clip', return_value=s._fast_reaction_silent['startle']):
                for now, flags in ((10, 8), (10.1, 32), (10.2, 0), (10.3, 32), (10.4, 0)):
                    clock[0] = s.state_at = now
                    c.robot_status = 0x300 | flags
                    s._brain_tick(now)
            landings = [e for e in s.moteur.pending if e.situation == 'put_down']
            if s.moteur.active is not None and s.moteur.active.situation == 'put_down':
                landings.append(s.moteur.active)
            self.assertLessEqual(len(landings), 1, landings)
            for now in (11.65, 12, 13):
                clock[0] = s.state_at = now
                s._brain_tick(now)
            counts = s.reactions.snapshot().get('put_down', {})
            self.assertNotIn('expired', counts)

    def test_fast_groggy_retries_flags_seen_only_at_playback(self):
        s, c = self.s, self.c
        c.robot_status = 0x300
        s.state_at = 10
        play = s._play_fast_reaction

        def flicker(*args):
            c.robot_status |= 32
            return play(*args)

        with patch('cozmonaute.robot.time.monotonic', return_value=10), \
                patch.object(s, '_play_fast_reaction', side_effect=flicker):
            s._companion_react('robot_groggy', c, 10)
        self.assertTrue(s._groggy_pending())
        self.assertEqual(s.reactions.pending[0].expires, 11.5)
        c.robot_status = 0x300
        with patch('cozmonaute.robot.time.monotonic', return_value=10.2):
            s._retry_reactions(10.2)
        self.assertFalse(s._groggy_pending())
        self.assertEqual(s.reactions.snapshot()['robot_groggy']['played'], 1)

    def test_cliff_during_catalog_build_retries_the_whole_aftermath(self):
        s, c = self.s, self.c
        clock = [10]
        s.state_at = 10
        c.robot_status = 0x300
        clip = s._fast_reaction_silent['groggy']
        def build(name, still):
            self.assertEqual(name, 'catalog-dizzy')
            if clock[0] == 10:
                s.companion_busy_until = 11.1  # Another activity extended the reservation.
                c.robot_status |= 0x4000
            return clip
        with self.synchronous_reactions(), patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]), \
                patch('cozmonaute.reactions.choose', return_value=('catalog-dizzy', None, None)), \
                patch.object(s, '_build_expression_clip', side_effect=build):
            s._companion_react('robot_groggy', c, 10)
            self.assertFalse(self.played)
            self.assertEqual(s.companion_busy_until, 11.1)
            self.assertEqual(s.reactions.pending[0].expires, 11.5)
            c.robot_status = 0x300
            clock[0] = s.state_at = 11.2
            s._retry_reactions(11.2)
            self.assertEqual(self.played, [clip])
            self.assertGreater(s._shake_hold_until, 12.6)
            self.assertEqual(s.reactions.snapshot()['robot_groggy']['played'], 1)

    def test_groggy_clips_use_unchanged_gate_have_no_treads_and_stop_cancels_them(self):
        self.s.state_at = 10
        self.c.robot_status = 0x300
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            for kind in ('robot_stunned', 'robot_groggy', 'robot_groggy_strong', 'robot_recovery'):
                self.assertTrue(self.s._play_fast_reaction(kind, self.c, 10), kind)
                names = {type(p).__name__ for packets in self.played[-1].keyframes.values() for p in packets}
                self.assertTrue({'AnimHead', 'AnimLift', 'DisplayImage'} <= names)
                self.assertFalse(names & {'AnimBody', 'AnimTreads', 'DriveWheels'})
            self.s.command('stop', {})
            before = len(self.played)
            self.assertFalse(self.s._play_fast_reaction('robot_groggy_strong', self.c, 10))
            self.assertEqual(len(self.played), before)
            self.assertTrue(self.s.motion.stop_latched)

    def install_animation_controller(self, clock):
        controller = self.c.anim_controller = AnimationController(self.c)
        controller.enable_animations(True)
        controller.enable_procedural_face(True)
        controller._get_face_image = lambda: DisplayImage(image=b'background')
        controller._played_base = 0
        self.c._next_anim_id = 1
        self.c.conn.post_event = lambda *a: None
        self.c.cancel_anim = controller.cancel_anim
        self.c.enable_animations = controller.enable_animations
        self.c.play_anim_ppclip = lambda clip: Client.play_anim_ppclip(self.c, clip)
        self.s.reactive_face = ReactiveFace(self.c, clock=lambda: clock[0])
        self.s.camera_enabled = self.s.companion_wheels = True
        self.s._turn_safe = lambda now: True
        self.s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None), submit=lambda *a: None)
        return controller

    def test_expression_lasts_whole_medium_and_hard_aftermath_with_face_in_view(self):
        for strength, duration, kind in ((3, 1.5, 'robot_groggy'), (5, 3, 'robot_groggy_strong')):
            with self.subTest(kind=kind):
                self.s.brain.start(0)
                self.s.shake_detector.reset()
                self.s.companion_busy_until = 0
                self.s.face_capture_at = self.s.last_face_seen_at = 0.0
                self.s.motion.resume()
                clock = [1.0]
                controller = self.install_animation_controller(clock)
                self.addCleanup(self.s.reactive_face.close)
                self.c.robot_status = 0x300
                self.c.accel = SimpleNamespace(x=0, y=0, z=9810)
                self.c.gyro = SimpleNamespace(x=0, y=0, z=0)
                # Drive the actual brain/session path, then consume the real 30 Hz
                # animation queue well beyond its final keyframe, with fresh faces.
                with patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]):
                    def tick(now):
                        clock[0] = self.s.state_at = now
                        self.s._brain_tick(now)
                    clock[0] = self.s.state_at = 4
                    self.s._shake_hold_until = 4 + duration
                    self.s._companion_react(kind, self.c, 4)
                    self.assertGreaterEqual(self.s._shake_hold_until, 4 + duration)
                    expected = {p.image for packets in self.s._fast_reaction_silent[
                        self.s.FAST_REACTIONS[kind]].keyframes.values() for p in packets
                        if isinstance(p, DisplayImage)}
                    self.s.face_follow_until = 100
                    self.c.commands.clear()
                    for frame in range(round(duration * 30)):
                        now = 4 + frame / 30
                        tick(now)
                        # Exercise the legacy face head path, gaze eyes/head/body,
                        # explicit body handoffs and name-search eyes on every frame.
                        self.s._on_detection([[80, 5, 15, 15]], 100, 100, now)
                        self.assertEqual(self.s.face_capture_at, now)
                        self.s._gaze_body_movement(self.c, now, body_deg=8,
                            target=gaze_decisions.Target('face:test', 'face', (.95, .15)))
                        self.s._follow_face_with_body(self.c, .45, now)
                        self.s._name_search_gaze(self.c, now)
                        controller.num_audio_frames_played = controller.frames_sent - 2
                        self.c.conn.sent.clear()
                        controller._run_frame()
                        images = [p.image for p in self.c.conn.sent if isinstance(p, DisplayImage)]
                        self.assertTrue(images, now)
                        self.assertTrue(all(im in expected for im in images), now)
                        self.assertFalse(self.s._gaze_motor_safe(self.c, now))
                        self.assertFalse(self.s.reactive_face.samples)
                        self.assertFalse([c for c in self.c.commands if c[0] in ('drive', 'head')])
                        self.assertFalse([p for p in self.c.conn.sent if type(p).__name__ in
                                          ('DriveWheels', 'AnimBody', 'AnimTreads')])
                    self.assertTrue(controller.queue.is_empty())
                    clock[0] = self.s.state_at = 4 + duration
                    self.s._companion_react('robot_recovery', self.c, 4 + duration)
                    tick(6.1 + duration)
                    self.assertFalse(controller.image_displayed)
                self.s.reactive_face.close()
                self.s.reactive_face = None

    def test_held_image_is_replaced_on_new_shake_and_released_on_stop_or_real_fall(self):
        clock = [10.0]
        controller = self.install_animation_controller(clock)
        self.c.robot_status = 0x300
        self.s.state_at = 10
        with patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]):
            self.s._shake_hold_until = 20
            self.assertTrue(self.s._play_fast_reaction('robot_groggy_strong', self.c, 10))
            self.assertTrue(controller.image_displayed)
            self.assertTrue(self.s._play_fast_reaction('robot_shaken', self.c, 10))
            self.c.conn.sent.clear()
            controller._run_frame()
            controller._run_frame()
            startle = self.s._fast_reaction_silent['startle'].keyframes[0][0].image
            self.assertEqual([p.image for p in self.c.conn.sent if isinstance(p, DisplayImage)][-1], startle)
            # A real fall releases the held expression even though the detector
            # may still own its episode; motor safety remains the common gate.
            self.s._moteur_flags = (False, False, False, False)
            self.c.robot_status = 0x300 | 32
            self.c.accel = SimpleNamespace(x=0, y=0, z=0)
            self.s._brain_tick(10)
            self.assertFalse(controller.image_displayed)
            self.c.robot_status = 0x300
            self.c.accel = SimpleNamespace(x=0, y=0, z=9810)
            self.assertTrue(self.s._play_fast_reaction('robot_groggy_strong', self.c, 10))
            self.s.command('stop', {})
            self.assertFalse(controller.image_displayed)
            self.assertTrue(controller.queue.is_empty())
            self.assertFalse(self.s._play_fast_reaction('robot_groggy_strong', self.c, 10))

    def test_hard_aftermath_lowers_calm_longer_than_light_relief(self):
        self.s.state_at = 10
        self.c.robot_status = 0x300
        with patch('cozmonaute.robot.time.monotonic', return_value=10):
            before = self.s.humeurs.values()['calme']
            self.s._companion_react('robot_recovery', self.c, 10)
            self.assertEqual(self.s.humeurs.values()['calme'], before)
            self.s._companion_react('robot_groggy_strong', self.c, 10)
            self.assertLess(self.s.humeurs.values()['calme'], before - .2)
        with patch('cozmonaute.robot.time.monotonic', return_value=40):
            self.assertLess(self.s.humeurs.values()['calme'], before - .2)
