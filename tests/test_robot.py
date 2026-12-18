import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from cozmonaute.robot import RobotSession, RobotError


class Connection:
    CONNECTED = 3
    state = 3
    def __init__(self): self.sent = []
    def send(self, packet): self.sent.append(packet)


class FakeRobot:
    def __init__(self):
        self.conn = Connection()
        self.commands = []
        self.robot_status = 0
        self.cliff_raw = 920
        self.battery_voltage = 4.0
    def drive_wheels(self, left, right, **kwargs): self.commands.append(('drive', left, right))
    def set_cube_lights(self, object_id, states, **kwargs):
        from pycozmo.protocol_encoder import CubeId, CubeLights
        self.conn.send(CubeId(object_id=object_id))
        self.conn.send(CubeLights(states=states))
    def stop_all_motors(self): self.commands.append(('stop',))
    def cancel_anim(self): self.commands.append(('cancel',))
    def set_head_angle(self, angle, **kwargs): self.commands.append(('head', angle))
    def set_volume(self, value): self.commands.append(('volume', value))
    def disconnect(self): self.commands.append(('disconnect',))
    def stop(self): self.commands.append(('close',))


def place(client, x=0.0, y=0.0, heading=0.0, origin=1, left=0.0, right=0.0):
    """Give the fake robot a pose and wheel speeds."""
    client.pose = SimpleNamespace(position=SimpleNamespace(x=x, y=y),
                                  rotation=SimpleNamespace(angle_z=SimpleNamespace(radians=heading)), origin_id=origin)
    client.pose_frame_id = 0
    client.left_wheel_speed, client.right_wheel_speed = SimpleNamespace(mmps=left), SimpleNamespace(mmps=right)


def drive_path(session, client, points):
    """Record a path the robot drove (floor it stood on)."""
    for x, y, heading in points:
        place(client, x, y, heading)
        session.table.note_pose(x, y, heading, 1)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        # The injected transport stays quiet unless this scenario starts the companion.
        self.session.companion_wanted = False
        self.client = FakeRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = time.monotonic()

    def tearDown(self): self.session.close()

    def prepare_cube(self):
        s = self.session
        place(self.client)
        s.brain.start(time.monotonic())
        s.cube_seen = {'at': time.monotonic(), 'xy': (300, 0), 'name': 'MARKER_LIGHTCUBEJ_FRONT'}
        s.cube_connections = {7: {'type': 'Block_LIGHTCUBE2', 'factory_id': 123},
                              8: {'type': 'Block_LIGHTCUBE1', 'factory_id': 456}}
        return s

    def test_cube_play_command_forces_game_or_selects_one(self):
        from cozmonaute.cube_play import CubePlay
        s = self.prepare_cube()
        s.command('cube_play', {'game': 'carry'})
        self.assertEqual(s.cube_play.game, 'carry')
        s._stop_cube_play('Arrêt du test')
        s.command('cube_play', {})
        self.assertIn(s.cube_play.game, CubePlay.GAMES)

    def test_cube_play_command_refusals(self):
        cases = [
            ('companion', lambda s: setattr(s.brain, 'enabled', False), 'Wait for the companion to resume'),
            ('missing', lambda s: setattr(s, 'cube_seen', None), 'Show Cozmo a cube'),
            ('old', lambda s: s.cube_seen.update(at=time.monotonic() - 9), 'Show Cozmo a cube'),
            ('running', lambda s: setattr(s, 'cube_play', SimpleNamespace()), 'already running'),
            ('wheels', lambda s: setattr(s, 'companion_wheels', False), "Allow companion mode's wheels"),
            ('lifted', lambda s: setattr(self.client, 'robot_status', 0x8), 'Put Cozmo down'),
            ('falling', lambda s: setattr(self.client, 'robot_status', 0x20), 'Put Cozmo down'),
            ('charger', lambda s: setattr(self.client, 'robot_status', 0x1000), 'charger'),
            ('charging', lambda s: setattr(self.client, 'robot_status', 0x2000), 'charger'),
            ('drop', lambda s: setattr(self.client, 'robot_status', 0x4000), 'edge'),
            ('retreat', lambda s: setattr(s, 'cliff_retreat', {}), 'edge'),
            ('asleep', lambda s: setattr(s, 'lifecycle', 'asleep'), 'Wake Cozmo'),
            ('telemetry', lambda s: setattr(s, 'state_at', None), 'Telemetry'),
            ('game', lambda s: s.game.start(7, time.monotonic()), 'Stop the game'),
            ('pose', lambda s: setattr(self.client, 'pose', None), 'position'),
        ]
        for name, change, message in cases:
            with self.subTest(name=name):
                s = self.prepare_cube()
                s.cube_play = None
                s.lifecycle = 'awake'
                s.state_at = time.monotonic()
                s.companion_wheels = True
                s.cliff_retreat = None
                self.client.robot_status = 0
                change(s)
                with self.assertRaisesRegex(RobotError, message):
                    s.command('cube_play', {'game': 'carry'})
                s.cube_play = None
                s.game.cancel('Arrêt du test')
        s = self.prepare_cube()
        with self.assertRaises(ValueError):
            s.command('cube_play', {'game': 'unknown'})
        self.assertIsNone(s.cube_play)

    def test_non_lamp_tap_is_handled_and_only_accepts_a_live_invitation(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.prepare_cube()
        s.cube_connections[7]['type'] = 'Block_LIGHTCUBE3'
        with patch.object(s, '_prepare_game') as prepare, patch.object(s, '_event') as event, \
                patch('cozmonaute.robot.time.monotonic', return_value=15):
            s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=1))
            prepare.assert_not_called()
            self.assertEqual(s.cube_signal_at, 15)
            event.assert_any_call('cube_tap refused:no_invitation', category='robot.reaction')
            s.game_invitation = ('memoire_cubes', 20)
            s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=2))
            prepare.assert_called_once_with('memoire_cubes', 15)
            self.assertIsNone(s.game_invitation)

    def test_tap_after_invitation_starts_the_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.prepare_cube()
        s.game_invitation = ('feu_vert', 20.0)
        with patch.object(s, '_prepare_game') as prepare, patch('cozmonaute.robot.time.monotonic', return_value=15):
            s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7))
        prepare.assert_called_once_with('feu_vert', 15)
        self.assertIsNone(s.game_invitation)

    def test_lamp_tap_without_live_invitation_is_handled_without_starting_a_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.prepare_cube()
        for timestamp, invitation in enumerate((None, ('memoire_cubes', 10.0))):
            with self.subTest(invitation=invitation):
                s.game_invitation = invitation
                s.cube_signal_at = 0.0
                with patch.object(s, '_prepare_game') as prepare, patch.object(s, '_event') as event, \
                        patch('cozmonaute.robot.time.monotonic', return_value=15):
                    s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=timestamp))
                prepare.assert_not_called()
                event.assert_any_call('cube_tap refused:no_invitation', category='robot.reaction')
                self.assertEqual(s.cube_signal_at, 15)
                self.assertIsNone(s.game_invitation)

    def test_tap_accepting_invitation_cancels_cube_search_first(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.prepare_cube()
        s.lifecycle = 'awake'
        s.cube_search = {'step': 0, 'phase': 'settle', 'until': 99, 'started': 0, 'game': False}
        s.game_invitation = ('feu_vert', 20.0)
        with patch('cozmonaute.robot.time.monotonic', return_value=15):
            s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7))
        self.assertIsNone(s.cube_search)
        self.assertTrue(s._preparing_game())
        self.assertEqual(s.game_preparation['name'], 'feu_vert')

    def test_tap_with_live_invitation_does_not_start_game_when_not_idle(self):
        from pycozmo.protocol_encoder import ObjectTapped
        cases = [
            ('asleep', 'not_awake', lambda s: setattr(s, 'lifecycle', 'asleep')),
            ('stop', 'stop', lambda s: s.motion.stop(self.client)),
            ('cube_play', 'game', lambda s: setattr(s, 'cube_play', SimpleNamespace())),
            ('preparing', 'game', lambda s: setattr(s, 'game_preparation', {'name': 'feu_vert', 'state': 'searching'})),
        ]
        for index, (name, reason, change) in enumerate(cases):
            with self.subTest(name=name):
                s = self.prepare_cube()
                s.lifecycle = 'awake'
                s.cube_play = None
                s.game_preparation = None
                s.motion.resume(user=True)
                s.cube_tap_timestamps.clear()
                s.game_invitation = ('feu_vert', 20.0)
                change(s)
                self.assertTrue(name != 'stop' or s.motion.stop_latched)
                with patch.object(s, '_prepare_game') as prepare, patch.object(s, '_event') as event, \
                        patch('cozmonaute.robot.time.monotonic', return_value=15):
                    s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7, timestamp=index + 1))
                prepare.assert_not_called()
                event.assert_any_call(f'cube_tap refused:{reason}', category='robot.reaction')
                s.cube_play = None
                s.game_preparation = None
                s.motion.resume(user=True)

    def test_tap_after_replay_greeting_prepares_the_named_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        s = self.prepare_cube()
        s.cube_seen = None
        now = time.monotonic()
        words = {'nom': 'Alice', 'jeu': 'Feu vert'}
        with patch.object(s, '_companion_react') as react:
            s._social_reaction('face_known_replay', self.client, now, words)
        react.assert_called_once_with('face_known_replay', self.client, now, words)
        # Requesting the greeting does not arm the tap: only its vocal clip,
        # admitted and playing, does (see test_single_engine).
        self.assertIsNone(s.game_invitation)
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import OutputAudio
        vocal = PreprocessedClip({0: [OutputAudio(samples=[0] * 744)]})
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.assertTrue(s._arm_invitation_if_played(
                'face_known_replay', words, vocal, s.brain_generation, self.client))
        self.assertEqual(s.game_invitation[0], 'feu_vert')
        with patch.object(s, '_prepare_game') as prepare, patch('cozmonaute.robot.time.monotonic', return_value=now + 1):
            s._on_cube_signal(self.client.conn, ObjectTapped(object_id=7))
        prepare.assert_called_once_with('feu_vert', now + 1)
        self.assertIsNone(s.game_invitation)

    def test_refused_tap_reports_reason_and_allows_retry_until_original_deadline(self):
        s = self.prepare_cube()
        s.game_invitation = ('feu_vert', 20.0)
        with patch.object(s, '_prepare_game', side_effect=[RobotError('busy'), None]), \
                patch.object(s, '_event') as event:
            s._accept_game_invitation(15)
            self.assertIn('busy', event.call_args.args[0])
            self.assertEqual(s.game_invitation, ('feu_vert', 20.0))
            s._accept_game_invitation(16)
            self.assertIsNone(s.game_invitation)

    def test_pickup_requires_target_motion_or_lift_load(self):
        from pycozmo.protocol_encoder import ObjectTapped, ObjectMoved
        s = self.prepare_cube()
        s.cube_play_pickup_at = 10.0
        s.cube_play = SimpleNamespace()
        result = {'at': 20.0, 'success': True}
        self.assertIsNone(s._pickup_verdict(result, 23.9))
        for packet in (ObjectTapped(object_id=7), ObjectMoved(object_id=8)):
            with self.subTest(packet=type(packet).__name__):
                with patch('cozmonaute.robot.time.monotonic', return_value=15):
                    s._on_cube_signal(self.client.conn, packet)
                self.assertEqual(s.cube_signal_at, 15)
                self.assertEqual(s._pickup_verdict(result, 24), 'failed')
        s.cube_moved_at[7] = 9.0
        self.assertEqual(s._pickup_verdict(result, 24), 'failed')
        with patch('cozmonaute.robot.time.monotonic', return_value=15):
            s._on_cube_signal(self.client.conn, ObjectMoved(object_id=7))
        self.assertEqual(s._pickup_verdict(result, 24), 'success')
        for name in ('MARKER_LIGHTCUBE', 'unknown', 'MARKER_LIGHTCUBEK_FRONT'):
            s.cube_seen['name'] = name
            self.assertEqual(s._pickup_verdict(result, 24), 'failed')
        s.lift_load = {'at': 21, 'has_load': True}
        self.assertEqual(s._pickup_verdict(result, 21), 'success')
        s.cube_seen['name'] = 'MARKER_LIGHTCUBEJ_FRONT'
        s.lift_load['has_load'] = False
        self.assertEqual(s._pickup_verdict(result, 24), 'failed')
        s.cube_play = None

    def test_manual_target_motion_invalidates_pose_only_when_idle(self):
        from pycozmo.protocol_encoder import ObjectMoved, ObjectTapped
        s = self.prepare_cube()
        for active in (None, 'cube_play', 'fw_dock', 'put_down_run'):
            for packet in (ObjectMoved(object_id=7), ObjectMoved(object_id=8), ObjectTapped(object_id=7)):
                with self.subTest(active=active, packet=type(packet).__name__, object_id=packet.object_id):
                    seen = {'at': time.monotonic(), 'xy': (300, 0), 'name': 'MARKER_LIGHTCUBEJ_FRONT'}
                    s.cube_seen = seen
                    if active:
                        setattr(s, active, SimpleNamespace())
                    s._on_cube_signal(self.client.conn, packet)
                    if active is None and isinstance(packet, ObjectMoved) and packet.object_id == 7:
                        self.assertIsNone(s.cube_seen)
                    else:
                        self.assertIs(s.cube_seen, seen)
                    if active:
                        setattr(s, active, None)

    def test_cube_motion_cleanup_on_disconnect_and_slot_replacement(self):
        from pycozmo.protocol_encoder import ObjectConnectionState
        s = self.prepare_cube()
        s.cube_moved_at = {7: 15, 8: 16}
        s._on_cube_connection(self.client.conn, ObjectConnectionState(
            object_id=7, factory_id=123, object_type=2, connected=False))
        self.assertEqual(s.cube_moved_at, {8: 16})
        s._on_cube_connection(self.client.conn, ObjectConnectionState(
            object_id=8, factory_id=999, object_type=1, connected=True))
        self.assertEqual(s.cube_moved_at, {})
        s.cube_moved_at[8] = 17
        s._disconnect_now()
        self.assertEqual(s.cube_moved_at, {})

    def test_wheels_stop_when_lease_expires(self):
        self.session.command('drive', {'left': 30, 'right': 20})
        time.sleep(.85)
        self.assertEqual(self.client.commands[:2], [('drive', 30, 20), ('stop',)])

    def test_builtin_animation_dispatches_preprocessed_clip_and_interrupts_companion(self):
        from pycozmo.anim import PreprocessedClip
        self.client.enable_animations = Mock()
        self.client.play_anim_ppclip = Mock()
        self.session.brain.start(time.monotonic())
        self.session.command('animation', {'name': 'rea:bonjour'})
        self.assertFalse(self.session.brain.enabled)
        self.assertIn(('stop',), self.client.commands)
        self.client.enable_animations.assert_called_once_with(True)
        clip = self.client.play_anim_ppclip.call_args.args[0]
        self.assertIsInstance(clip, PreprocessedClip)
        self.assertTrue(clip.keyframes)

    def test_a_played_sound_holds_companion_reactions_until_its_end(self):
        self.client.enable_animations = Mock()
        self.client.anim_controller = Mock()
        packets = ['frame'] * 60                                  # 2 s of audio
        with patch.object(self.session.media, 'decode_voice', return_value=packets):
            before = time.monotonic()
            self.session.command('voice', {'id': 'mine:hello'})
        self.client.anim_controller.play_audio.assert_called_once_with(packets)
        self.assertGreaterEqual(self.session.companion_busy_until, before + 2.0)

    def test_values_rejected_before_sending(self):
        for value in (81, float('nan'), True, '20'):
            with self.assertRaises(ValueError):
                self.session.command('drive', {'left': value, 'right': 0})
        self.assertEqual(self.client.commands, [])

    def test_volume_scales_percent_and_rejects_invalid_values(self):
        for percent, expected in [(0, 0), (50, 32768), (100, 65535)]:
            self.session.command('volume', {'percent': percent})
            self.assertEqual(self.client.commands[-1], ('volume', expected))
            self.assertEqual(self.session.volume_percent, percent)
        count = len(self.client.commands)
        for value in (-1, 101, True, '50', 12.5, None):
            with self.assertRaises(ValueError):
                self.session.command('volume', {'percent': value})
        self.assertEqual(len(self.client.commands), count)

    def test_camera_frame_in_flight_after_disable_is_dropped(self):
        from PIL import Image
        self.client.enable_camera = lambda enabled: None
        self.session.command('camera', {'enabled': True})
        self.session._on_image(self.client, Image.new('L', (8, 8)))
        self.assertTrue(self.session.image)
        self.session.command('camera', {'enabled': False})
        self.session._on_image(self.client, Image.new('L', (8, 8)))
        self.assertIsNone(self.session.image)

    def test_stop_and_disconnect(self):
        self.session.command('drive', {'left': 1, 'right': 1})
        self.session.disconnect()
        self.assertEqual(self.client.commands[-3:], [('stop',), ('disconnect',), ('close',)])
        with self.assertRaises(RobotError): self.session.command('stop', {})

    def test_reject_stale_connection(self):
        self.client.conn.state = 1
        with self.assertRaises(RobotError): self.session.command('drive', {'left': 1, 'right': 1})
        self.assertEqual(self.client.commands, [])

    def test_retry_after_connection_error(self):
        self.session.client = None
        self.session.phase = 'error'
        self.session.error = 'Échec précédent'
        with patch('cozmonaute.robot.threading.Thread') as thread:
            self.session.connect()
            self.assertEqual(self.session.phase, 'connecting')
            self.assertIsNone(self.session.error)
            thread.return_value.start.assert_called_once()

    def test_retry_waits_for_previous_cleanup(self):
        self.session.phase = 'error'
        with self.assertRaisesRegex(RobotError, 'previous'):
            self.session.connect()

    def test_stale_telemetry_disables_commands_and_reports_lost(self):
        self.session.state_at = time.monotonic() - 10
        self.assertEqual(self.session.status()['phase'], 'lost')
        with self.assertRaises(RobotError):
            self.session.command('drive', {'left': 1, 'right': 1})
        self.session.command('stop', {})
        self.assertEqual(self.client.commands, [('cancel',), ('stop',)])

    def test_watchdog_stops_on_loss_of_telemetry(self):
        self.session.state_at = time.monotonic() - 10
        time.sleep(.3)
        self.assertIn(('stop',), self.client.commands)
        self.assertIn(('cancel',), self.client.commands)

    def test_face_follow_moves_head_only_with_fresh_telemetry(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.autonomy = True
        self.client.head_angle = SimpleNamespace(radians=0.0)
        self.client.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.0))
        self.session._on_detection([[20, 60, 30, 30]], 100, 100, time.monotonic())
        self.assertEqual(self.client.commands[0][0], 'head')
        self.assertEqual(len(self.client.commands), 1)
        self.session.last_auto_move = 0
        self.session.state_at = time.monotonic() - 10
        self.session._on_detection([[20, 60, 30, 30]], 100, 100, time.monotonic())
        self.assertEqual(len(self.client.commands), 1)

    def test_search_stops_wheels_on_face_and_keeps_tracking(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = True
        self.session.autonomy = True
        self.client.head_angle = SimpleNamespace(radians=0.0)
        self.client.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.0))
        with self.session.lock:
            self.session.face_time = time.monotonic()
            self.session.command('search', {'enabled': True})
            self.session._search_tick(time.monotonic())
            self.assertTrue(self.session.search_wheels_active)
            self.session._on_detection([[25, 25, 50, 50]], 100, 100, time.monotonic())
            self.assertFalse(self.session.searching)
            self.assertTrue(self.session.autonomy)
            self.assertIn(('drive', 0, 0), self.client.commands)

    def test_search_rejects_charger_and_stops_on_cliff(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        self.session.face_time = time.monotonic()
        with self.session.lock:
            self.client.robot_status = 0x1000
            with self.assertRaises(RobotError): self.session.command('search', {'enabled': True})
            self.client.robot_status = 0
            self.session.command('search', {'enabled': True})
            self.session._search_tick(time.monotonic())
            self.client.robot_status = 0x4000
            self.session._search_tick(time.monotonic())
            self.assertFalse(self.session.searching)
            self.assertEqual(self.client.commands[-1], ('drive', 0, 0))

    def test_search_stops_when_camera_stale(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        with self.session.lock:
            self.session.face_time = time.monotonic()
            self.session.command('search', {'enabled': True})
            self.session._search_tick(time.monotonic())
            self.session.face_time -= 3
            self.session._search_tick(time.monotonic())
            self.assertFalse(self.session.searching)
            self.assertEqual(self.client.commands[-1], ('drive', 0, 0))

    def test_search_stops_at_time_limit(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        with self.session.lock:
            self.session.face_time = time.monotonic()
            self.session.command('search', {'enabled': True})
            self.session._search_tick(time.monotonic())
            self.session.search_started -= self.session.SEARCH_LIMIT
            self.session._search_tick(time.monotonic())
            self.assertFalse(self.session.searching)
            self.assertEqual(self.client.commands[-1], ('drive', 0, 0))

    def test_search_sweeps_both_directions_and_changes_position(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        with self.session.lock:
            self.session.face_time = time.monotonic()
            self.session.command('search', {'enabled': True})
            for step in range(10):
                now = time.monotonic() + step * 1.25
                self.session.state_at = self.session.face_time = now
                self.session.search_wheels_active = False
                self.session._search_tick(now)
            moves = [cmd[1:] for cmd in self.client.commands if cmd[0] == 'drive']
            self.assertEqual(moves.count((-35, 35)), 4)
            self.assertEqual(moves.count((35, -35)), 4)
            self.assertIn((35, 35), moves)
            self.assertIn((-35, -35), moves)

    def test_companion_explores_then_manual_control_preempts(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        self.client.set_lift_height = lambda mm: None
        self.client.set_head_angle = lambda rad: None
        self.client.cancel_anim = lambda: None
        self.client.enable_camera = lambda enabled: None
        self.client.pose = SimpleNamespace(position=SimpleNamespace(x=0.0, y=0.0), origin_id=1,
                                           rotation=SimpleNamespace(angle_z=SimpleNamespace(radians=0.0)))
        self.client.pose_frame_id = 1
        self.client.left_wheel_speed = self.client.right_wheel_speed = SimpleNamespace(mmps=0.0)
        self.client.head_angle = SimpleNamespace(radians=0.0)
        self.client.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.0))
        with self.session.lock:
            now = time.monotonic()
            self.session.state_at = self.session.face_time = now
            self.session.brain.start(now - 20)
            self.session.moteur.receive('freeplay', family='exploration',
                                         situation='explore_look', wheels=True)
            self.session._brain_tick(now)
            self.assertIsNotNone(self.session.explore)
            self.assertTrue(self.session.status()['companion']['exploring'])
            for k in range(30):
                self.session.state_at = now + .1 * k
                self.session._explore_tick(now + .1 * k)
            self.assertTrue(any(cmd[0] == 'drive' for cmd in self.client.commands))
            self.session.command('drive', {'left': 10, 'right': 10})
            self.assertFalse(self.session.brain.enabled)
            self.assertIsNone(self.session.explore)

    def test_the_time_on_the_charger_ignores_contact_flicker_and_companion_restarts(self):
        s = self.session
        s._track_charge_time(True, 100.0)
        s._track_charge_time(False, 200.0)
        s._track_charge_time(True, 201.0)
        self.assertEqual(s.charger_since, 100.0)
        with s.lock:
            s.brain.start(250.0)
            self.client.robot_status = 0x3000
            self.assertAlmostEqual(400.0 - s.charger_since, 300.0)
        s._track_charge_time(False, 500.0)
        s._track_charge_time(False, 501.6)
        self.assertIsNone(s.charger_since)

    def messages(self):
        return [r['message'] for r in self.session.event_journal.records()]

    def test_the_battery_voltage_off_the_charger_is_a_median(self):
        s = self.session
        for i in range(40):                       # 10 s at 3.73 V, with dips during an animation and the wheels
            s._track_battery(False, 3.55 if i % 4 == 0 else 3.728, 100.0 + i * .25)
        self.assertAlmostEqual(s._filtered_battery(), 3.728)
        for i in range(80):                       # 20 s really low: the old samples leave the window
            s._track_battery(False, 3.5, 110.0 + i * .25)
        self.assertAlmostEqual(s._filtered_battery(), 3.5)
        self.assertLessEqual(len(s.battery_samples), 61)
        s._track_battery(True, 4.6, 131.0)        # on the charger it reads the charger's voltage
        self.assertIsNone(s._filtered_battery())
        with s.lock:
            s.brain.start(131.0)
            self.client.robot_status = 0x1000
            self.assertIsNone(s._filtered_battery())

    def test_a_charge_seen_then_over_and_the_departure_are_told(self):
        s = self.session
        s._track_charge_time(True, 100.0)
        s._track_charge_time(True, 110.0, charging=True)
        self.assertTrue(s.charge_seen)
        s._track_charge_time(True, 1300.0)
        s._track_charge_time(True, 1340.0)
        self.assertEqual(s.charge_ended_at, 1300.0)
        with s.lock:
            s.brain.start(1340.0)
            self.client.robot_status = 0x1000
        self.assertEqual((s.charge_seen, 1340.0 - s.charge_ended_at, s.weak_stay), (True, 40.0, False))
        s._track_charge_time(False, 1400.0)
        s._track_charge_time(False, 1401.6)
        self.assertEqual(s.departure['stay_s'], 1300.0)
        self.assertIn('Left the charger after 22 min on it (charge complete)', self.messages())
        for i in range(300):
            s._track_battery(False, 3.72, 1401.6 + i * .25)
        self.assertEqual(s.departure['voltages'], {'tension_10s_v': 3.72, 'tension_60s_v': 3.72})
        self.assertIn('Battery 10 s after leaving the charger: 3.72 V (filtered voltage)', self.messages())
        self.assertIn('Battery 60 s after leaving the charger: 3.72 V (filtered voltage)', self.messages())
        with s.lock:
            self.client.robot_status = 0
        self.assertAlmostEqual(s._off_charger_for(1430.0), 30.0)
        self.assertAlmostEqual(s._filtered_battery(), 3.72)
        self.assertIsNone(s.charge_ended_at)

    def test_leaving_the_charger_with_a_weak_battery_does_not_send_it_straight_back(self):
        """2026-11-27: 3.73 V at rest after leaving, dips under load; it went straight back onto its charger."""
        s = self.session
        # Synthetic battery time must not interleave with the real-time watchdog.
        s.closed.set()
        s.watchdog.join(1)
        s._track_charge_time(True, 0.0, charging=True)
        s._track_charge_time(True, 1000.0)

        def tick(t, voltage, status=0):
            self.client.robot_status = status
            self.client.battery_voltage = voltage
            s.state_at = t                            # telemetry on the same synthetic clock
            s._track_charge_time(bool(status), t, charging=bool(status & 0x2000))
            s._track_battery(bool(status), voltage, t)
        with s.lock:
            s.brain.start(1000.0)
            for i in range(40):
                tick(1000.0 + i * .25, 4.6, 0x1000)
            for i in range(800):                      # 200 s: driving off, animations, a little wandering
                t = 1010.0 + i * .25
                tick(t, 3.45 if t < 1013 else 3.55 if i % 12 < 4 else 3.728)
            s._brain_tick(1210.0)
        self.assertIsNone(s.docking, 'no autonomous return in the single engine')
        self.assertEqual(s.departure['voltages']['tension_60s_v'], 3.728)
        with s.lock:                                  # a really empty battery only tires the eyes
            for i in range(120):
                tick(1210.0 + i * .25, 3.5)
            s._brain_tick(1240.0)
        self.assertIsNone(s.docking)
        self.assertEqual(s._tiredness(), 2)

    def test_a_quick_return_for_a_low_battery_makes_the_next_stay_longer(self):
        s = self.session
        s._track_charge_time(True, 0.0, charging=True)
        s._track_charge_time(False, 1800.0)
        s._track_charge_time(False, 1802.0)
        s._track_battery(False, 3.55, 1900.0)
        s._low_battery_return(1900.0)
        self.assertTrue(s.weak_return_pending)
        self.assertEqual(s.departure['low_return'], {'after_s': 100.0, 'voltage': 3.55})
        self.assertEqual(s._return_data(1950.0), {
            'hors_chargeur_s': 150, 'charge_precedente_s': 1800, 'charge_terminee': False, 'charge_longue': False,
            'batterie_faible': True, 'tension_retour_v': 3.55})
        s._track_charge_time(True, 1950.0, charging=True)
        self.assertTrue(s.weak_stay)
        self.assertFalse(s.weak_return_pending)
        with s.lock:
            s.brain.start(1950.0)
            self.client.robot_status = 0x3000
            self.assertTrue(s.weak_stay)
        # Neither a brief contact nor a reconnection shortens it; leaving the charger ends it.
        s._track_charge_time(False, 1960.0)
        s._track_charge_time(False, 1962.0)
        s._track_charge_time(True, 1970.0)
        self.assertTrue(s.weak_stay)
        s.charger_since = s.charger_off_at = None
        s._track_charge_time(True, 2000.0)
        self.assertTrue(s.weak_stay)
        s._track_charge_time(False, 5000.0)
        s._track_charge_time(False, 5002.0)
        self.assertFalse(s.weak_stay)
        self.assertTrue(s.departure['weak'])

    def test_a_late_return_for_a_low_battery_is_an_ordinary_one(self):
        s = self.session
        s._track_charge_time(True, 0.0)
        s._track_charge_time(False, 1800.0)
        s._track_charge_time(False, 1802.0)
        s._low_battery_return(1800.0 + s.QUICK_RETURN + 1)
        self.assertFalse(s.weak_return_pending)

    def test_a_return_to_the_charger_remembers_the_departure_before_it(self):
        from cozmonaute.memory import Memoire
        s = self.session
        s.memoire = Memoire()
        s.memoire.open(0x1234)
        s._track_charge_time(True, 0.0)
        s._track_charge_time(False, 600.0)
        s._track_charge_time(False, 602.0)
        s._mood_event('retour_chargeur_reussi', data=s._return_data(900.0))
        s.memoire.flush()
        event = s.memoire.events(kind='retour_chargeur')[0]
        self.assertEqual(event['donnees']['charge_precedente_s'], 600)
        self.assertFalse(event['donnees']['batterie_faible'])

    def test_companion_sleeps_on_the_charger_and_wakes_when_touched_lifted_or_charged(self):
        wakes = []
        self.session._start_lifecycle = lambda kind, client, disconnect_after=False: wakes.append(kind)
        with self.session.lock:
            now = time.monotonic()
            self.session.brain.start(now)
            for flags, setup, expected in [
                    (0x3000, lambda: setattr(self.session, 'poked_at', now), 'touched'),
                    (0x3000, lambda: setattr(self.session, 'cube_signal_at', now), 'cube handled'),
                    (0x3008, lambda: None, 'picked up'),
                    (0x0000, lambda: None, 'no longer on the charger')]:
                self.session.lifecycle, self.session.poked_at = 'asleep', None
                self.session.cube_signal_at = None
                self.session.companion_sleep_full_since = None
                self.session.companion_slept_at = now
                self.client.robot_status = flags
                self.session.state_at = now
                setup()
                self.session.companion_off_charger_since = None
                self.session._companion_sleep_tick(now)
                if not flags & 0x1000:
                    # Off the charger: only once it lasts (contact flicker).
                    self.assertNotEqual(self.session.event_journal.records()[-1]['message'], 'Woken: no longer on the charger')
                    self.session.state_at = now + 2
                    self.session._companion_sleep_tick(now + 2)
                self.assertEqual(wakes[-1], 'wake')
                self.assertIn(expected, self.session.event_journal.records()[-1]['message'])
            # Charged: charging stopped for 30 s.
            self.session.lifecycle, count = 'asleep', len(wakes)
            self.client.robot_status = 0x1000
            self.session.state_at = now
            self.session._companion_sleep_tick(now)
            self.session.state_at = now + 31
            self.session._companion_sleep_tick(now + 20)
            self.assertEqual(len(wakes), count)
            self.session._companion_sleep_tick(now + 31)
            self.assertEqual(len(wakes), count + 1)
            self.assertIn('charge complete', self.session.event_journal.records()[-1]['message'])

    def test_face_follow_turns_the_body_toward_the_face_only_when_asked(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            # This controller test advances timestamps without running the monitor.
            s.motion.clock = lambda: now
            s.brain.start(now)
            s.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
            s.autonomy = True
            s._companion_react = Mock()
            s._connect_available_cube = Mock()
            c.robot_status = 0x300
            c.head_angle = SimpleNamespace(radians=0)
            place(c)

            def detect(offset, x):
                at = now + offset
                s.state_at = at
                # The watchdog normally expires the previous short wheel lease.
                s.drive_deadline = 0
                with patch('cozmonaute.robot.time.monotonic', return_value=at):
                    s._on_detection([[x, 40, 20, 20]], 100, 100, at)

            detect(0, 70)  # Off-centre, inside the gaze handoff edge.
            self.assertFalse([cmd for cmd in c.commands if cmd[0] == 'drive'])
            with patch('cozmonaute.robot.time.monotonic', return_value=now):
                s._brain_tick(now)  # The greeting requests turn_to_face.
            self.assertGreater(s.face_follow_until, now)
            s.companion_busy_until = now + 3  # Greeting clip keeps its head/audio.
            detect(.1, 70)
            self.assertEqual([cmd for cmd in c.commands if cmd[0] == 'drive'][-1][1:], (22.0, -22.0))
            detect(.5, 10)
            self.assertEqual([cmd for cmd in c.commands if cmd[0] == 'drive'][-1][1:], (-22.0, 22.0))
            count = len(c.commands)
            detect(.9, 45)  # Centred.
            c.robot_status = 0x1300
            detect(1.1, 70)  # On the charger.
            c.robot_status = 0x4300
            detect(1.3, 70)  # Front over a drop.
            c.robot_status = 0x300
            s.table.note_edge(0, 0, 0, 1, now)
            detect(1.5, 70)  # Corners would swing over the drop.
            self.assertEqual(len(c.commands), count)
            place(c, -60)  # Room to turn.
            detect(1.9, 70)
            self.assertEqual(len(c.commands), count + 1)

    def test_drop_ahead_stops_companion_moves_and_backs_off_within_known_floor(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            s.brain.start(now)
            drive_path(s, c, [(x, 0, 0) for x in range(-100, 1, 10)])
            s.cube_search = {'step': 1, 'phase': 'turn', 'until': now + 4, 'from': 0, 'from_heading': 0,
                             'looked': 0, 'started': now}
            c.robot_status = 0x4000 | 0x40                       # front over a drop, animating
            s.state_at = now
            s._edge_tick(now)
            self.assertIsNone(s.cube_search)
            self.assertIn(('cancel',), c.commands)               # no lift swing over the edge
            self.assertEqual(c.commands[-1], ('drive', -40.0, -40.0))
            self.assertIsNotNone(s.cliff_retreat)
            self.assertEqual(len(s.table.edges), 1)
            count = len(c.commands)
            s._companion_react('fun', c, now)                    # retreating, still over the drop
            self.assertEqual(len(c.commands), count)
            place(c, -60)
            c.robot_status = 0
            s.state_at = now + 2.5
            s._edge_tick(now + 2.5)                              # backed 6 cm: turn away
            self.assertEqual(s.cliff_retreat.phase, 'turn')
            s.cliff_retreat.target = 0.0
            s.state_at = now + 3
            s._edge_tick(now + 3)
            self.assertIsNone(s.cliff_retreat)
            self.assertIn('Away from the edge', s.event_journal.records()[-1]['message'])

    def test_still_over_the_drop_after_backing_waits_for_help(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            s.brain.start(now)
            place(c)
            s.table.note_pose(0, 0, 0, 1)
            c.robot_status = 0x4000
            s.state_at = now
            s._edge_tick(now)
            self.assertEqual(s.cliff_retreat.goal_mm, 15.0)      # nothing known behind: barely back
            s.state_at = now + 4.5
            s._edge_tick(now + 4.5)                              # did not move: still over it
            self.assertIsNone(s.cliff_retreat)
            self.assertTrue(s.edge_stuck)
            count = len([cmd for cmd in c.commands if cmd[0] == 'drive' and cmd[1] < 0])
            s.state_at = now + 5
            s._edge_tick(now + 5)
            self.assertEqual(len([cmd for cmd in c.commands if cmd[0] == 'drive' and cmd[1] < 0]), count)
            c.robot_status = 0
            s.state_at = now + 6
            s._edge_tick(now + 6)
            self.assertFalse(s.edge_stuck)

    def test_drops_seen_around_a_lift_are_not_edges(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            s.brain.start(now)
            place(c)
            s.table.note_pose(0, 0, 0, 1)
            c.robot_status = 0x4000                              # wheels leave the table first...
            s.state_at = now
            s._edge_tick(now)
            self.assertEqual(len(s.table.edges), 1)
            c.robot_status = 0x8 | 0x4000                        # ...then the lift is reported
            s.state_at = now + 1
            s._edge_tick(now + 1)
            self.assertEqual(len(s.table.edges), 0)
            c.robot_status = 0x4000                              # put down: still "a drop" a moment
            s.state_at = now + 1.5
            s._edge_tick(now + 1.5)
            self.assertEqual(len(s.table.edges), 0)
            self.assertIsNone(s.cliff_retreat)
            s.state_at = now + 3.5                               # a real drop once settled
            s._edge_tick(now + 3.5)
            self.assertEqual(len(s.table.edges), 1)
            self.assertIsNotNone(s.cliff_retreat)

    def test_blind_moves_under_way_stop_off_known_floor_or_near_an_edge(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            s.brain.start(now)
            place(c, left=-30, right=-30)                        # backing up where nothing is known
            s.table.note_pose(0, 0, 0, 1)
            s.drive_deadline = now + 1
            s._edge_tick(now)
            self.assertEqual(c.commands[-1], ('drive', 0, 0))
            self.assertEqual(s.drive_deadline, 0)
            self.assertIn('Reversing stopped', s.event_journal.records()[-1]['message'])
            count = len(c.commands)
            place(c, left=-30, right=0)                          # a turn starting: one tread first
            s.drive_deadline = now + 1
            s._edge_tick(now)
            self.assertEqual(len(c.commands), count)
            s.table.note_edge(0, 0, 0, 1, now)
            place(c, left=-22, right=22)                         # turning in place next to it
            s.face_follow_until = now + 10
            s.state_at = now + 6
            s._edge_tick(now + 6)
            self.assertEqual(c.commands[-1], ('drive', 0, 0))
            self.assertEqual(s.face_follow_until, 0.0)
            self.assertIn('(face following)', s.event_journal.records()[-1]['message'])
            c.robot_status = 0x1000 | 0x4000                     # on the charger: platform edge, not a drop
            count = len(c.commands)
            s.state_at = now + 12
            s._edge_tick(now + 12)
            self.assertEqual(len(c.commands), count)
            self.assertIsNone(s.cliff_retreat)

    def test_put_down_backs_only_over_known_floor_and_stops_with_the_stop_command(self):
        s, c = self.session, self.client
        c.set_lift_height = lambda mm: c.commands.append(('lift', mm))
        with s.lock:
            now = time.monotonic()
            drive_path(s, c, [(x, 0, 0) for x in range(-20, 1, 10)])   # 2 cm known behind: no backup
            s._start_put_down(c)
            s._put_down_tick(now + 2)
            self.assertEqual(s.put_down_run['phase'], 'backing')
            self.assertLess(s.put_down_run['goal'], 10.0)
            s._put_down_tick(now + 2.1)
            self.assertIsNone(s.put_down_run)
            self.assertEqual(c.commands[-1], ('drive', 0, 0))
            drive_path(s, c, [(x, 0, 0) for x in range(-60, 1, 10)])   # 6 cm known: backs, short of the limit
            s._start_put_down(c)
            s._put_down_tick(now + 2)
            self.assertTrue(10 <= s.put_down_run['goal'] <= 45)
            s._put_down_tick(now + 2.1)
            self.assertEqual(c.commands[-1], ('drive', -30.0, -30.0))
        s.command('stop', {})
        with s.lock:
            self.assertIsNone(s.put_down_run)
            count = len(c.commands)
            s._put_down_tick(now + 2.5)
            self.assertEqual(len(c.commands), count)

    def test_reactions_near_an_edge_keep_head_and_lift_still(self):
        s, c = self.session, self.client
        with s.lock, patch('cozmonaute.robot.threading.Thread') as thread:
            now = time.monotonic()
            place(c)
            s._companion_react('fun', c, now)
            self.assertFalse(thread.call_args.kwargs['args'][-1])
            s.table.note_edge(0, 0, 0, 1, now)
            s._companion_react('fun', c, now + 2)
            self.assertTrue(thread.call_args.kwargs['args'][-1])

    def test_charger_platform_edge_is_not_remembered(self):
        s, c = self.session, self.client
        with s.lock:
            now = time.monotonic()
            place(c)
            c.robot_status = 0x4000
            s.charger_exit = {'phase': 'drive'}
            s._edge_tick(now)
            self.assertEqual(len(s.table.edges), 0)
            s.charger_exit = None

    def test_close_or_fast_approaching_face_is_noticed_and_backing_away_is_short(self):
        s = self.session
        s._note_face_size(.2, 0.0)
        self.assertIsNone(s.face_close_at)
        s._note_face_size(.3, 1.0)                     # +50 % within 1.5 s: leaning in
        self.assertEqual(s.face_close_at, 1.0)
        s.face_close_at = None
        s._note_face_size(.31, 5.0)
        s._note_face_size(.33, 5.5)                    # slow growth: fine
        self.assertIsNone(s.face_close_at)
        s._note_face_size(.5, 9.0)                     # very close
        self.assertEqual(s.face_close_at, 9.0)
        with s.lock:
            s.brain.start(0)
            self.client.robot_status = 0
            now = time.monotonic()
            place(self.client)
            s.table.note_pose(0, 0, 0, 1)
            s._back_away(self.client, now)              # just put down: nothing known behind
            self.assertFalse([c for c in self.client.commands if c[0] == 'drive'])
            drive_path(s, self.client, [(x, 0, 0) for x in range(-100, 1, 10)])
            s._back_away(self.client, now)              # came from behind: back over that floor
            self.assertEqual([c for c in self.client.commands if c[0] == 'drive'][-1][1:], (-40.0, -40.0))
            self.assertAlmostEqual(s.drive_deadline, now + 1.5)
            count = len(self.client.commands)
            self.client.robot_status = 0x1000
            s._back_away(self.client, now)              # never off the charger backwards
            self.assertEqual(len(self.client.commands), count)

    def test_explicit_search_is_rotation_only_and_manual_control_preempts(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        self.session.companion_explore = False
        with self.session.lock:
            now = time.monotonic()
            self.session.state_at = self.session.face_time = now
            self.session.brain.start(now)
            place(self.client)
            self.session.command('search', {'enabled': True})
            self.assertTrue(self.session.searching)
            self.session.table.note_edge(0, 0, 0, 1, now)       # a known edge just ahead: head only
            self.session._search_tick(time.monotonic())
            self.assertFalse([cmd for cmd in self.client.commands if cmd[0] == 'drive'])
            self.session.table.edges.clear()
            self.session._search_tick(time.monotonic())
            drive = [cmd for cmd in self.client.commands if cmd[0] == 'drive'][-1]
            self.assertEqual(drive[1], -drive[2])
            self.session.command('drive', {'left': 10, 'right': 10})
            self.assertFalse(self.session.brain.enabled)
            self.assertFalse(self.session.searching)

    def test_companion_reacts_when_picked_up_and_stops_its_wheels(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        self.session.camera_enabled = self.session.autonomy = True
        with self.session.lock:
            now = time.monotonic()
            self.session.state_at = self.session.face_time = now
            self.session.brain.start(now)
            self.session.searching = self.session.search_wheels_active = True
            self.client.robot_status = 0
            self.session._moteur_body(self.client, now)
            self.client.robot_status = 0x8
            self.session._brain_tick(now)
            self.assertTrue(self.session.brain.enabled)
            messages = [r['message'] for r in self.session.event_journal.records()]
            self.assertTrue(any('picked_up' in m for m in messages), messages[-8:])
            self.assertFalse(self.session.searching)
            self.assertIn(('drive', 0, 0), self.client.commands)

    def test_companion_resumes_after_a_link_loss_but_not_after_a_user_stop(self):
        self.client.enable_camera = lambda enabled: None
        with patch('cozmonaute.vision.FaceVision', side_effect=RuntimeError('no camera')):
            self.session.command('companion', {'enabled': True})
            self.assertTrue(self.session.brain.enabled)
            with self.session.lock:
                self.session._stop_companion('Telemetry lost', keep_wanted=True)
                self.assertFalse(self.session.brain.enabled)
                self.session.state_at = time.monotonic()
                self.session._companion_resume_tick(time.monotonic())
            self.assertTrue(self.session.brain.enabled)
            self.session.command('stop', {})
            with self.session.lock:
                self.session._companion_resume_tick(time.monotonic())
            self.assertFalse(self.session.brain.enabled)

    def test_object_events_are_only_recorded_for_current_robot(self):
        packet = SimpleNamespace(factory_id=123, object_type=SimpleNamespace(name='Cube'), rssi=-50)
        self.session._on_object_available(FakeRobot(), packet)
        self.assertEqual(self.session.objects, {})
        self.session._on_object_available(self.client, packet)
        self.assertEqual(self.session.objects[123]['type'], 'Cube')

    def test_real_pycozmo_packet_dispatch_reaches_cube_handler(self):
        import pycozmo
        from pycozmo.protocol_encoder import ObjectAvailable, RobotPoked
        client = pycozmo.Client(auto_initialize=False)
        prior = self.session.client
        try:
            self.session.client = client
            client.add_handler(ObjectAvailable, self.session._on_object_available)
            client.add_handler(RobotPoked, self.session._on_poked)
            client.conn._on_packet_received(ObjectAvailable(factory_id=123, object_type=1, rssi=-45))
            client.conn._on_packet_received(RobotPoked())
            self.assertEqual(self.session.objects[123]['type_value'], 1)
            self.assertGreater(self.session.poked_at, 0)
        finally:
            self.session.client = prior
            client.conn.sock.close()

    def test_cube_connection_and_reaction(self):
        from pycozmo.protocol_encoder import ObjectAvailable, ObjectConnectionState, ObjectTapped
        available = ObjectAvailable(factory_id=123, object_type=1, rssi=-50)
        self.session._on_object_available(self.client, available)
        with self.session.lock:
            self.session._connect_available_cube(self.client, time.monotonic())
            self.assertEqual(len(self.client.conn.sent), 1)
            self.session._connect_available_cube(self.client, time.monotonic())
            self.assertEqual(len(self.client.conn.sent), 1)
            self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=123, object_type=1, connected=True))
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=7))
            self.assertGreater(self.session.cube_signal_at, 0)
            self.session.command('cube_lights', {'object_id': 7, 'color': 'blue'})
            self.assertEqual(len(self.client.conn.sent), 5)   # connect, slot colour (2), chosen colour (2); companion off
            self.assertEqual(self.session.cube_connections[7]['color'], 'blue')
            # Blink: in its colour, then back to it.
            self.session.command('cube_blink', {'object_id': 7})
            blink = self.client.conn.sent[-1].states[0]
            self.assertEqual((blink.off_color, blink.on_frames > 0), (0, True))
            self.assertNotEqual(blink.on_color, 0)
            count = len(self.client.conn.sent)
            self.session._cube_blink_tick(time.monotonic() + 1)
            self.assertEqual(len(self.client.conn.sent), count)
            self.session._cube_blink_tick(time.monotonic() + 3)
            steady = self.client.conn.sent[-1].states[0]
            self.assertEqual((steady.on_color, steady.off_color), (blink.on_color, blink.on_color))
            self.assertEqual(self.session.cube_connections[7]['color'], 'blue')
            with self.assertRaises(RobotError):
                self.session.command('cube_blink', {'object_id': 8})
            # Another cube in the same slot gets the slot's colour, on the cube and in the status.
            self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=123, object_type=1, connected=False))
            self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=7, factory_id=456, object_type=2, connected=True))
            self.assertEqual(self.session.cube_connections[7]['color'], 'blue')
            self.assertEqual(self.client.conn.sent[-1].states[0].on_color, steady.on_color)

    def test_saved_cube_is_preferred_and_reported(self):
        from pycozmo.protocol_encoder import ObjectAvailable
        self.session.saved_cube_reader = lambda conn, timeout: {
            'Block_LIGHTCUBE1': 0, 'Block_LIGHTCUBE2': 456, 'Block_LIGHTCUBE3': 0}
        self.session._read_saved_cubes(self.client)
        self.assertEqual((self.session.saved_cubes, self.session.saved_cubes_state), ({456: 2}, 'read'))
        for ident in (123, 456):
            self.session._on_object_available(self.client, ObjectAvailable(factory_id=ident, object_type=1, rssi=-40))
        with self.session.lock:
            self.session._connect_available_cube(self.client, time.monotonic())
        self.assertEqual(self.client.conn.sent[-1].factory_id, 456)
        self.session.phase = 'disconnected'  # status() without fake telemetry
        status = self.session.status()
        self.session.phase = 'connected'
        self.assertEqual(status['saved_cubes'], {'state': 'read', 'count': 1})
        self.assertEqual({o['factory_id']: o['saved'] for o in status['objects']}, {123: False, 456: True})

    def test_saved_cube_read_failure_or_stale_client_changes_nothing(self):
        def failing(conn, timeout): raise RuntimeError('NV')
        self.session.saved_cube_reader = failing
        self.session._read_saved_cubes(self.client)
        self.assertEqual((self.session.saved_cubes, self.session.saved_cubes_state), ({}, 'failed'))
        self.session.saved_cube_reader = lambda conn, timeout: {'Block_LIGHTCUBE1': 9}
        self.session._read_saved_cubes(FakeRobot())
        self.assertEqual(self.session.saved_cubes, {})
        self.session.saved_cube_reader = lambda conn, timeout: {'Block_LIGHTCUBE1': 0}
        self.session._read_saved_cubes(self.client)
        self.assertEqual(self.session.saved_cubes_state, 'empty')
        self.assertEqual(self.client.conn.sent, [])

    def test_cube_connect_rejects_unannounced_or_non_cube(self):
        from pycozmo.protocol_encoder import ObjectAvailable
        self.session._on_object_available(self.client, ObjectAvailable(factory_id=555, object_type=13, rssi=-50))
        with self.assertRaises(RobotError):
            self.session.command('cube_connect', {'factory_id': 555})
        with self.assertRaises(RobotError):
            self.session.command('cube_connect', {'factory_id': 999})
        self.assertEqual(self.client.conn.sent, [])

    def test_companion_does_not_replace_an_already_connected_cube(self):
        from pycozmo.protocol_encoder import ObjectAvailable, ObjectConnectionState
        self.session._on_object_available(self.client.conn, ObjectAvailable(factory_id=123, object_type=1, rssi=-50))
        self.session._on_object_available(self.client.conn, ObjectAvailable(factory_id=456, object_type=2, rssi=-50))
        self.session._on_cube_connection(self.client.conn, ObjectConnectionState(object_id=1, factory_id=123, object_type=1, connected=True))
        self.session._connect_available_cube(self.client, time.monotonic())
        # Only the slot colour sent on connection; no connection request.
        self.assertEqual([type(p).__name__ for p in self.client.conn.sent],
                         ['CubeId', 'CubeLights'])

    def test_face_observation_is_debounced(self):
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda: None))
        now = time.monotonic()
        with patch('cozmonaute.robot.time.monotonic', return_value=now):
            self.session._on_detection([[1, 1, 20, 20]], 100, 100, now)
        with patch('cozmonaute.robot.time.monotonic', return_value=now + .1):
            self.session._on_detection([], 100, 100, now + .1)
        with patch('cozmonaute.robot.time.monotonic', return_value=now + .2):
            self.session._on_detection([[1, 1, 20, 20]], 100, 100, now + .2)
        self.assertEqual(sum(event['message'] == 'Face detected' for event in self.session.events), 1)
        self.assertEqual(self.session.last_face_seen_at, now + .2)


class FrenchMessagesTests(unittest.TestCase):
    """English is the source language; in French the session keeps the wording French users had before."""

    def setUp(self):
        from cozmonaute import i18n
        self.i18n = i18n
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')
        self.session = RobotSession()
        self.addCleanup(self.session.close)
        self.session.companion_wanted = False
        self.client = FakeRobot()
        self.session.client = self.client
        self.session.phase = 'connected'
        self.session.state_at = time.monotonic()

    def messages(self):
        return [r['message'] for r in self.session.event_journal.records()]

    def test_errors_and_status_texts_keep_their_french_wording(self):
        self.assertEqual(RobotSession().cubes_multi_result, 'Diagnostic des trois cubes non effectué.')
        with self.assertRaisesRegex(ValueError, r'^Un nom de 1 à 24 caractères\.$'):
            self.session.memory_name({'nom': 'x' * 30})
        with self.assertRaisesRegex(RobotError, r'^Cube non connecté\.$'):
            self.session.command('cube_color', {'object_id': 1, 'color': 'red'})
        self.i18n.set_language('en')
        with self.assertRaisesRegex(ValueError, r'^A name of 1 to 24 characters\.$'):
            self.session.memory_name({'nom': 'x' * 30})

    def test_journal_messages_with_values_keep_their_french_wording(self):
        s = self.session
        s._track_charge_time(True, 100.0)
        s._track_charge_time(True, 110.0, charging=True)
        s._track_charge_time(True, 1300.0)
        s._track_charge_time(False, 1400.0)
        s._track_charge_time(False, 1401.6)
        self.assertIn('Chargeur quitté après 22 min sur le chargeur (charge terminée)', self.messages())
        for i in range(60):
            s._track_battery(False, 3.72, 1401.6 + i * .25)
        # French keeps the decimal comma of the voltages.
        self.assertIn('Batterie 10 s après la descente du chargeur : 3,72 V (tension filtrée)', self.messages())
        with patch('cozmonaute.robot.time.monotonic', return_value=50.0):
            s.face_follow_until = 60.0
            self.assertEqual(s._moving_activity(50.0), 'suivi du visage')

    def test_charger_failures_are_still_recognised_in_french(self):
        s = self.session
        for reason, outcome in (('Rotation bloquée', 'failed'), ('Arrêt demandé', 'stopped')):
            with self.subTest(reason=reason):
                s.charger_search = {'client': self.client, 'sightings': []}
                with patch.object(s, '_finish_intention') as finish:
                    s._finish_charger_search('failed', reason)
                finish.assert_called_once_with('aller_chargeur', outcome, self.client)
                self.assertEqual(self.messages()[-1], 'Recherche du chargeur : ' + reason)
        for reason, outcome in (('Délai dépassé', 'failed'), ('Robot soulevé ou bord détecté', 'stopped')):
            with self.subTest(reason=reason):
                s.docking = {'client': self.client, 'phase': 'reverse'}
                with patch.object(s, '_finish_intention') as finish:
                    s._finish_docking('failed', reason)
                finish.assert_called_once_with('aller_chargeur', outcome, self.client)
                self.assertEqual(self.messages()[-1], 'Retour au chargeur : ' + reason)

if __name__ == '__main__': unittest.main()
