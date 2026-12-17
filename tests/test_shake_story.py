"""Shake story: pure transitions and complete IMU/session replay without sockets."""
from dataclasses import replace
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute import gaze_decisions
from cozmonaute.reactive_face import ReactiveFace
from pycozmo.anim_controller import AnimationController
from pycozmo.client import Client
from pycozmo.protocol_encoder import DisplayImage
import test_shake_detector as recorded


def observation(now, **kw):
    return Observation(now=now, link_ok=True, **kw)


class StoryBrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain()
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def react(self, now, **kw):
        return [a[1] for a in self.brain.step(observation(now, **kw)) if a[0] == 'react']

    def hard_shake(self, *, held=True):
        self.assertEqual(self.react(1, robot_shaken=True, picked_up=held), ['robot_shaken'])
        for i in range(1, 21):
            self.react(1 + i * .1, robot_still_shaking=True, robot_shaking_now=True,
                       robot_shake_strength=5, picked_up=held)

    def test_held_stop_then_put_down_has_one_groggy_story_and_no_competing_expression(self):
        self.hard_shake()
        self.assertEqual(self.react(3.6, picked_up=True), ['robot_stunned'])
        # The pickup flag flickered while still shaking; stable ground is needed.
        self.assertEqual(self.react(3.7), [])
        self.assertEqual(self.react(3.8, picked_up=True), [])
        self.assertEqual(self.react(4.0, falling=True), [])
        self.assertEqual(self.react(4.2), [])
        self.assertEqual(self.react(4.6, poked=True, hand_approach='wary'), ['robot_groggy_strong'])
        for now in (4.7, 5, 6, 7):
            self.assertEqual(self.react(now, poked=True, touch_count=99, hand_approach='wary'), [])
        self.assertEqual(self.react(7.6), ['robot_recovery'])
        self.assertEqual(self.react(7.7, picked_up=True), [])
        self.assertEqual(self.react(8), ['put_down'])
        self.assertEqual(self.react(9), [])
        self.assertEqual(self.react(9.7), [])

    def test_table_shake_has_the_same_aftermath_without_pickup(self):
        self.hard_shake(held=False)
        self.assertEqual(self.react(3.6), [])
        self.assertEqual(self.react(4), ['robot_groggy_strong'])
        self.assertEqual(self.react(7), ['robot_recovery'])
        self.assertEqual(self.react(7.1), [])

    def test_pickup_and_landing_during_grogginess(self):
        self.hard_shake(held=False)
        self.react(3.6)
        self.assertEqual(self.react(4), ['robot_groggy_strong'])
        self.assertEqual(self.react(4.2, picked_up=True), [])
        self.assertEqual(self.react(4.6), ['put_down'])
        self.assertEqual(self.react(7), [])

    def test_light_brief_shake_has_short_ground_grogginess(self):
        self.react(1, robot_shaken=True, picked_up=True)
        self.react(1.1, robot_still_shaking=True, robot_shaking_now=True, picked_up=True,
                   robot_shake_strength=1.1)
        self.assertEqual(self.react(1.7, picked_up=True), ['robot_stunned'])
        self.assertEqual(self.react(1.8), [])
        self.assertEqual(self.react(2.2), ['robot_groggy'])
        self.assertEqual(self.react(2.3), [])

    def test_medium_shake_has_a_shorter_groggy_aftermath_even_with_a_short_hard_peak(self):
        for strength, duration in ((3, 1), (5, .1)):
            with self.subTest(strength=strength, duration=duration):
                self.setUp()
                self.react(1, robot_shaken=True, robot_shake_strength=strength)
                for i in range(1, round(duration * 10) + 1):
                    self.react(1 + i * .1, robot_still_shaking=True, robot_shaking_now=True,
                               robot_shake_strength=strength)
                self.react(1.6 + duration)
                start = 2 + duration
                self.assertEqual(self.react(start), ['robot_groggy'])
                self.assertEqual(self.react(start + 1.49), [])
                self.assertEqual(self.react(start + 1.5), ['robot_recovery'])

    def test_late_put_down_keeps_aftermath_while_waiting_for_stability_and_imu_end(self):
        for delay in (4.5, 5.9, 6):
            with self.subTest(delay=delay):
                self.setUp()
                self.hard_shake()
                self.assertEqual(self.react(3.6, picked_up=True), ['robot_stunned'])
                put_down = 3.6 + delay
                self.assertEqual(self.react(put_down, robot_still_shaking=True), [])
                # The knock keeps the detector episode open past the 6 s deadline.
                self.assertEqual(self.react(9.7, robot_still_shaking=True), [])
                self.assertEqual(self.react(10.5, robot_shake_ended=True), ['robot_groggy_strong'])
                self.assertEqual(self.react(13.5), ['robot_recovery'])

    def test_put_down_after_window_only_recovers_in_hand(self):
        self.hard_shake()
        self.react(3.6, picked_up=True)
        self.assertEqual(self.react(9.7), ['robot_recovery'])
        self.assertEqual(self.react(10.2), [])

    def test_landing_after_in_hand_recovery_gets_a_put_down(self):
        self.hard_shake()
        self.react(3.6, picked_up=True)
        self.assertEqual(self.react(9.7, picked_up=True), ['robot_recovery'])
        self.assertEqual(self.react(10.2), ['put_down'])

    def test_new_shake_interrupts_grogginess_and_cancels_the_old_recovery(self):
        self.hard_shake(held=False)
        self.react(3.6)
        self.assertEqual(self.react(4), ['robot_groggy_strong'])
        self.assertEqual(self.react(4.1, robot_shaken=True, robot_shaking_now=True), ['robot_shaken'])
        self.assertEqual(self.brain.memory.shake_phase, 'shaking')
        for i in range(1, 40):
            self.react(4.1 + i * .1, robot_still_shaking=True, robot_shaking_now=True)
        self.assertEqual(self.brain.memory.shake_phase, 'shaking')

    def test_real_fall_and_stop_keep_priority_during_grogginess(self):
        for event, expected in ((dict(falling=True, free_fall=True), [('react', 'falling')]),
                                (dict(gesture='stop', robot_shaken=True), [('hand_stop',)])):
            with self.subTest(event=event):
                self.setUp()
                self.hard_shake(held=False)
                self.react(3.6)
                self.react(4)
                self.assertEqual(self.brain.step(observation(4.1, **event)), expected)
                if 'gesture' in event:
                    self.assertEqual(self.brain.step(observation(20, robot_shaken=True)), [])
        self.setUp()
        self.hard_shake()
        self.assertEqual(self.react(3.1, falling=True), [])
        self.assertEqual(self.react(3.5, falling=True), ['falling'])
        self.setUp()
        self.hard_shake()
        self.react(3.1, free_fall=True)
        self.assertEqual(self.react(3.2, falling=True), ['falling'])

    def test_put_down_without_shake_stays_quiet(self):
        self.assertEqual(self.react(1, picked_up=True), ['picked_up'])
        self.assertEqual(self.react(2), ['put_down'])
        self.assertEqual(self.react(3), [])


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
        self.s.brain.next_idle_at = 1e9
        self.s.companion_wheels = False
        # Replays exercise expression arbitration; voice waveform is checked in
        # the prepared-cache tests, without synthesizing unrelated idle babble.
        self.s.vocalizations_enabled = False

    def replay(self, *, progress=None, samples):
        """Run synthetic transport flags through the real decisions and clips."""
        onsets, reactions, decisions = [], [], []
        play, react = self.s._play_fast_reaction, self.s._companion_react
        def fast(kind, client, now):
            accepted = play(kind, client, now)
            if accepted:
                reactions.append((round(now, 3), kind))
            return accepted
        def decision(kind, client, now=None, **kw):
            decisions.append((round(now, 3), kind))
            return react(kind, client, now, **kw)
        clock, own = [0.0], [None]
        own_motion = self.s.motion.own_body_motion
        def measured_motion(client, now):
            return own_motion(client, now) if own[0] is None else own[0]
        with self.synchronous_reactions(), patch.object(self.s, '_play_fast_reaction', new=fast), \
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
        self.assertFalse(self.s.reactions.snapshot().get('put_down', {}).get('merged'))
        self.assertGreater(self.s.reactions.snapshot()['robot_groggy_strong']['played'], 0)
        for onset, start in zip(onsets, (10, 30, 88)):
            self.assertTrue(start <= onset <= start + .3)
        self.assertFalse([at for at in onsets if 41 < at < 43 or 152 < at < 155])
        long = [(at, kind) for at, kind in reactions if 88 <= at < 120]
        self.assertEqual(long[0][1], 'robot_shaken')
        self.assertIn('robot_dizzy', [kind for _, kind in long])
        self.assertIn('robot_annoyed', [kind for _, kind in long])
        self.assertEqual(sum(kind == 'robot_groggy_strong' for _, kind in long), 1)
        self.assertEqual(sum(kind == 'robot_recovery' for _, kind in long), 1)
        self.assertFalse([(at, kind) for at, kind in result['decisions']
                          if 88 <= at < 100 and kind == 'put_down'])

    def test_session_put_down_without_shake_uses_the_existing_quiet_reaction(self):
        samples = [dict(t=10 + i * .03, a=[0, 0, 9810], g=[0, 0, 0],
                        s=0x300 | (8 if 10 <= i < 50 else 0)) for i in range(100)]
        result = self.replay(samples=samples)
        self.assertEqual(result['onsets'], [])
        self.assertEqual(result['reactions'], [(10.3, 'picked_up')])
        self.assertEqual([kind for _, kind in result['decisions']], ['picked_up', 'put_down'])

    def test_session_put_down_then_new_shake_interrupts_grogginess(self):
        samples = []
        for i in range(500):
            shaken = 20 <= i < 45 or 160 <= i < 185
            flags = 0x300 | (8 if i < 80 else 0) | (32 if 80 <= i < 86 else 0)
            samples.append(dict(t=10 + i * .03, a=[(-1)**i * 18000 if shaken else 0, 0, 9810],
                                g=[5 if shaken else 0, 0, 0], s=flags))
        result = self.replay(samples=samples)
        self.assertEqual(len(result['onsets']), 2)
        kinds = [kind for _, kind in result['reactions']]
        self.assertEqual(kinds.count('robot_shaken'), 2)
        self.assertEqual(kinds.count('robot_groggy'), 2)
        self.assertEqual(kinds.count('robot_recovery'), 1)
        second = result['onsets'][1]
        self.assertEqual([kind for at, kind in result['reactions'] if abs(at - second) < .001],
                         ['robot_shaken'])
        self.assertFalse([kind for at, kind in result['decisions'] if at >= result['onsets'][0]
                          and kind in ('falling', 'put_down', 'robot_annoyed', 'bored', 'too_close_annoyed')])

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
                s.brain.memory.shake_finish_at = start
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
                    self.assertGreaterEqual(s.brain.memory.shake_finish_at, s.companion_busy_until)

    def test_slow_catalog_build_holds_recovery_until_playback_finishes(self):
        s, c = self.s, self.c
        clock = [10]
        s.state_at = 10
        c.robot_status = 0x300
        memory = s.brain.memory
        memory.shake_phase, memory.shake_finish_at, memory.shake_until = 'groggy', 11.5, 13.5
        clip = s._fast_reaction_silent['groggy']

        def build(name, still):
            clock[0] = s.state_at = 11.6
            s._brain_tick(11.6)
            self.assertEqual(memory.shake_phase, 'groggy')
            return clip

        with self.synchronous_reactions(), patch('cozmonaute.robot.time.monotonic', new=lambda: clock[0]), \
                patch('cozmonaute.reactions.choose', return_value=('catalog-dizzy', None, None)), \
                patch.object(s, '_build_expression_clip', side_effect=build):
            s._companion_react('robot_groggy', c, 10)
            self.assertEqual(self.played, [clip])
            self.assertGreater(memory.shake_finish_at, 13)
            clock[0] = s.state_at = memory.shake_finish_at
            s._brain_tick(clock[0])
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
            self.assertEqual([item.expires for item in s.reactions.pending if item.situation == 'put_down'], [11.7])
            for now in (11.65, 12):
                clock[0] = s.state_at = now
                s._brain_tick(now)
            counts = s.reactions.snapshot()['put_down']
            self.assertEqual(counts.get('played'), 1)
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
            self.assertGreater(s.brain.memory.shake_finish_at, 12.6)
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
                self.s.brain.next_idle_at = self.s.brain.next_explore_at = 1e9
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
                    def tick(now, **kw):
                        clock[0] = self.s.state_at = now
                        obs = replace(self.s._brain_observation(self.c, now), **kw)
                        with patch.object(self.s, '_brain_observation', return_value=obs):
                            self.s._brain_tick(now)
                    tick(1, robot_shaken=True, robot_shake_strength=strength)
                    for i in range(1, 21):
                        tick(1 + i * .1, robot_still_shaking=True, robot_shaking_now=True,
                             robot_shake_strength=strength)
                    tick(3.6)
                    tick(4)
                    self.assertEqual(self.s.brain.memory.shake_finish_at, 4 + duration)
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
                    tick(4 + duration)
                    self.assertEqual(self.s.brain.memory.shake_phase, 'done')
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
            self.s.brain.memory.shake_until = 20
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
            obs = observation(10, falling=True, free_fall=True)
            with patch.object(self.s, '_brain_observation', return_value=obs), \
                    patch.object(self.s, '_companion_react') as reaction:
                self.s._brain_tick(10)
            reaction.assert_called_once_with('falling', self.c, 10)
            self.assertFalse(controller.image_displayed)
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
