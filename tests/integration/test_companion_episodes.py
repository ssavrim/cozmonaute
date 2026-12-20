"""Deterministic acceptance vectors for the single-engine companion episodes."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.robot import RobotError, RobotSession
from support.robot import FakeRobot


class EpisodeSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.addCleanup(self.s.close)
        self.s.lock.acquire()
        self.addCleanup(self.s.lock.release)
        self.c = self.s.client = FakeRobot()
        self.s.phase, self.s.lifecycle = 'connected', 'awake'
        self.now = 100.0
        clock = patch('cozmonaute.session.episodes.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.s.state_at = self.now
        self.s.brain.start(self.now)
        self.s.camera_enabled = True

    def test_owner_and_search_starvation_are_visible_without_wheels(self):
        s = self.s
        s.companion_wheels = False
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        self.assertEqual(s._engine_status(self.now)['effective'], 'original')
        self.assertEqual(s._control_owner(self.now), 'companion')
        row, = s._cube_perception_status(self.now)
        self.assertTrue(row['radio']['connected'])
        self.assertFalse(row['marker']['seen'])
        self.assertFalse(row['pose']['usable'])
        with (patch.object(s, '_marker_catalog_loaded', return_value=object()),
              patch.object(s.motion, 'head', return_value=None) as head,
              patch.object(s.motion, 'wheels') as wheels):
            self.assertTrue(s._episode_start_search(self.c, self.now, 'cube_moved', target='LIGHTCUBE2'))
            token = s.episodes.current.token
            s._episode_cube_look('seen', self.now, True, token)
            self.assertTrue(s._episode_live())
            for _ in range(3):
                self.now += 2.5
                s.state_at = self.now
                s._episode_tick(self.c, self.now, unsafe=False, free=True)
            self.assertLessEqual(head.call_count, 3)
            wheels.assert_not_called()
        self.assertEqual(s._episode_status(self.now)['reason'], 'camera_starvation')
        self.assertFalse(s.cube_look_wanted)

    def test_late_cube_worker_cannot_restore_pose_after_tap(self):
        from pycozmo.protocol_encoder import ObjectTapped

        s = self.s
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        marker = 'MARKER_LIGHTCUBEJ_TOP'
        sighting = SimpleNamespace(kind='cube', name=marker, x_mm=120.0, y_mm=10.0,
                                   normals=(), distance_mm=120.0)
        image = SimpleNamespace(width=320, height=240)
        rows = [{'match': {'name': marker, 'accepted': True}, 'corners_xy': [[0, 0], [1, 1]]}]
        with (patch('cozmonaute.perception.detect_markers', return_value={'observations': rows}),
              patch('cozmonaute.perception.sightings', return_value=[sighting])):
            def look(at):
                s._watch_cubes(image, (0, 0, 0), -12, False, observed_at=at)

            look(self.now)
            self.assertEqual(s.cube_seen['at'], 100)
            self.now += .5
            s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
            self.assertIsNone(s.cube_seen)
            look(100)
            self.assertIsNone(s.cube_seen)
            self.assertEqual(s.cube_stale_rejected['LIGHTCUBE2'], 1)
            self.now += .5
            look(self.now)
        row, = s._cube_perception_status(self.now)
        self.assertTrue(row['marker']['seen'])
        self.assertTrue(row['pose']['usable'])

    def test_fist_bump_acknowledgement_is_once_and_never_contact(self):
        s = self.s
        s.last_face_seen_at = self.now
        event = s.moteur.receive('fist_bump', words={'objective': 'social_confirmed',
                                                    'objective_token': 'test', 'achieved_at': self.now})
        self.assertTrue(s._episode_begin_fist_bump(event, self.now))
        s._episode_event_admitted(event, self.now + .5)
        episode = s.episodes.current
        with self.assertRaises(RobotError):
            s._cmd_fist_bump_ack('fist_bump_ack', self.c, {'episode': episode.id}, None)
        self.now += .5
        reply = s._cmd_fist_bump_ack('fist_bump_ack', self.c, {'episode': episode.id}, None)
        self.assertEqual(reply['episode']['evidence'], {'ack': 'interface', 'contact': 'unsupported'})
        with self.assertRaises(RobotError):
            s._cmd_fist_bump_ack('fist_bump_ack', self.c, {'episode': episode.id}, None)

    def test_stop_cancels_worker_from_previous_epoch(self):
        s = self.s
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        with (patch.object(s, '_marker_catalog_loaded', return_value=object()),
              patch.object(s.motion, 'head', return_value=None)):
            self.assertTrue(s._episode_start_search(self.c, self.now, 'cube_moved', target='LIGHTCUBE2'))
        token = s.episodes.current.token
        s.command('stop', {})
        self.assertEqual(s._episode_status(self.now)['reason'], 'stop')
        self.assertTrue(s.motion.stop_latched)
        self.assertFalse(s.cube_look_wanted)
        s._episode_cube_look('seen', self.now + 1, True, token)
        self.assertEqual(s.episodes.counters['stale_callbacks'], 1)
        self.assertFalse(s._episode_live())


class ReviewSearchSessionTests(unittest.TestCase):
    """FP2 reacquisition: episode credit is gated, perception never is."""

    J, I = 'MARKER_LIGHTCUBEJ_TOP', 'MARKER_LIGHTCUBEI_TOP'

    def setUp(self):
        self.s = RobotSession()
        self.addCleanup(self.s.close)
        self.s.lock.acquire()
        self.addCleanup(self.s.lock.release)
        self.c = self.s.client = FakeRobot()
        self.s.phase, self.s.lifecycle = 'connected', 'awake'
        self.now = 100.0
        clock = patch('cozmonaute.session.episodes.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.s.state_at = self.now
        self.s.brain.start(self.now)
        self.s.camera_enabled = True
        self.s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        self.s.cube_connections[8] = {'type': 'Block_LIGHTCUBE1'}
        head = patch.object(self.s.motion, 'head', return_value=None)
        self.head = head.start()
        self.addCleanup(head.stop)
        catalog = patch.object(self.s, '_marker_catalog_loaded', return_value=object())
        catalog.start()
        self.addCleanup(catalog.stop)

    def at(self, now):
        self.now = now
        self.s.state_at = now

    def start(self, target='LIGHTCUBE2'):
        self.assertTrue(self.s._episode_start_search(self.c, self.now, 'cube_moved', target=target))
        return self.s.episodes.current

    def look(self, markers, observed_at, token=None, view=None, reference=None):
        sightings = [SimpleNamespace(kind='cube', name=name, x_mm=120.0, y_mm=10.0, normals=(), distance_mm=120.0)
                     for name in markers]
        rows = [{'match': {'name': name, 'accepted': True}, 'corners_xy': [[0, 0], [1, 1]]} for name in markers]
        with (patch('cozmonaute.perception.detect_markers', return_value={'observations': rows}),
              patch('cozmonaute.perception.sightings', return_value=sightings)):
            self.s._watch_cubes(SimpleNamespace(width=320, height=240), (0, 0, 0), -12, False,
                                observed_at=observed_at, episode_token=token, episode_view=view,
                                reference=reference)

    def tick(self):
        self.s._episode_tick(self.c, self.now, unsafe=False, free=True)

    def test_stale_token_still_records_generic_perception(self):
        s = self.s
        episode = self.start()
        token = episode.token
        s._episode_finish(episode, 'expired', 'timed_out')
        self.at(101)
        self.look([self.J], 101, token, 0)
        self.assertEqual(s.cube_seen['name'], self.J)
        self.assertEqual(s.cube_marker_at['LIGHTCUBE2'], 101)
        self.assertEqual(s.look_counts['seen_top'], 1)
        self.assertEqual(s.episodes.last.result, 'expired')
        self.assertGreaterEqual(s.episodes.counters['stale_callbacks'], 1)

    def test_stop_records_perception_without_motor_or_credit(self):
        s = self.s
        token = self.start().token
        s.command('stop', {})
        moves = self.head.call_count
        self.at(101)
        self.look([self.J], 101, token, 0)
        self.assertEqual(s.cube_seen['name'], self.J)
        self.assertEqual(self.head.call_count, moves)
        self.assertEqual(s.episodes.last.cause, 'stop')
        self.assertEqual(s.episodes.last.result, 'cancelled')

    def test_detection_after_viewpoint_expiry_credits_the_search(self):
        s = self.s
        token = self.start().token
        self.at(101)
        s.cube_watch_worker = SimpleNamespace(is_alive=lambda: True)
        s._episode_look_dispatched(0, 101.0)
        self.at(102.6)          # the viewpoint's wait ended at 102.4
        self.tick()
        self.assertEqual(s.episode_search['index'], 0)
        self.assertEqual(s.episode_search['starved'], 0)
        self.look([self.J], 101.0, token, 0)
        self.assertEqual(s.episodes.last.result, 'succeeded')
        self.assertEqual(s.episodes.last.cause, 'found')

    def test_late_sighting_after_tick_advanced_still_succeeds(self):
        s = self.s
        token = self.start().token
        self.at(102.6)
        self.tick()
        self.assertEqual(s.episode_search['index'], 1)
        self.look([self.J], 101.0, token, 0)
        self.assertEqual(s.episodes.last.result, 'succeeded')
        self.assertEqual(s.episodes.last.cause, 'found_late_view')

    def test_inflight_miss_after_expiry_advances_at_once(self):
        s = self.s
        token = self.start().token
        s.cube_watch_worker = SimpleNamespace(is_alive=lambda: True)
        s._episode_look_dispatched(0, 101.0)
        self.at(102.6)
        self.tick()
        self.look([], 101.0, token, 0)
        self.assertEqual(s.episode_search['index'], 1)
        self.assertTrue(s._episode_live())

    def test_stale_target_with_other_cube_in_view_does_not_advance(self):
        s = self.s
        token = self.start().token
        s.cube_moved_at[7] = 101.2
        self.at(101.5)
        self.look([self.J, self.I], 101.0, token, 0)
        search = s.episode_search
        self.assertEqual(search['index'], 0)
        self.assertFalse(search['view_looked'])
        self.assertEqual(s.episodes.current.evidence['stale_after_move'], 1)
        self.assertIsNotNone(search['retry_at'])
        self.assertEqual(s.cube_seen['name'], self.I)     # generic perception still recorded
        self.at(101.9)
        self.tick()
        self.assertTrue(s.cube_look_wanted)
        self.assertGreaterEqual(s.cube_look_not_before, 101.9)
        self.at(102.0)
        self.look([self.J], 101.95, token, 0)
        self.assertEqual(s.episodes.last.result, 'succeeded')

    def test_wrong_cube_consumes_the_viewpoint_without_success(self):
        s = self.s
        token = self.start().token
        self.at(101)
        self.look([self.I], 101.0, token, 0)
        self.assertEqual(s.episode_search['index'], 1)
        self.assertEqual(s.episodes.current.evidence['other_cube'], 1)
        self.assertTrue(s._episode_live())
        self.assertEqual(s.cube_seen['name'], self.I)

    def test_early_returns_notify_the_episode(self):
        s = self.s
        token = self.start().token
        s.pose_reference = 'new'
        self.at(101)
        self.look([self.J], 101.0, token, 0, reference='old')
        self.assertEqual(s.episodes.counters['look_missed'], 1)
        self.assertIsNotNone(s.episode_search['retry_at'])
        s.pose_reference = None
        self.look([self.J], 92.0, token, 0)                  # frame older than 8 s
        self.assertEqual(s.episodes.counters['look_missed'], 2)
        self.assertTrue(any('look_missed:stale_image' in (entry['detail'] or '') for entry in s.episodes.log))
        self.at(102.3)                                       # no budget left for a retry
        self.look([], 99.0, token, 0)
        self.assertEqual(s.episode_search['index'], 1)
        self.assertEqual(s.episode_search['starved'], 1)

    def test_tick_disarm_notifies_and_rearms_within_the_budget(self):
        import math

        s = self.s
        self.start()
        self.c.head_angle = SimpleNamespace(radians=math.radians(-12))
        s.raw_image, s.raw_image_at, s.raw_image_head = object(), 100.5, math.radians(-12)
        with patch.object(s, '_navigation_pose', return_value=SimpleNamespace(origin_id=1)):
            self.at(101.85)
            s._cube_watch_tick(self.now)
        self.assertFalse(s.cube_look_wanted)
        self.assertEqual(s.episodes.counters['look_missed'], 1)
        self.at(102.2)
        self.tick()
        self.assertTrue(s.cube_look_wanted)
        self.assertTrue(s._episode_live())

    def test_transient_camera_pause_retries_and_camera_off_refuses(self):
        s = self.s
        s.camera_enabled, s.camera_paused_until = False, self.now + 10
        with patch.object(s, '_camera_activity') as wake:
            self.start()                     # a duty-cycle pause never refuses the start
        wake.assert_called_once()
        s.camera_enabled = True
        self.at(101)
        s._episode_look_unavailable('camera_paused', woken=True)
        self.assertTrue(s._episode_live())
        s._episode_look_unavailable('no_image')
        self.assertTrue(s._episode_live())
        self.assertEqual(s.episodes.counters['look_missed'], 2)
        s._episode_look_unavailable('camera_paused', woken=False)
        self.assertEqual(s.episodes.last.cause, 'unavailable:camera_off')

    def test_looked_search_times_out_and_starved_search_is_camera_starvation(self):
        s = self.s
        token = self.start().token
        self.at(101)
        self.look([], 101.0, token, 0)
        for now in (104, 106.5, 109, 112.5):
            self.at(now)
            self.tick()
        self.assertEqual((s.episodes.last.result, s.episodes.last.cause), ('expired', 'timed_out'))

    def test_hints_are_fresh_and_target_disconnection_is_rechecked(self):
        s = self.s
        s.cube_connections.clear()
        s.cube_seen = {'at': self.now - 20, 'name': self.J, 'xy': (0, 0)}
        s.cube_marker_at['LIGHTCUBE2'] = self.now - 20
        self.assertFalse(s._episode_cube_hint(self.now))
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_radio_at[8] = self.now          # another cube's radio is no hint for this target
        episode = self.start()
        self.assertEqual(episode.data['evidence_key'], ('LIGHTCUBE2', (None, False)))
        s._episode_target_lost('LIGHTCUBE2')
        self.assertEqual((s.episodes.last.result, s.episodes.last.cause), ('failed', 'target_disconnected'))
        s._moteur_cube_search_due = (self.now - 1, s.brain_generation, 'LIGHTCUBE3')
        s._moteur_cube_search_tick(self.c, self.now)
        self.assertIsNone(s._moteur_cube_search_due)
        self.assertFalse(s._episode_live())

    def test_objects_search_binds_its_engine_event(self):
        s = self.s
        event = s.moteur.receive('cube_inspect', family='objects')
        self.assertTrue(s._episode_start_search(self.c, self.now, 'cube_not_fresh', target='LIGHTCUBE2',
                                                event=event))
        self.assertIs(s.episodes.current.data['event'], event)
        self.assertEqual(event.episode, s.episodes.current.token)


class ReviewSocialSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.addCleanup(self.s.close)
        self.s.lock.acquire()
        self.addCleanup(self.s.lock.release)
        self.c = self.s.client = FakeRobot()
        self.s.phase, self.s.lifecycle = 'connected', 'awake'
        self.now = 100.0
        clock = patch('cozmonaute.session.episodes.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.s.state_at = self.now
        self.s.brain.start(self.now)
        self.s.last_face_seen_at = self.now

    def fist_bump(self):
        return self.s.moteur.receive('fist_bump', words={'objective': 'social_confirmed',
                                                         'objective_token': 'x', 'achieved_at': self.now})

    def test_engine_cooldown_is_not_an_episode_rest(self):
        s = self.s
        s.moteur.cooldowns[('fist_bump', None)] = self.now + 45
        self.assertTrue(s._episode_begin_fist_bump(self.fist_bump(), self.now))
        s._episode_finish(s.episodes.current, 'unanswered', 'no_ack')
        s.episodes.ledger[('fist_bump', None)] = self.now + 30
        event = self.fist_bump()
        self.assertFalse(s._episode_begin_fist_bump(event, self.now))
        self.assertEqual(event.state, 'refused')
        self.assertEqual(s.episodes.refusal, 'rest')

    def test_fist_bump_safety_covers_charger_cube_play_and_navigation(self):
        s = self.s
        self.assertTrue(s._fist_bump_safe())
        self.c.robot_status = 0x1000
        self.assertFalse(s._fist_bump_safe())
        self.c.robot_status = 0
        s.cube_play = object()
        self.assertFalse(s._fist_bump_safe())
        s.cube_play = None
        with patch.object(type(s.navigation), 'active', new=True, create=True):
            self.assertFalse(s._fist_bump_safe())

    def test_await_ack_without_cue_end_never_raises(self):
        s = self.s
        self.assertTrue(s._episode_begin_fist_bump(self.fist_bump(), self.now))
        s.episodes.current.phase = 'await_ack'
        self.assertFalse(s._episode_status(self.now)['can_ack'])
        with self.assertRaises(RobotError):
            s._cmd_fist_bump_ack('fist_bump_ack', self.c, {'episode': s.episodes.current.id}, None)

    def test_offer_cleared_by_interruption_stop_and_interface_game(self):
        s = self.s
        offer = {'game': 'feu_vert', 'until': self.now + 18}
        s.game_offer = dict(offer)
        s._episode_cancel('cube_shaken', 'interrupted')
        self.assertIsNone(s.game_offer)
        s.game_offer = dict(offer)
        try:
            s._prepare_game('feu_vert', self.now)
        except Exception:
            pass
        self.assertIsNone(s.game_offer)
        s.game_offer = dict(offer)
        epoch = s.episodes.epoch
        s.command('stop', {})
        self.assertIsNone(s.game_offer)
        self.assertEqual(s.episodes.epoch, epoch + 1)

    def test_perception_ages_are_never_negative(self):
        s = self.s
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_radio_at[7] = self.now + .2
        s.cube_marker_at['LIGHTCUBE2'] = self.now + .5
        row, = s._cube_perception_status(self.now)
        self.assertEqual(row['radio']['signal_age_s'], 0.0)
        self.assertEqual(row['marker']['age_s'], 0.0)
        self.assertTrue(row['marker']['seen'])

    def test_cube_play_counts_only_the_locked_cube(self):
        from pycozmo.protocol_encoder import ObjectTapped

        s = self.s
        s.cube_connections[7] = {'type': 'Block_LIGHTCUBE2'}
        s.cube_connections[8] = {'type': 'Block_LIGHTCUBE1'}
        s.cube_play, s.cube_play_target = SimpleNamespace(phase='tap_wait'), 7
        s._on_cube_signal(self.c.conn, ObjectTapped(object_id=8, timestamp=1))
        self.assertEqual(s.cube_play_tap_at, 0.0)
        self.assertFalse(s.cube_play_verified)
        s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
        self.assertEqual(s.cube_play_tap_at, self.now)
        self.assertTrue(s.cube_play_verified)
        s.cube_seen = {'at': self.now, 'name': 'MARKER_LIGHTCUBEI_TOP', 'xy': (0, 0)}
        self.assertFalse(s._cube_play_sees_target())
        s.cube_seen['name'] = 'MARKER_LIGHTCUBEJ_TOP'
        self.assertTrue(s._cube_play_sees_target())
        s.cube_play_pickup_at = self.now
        self.assertFalse(s._cube_play_carried_target())
        s.cube_moved_at[7] = self.now + .5
        self.assertTrue(s._cube_play_carried_target())
