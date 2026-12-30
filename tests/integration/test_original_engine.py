"""Synthetic policy and session checks for the original engine."""

import ast
import math
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cozmonaute.pycozmo_ext.decision.needs import Bracket, NeedId

from cozmonaute.protection import Refusal
from cozmonaute.reaction_ledger import Pending
from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place


class SessionTests(unittest.TestCase):
    def test_one_decision_point_always_runs_the_engine(self):
        s = RobotSession()
        try:
            self.assertIsNotNone(s.moteur)
            with patch.object(s, '_moteur_tick') as original, patch.object(s, '_retry_reactions') as retry:
                s._brain_tick(0)
                retry.assert_called_once_with(0)
                original.assert_called_once_with(0)
        finally:
            s.close()

    def test_no_reference_to_client_driving_brain(self):
        root = Path(__file__).resolve().parents[2] / 'cozmonaute'
        for path in root.rglob('*.py'):
            source = path.read_text()
            self.assertNotIn('pycozmo.brain', source)
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ImportFrom) and node.module == 'pycozmo':
                    self.assertNotIn('brain', [alias.name for alias in node.names])

    @patch.dict('os.environ', {'COZMONAUTE_SPARKS': '0'})
    def test_original_uses_gate_and_stop_cancels_queue(self):
        s = RobotSession(companion_wheels=False)
        try:
            with s.lock:
                c = s.client = FakeRobot()
                c.enable_animations = lambda enabled: None
                c.play_anim_ppclip = lambda clip: c.commands.append(("clip", clip))
                s.phase, s.lifecycle = 'connected', 'awake'
                s.state_at = now = time.monotonic()
                s.brain.start(now)
                s._moteur_body(c, now)
                c.robot_status = 8
                voltage = c.battery_voltage
                s.moteur.needs.feed()
                self.assertEqual(c.battery_voltage, voltage)
                self.assertFalse(hasattr(s.brain, 'step'), 'legacy policy must not exist')
                with patch.object(s.motion, 'play_clip', wraps=s.motion.play_clip) as play:
                    with patch.object(s.motion, 'play_clip', return_value=Refusal('cliff', 'test')):
                        s._brain_tick(now)
                    self.assertIsNone(s.moteur.active)
                    self.assertFalse(s.moteur.cooldowns)
                    pickup = s.moteur.receive('pickup')
                    s._brain_tick(now)
                    play.assert_called_once()
                    self.assertEqual(play.call_args.args[0], 'secousse')
                    self.assertEqual(pickup.state, 'admitted')
                    self.assertEqual(s.moteur.active.kind, 'pickup')
                    s.last_face_seen_at = now
                    pending = s.moteur.receive('face')
                    wheels = s.moteur.receive('freeplay', family='exploration', situation='explore_look', wheels=True)
                    s._brain_tick(now)
                    self.assertEqual(pending.state, 'pending')
                    self.assertEqual(wheels.state, 'refused')
                    play.assert_called_once()
                    s.command('stop', {})
                    self.assertTrue(s.motion.stop_latched)
                    self.assertEqual(pending.state, 'refused')
                    self.assertIsNone(s.moteur.active)
                    s._brain_tick(now)
                    play.assert_called_once()
        finally:
            s.close()

class OriginalRegressionTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict('os.environ', {'COZMONAUTE_SPARKS': '0'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        self.c = c = FakeRobot()
        c.enable_animations = Mock()
        c.play_anim_ppclip = Mock()
        c.enable_procedural_face = Mock()
        c.enable_camera = Mock()
        # RobotSession may start a monitor. Keep manual ticks deterministic.
        s.lock.acquire()
        self.addCleanup(s.lock.release)
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        s.vocalizations_enabled = False
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = math.inf

    def tick(self, offset=0):
        with patch.object(self.s, '_connect_available_cube'):
            self.s.state_at = self.now + offset
            self.s._brain_tick(self.now + offset)

    def sample_body(self, offset, accel, flags=0, gyro=(0, 0, 0)):
        self.s.state_at = self.now + offset
        self.c.robot_status = flags
        with patch.object(self.s, '_accel', return_value=accel), patch.object(self.s, '_gyro', return_value=gyro):
            self.s._moteur_body(self.c, self.s.state_at)

    def pending(self, kind):
        return [event for event in self.s.moteur.pending if event.kind == kind]

    def test_orientation_debounces_once_until_stably_upright(self):
        upright, left, right = (0, 0, 9810), (0, 9810, 0), (0, -9810, 0)
        self.sample_body(0, upright)
        self.sample_body(.25, left)
        self.sample_body(.5, right)
        self.sample_body(.75, right)
        self.assertEqual(self.pending('orientation'), [])
        self.sample_body(1, right)
        self.sample_body(2, left)
        self.sample_body(2.25, left)
        self.sample_body(3, upright)
        self.sample_body(3.25, left)
        self.sample_body(4, upright)
        self.sample_body(4.5, upright)
        self.sample_body(5, left)
        self.sample_body(5.5, left)
        self.assertEqual([e.situation for e in self.pending('orientation')], ['on_right', 'on_left'])

    def test_orientation_suppressed_by_handling_charger_and_self_righting(self):
        left = (0, 9810, 0)
        for i, flags in enumerate((8, 0x20, 0x1000)):
            self.sample_body(i, left, flags)
            self.sample_body(i + .5, left, flags)
        self.s.self_righting.active = True
        self.sample_body(3, left)
        self.sample_body(3.5, left)
        self.sample_body(4, left)
        self.assertEqual(self.pending('orientation'), [])
        self.s.self_righting.active = False
        self.sample_body(4.5, left)
        self.sample_body(5, left)
        event, = self.pending('orientation')
        self.s.self_righting.active = True
        self.assertTrue(self.s._moteur_playback_blocked(event, self.c, self.now + 5))
        self.s.self_righting.active = False
        with patch.object(self.s, '_try_play_companion_clip') as play:
            self.s._moteur_play(event, self.c, self.s.brain_generation, False)
        self.assertTrue(play.call_args.kwargs['still'])

    def test_pet_owns_touch_playback_and_updates_interaction(self):
        s = self.s
        s.moteur.boredom = 2
        s.companion_busy_until = self.now + 20
        with patch.object(s, '_companion_react') as legacy:
            s._note_touch(self.now, gentle=True)
            s._note_touch(self.now + 1, gentle=True)
            s._note_touch(self.now + 2)
            legacy.assert_not_called()
        self.assertEqual([e.situation for e in self.pending('pet')], ['touch_happy', 'poked', 'touch_annoyed'])
        with patch.object(s, '_try_play_companion_clip'):
            self.tick(2)
        self.assertEqual(s.moteur.boredom, 0)

    def test_impact_body_sample_and_stop_cancel_all_contact_reactions(self):
        self.sample_body(0, (0, 0, 14000), 0x8000)
        self.assertEqual(self.pending('impact'), [])
        self.sample_body(.25, (0, 0, 14000))
        self.sample_body(.5, (0, 0, 14000))
        self.sample_body(.75, (0, -9810, 0))
        self.sample_body(1.25, (0, -9810, 0))
        self.s._note_touch(self.now + 1.25)
        events = [event for kind in ('impact', 'orientation', 'pet') for event in self.pending(kind)]
        self.assertEqual([e.situation for e in events], ['robot_stunned', 'on_right', 'poked'])
        self.s.command('stop', {})
        self.assertTrue(self.s.motion.stop_latched)
        self.assertEqual([e.state for e in events], ['refused'] * 3)
        self.assertFalse(self.s.moteur.pending)

    def test_media_watchdog_releases_active_and_admits_pending_event(self):
        s, p = self.s, self.s.moteur
        media = self.c.anim_controller = Mock(queue=None, playing_animation=True,
                                             streaming_animation=False, playing_audio=False)
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch.object(s, '_event') as journal, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            active = p.receive('cube_moved', source=1)
            p.admit(p.reserve(wheels=False), self.now + 1, media_grace=s.MOTEUR_MEDIA_GRACE_S)
            pending = p.receive('cube_moved', source=2)
            clock.return_value = active.media_deadline - .05
            self.tick(clock.return_value - self.now)
            self.assertIs(p.active, active)
            self.assertEqual(active.ends, active.media_deadline)
            self.assertEqual(pending.state, 'pending')
            thread.assert_not_called()

            clock.return_value = active.media_deadline
            self.tick(clock.return_value - self.now)
            self.assertEqual(active.state, 'interrupted')
            journal.assert_any_call(
                f'{active.id} cube_moved/cube cube=1 interrupted (watchdog/media_busy_timeout)',
                category='robot.engine')
            self.assertIsNone(p.active)
            self.assertEqual(pending.state, 'reserved')
            self.assertFalse(s._moteur_playback_blocked(pending, self.c, clock.return_value))
            self.assertTrue(media.playing_animation)
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*thread.call_args.kwargs['args'])
            self.assertIs(p.active, pending)

    def test_media_watchdog_unblocks_idle_scheduling_once_per_episode(self):
        s, p = self.s, self.s.moteur
        s.companion_busy_until = math.inf
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch.object(s, '_event') as journal, patch.object(p, 'background') as background, \
                patch('cozmonaute.session.engine.threading.Thread'):
            pending = p.receive('cube_moved')
            self.tick()
            self.assertEqual(pending.state, 'pending')
            background.assert_not_called()
            timeout = s.MOTEUR_IDLE_MEDIA_TIMEOUT_S
            for offset in (timeout, timeout + 1):
                clock.return_value = self.now + offset
                self.tick(offset)
            self.assertEqual(pending.state, 'reserved')
            self.assertFalse(s._moteur_playback_blocked(pending, self.c, clock.return_value))
            background.assert_called_once()
            watchdog = ('watchdog/media_busy_timeout (no active event)',)
            self.assertEqual(journal.call_args_list.count(
                unittest.mock.call(*watchdog, category='robot.engine')), 1)

            s.companion_busy_until = 0
            self.tick(timeout + 1)
            s.companion_busy_until = math.inf
            self.assertTrue(s._moteur_playback_blocked(pending, self.c, clock.return_value))

    def test_media_watchdog_preserves_long_clip_estimate(self):
        s, p = self.s, self.s.moteur
        clip_end = self.now + 24
        with patch.object(p, 'clock', return_value=self.now) as clock, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            event = p.receive('cube_moved')
            self.tick()
            s.companion_busy_until = clip_end
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*thread.call_args.kwargs['args'])
            self.assertEqual(event.media_deadline, clip_end + s.MOTEUR_MEDIA_GRACE_S)
            for offset in (4, 21, 23):
                clock.return_value = self.now + offset
                self.tick(offset)
                self.assertIs(p.active, event)
                self.assertEqual(event.ends, clip_end)
            clock.return_value = clip_end
            self.tick(24)
            self.assertEqual(event.state, 'done')

    def test_media_watchdog_does_not_truncate_feed_window(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels.update({NeedId.PLAY: 10, NeedId.ENERGY: 10})
        s.cube_connections[1] = {'color': 'green'}
        event = p.receive('feed_request')
        p.reserve(wheels=True)
        p.admit(event, self.now + 1, media_grace=s.MOTEUR_MEDIA_GRACE_S)
        s._moteur_open_feed(event, self.now)
        self.assertIsNone(event.media_deadline)
        s.companion_busy_until = math.inf
        with patch.object(p, 'clock', return_value=self.now + 10):
            self.tick(10)
        self.assertIs(p.active, event)
        self.assertIsNotNone(s._moteur_feed)

    def test_shake_interrupts_unowned_media_and_soft_owners(self):
        s, p = self.s, self.s.moteur
        # A greeting clip no moteur event owns, plus a face search: the
        # shake used to wait behind media_busy until it expired.
        s.companion_busy_until = self.now + 30
        s.searching = True
        s.face_follow_until = self.now + 30
        event = p.receive('shake')
        self.assertFalse(s._moteur_playback_blocked(event, self.c, self.now))
        with patch.object(s, '_moteur_play') as play:
            self.tick()
        self.assertEqual(event.state, 'reserved')
        play.assert_called_once()
        self.assertFalse(s.searching)
        self.assertEqual(s.face_follow_until, 0.0)
        ordinary = p.receive('cube_moved', source=1)
        self.assertTrue(s._moteur_playback_blocked(ordinary, self.c, self.now))
        # Hard owners never yield, even to an interruptive reaction.
        with patch.object(s, 'docking', {'run': True}):
            self.assertTrue(s._moteur_playback_blocked(event, self.c, self.now))
            self.assertTrue(s._moteur_activity_busy(self.now, interruptible=True))

    def test_cube_glance_stale_frame_and_top_marker(self):
        from types import SimpleNamespace
        s = self.s
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=math.radians(20))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head:
            s._cube_watch_tick(self.now)
            head.assert_called_once()
            self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
            self.assertEqual(s.cube_glance_next, self.now + 6)
            self.assertGreater(s.cube_glance_until, self.now + 3)
            # Head still up before the glance lands: no marker detection.
            s.cube_watch_next = 0.0
            with patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
                s._cube_watch_tick(self.now + 0.1)
                thread.assert_not_called()
            self.assertEqual(s.look_recent[-1], 'head_too_high')
            # A stale frame is never re-detected.
            self.c.head_angle.radians = math.radians(-12)
            s.raw_image_at = self.now - 5
            s.cube_watch_next = 0.0
            with patch('cozmonaute.session.cube_activities.threading.Thread') as thread, \
                    patch.object(s, '_camera_activity') as wake:
                s._cube_watch_tick(self.now)
                thread.assert_not_called()
                wake.assert_called_once()
            self.assertEqual(s.look_recent[-1], 'stale_image')
        # Top marker alone still counts as a sighting, even when the slow
        # detection makes the frame stale by the time it returns.
        sighting = SimpleNamespace(kind='cube', name='MARKER_LIGHTCUBEJ_TOP', x_mm=120.0,
                                   y_mm=10.0, normals=(), distance_mm=120.0)
        image = SimpleNamespace(width=320, height=240)
        with patch('cozmonaute.perception.detect_markers',
                   return_value={'observations': [{'match': {'name': sighting.name, 'accepted': True},
                                                   'corners_xy': [[0, 0], [1, 0], [1, 1], [0, 1]]}]}), \
                patch('cozmonaute.perception.sightings', return_value=[sighting]):
            # origin set: the world model must not receive the top marker.
            s._watch_cubes(image, (0, 0, 0), -12, False, origin=1, observed_at=self.now - 2)
        self.assertEqual(s.look_recent[-1], 'seen_top')
        self.assertEqual(s.cube_seen['xy'], (120.0, 10.0))
        self.assertEqual(s.cube_seen['normals'], ())

    def test_feed_admission_target_shake_and_stop_restore_light(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels.update({NeedId.PLAY: 10, NeedId.ENERGY: 10})
        s.cube_connections.update({1: {'color': 'green'}, 2: {'color': 'red'}})
        event = p.receive('feed_request')
        p.reserve(wheels=True)
        p.admit(event, self.now + 1)
        s._moteur_open_feed(event, self.now)
        self.assertEqual(s.cube_connections[1]['color'], 'blue')
        cooldown = s.brain.CUBE_COOLDOWN
        s.cube_shake_until.update({1: self.now - 1 + cooldown, 2: self.now + 1 + cooldown})
        s._moteur_feed_tick(self.now + 2)
        self.assertIsNotNone(s._moteur_feed)
        self.assertEqual(p.needs.model.level(NeedId.ENERGY), 10)
        s.cube_shake_until[1] = self.now + 3 + cooldown
        s._moteur_feed_tick(self.now + 4)
        self.assertIsNone(s._moteur_feed)
        self.assertEqual(s.cube_connections[1]['color'], 'green')
        self.assertIs(p.needs.model.bracket(NeedId.ENERGY), Bracket.FULL)
        self.assertIs(p.needs.model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIn('feed_success', [e.kind for e in p.pending])
        p.needs.model.levels[NeedId.PLAY] = 10
        event = p.receive('feed_request', rank=25)
        p.reserve(wheels=True)
        p.admit(event, self.now + 5)
        s._moteur_open_feed(event, self.now + 4)
        s.command('stop', {})
        self.assertIsNone(s._moteur_feed)
        self.assertEqual(s.cube_connections[1]['color'], 'green')
        self.assertEqual(p.needs.model.level(NeedId.PLAY), 10)

    def test_peekaboo_requires_face_at_reservation_and_playback(self):
        s, p = self.s, self.s.moteur
        event = p.receive('peekaboo')
        with patch.object(s, '_face_in_view', return_value=False):
            self.tick()
            self.assertEqual(event.state, 'pending')
            self.assertTrue(s._moteur_playback_blocked(event, self.c, self.now))
        with patch.object(s, '_face_in_view', return_value=True):
            self.assertFalse(s._moteur_playback_blocked(event, self.c, self.now))

    def test_feed_times_out_or_closes_when_cube_connection_is_replaced(self):
        s, p = self.s, self.s.moteur
        p.needs.model.levels[NeedId.PLAY] = 10
        for replace_cube in (False, True):
            with self.subTest(replace_cube=replace_cube):
                s.cube_connections[1] = {'color': 'red'}
                event = p.receive('feed_request')
                p.reserve(wheels=True)
                p.admit(event, self.now + 1)
                s._moteur_open_feed(event, self.now)
                if replace_cube:
                    s.cube_connections[1] = {'color': 'green'}
                s._moteur_feed_tick(self.now + (1 if replace_cube else 20))
                self.assertIsNone(s._moteur_feed)
                self.assertIsNone(p.active)
                self.assertEqual(s.cube_connections[1]['color'], 'green' if replace_cube else 'red')
                self.assertEqual(p.needs.model.level(NeedId.PLAY), 10)

    def test_autonomous_cube_reservation_requires_fresh_sighting_and_gate_admission(self):
        s, p = self.s, self.s.moteur
        place(self.c)
        event = p.receive('freeplay', family='cube_play', situation='carry', wheels=True)
        self.tick()
        self.assertEqual(event.state, 'pending')
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        with patch.object(s, '_navigation_pose', return_value=Mock(x_mm=0, y_mm=0, heading_rad=0)):
            self.tick()
        self.assertEqual(event.state, 'reserved')
        self.assertEqual(s.cube_play.game, 'carry')
        self.assertIsNone(p.active)
        s._moteur_cube_motion(Refusal('edge', 'test'))
        self.assertEqual(event.state, 'refused')
        self.assertIsNone(s.cube_play)
        roll = p.receive('freeplay', family='cube_play', situation='roll', wheels=True)
        with patch.object(s, '_navigation_pose', return_value=Mock(x_mm=0, y_mm=0, heading_rad=0)):
            self.tick()
        s._moteur_cube_motion(Mock())
        self.assertIs(p.active, roll)
        s.command('stop', {})
        self.assertIsNone(s.cube_play)
        self.assertIsNone(p.active)

    def start_carry(self, game='carry'):
        s = self.s
        place(self.c)
        self.c.set_lift_height = Mock()
        self.c.move_lift = Mock()
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        with patch.object(s, '_navigation_pose', return_value=pose):
            self.assertIsNone(s._start_cube_play(self.c, self.now, game=game))

    def test_cube_game_result_is_counted_once_even_when_the_reaction_is_deferred(self):
        s, p = self.s, self.s.moteur
        self.start_carry()
        s.companion_busy_until = self.now + 5
        with patch.object(p, 'outcome') as outcome, patch.object(s.besoins, 'apply') as needs:
            s._companion_react('cube_sad', self.c, self.now)
            item = s.reactions.pending.pop()
            self.assertTrue(item.cube_game)
            s.cube_play, s.companion_busy_until = None, 0
            with patch.object(s, '_play_companion_clip'), patch('threading.Thread'):
                s._companion_react('cube_sad', self.c, self.now, pending=item)
        outcome.assert_not_called()
        needs.assert_not_called()

    def test_autonomous_carry_respects_unlocks_and_explore_setting(self):
        s, p = self.s, self.s.moteur
        place(self.c)
        s.cube_seen = {'at': self.now, 'xy': (250, 0), 'name': 'MARKER_LIGHTCUBEI_FRONT'}
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        event = p.receive('freeplay', family='cube_play', situation='carry', wheels=True)
        with patch.object(s, '_navigation_pose', return_value=pose):
            for unlocked, explore in ((('tap',), True), (('carry',), False), (('roll',), True)):
                s.stage_behavior, s.companion_explore = Mock(unlocked_games=unlocked), explore
                self.tick()
                self.assertIsNone(s.cube_play, (unlocked, explore))
            s.stage_behavior, s.companion_explore = Mock(unlocked_games=('carry',)), True
            self.tick()
        self.assertEqual(event.state, 'reserved')
        self.assertEqual(s.cube_play.game, 'carry')

    def test_own_cube_movement_does_not_reset_boredom(self):
        s, p = self.s, self.s.moteur
        self.start_carry()
        s.cube_connections[1] = {'type': 'LIGHTCUBE1', 'color': 'off'}
        p.boredom, p.last_interaction = 2, self.now - 100
        s.cube_pending_moves[1] = self.now
        s.cube_signal_at = self.now
        s._moteur_absorb_own_cube()
        self.tick()
        self.assertEqual((p.boredom, s.cube_pending_moves), (2, {}))
        s.cube_pending_moves[1] = self.now + 5
        s._stop_cube_play('interrupted')
        self.assertNotIn(1, s.cube_pending_moves)

    def test_tap_in_feed_window_does_not_start_a_game(self):
        from pycozmo.protocol_encoder import ObjectTapped

        s = self.s
        s.cube_connections[1] = {'type': 'LIGHTCUBE2', 'color': 'blue'}
        with patch.object(s, '_prepare_game') as prepare:
            s._moteur_feed = Mock()
            s._on_cube_signal(self.c, ObjectTapped(timestamp=1, object_id=1))
            prepare.assert_not_called()
            s._moteur_feed = None
            s._on_cube_signal(self.c, ObjectTapped(timestamp=2, object_id=1))
            prepare.assert_not_called()

    def test_interrupted_carry_puts_the_cube_down_but_not_after_stop(self):
        s = self.s
        for stop in (False, True):
            with self.subTest(stop=stop):
                self.start_carry()
                s.cube_carried = True
                if stop:
                    s.command('stop', {})
                else:
                    s._stop_cube_play('interrupted')
                self.assertTrue(s.cube_carried)
                self.assertEqual(s.cube_put_down_due, not stop)
                # A held robot waits; a grounded one lowers the lift, unless Stop intervened.
                self.c.robot_status = 8
                s._put_down_tick(self.now)
                self.assertIsNone(s.put_down_run)
                self.c.robot_status = 0
                self.c.set_lift_height.reset_mock()
                with patch.object(s, '_navigation_pose', return_value=None):
                    s._put_down_tick(self.now)
                    if stop:
                        self.assertIsNone(s.put_down_run)
                        self.c.set_lift_height.assert_not_called()
                    else:
                        self.c.set_lift_height.assert_called_once()
                        s._put_down_tick(s.put_down_run['until'])
                        self.assertFalse(s.cube_carried)

    def test_stack_rejects_other_frame_and_keeps_firmware_disabled(self):
        from cozmonaute.cube_stacks import CubePosition

        s = self.s
        pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)
        frame = (s.pose_reference, pose.origin_id)
        first, second = 'LIGHTCUBE1', 'LIGHTCUBE2'
        s.world.seen(first, (180, 0), 1, 180, self.now)
        s.world.seen(second, (280, 0), 1, 280, self.now)
        top = CubePosition(first, (180, 0, 0), 2, 0, self.now, frame)
        base = CubePosition(second, (280, 0, 0), 2, 0, self.now, (s.pose_reference, 2))
        s.world.camera_positions.update({first: top, second: base})
        with patch.object(s, '_navigation_pose', return_value=pose), patch.object(s, '_start_fw_dock') as dock:
            self.assertEqual(s._start_cube_play(self.c, self.now, game='stack'), 'Show Cozmo two separate cubes first.')
            s.world.camera_positions[second] = CubePosition(second, (280, 0, 0), 2, 0, self.now, frame)
            self.assertIn('identity of the cube placed high is not guaranteed',
                          s._start_cube_play(self.c, self.now, game='stack'))
            dock.assert_not_called()
        self.assertIsNone(s.cube_play)

    def test_battery_refusal_backs_off_after_playback_attempt(self):
        s = self.s
        engine = s.moteur
        engine.last_expression = self.now - 30
        self.c.battery_voltage = 3.0

        def run_worker(*, target, args, **kwargs):
            return Mock(start=lambda: target(*args))

        with patch('cozmonaute.session.engine.threading.Thread', side_effect=run_worker), \
                patch.object(s.motion, 'play_clip', return_value=Refusal('battery', 'test')) as play, \
                patch.object(s, '_event') as journal:
            self.tick()
            for offset in (.1, .2, .3, 1, 2):
                self.tick(offset)
            play.assert_called_once()
            journal.assert_any_call('1 fallback/bored refused (motion_gate:battery)', category='robot.engine')
            self.assertFalse(engine.cooldowns)
            self.assertIsNone(engine.active)

    def test_legacy_queue_plays_expires_and_refuses_with_trace(self):
        s = self.s
        s.companion_busy_until = self.now + .1
        s._companion_react('cube_colour', self.c, self.now)
        self.assertEqual([item.situation for item in s.reactions.pending], ['cube_colour'])
        s.reactions.pending.append(Pending('robot_greeting', self.now - 3, self.now, None, s.brain_generation))
        s.reactions.pending.append(Pending('game_finish_win', self.now, self.now + 2, None, s.brain_generation - 1))
        with patch('cozmonaute.session.clips.threading.Thread') as thread, patch.object(s, '_event') as event:
            self.tick(.2)
            worker = thread.call_args.kwargs
            self.assertEqual(worker['args'][5], 'cube_colour')
            with patch.object(s, '_try_play_companion_clip', return_value=True):
                worker['target'](*worker['args'], **worker['kwargs'])
            event.assert_any_call('cube_colour played', category='robot.reaction')
            event.assert_any_call('robot_greeting expired', category='robot.reaction')
            event.assert_any_call('game_finish_win refused:superseded', category='robot.reaction')
        self.assertFalse(s.reactions.pending)

    def test_game_retry_retains_legacy_context(self):
        s = self.s
        s.game = Mock(active=True, state='waking')
        context = s.game_generation, s.game.state
        item = Pending('game_body_wake', self.now, self.now + 2, None, s.brain_generation, context)
        s.reactions.pending.append(item)
        with patch.object(s, '_companion_react') as react:
            self.tick()
            react.assert_called_once_with(item.situation, self.c, self.now, None, pending=item)
        s.game = Mock(active=False)

    def test_activity_owners_block_exploration_and_freeplay(self):
        s = self.s
        s.companion_wheels = s.companion_explore = True
        event = s.moteur.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        with patch.object(s, '_start_explore') as explore, patch.object(s.moteur, 'background') as background:
            for slot in ('searching', 'escape_lease', 'cube_play', 'cube_search', 'put_down_run',
                         'fw_dock', 'learning_trial'):
                with self.subTest(slot=slot), patch.object(s, slot, True):
                    self.tick()
                    self.assertEqual(event.state, 'pending')
            s.escape.steps.append(object())
            self.tick()
            s.escape.steps.clear()
            with patch.object(s, '_preparing_game', return_value=True):
                self.tick()
            explore.assert_not_called()
            background.assert_not_called()
            self.tick()
            explore.assert_called_once()

    def test_search_started_during_clip_build_keeps_media_ownership(self):
        s = self.s
        event = s.moteur.receive('freeplay', situation='fun', family='idle')
        with patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
        self.assertEqual(event.state, 'reserved')
        worker = thread.call_args.kwargs
        with patch.object(s, 'searching', True), patch.object(s.motion, 'play_clip') as play:
            worker['target'](*worker['args'])
            play.assert_not_called()
        self.assertEqual(event.state, 'pending')
        self.assertIsNone(s.moteur.active)

    def test_user_search_takes_over_admitted_exploration_and_keeps_sweeping(self):
        s, c = self.s, self.c
        place(c)
        c.set_lift_height = Mock()
        s.companion_wheels = s.companion_explore = True
        engine = s.moteur
        event = engine.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        self.tick()
        s.explore.pause_until = self.now
        s._explore_tick(self.now)
        self.assertEqual(event.state, 'admitted')
        self.assertEqual(s.motion.origin, 'compagnon')

        s.autonomy = s.camera_enabled = True
        s.vision = Mock()
        s.face_time = self.now
        s.command('search', {'enabled': True})
        now = s.search_started
        c.commands.clear()
        s._search_tick(now)
        s._explore_tick(now)
        self.assertIsNone(s.explore)
        self.assertEqual(event.state, 'interrupted')
        self.assertEqual(s.motion.origin, 'interface')
        self.assertAlmostEqual(s.drive_deadline, now + .6)
        s._drive_deadline_tick(now + .61)
        s.state_at = s.face_time = time.monotonic()
        s._search_tick(now + 1.25)
        self.assertTrue(s.searching)
        self.assertTrue(s.search_wheels_active)
        self.assertEqual(s.search_step, 2)
        self.assertEqual(c.commands.count(('drive', -25, 25)), 2)
        self.assertFalse(engine.failures)

    def test_raw_cliff_on_charger_keeps_landing_pending_until_expiry(self):
        s, c = self.s, self.c
        c.robot_status = 0x5000
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_near_charger', return_value=True), \
                patch.object(s, '_event') as journal, patch.object(s, '_moteur_play') as play:
            event = s.moteur.receive('landing', situation='put_down')
            for tick in range(101):
                clock.return_value = self.now + tick / 10
                self.tick(tick / 10)
            play.assert_not_called()
        self.assertEqual([call.args[0].split()[2] for call in journal.call_args_list
                          if call.kwargs.get('category') == 'robot.engine'],
                         ['received', 'pending', 'expired'])
        self.assertEqual(event.state, 'expired')

    def test_groggy_mood_follows_admitted_recovery(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood:
            for severity, expected in ((1, 'secoue_apres'), (2, 'secoue_fort')):
                with self.subTest(severity=severity):
                    s._moteur_groggy_mood_at = -math.inf
                    s.moteur.groggy = severity
                    event = s.moteur.recover()
                    self.tick()
                    self.assertEqual(event.state, 'admitted')
                    mood.assert_called_once_with(expected, apply_needs=False)
                    mood.reset_mock()
                    s.moteur.finish()
                    s.companion_busy_until = 0

    def test_own_groggy_head_track_never_regenerates_grogginess(self):
        """Field 2026-12-18: the groggy head track read as a shake; 82 severe dizzy spells."""
        from types import SimpleNamespace
        from support.shake import head_track
        s, c = self.s, self.c
        for flags, label in ((0x1000 | 0x2000, 'on charger'), (0, 'on the table')):
            with self.subTest(label):
                s.shake_detector.reset()
                s.robot_shaken_at = None
                s._shake_motion_until = s._companion_body_until = self.now + 10
                c.robot_status = flags
                for at, accel, gyro in head_track(self.now):
                    c.accel = SimpleNamespace(**dict(zip('xyz', accel)))
                    c.gyro = SimpleNamespace(**dict(zip('xyz', gyro)))
                    s._detect_robot_shake(c, at)
                self.assertIsNone(s.robot_shaken_at)
                self.assertFalse(s.shake_detector.still_shaking)

    def test_charger_blinds_shake_onset_until_lifted(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        s._shake_motion_until = s._companion_body_until = 0
        s.motion.body_until = -math.inf

        def shake(flags):
            s.shake_detector.reset()
            s.robot_shaken_at = None
            c.robot_status = flags
            for i in range(50):
                quiet = i < 10  # seeds the gravity reference
                c.accel = SimpleNamespace(x=0 if quiet else (-1) ** i * 18000, y=0, z=9810)
                c.gyro = SimpleNamespace(x=0 if quiet else 5, y=0, z=0)
                with patch.object(s, '_brain_tick'):
                    s._detect_robot_shake(c, self.now + i * .03)
            return s.robot_shaken_at

        self.assertIsNotNone(shake(0))
        self.assertIsNone(shake(0x1000))
        self.assertIsNotNone(shake(0x1000 | 0x8))

    def test_groggy_mood_hit_at_most_once_per_minute(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood, \
                patch('cozmonaute.session.engine.time.monotonic', return_value=self.now):
            for _ in range(2):
                s.moteur.groggy = 2
                s.moteur.recover()
                self.tick()
                s.moteur.finish()
                s.companion_busy_until = 0
        self.assertEqual([call.args[0] for call in mood.call_args_list if call.args[0].startswith('secoue')],
                         ['secoue_fort'])

    def test_look_for_cube_lowers_the_head_and_requests_a_look(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        s.camera_enabled = True
        s._marker_catalog = object()
        c.head_angle = SimpleNamespace(radians=math.radians(-6.6))
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        event = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(event)
        with patch.object(s.motion, 'head', return_value=None) as head:
            s._moteur_look_for_cube(event, c, self.now)
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        self.assertEqual(event.state, 'admitted')
        self.assertTrue(s.cube_look_wanted)
        self.assertGreater(s.cube_glance_until, self.now)
        s._episode_cancel('test')
        refused = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(refused)
        with patch.object(s.motion, 'head', return_value=Refusal('stop_latched', 'test')):
            s._moteur_look_for_cube(refused, c, self.now)
        self.assertEqual(refused.state, 'refused')

    def test_session_schedules_look_for_cube_without_fresh_sighting(self):
        s = self.s
        s.cube_seen = {'at': self.now - 263, 'xy': (100, 0), 'name': 'x', 'distance': 134, 'normals': ()}
        with patch.object(s.moteur, 'background', wraps=s.moteur.background) as background:
            self.tick()
        self.assertFalse(background.call_args.kwargs['cube_seen_fresh'])
        s.cube_seen['at'] = self.now - 5
        with patch.object(s.moteur, 'background') as background:
            self.tick()
        self.assertTrue(background.call_args.kwargs['cube_seen_fresh'])

    def test_slow_detection_of_a_fresh_frame_is_not_stale(self):
        """Field 2026-12-18: 20/20 'stale_image' while image_age_s was 0.02."""
        from types import SimpleNamespace
        s = self.s
        image = SimpleNamespace(width=320, height=240)
        with patch('cozmonaute.perception.detect_markers', return_value={'observations': []}), \
                patch('cozmonaute.perception.sightings', return_value=[]), \
                patch('cozmonaute.session.cube_activities.time.monotonic', return_value=self.now + 1.5):
            # Fresh at dispatch, 1.5 s of detection on a small CPU.
            s._watch_cubes(image, (0, 0, 0), -12, False, observed_at=self.now - .02, dispatched_at=self.now)
            self.assertEqual(s.look_recent[-1], 'no_marker_candidate')
            self.assertEqual(s.cube_look_timing, {'frame_age_s': .02, 'detect_s': 1.5})
            # Already old when handed to the detector: that one is stale.
            s._watch_cubes(image, (0, 0, 0), -12, False, observed_at=self.now - 1, dispatched_at=self.now)
            self.assertEqual(s.look_recent[-1], 'stale_image')

    def test_glance_lowers_a_mid_head_to_the_table_target(self):
        from types import SimpleNamespace
        s = self.s
        place(self.c)
        self.c.head_angle = SimpleNamespace(radians=math.radians(-6.6))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head:
            s._cube_watch_tick(self.now)
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        # Already at the target: no glance, a normal look instead.
        self.c.head_angle.radians = math.radians(-12)
        s.cube_glance_next = s.cube_watch_next = 0.0
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None) as head, \
                patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
            s._cube_watch_tick(self.now)
        head.assert_not_called()
        thread.assert_called_once()

    def test_charger_calm_status(self):
        s = self.s
        self.sample_body(0, (0, 0, 9810), flags=0x1000)
        self.sample_body(.5, (0, 0, 9810), flags=0x1000)
        status = s._moteur_charger_status(self.now + 2)
        self.assertTrue(status['active'])
        self.assertEqual(status['families'], ['calm', 'social'])
        self.assertFalse(status['auto_exit'])
        self.sample_body(1, (0, 0, 9810), flags=0)
        self.sample_body(1.5, (0, 0, 9810), flags=0)
        self.assertFalse(s._moteur_charger_status(self.now + 2)['active'])

    def test_retreat_completion_merges_with_recent_cliff_expression(self):
        s, c = self.s, self.c
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_event') as journal:
            cliff = s.moteur.receive('cliff')
            s.moteur.admit(s.moteur.reserve(wheels=True), self.now + 1)
            clock.return_value = self.now + 3
            s.moteur.advance()
            self.assertEqual(cliff.state, 'done')
            s._run_retreat_commands(c, [('done', 'safe')], clock.return_value)
            self.assertFalse(s.moteur.pending)
            journal.assert_any_call('2 cliff/cliff merged (cliff_event_1)', category='robot.engine')
            clock.return_value = self.now + s.moteur.CLIFF_MERGE_S + .001
            self.assertEqual(s.moteur.receive('cliff').state, 'pending')

    def test_charger_seed_stop_resume_and_flicker(self):
        s, c = self.s, self.c
        c.robot_status = 0x1000
        with patch.object(s.moteur, 'receive', wraps=s.moteur.receive) as receive:
            self.tick()
            s.command('stop', {})
            self.tick(.1)
            s.command('resume', {})
            s.brain.start(self.now + .2)
            self.tick(.2)
            for offset, flag in ((.3, 0), (.4, 0x1000), (.5, 0), (.6, 0x1000)):
                c.robot_status = flag
                self.tick(offset)
            receive.assert_not_called()
            # A sustained disconnect and reconnect establishes a new contact.
            c.robot_status = 0
            self.tick(.7)
            self.tick(1.1)
            c.robot_status = 0x1000
            with patch.object(s.moteur, 'reserve', return_value=None):
                self.tick(1.2)
                self.tick(1.6)
                c.robot_status = 0
                self.tick(1.7)
                self.tick(2.1)
                c.robot_status = 0x1000
                self.tick(2.2)
                self.tick(2.6)
            receive.assert_called_once_with('landing', situation='placed_on_charger')

    def test_put_down_survives_flicker_during_release(self):
        s, c = self.s, self.c
        with patch.object(s.moteur, 'reserve', return_value=None):
            c.robot_status = 8
            self.tick()
            c.robot_status = 0x1000
            self.tick(.1)
            self.assertFalse(s.moteur.pending)
            c.robot_status = 0
            self.tick(.2)
        self.assertEqual([(e.kind, e.situation) for e in s.moteur.pending], [('landing', 'put_down')])

    def test_pickup_applies_legacy_mood_once_per_edge(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood, patch.object(s.moteur, 'reserve', return_value=None):
            self.tick()
            self.c.robot_status = 8
            self.tick(.1)
            self.tick(.2)
            mood.assert_called_once_with('souleve', apply_needs=True)
            self.assertEqual(s.moteur.pending[0].kind, 'pickup')

    def test_first_face_commits_milestone_and_submits_at_cooldown(self):
        s = self.s
        s.life = {'stade': 'adulte'}
        s.first_face_pending = True
        s.last_face_seen_at = self.now
        with patch.object(s.memoire, 'add_milestone') as milestone, \
                patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
            args = thread.call_args.kwargs['args']
            self.assertEqual(args[0].situation, 'first_face')
            self.assertTrue(s.first_face_pending)
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*args)
            self.assertFalse(s.first_face_pending)
            self.assertEqual(milestone.call_args.args[0], 'premier_visage')
            thread.reset_mock()
            s.last_face_seen_at = self.now + 6
            with patch.object(s.moteur, 'background'):
                self.tick(6)
            thread.assert_not_called()
            self.assertFalse(s.moteur.pending)

    def test_stale_face_is_refused_fast_and_fist_bump_waits_and_expires(self):
        s = self.s
        face = s.moteur.receive('face')
        with patch.object(s.moteur, '_probable', return_value=True):
            bump = s.moteur.receive('fist_bump')
        with patch('cozmonaute.session.engine.threading.Thread') as thread:
            self.tick()
            # No face seen recently: the greeting is refused now, not after 35 s.
            self.assertEqual([face.state, bump.state], ['refused', 'pending'])
            with patch.object(s.moteur, 'clock', return_value=self.now + 36), \
                    patch.object(s.moteur, 'background'):
                self.tick(36)
            self.assertEqual(bump.state, 'expired')
            thread.assert_not_called()

    def test_recent_face_admitted_after_glimpse_and_preempts_unstarted_freeplay(self):
        s = self.s
        build = s.moteur.receive('freeplay', situation='fun', family='idle')
        s.moteur.pending.remove(build)
        s.moteur.transition(build, 'reserved')
        s._moteur_build = build
        # Glimpsed 2 s ago: out of the 1.2 s in-view window, still greeted.
        s.last_face_seen_at = self.now - 2
        face = s.moteur.receive('face')
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick()
        self.assertEqual(build.state, 'refused')
        self.assertIs(s._moteur_build, face)
        self.assertEqual(thread.call_args.kwargs['args'][0], face)

    def _admit_background(self, kind='freeplay', family='idle', situation='fun'):
        s = self.s
        clip = s.moteur.receive(kind, family=family, situation=situation)
        self.assertIs(s.moteur.reserve(wheels=True), clip)
        s.moteur.admit(clip, time.monotonic() + 8, media_grace=s.MOTEUR_MEDIA_GRACE_S)
        s.companion_busy_until = time.monotonic() + 8     # the clip holds the media channel
        return clip

    def test_face_just_after_freeplay_starts_is_admitted_within_two_seconds(self):
        """Review 2026-12-18: an active freeplay clip (or a 3.4 s look_for_cube) held the greeting back."""
        from pycozmo.anim import PreprocessedClip
        s, c = self.s, self.c
        c.cancel_anim = Mock()
        for situation, family in (('fun', 'idle'), ('look_for_cube', 'objects')):
            with self.subTest(situation=situation):
                s.moteur.cooldowns.clear()
                s._moteur_face_due = 0
                s._moteur_face_greeted = False   # each subtest starts with a new arrival
                clip = self._admit_background(family=family, situation=situation)
                # A face appears just after the clip started.
                s.last_face_seen_at = time.monotonic()
                with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                        patch.object(s.moteur, 'background'):
                    self.tick(time.monotonic() - self.now)
                face = thread.call_args.kwargs['args'][0]
                self.assertEqual((face.kind, face.state), ('face', 'reserved'))
                with patch.object(s, '_build_expression_clip', return_value=PreprocessedClip({0: []})), \
                        patch.object(s.motion, 'play_clip', return_value=None):
                    s._moteur_play(*thread.call_args.kwargs['args'])
                self.assertEqual(face.state, 'admitted')
                self.assertEqual(clip.state, 'interrupted')
                c.cancel_anim.assert_called()
                self.assertLess(face.admitted_at - face.received_at, 2)
                s.moteur.finish()
                s.companion_busy_until = 0
                c.cancel_anim.reset_mock()

    def test_face_waits_behind_an_urgent_reaction_clip(self):
        s = self.s
        landing = s.moteur.receive('landing')
        self.assertIs(s.moteur.reserve(wheels=True), landing)
        s.moteur.admit(landing, time.monotonic() + 8)
        s.companion_busy_until = time.monotonic() + 8
        s.last_face_seen_at = time.monotonic()
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertIs(s.moteur.active, landing)
        self.assertEqual([event.kind for event in s.moteur.pending], ['face'])

    def test_cube_inspect_rechecks_freshness_at_reservation_and_playback(self):
        s, c = self.s, self.c
        from types import SimpleNamespace
        c.head_angle = SimpleNamespace(radians=0.0)
        s.camera_enabled = True
        s._marker_catalog = object()
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_seen = {'at': time.monotonic(), 'xy': (100, 0), 'name': 'x', 'distance': 134, 'normals': ()}
        # Queued fresh, reserved after the sighting expired: look for the cube.
        queued = s.moteur.receive('freeplay', situation='cube_inspect', family='objects')
        s.cube_seen['at'] = time.monotonic() - 30
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'), \
                patch.object(s.motion, 'head', return_value=None) as head:
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertEqual((queued.situation, queued.state), ('look_for_cube', 'admitted'))
        self.assertAlmostEqual(head.call_args.args[2], math.radians(-12))
        s._episode_cancel('test')
        s.moteur.cooldowns.clear()
        s.cube_seen['at'] = time.monotonic()
        # Reserved fresh, invalidated while the clip was being built.
        built = s.moteur.receive('freeplay', situation='cube_inspect', family='objects')
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'):
            self.tick(time.monotonic() - self.now)
        self.assertIs(thread.call_args.kwargs['args'][0], built)
        s.cube_seen = None
        with patch.object(s, '_build_expression_clip') as build, \
                patch.object(s.motion, 'play_clip') as play:
            s._moteur_play(*thread.call_args.kwargs['args'])
        play.assert_not_called()
        self.assertEqual((built.state, built.situation), ('pending', 'cube_inspect'))
        built.retry_at = -math.inf
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s.moteur, 'background'), \
                patch.object(s.motion, 'head', return_value=None):
            self.tick(time.monotonic() - self.now)
        thread.assert_not_called()
        self.assertEqual((built.situation, built.state), ('look_for_cube', 'admitted'))

    def test_docked_with_face_refuses_pre_queued_song_and_rests_peekaboo(self):
        s, c = self.s, self.c
        s.moteur.next_sing = s.moteur.next_trick = math.inf
        song = s.moteur.receive('sing')
        building = s.moteur.receive('trick', situation='fun')
        s.moteur.pending.remove(building)
        s.moteur.transition(building, 'reserved')
        s._moteur_build = building
        # A social clip just played: social is resting.
        s.moteur.freeplay.admitted('social')
        s.moteur.next_peekaboo = s.moteur.next_freeplay = 0
        s.last_face_seen_at = time.monotonic()
        s._moteur_face_due = math.inf
        c.robot_status = 0x1000
        with patch('cozmonaute.session.engine.threading.Thread') as thread, \
                patch.object(s, '_event') as journal:
            self.tick(time.monotonic() - self.now)
            self.tick(time.monotonic() - self.now + .5)
        self.assertEqual(song.state, 'refused')
        self.assertEqual(building.state, 'refused')
        # Only calm-mode work may be in flight now (a calm family clip).
        self.assertIn(getattr(s._moteur_build, 'family', None), (None, 'calm'))
        lines = [call.args[0] for call in journal.call_args_list]
        self.assertIn(f'{song.id} sing/sing refused (on_charger)', lines)
        self.assertIn(f'{building.id} trick/fun refused (on_charger)', lines)
        self.assertFalse([event for event in s.moteur.pending if event.kind == 'peekaboo'])
        started = [call.kwargs['args'][0] for call in thread.call_args_list]
        self.assertFalse([event for event in started if event.kind in ('sing', 'trick', 'peekaboo')])
        # Playback recheck: a song reserved before docking never starts after it.
        late = s.moteur.receive('sing')
        s.moteur.pending.remove(late)
        s.moteur.transition(late, 'reserved')
        s._moteur_build = late
        with patch.object(s, '_build_expression_clip'), patch.object(s.motion, 'play_clip') as play:
            s._moteur_play(late, c, s.brain_generation, True)
        play.assert_not_called()
        self.assertEqual(late.state, 'pending')

    def test_look_for_cube_detects_only_a_frame_taken_after_the_head_lowered(self):
        from types import SimpleNamespace
        s, c = self.s, self.c
        place(c)
        c.head_angle = SimpleNamespace(radians=math.radians(20))
        s.camera_enabled = True
        s.raw_image = object()
        s.raw_image_at = self.now
        s.raw_image_head = math.radians(20)
        s._marker_catalog = object()
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        event = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
        s.moteur.pending.remove(event)
        with patch.object(s.motion, 'head', return_value=None):
            s._moteur_look_for_cube(event, c, self.now)
        with patch.object(s, '_marker_catalog_loaded', return_value=object()), \
                patch.object(s.motion, 'head', return_value=None), \
                patch.object(s, '_camera_activity'), \
                patch('cozmonaute.session.cube_activities.threading.Thread') as thread:
            # Head still travelling: no look yet, the request stays armed.
            s._cube_watch_tick(self.now + .1)
            # Settled, but the newest frame predates the lowering.
            s._cube_watch_tick(self.now + .9)
            thread.assert_not_called()
            self.assertTrue(s.cube_look_wanted)
            # A frame captured after the head came down: detected.
            c.head_angle.radians = s.raw_image_head = math.radians(-12)
            s.raw_image_at = self.now + .85
            s._cube_watch_tick(self.now + .9)
            thread.assert_called_once()
            self.assertAlmostEqual(thread.call_args.kwargs['args'][2], -12)
            self.assertTrue(thread.call_args.kwargs['args'][3])
            # A frame that never comes gives up explicitly, not with a head-up look.
            thread.reset_mock()
            s.cube_watch_worker = None
            s._episode_cancel('test')
            retry = s.moteur.receive('freeplay', situation='look_for_cube', family='objects')
            s.moteur.pending.remove(retry)
            s._moteur_look_for_cube(retry, c, self.now + 10)
            c.head_angle.radians = s.raw_image_head = math.radians(20)
            s._cube_watch_tick(self.now + 11.9)
            thread.assert_not_called()
            self.assertEqual(s.look_recent[-1], 'stale_image')
            self.assertFalse(s.cube_look_wanted)

    def test_session_events_replenish_needs_without_changing_battery(self):
        s = self.s
        model = s.moteur.needs.model
        voltage = self.c.battery_voltage
        model.levels.update(dict.fromkeys(NeedId, 0))
        s._mood_event('visage_vu')
        self.assertGreater(model.level(NeedId.PLAY), 0)
        self.assertEqual(model.level(NeedId.ENERGY), 0)
        self.c.robot_status = 0x2000
        self.tick()
        self.tick(s.MOTEUR_CHARGE_INTERVAL_S)
        self.assertGreater(model.level(NeedId.ENERGY), 0)
        s._remember('jeu_fini', data={'jeu': 'test', 'gagne': True})
        self.assertIs(model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIs(model.bracket(NeedId.ENERGY), Bracket.FULL)
        s._mood_event('entretien')
        self.assertIs(model.bracket(NeedId.REPAIR), Bracket.FULL)
        self.assertEqual(model.num_damaged_parts, 0)
        self.assertEqual(self.c.battery_voltage, voltage)
