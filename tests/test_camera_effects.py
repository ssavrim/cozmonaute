"""Moon return protection and ephemeral camera metadata, without image processing."""
import ast
import http.client
import json
from pathlib import Path
import threading
import unittest
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, PropertyMock, patch

from cozmonaute.__main__ import make_handler
from cozmonaute.robot import RobotError
from test_docking import DockingFixture


class ScreenshotServerTests(unittest.TestCase):
    def test_configured_port_and_server_address_are_used_in_the_capture_url(self):
        # Execute only the server and URL assignments, without sockets or a browser.
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'scripts/screenshots.py').read_text())
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        assignments = [node for node in main.body if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id in ('server', 'url')
                               for target in node.targets)]
        server_factory = Mock(return_value=Mock(server_address=('127.0.0.1', 41777)))
        handler_factory = Mock()
        namespace = {'ThreadingHTTPServer': server_factory, 'make_handler': handler_factory,
                     'demo': object(), 'DemoPlanner': Mock(),
                     'os': Mock(environ={'COZMO_SCREENSHOT_PORT': '41000'})}
        exec(compile(ast.Module(body=assignments, type_ignores=[]), '<screenshot server>', 'exec'), namespace)
        self.assertEqual(server_factory.call_args.args[0], ('127.0.0.1', 41000))
        self.assertEqual(namespace['url'], 'http://127.0.0.1:41777/')


class MoonReturnTests(DockingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.session.close)
        self.remember_charger()
        self.client.place(100, 0, 0)
        self.session.lifecycle = 'awake'
        self.session.brain.start(self.now)
        self.session.companion_wanted = True
        self.session.motion.clock = lambda: self.now
        self.client.set_head_angle = Mock()
        self.client.set_lift_height = Mock()
        self.client.enable_camera = Mock()

    def moon(self):
        return self.session.command('return_to_charger', {'purpose': 'rest'})

    def test_known_charger_uses_common_return_and_protected_wheels(self):
        self.assertEqual(self.moon()['message'], 'Il rentre se reposer')
        self.assertTrue(self.session.brain.enabled)
        self.assertEqual(self.session.home_purpose, 'rest')
        self.assertEqual(self.session.docking['motion_origin'], 'compagnon')
        self.assertTrue(self.session.status()['companion']['rest_return']['active'])
        run = self.session.docking
        self.moon()
        self.assertIs(self.session.docking, run, 'double tap keeps the same controller')
        with patch.object(self.session.motion, 'wheels', wraps=self.session.motion.wheels) as wheels:
            self.tick()
            self.assertTrue(wheels.called)
        self.client.robot_status = 0x3000
        self.tick()
        self.assertIsNone(self.session.docking)
        self.assertTrue(self.session.brain.enabled)
        self.assertFalse(self.session.status()['companion']['rest_return']['active'])

    def test_autonomous_exploration_yields_to_the_moon(self):
        self.session.explore = object()
        self.session.drive_deadline = self.now + .6
        self.moon()
        self.assertIsNone(self.session.explore)
        self.assertIsNotNone(self.session.docking)
        self.assertTrue(self.session.brain.enabled)

    def test_unknown_charger_uses_existing_search(self):
        self.session.charger_home = None
        self.session._marker_catalog = object()
        with patch.object(self.session, '_turn_safe', return_value=True):
            self.moon()
        self.assertEqual(self.session.charger_search['motion_origin'], 'compagnon')
        self.assertTrue(self.session.camera_enabled)
        self.assertTrue(self.session.brain.enabled)
        run = self.session.charger_search
        self.moon()
        self.assertIs(self.session.charger_search, run)

    def test_already_on_charger_has_no_movement(self):
        self.client.robot_status = 0x1000
        before = list(self.client.commands)
        self.assertEqual(self.moon()['message'], 'Il se repose déjà.')
        self.assertEqual(self.client.commands, before)
        self.assertIsNone(self.session.docking)

    def test_http_reply_carries_the_refusal_wording(self):
        self.client.robot_status = 0x1000
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.session))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        try:
            connection.request('POST', '/api/command/return_to_charger', json.dumps({'purpose': 'rest'}),
                               {'Content-Type': 'application/json'})
            response = connection.getresponse()
            body = json.loads(response.read())
            self.assertEqual((response.status, body), (200, {'ok': True, 'message': 'Il se repose déjà.'}))
        finally:
            connection.close()
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_moon_asks_him_to_stay_until_rested(self):
        self.assertEqual(self.session.rest_requested_until, 0.0)
        self.moon()
        self.assertGreater(self.session.rest_requested_until, self.now)

    def test_status_says_why_he_does_not_right_himself(self):
        self.session.self_right_back = True
        info = self.session.status()['companion']['redressement']
        self.assertEqual(set(info), {'phase', 'attempts', 'active', 'blockers', 'debug', 'still_for'})
        self.assertIsInstance(info['blockers'], list)
        self.assertEqual(self.session._self_right_permitted(self.now), not info['blockers'])

    def test_refusals_do_not_start_a_return(self):
        s, c = self.session, self.client
        cases = [
            ('offline', [(s, 'phase', 'lost')], 'hors ligne'),
            ('manual', [(s, 'drive_deadline', self.now + .6)], 'pilotage'),
            ('manual quiet', [(s, 'companion_resume_after', self.now + 1)], 'pilotage'),
            ('held', [(c, 'robot_status', 0x8)], 'plat'),
            ('falling', [(c, 'robot_status', 0x20)], 'plat'),
            ('edge', [(c, 'robot_status', 0x4000)], 'bord'),
            ('stale', [(s, 'state_at', self.now - 1)], 'Télémétrie'),
            ('cliff guard', [(s, 'cliff_guard_receipt', None)], 'Protection de bord'),
            ('raw cliff', [(c, 'cliff_raw', None)], 'Capteur de bord'),
            ('sleep', [(s, 'lifecycle', 'asleep')], 'reprise'),
            ('wheels', [(s, 'companion_wheels', False)], 'reprise'),
            ('learning', [(s, 'learning_mode', 'body')], 'activité'),
            ('cube play', [(s, 'cube_play', object())], 'partie'),
            ('cube search', [(s, 'cube_search', object())], 'partie'),
        ]
        for name, changes, message in cases:
            with self.subTest(name=name), ExitStack() as stack:
                for obj, attr, value in changes:
                    stack.enter_context(patch.object(obj, attr, value))
                with self.assertRaisesRegex(RobotError, message):
                    self.moon()
                self.assertIsNone(s.pending_home)
                self.assertIsNone(s.docking)
                self.assertIsNone(s.charger_search)
        for activity in (s.game, s.program):
            with patch.object(type(activity), 'active', new_callable=PropertyMock, return_value=True):
                with self.assertRaisesRegex(RobotError, 'partie|séquence'):
                    self.moon()
        with patch.object(s, '_shake_priority', return_value=True):
            with self.assertRaisesRegex(RobotError, 'étourdi'):
                self.moon()
        with patch.object(s, '_accel', return_value=(0, 9810, 0)):
            with self.assertRaisesRegex(RobotError, 'plat'):
                self.moon()

    def test_search_refuses_unsafe_turn_missing_markers_and_camera_opt_out(self):
        s = self.session
        s.charger_home = None
        with patch.object(s, '_turn_safe', return_value=False):
            with self.assertRaisesRegex(RobotError, 'sans risque'):
                self.moon()
        with patch.object(s, '_turn_safe', return_value=True):
            with self.assertRaisesRegex(RobotError, 'reconnaître'):
                self.moon()
            s.companion_disabled_controls.add('camera')
            with self.assertRaisesRegex(RobotError, 'caméra'):
                self.moon()
        self.assertFalse(s.camera_enabled)

    def test_stop_wins_before_and_during_return(self):
        self.moon()
        self.session.command('stop', {})
        self.assertTrue(self.session.motion.stop_latched)
        self.assertIsNone(self.session.docking)
        before = list(self.client.commands)
        with self.assertRaisesRegex(RobotError, 'Arrêt'):
            self.moon()
        self.assertTrue(self.session.motion.stop_latched)
        self.assertEqual(self.client.commands, before)
        self.assertFalse(self.session.status()['companion']['rest_return']['active'])

    def test_delayed_start_rechecks_stop_and_reports_failure(self):
        s = self.session
        # Keep the actual delayed route but replace the eyes-only announcement.
        s.life = {'stade': 'adulte', 'naissance_a': None, 'nom': None}
        with patch.object(s, '_announce_intention') as announcement:
            self.moon()
            self.assertEqual(announcement.call_args.kwargs['phrase'], 'Je rentre me reposer.')
        self.assertIsNotNone(s.pending_home)
        s.motion.stop(self.client)
        self.now += .6
        s.state_at = self.now
        s._intention_tick(self.now)
        self.assertIsNone(s.pending_home)
        self.assertIsNone(s.docking)
        s.motion.resume(user=True)
        s.brain.start(self.now)
        with patch.object(s, '_announce_intention'):
            self.moon()
        self.now += .6
        s.state_at = self.now
        with patch.object(s, '_begin_home', side_effect=RobotError('Trajet bloqué.')):
            s._intention_tick(self.now)
        self.assertEqual(s.status()['companion']['rest_return']['error'], 'Trajet bloqué.')
        self.assertIsNone(s.home_purpose)

    def test_return_errors_expire_from_each_failure_path(self):
        for route in ('docking', 'search', 'delayed', 'interrupted'):
            with self.subTest(route=route):
                s = self.session
                s.home_purpose = 'rest'
                if route == 'docking':
                    s.docking = {'client': self.client, 'phase': 'reverse'}
                    s._finish_docking('failed', 'Trajet bloqué.')
                elif route == 'search':
                    s.charger_search = {'client': self.client, 'sightings': []}
                    s._finish_charger_search('failed', 'Trajet bloqué.')
                else:
                    s.pending_home = (self.client, self.now, False, s.brain_generation)
                    s.state_at = self.now
                    with patch.object(s, '_begin_home', side_effect=RobotError('Trajet bloqué.')):
                        if route == 'interrupted':
                            with patch.object(s, 'lifecycle', 'asleep'):
                                s._intention_tick(self.now)
                        else:
                            s._intention_tick(self.now)
                self.assertIsNotNone(s.status()['companion']['rest_return']['error'])
                self.now += 5.9
                self.assertIsNotNone(s.status()['companion']['rest_return']['error'])
                self.now += .2
                self.assertIsNone(s.status()['companion']['rest_return']['error'])
                self.assertIsNone(s.rest_return_error)

    def test_arriving_on_charger_clears_return_error_immediately(self):
        self.moon()
        self.session._finish_docking('failed', 'Trajet bloqué.')
        self.assertEqual(self.session.status()['companion']['rest_return']['error'], 'Trajet bloqué.')
        self.client.robot_status = 0x1000
        self.assertIsNone(self.session.status()['companion']['rest_return']['error'])
        self.client.robot_status = 0
        self.assertIsNone(self.session.status()['companion']['rest_return']['error'])


class CameraMetadataTests(DockingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.session.close)

    def test_recognised_boxes_normalised_clipped_and_capture_fresh(self):
        s = self.session
        s.camera_enabled, s.vision = True, object()
        s.faces = [(-10, 30, 80, 90), (200, 200, 150, 100), (90, 30, 40, 50)]
        s.face_names = ['Léa', 'Sam', None]
        s.face_width, s.hand_image_height = 320, 240
        s.face_capture_at = self.now - .5
        boxes = s.status()['vision']['boxes']
        self.assertEqual([box['name'] for box in boxes], ['Léa', 'Sam'])
        self.assertEqual(boxes[0]['x'], 0)
        self.assertEqual(boxes[0]['y'], .125)
        self.assertEqual(boxes[1]['x'] + boxes[1]['width'], 1)
        self.assertEqual(boxes[1]['y'] + boxes[1]['height'], 1)
        self.assertEqual(boxes[0]['remaining_s'], 1.5)
        self.now += 1.6
        self.assertEqual(s.status()['vision']['boxes'], [])
        s.face_capture_at = self.now
        s.camera_enabled = False
        self.assertEqual(s.status()['vision']['boxes'], [])
        s.camera_enabled, s.vision = True, None
        self.assertEqual(s.status()['vision']['boxes'], [])

    def test_rewards_expire_and_stop_hides_them(self):
        s = self.session
        for kind in ('win', 'hearts'):
            s._camera_reward(kind, self.now)
            result = s.status()['camera_effects']['reward']
            self.assertEqual(result['kind'], kind)
            self.assertEqual(result['remaining_s'], 4)
            self.now += 4.1
            self.assertIsNone(s.status()['camera_effects']['reward'])
        s._camera_reward('win', self.now)
        s.motion.stop(self.client)
        self.assertIsNone(s.status()['camera_effects']['reward'])

    def test_shaken_covers_reaction_then_ends(self):
        s = self.session
        s.brain.memory.shake_until = self.now + 1
        self.assertTrue(s.status()['camera_effects']['shaken'])
        self.now += 2
        self.assertFalse(s.status()['camera_effects']['shaken'])
        s._shake_motion_until = self.now + 1
        self.assertTrue(s.status()['camera_effects']['shaken'])
        self.now += 2
        self.assertFalse(s.status()['camera_effects']['shaken'])

    def test_feu_vert_only_rewards_a_winning_final_score(self):
        s = self.session
        for score in (3, 4):
            with self.subTest(score=score):
                s.camera_reward = None
                s.game_name = 'feu_vert'
                s.game.start(1, self.now)
                s.game.state, s.game.round, s.game.deadline = 'feedback', 6, self.now
                s.game.results = [{'round': n, 'outcome': 'hit' if n <= score else 'miss',
                                   'elapsed_ms': 100 if n <= score else None} for n in range(1, 7)]
                with patch.object(s, '_game_problem', return_value=None), patch.object(s, '_apply_game_light'), \
                        patch.object(s.progress, 'record'), patch.object(s, '_remember'):
                    s._game_tick(self.now)
                reward = s.status()['camera_effects']['reward']
                if score >= 4:
                    self.assertEqual(reward['kind'], 'win')
                else:
                    self.assertIsNone(reward)

    def test_game_reward_comes_from_a_real_celebration(self):
        s = self.session
        s.game.results = [{'round': 1, 'outcome': 'hit', 'elapsed_ms': 100}]
        s.game_name = 'memoire_cubes'
        s._record_game(self.now)
        self.assertEqual(s.status()['camera_effects']['reward']['kind'], 'win')
