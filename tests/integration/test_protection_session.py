"""Regression coverage for migration of the existing session controllers."""
import math
import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

from cozmonaute.robot import RobotError, RobotSession
from cozmonaute.protection import Motion, MotionGate, Refusal, REASONS
from support.robot import FakeRobot, place
from support.program_session import ProgramClient
from support.programs import document


class CompanionStartupTests(unittest.TestCase):
    def test_startup_wheel_permissions(self):
        from cozmonaute import __main__ as console

        for args, env, allowed in [([], None, True), ([], '0', True), ([], '1', False),
                                   (['--no-companion-wheels', '--companion'], '0', False)]:
            with self.subTest(args=args, env=env), patch.dict(os.environ), \
                    patch('sys.argv', ['cozmonaute', *args]), \
                    patch.object(console, 'RobotSession', side_effect=StopIteration) as factory, \
                    patch('cozmonaute.memory.Memoire'), patch('cozmonaute.progress.LocalProgress'):
                key = 'COZMONAUTE_NO_COMPANION_WHEELS'
                if env is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = env
                with self.assertRaises(StopIteration):
                    console.main()
                session = RobotSession(companion_wheels=factory.call_args.kwargs['companion_wheels'])
                self.addCleanup(session.close)
                status = session.status()['companion']
                self.assertIs(status['wheels'], allowed)
                self.assertIs(status['explore'], allowed)
                self.assertTrue(session.companion_wanted)
                self.assertIs(session.companion_wheels, allowed)
                self.assertIs(session.companion_explore, allowed)


class ProtectionSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(timeout=1)
        self.s.motion.close()
        self.c = ProgramClient()
        place(self.c)
        self.s.client = self.c
        self.s.phase = 'connected'
        self.now = time.monotonic()
        self.s.state_at = self.now
        self.s.cliff_guard_requested_at = self.now - .1
        self.s.cliff_guard_receipt = threading.Event()
        self.s.cliff_guard_receipt.set()
        # All controller deadlines and gate checks use this same advancing clock.
        self.clock_patch = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)
        self.s.motion.clock = lambda: self.now

    def tearDown(self):
        self.s.close()

    def drive(self, left, right):
        self.s.command('drive', {'left': left, 'right': right})

    def state(self, flags):
        self.c.robot_status = flags
        self.now += .03
        self.s._on_state(self.c)

    def test_manual_driving_stops_at_a_drop_and_only_lets_cozmo_back_away(self):
        # Robot test of 5 December 2026: driven by hand to the edge, Cozmo fell.
        self.s.lifecycle = 'awake'
        self.drive(40, 40)
        self.assertIsNotNone(self.s.motion.active)
        self.state(0x4000)
        self.assertIsNone(self.s.motion.active)
        self.assertTrue(self.s.manual_edge)
        for left, right in ((40, 40), (30, -30), (-30, 30), (40, 0)):
            with self.subTest(wheels=(left, right)):
                with self.assertRaises(RobotError):
                    self.drive(left, right)
        # The reading may flicker once stopped: still no way forward.
        self.state(0)
        with self.assertRaises(RobotError):
            self.drive(40, 40)
        self.state(0x4000)
        self.drive(-30, -30)                    # a straight retreat is allowed over the drop
        self.assertFalse(self.s.manual_edge)
        self.state(0)
        self.drive(40, 40)
        self.assertIsNotNone(self.s.motion.active)

    def test_picking_cozmo_up_forgets_the_drop(self):
        self.s.lifecycle = 'awake'
        self.drive(40, 40)
        self.state(0x4000)
        self.assertTrue(self.s.manual_edge)
        self.state(0x8)
        self.assertFalse(self.s.manual_edge)

    def test_a_drop_refuses_forward_wheels_even_without_a_remembered_edge(self):
        self.s.lifecycle = 'awake'
        self.c.robot_status = 0x4000
        with self.assertRaises(RobotError):
            self.drive(40, 40)
        self.drive(-20, -20)

    def start_program(self, steps):
        self.s.command('program_start', {'program': document(steps)})

    def test_autonomous_learning_has_the_same_budget_but_never_wheels(self):
        state = {'connected': True, 'state_at': self.now, 'edges_safe': True,
                 'known_floor': True, 'clearance_mm': 150}
        gate = MotionGate(self.c, state=lambda: state, clock=lambda: self.now)
        self.assertFalse(gate.start_learning_session(user=True, autonomous=True))
        self.assertTrue(gate.start_learning_session(autonomous=True))
        self.assertEqual(gate.request('apprentissage', Motion(left=10, right=10)).code,
                         'learning_autonomous')
        for i in range(20):
            lease = gate.request('apprentissage', Motion(kind='head', value=.1))
            self.assertTrue(lease, i)
            gate.finish(lease)
        self.assertEqual(gate.request('apprentissage', Motion(kind='lift', value=40)).code,
                         'learning_budget')
        self.assertFalse(gate.start_learning_session(autonomous=True))
        self.assertEqual(gate.learning_trials, 20)
        self.assertTrue(gate.start_learning_session(user=True))
        lease = gate.request('apprentissage', Motion(left=10, right=10))
        self.assertTrue(lease)
        gate.finish(lease)
        gate.stop(self.c)
        self.assertEqual(gate.request('apprentissage', Motion(kind='head', value=.1)).code,
                         'stop_latched')

    def test_autonomous_learning_ten_minute_deadline_cannot_be_reopened(self):
        # Subtracting this start from its deadline rounds down to 599.9999999999999.
        now = 1000.004
        deadline = now + 600
        gate = MotionGate(self.c, state=lambda: {'connected': True, 'state_at': now, 'edges_safe': True},
                          clock=lambda: now)
        self.assertTrue(gate.start_learning_session(autonomous=True))
        now = math.nextafter(deadline, -math.inf)
        self.assertTrue(gate.start_learning_session(autonomous=True))
        lease = gate.request('apprentissage', Motion(kind='head', value=.1))
        self.assertTrue(lease)
        gate.finish(lease)
        for now in (deadline, math.nextafter(deadline, math.inf)):
            with self.subTest(now=now):
                result = gate.request('apprentissage', Motion(kind='head', value=.1))
                self.assertIsInstance(result, Refusal)
                self.assertEqual(result.code, 'learning_budget')
                self.assertFalse(gate.start_learning_session(autonomous=True))

    def advance(self, seconds, *, telemetry=True):
        self.now += seconds
        if telemetry:
            self.s.state_at = self.now
        self.s.motion.tick()
        self.s._drive_deadline_tick(self.now)

    def start_long_drive(self, seconds=2):
        from cozmonaute.programs import compile_program
        source = document([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 500}])
        plan = compile_program(source)
        # The public compiler currently caps drive at 500 ms. Inject the requested
        # longer regression at the controller boundary without relaxing it.
        plan.steps[0]['ms'] = int(seconds * 1000)
        with patch('cozmonaute.robot.compile_program', return_value=plan), \
                patch('cozmonaute.programs.compile_program', return_value=plan):
            self.s.command('program_start', {'program': source})

    def test_two_second_program_drive_reaches_its_own_deadline(self):
        self.start_long_drive()
        lease = self.s.motion.active
        for _ in range(4):
            self.advance(.4)
            self.s._program_tick(self.now)
            self.assertTrue(lease.active)
            self.assertNotIn('stop', self.c.calls[-1:])
            self.assertEqual([c for c in self.c.calls if isinstance(c, tuple) and c[0] == 'drive'],
                             [('drive', 20, 20)])
        self.advance(.41)
        self.s._program_tick(self.now)
        self.assertFalse(lease.active)
        self.assertIsNone(self.s.motion.origin)
        self.assertEqual(self.s.program.results[0]['evidence'], 'elapsed')
        self.assertEqual(self.s.program.state, 'finished')

    def test_program_abort_releases_deadline_lease_and_safety_still_wins(self):
        from types import SimpleNamespace
        reasons = {'program_stop': 'finished', 'stop': 'stop_latched',
                   'picked_up': 'body_unsafe', 'falling': 'body_unsafe',
                   'upside_down': 'body_unsafe', 'cliff': 'cliff',
                   'telemetry': 'state_stale', 'disconnected': 'disconnected'}
        for stop, reason in reasons.items():
            with self.subTest(stop=stop):
                self.s.command('resume', {})
                self.c.robot_status = 0
                self.c.conn.state = self.c.conn.CONNECTED
                self.c.accel = SimpleNamespace(x=0, y=0, z=10300)
                self.s.state_at = self.now
                # Telemetry can go stale at 3 s, before this controller's deadline.
                self.start_long_drive(seconds=5)
                lease = self.s.motion.active
                self.advance(.7)
                self.s._program_tick(self.now)
                self.assertTrue(lease.active)
                if stop in ('program_stop', 'stop'):
                    self.s.command(stop, {})
                elif stop == 'telemetry':
                    # A little more than the timeout: rounding can put the exact value just below it.
                    self.advance(self.s.TELEMETRY_TIMEOUT + .01, telemetry=False)
                else:
                    if stop == 'upside_down':
                        self.c.accel.z = -10300
                        self.assertEqual(self.s.companion_orientation, 'upright')
                    elif stop == 'disconnected':
                        self.c.conn.state = 1
                    else:
                        self.c.robot_status = {'picked_up': 0x8, 'falling': 0x20, 'cliff': 0x4000}[stop]
                    self.s.motion.state_updated()
                self.assertFalse(lease.active)
                self.assertEqual(lease.stopped_by, reason)
                self.assertIsNone(self.s.motion.origin)
                self.assertIn('stop', self.c.calls)
                self.s._stop_program('Fin du test')

    def test_back_away_runs_for_the_known_floor_deadline(self):
        from support.robot import drive_path
        drive_path(self.s, self.c, [(x, 0, 0) for x in range(-100, 1, 5)])
        self.s._back_away(self.c, self.now)
        lease = self.s.motion.active
        self.assertEqual(self.s.drive_deadline, self.now + 1.5)
        for _ in range(3):
            self.advance(.4)
            self.assertTrue(lease.active)
            self.assertNotIn(('drive', 0, 0), self.c.calls)
        self.advance(.31)
        self.assertFalse(lease.active)
        self.assertIn(('drive', 0, 0), self.c.calls)
        self.assertIsNone(self.s.motion.origin)

    def test_hand_retreat_keeps_its_controller_deadline_and_releases_on_cancel(self):
        from support.robot import drive_path
        self.s.brain.start(self.now)
        self.s.camera_enabled = True
        self.s.mains_status['disponible'] = True
        self.s.hand_seen = (object(),)
        self.s.hand_seen_at = self.now
        drive_path(self.s, self.c, [(x, 0, 0) for x in range(-100, 1, 5)])
        # Exercise a deadline longer than the generic lease without changing the
        # provisional duration used on real hardware.
        with patch('cozmonaute.session.hand_actions.PROVISIONAL_HAND_MOVE_S', 1.5):
            self.assertTrue(self.s._hand_move(self.c, self.now, 'recule'))
        lease = self.s.motion.active
        self.assertEqual(lease.deadline_at, self.s.hand_move_until)
        self.c.calls.clear()
        for _ in range(2):
            self.advance(.4)
            self.s.hand_seen_at = self.now
            self.s._hands_maintenance(self.now)
            self.assertTrue(lease.active)
            self.assertNotIn(('drive', 0, 0), self.c.calls)
        self.s._cancel_hand_move(self.c)
        self.assertFalse(lease.active)
        self.assertEqual(lease.stopped_by, 'finished')
        self.assertEqual(self.s.drive_deadline, 0)
        self.assertIsNone(self.s.motion.origin)
        self.assertEqual(self.c.calls[-1], ('drive', 0, 0))

    def test_animation_command_plays_multiple_seconds_and_releases_its_lease(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimBody
        clip = PreprocessedClip({0: [AnimBody(speed=20)], 2000: [AnimBody(speed=0)]})
        with patch.object(self.s.media, 'animation_names', return_value=['wheel-clip']), \
                patch.object(self.s.media, 'build_animation', return_value=clip):
            self.s.command('animation', {'name': 'wheel-clip', 'motion': True})
        lease = self.s.motion.active
        self.c.calls.clear()
        for _ in range(5):
            self.advance(.4)
            self.assertTrue(lease.active)
            self.assertNotIn('cancel', self.c.calls)
            self.assertNotIn('stop', self.c.calls)
        self.advance(.04)
        self.assertFalse(lease.active)
        self.assertIn('stop', self.c.calls)
        self.assertIsNone(self.s.motion.origin)

    def start_dock(self):
        from types import SimpleNamespace
        self.s._marker_catalog = Mock()
        self.s._marker_catalog.variants = {}
        self.s._marker_catalog.detect.return_value = {'observations': [
            {'corners_xy': [[0, 0], [10, 0], [10, 10], [0, 10]],
             'match': {'name': 'LIGHTCUBE_FRONT', 'code': 1}}]}
        self.s._marker_catalog.track_quad.return_value = None
        with patch.object(self.s, '_marker_catalog_loaded', return_value=self.s._marker_catalog), \
                patch('cozmonaute.robot.threading.Thread'):
            self.s._start_fw_dock(self.c, {})
        self.s.raw_image = SimpleNamespace(convert=lambda _mode: object())
        self.s.raw_image_at = self.now
        self.s.raw_image_ts = 1000
        return self.s.fw_dock

    def drive_dock(self, run, on_gap):
        from cozmonaute.firmware_dock import ErrorSignal
        sleeps = [0]
        def next_frame(_seconds):
            sleeps[0] += 1
            self.assertLess(sleeps[0], 10, 'Docking controller did not end')
            self.advance(.4)
            self.s.raw_image_at = self.now
            self.s.raw_image_ts = 1000 + int((self.now - run['started']) * 1000)
            self.s._marker_catalog.detect.return_value = {'observations': []}
            on_gap(sleeps[0])
        with patch('cozmonaute.firmware_dock.error_signal', return_value=ErrorSignal(150, 0, 22, 0)), \
                patch.object(self.s, '_fw_record'), \
                patch('cozmonaute.robot.time.sleep', side_effect=next_frame):
            self.s._fw_dock_worker(run)

    def test_firmware_docking_survives_detection_gap_and_releases_on_result(self):
        from pycozmo.protocol_encoder import PickAndPlaceResult
        run = self.start_dock()
        def gap(index):
            self.assertTrue(run['lease'].active)
            self.assertEqual(run['lease'].deadline_at, run['started'] + self.s.FW_DOCK_TIMEOUT)
            self.assertFalse(any(type(p).__name__ == 'AbortDocking' for p in self.c.sent))
            if index == 4:  # 1.6 s with no marker or error signal, while firmware is still running.
                self.s._on_dock_event(self.c, PickAndPlaceResult(did_succeed=True))
        self.drive_dock(run, gap)
        self.assertEqual(run['signals'], 1)
        self.assertGreaterEqual(run['frames'], 4)
        self.assertIsNone(self.s.fw_dock)
        self.assertIsNone(self.s.motion.origin)
        self.assertEqual(run['lease'].stopped_by, 'finished')

    def test_firmware_docking_timeout_releases_lease_even_without_images(self):
        run = self.start_dock()
        def gap(_index):
            self.advance(self.s.FW_DOCK_TIMEOUT)
        self.drive_dock(run, gap)
        self.assertIsNone(self.s.fw_dock)
        self.assertIsNone(self.s.motion.origin)
        self.assertEqual(run['lease'].stopped_by, 'lease_expired')
        self.assertTrue(any(type(p).__name__ == 'AbortDocking' for p in self.c.sent))

    def test_firmware_docking_revocation_ends_run_during_detection_gap(self):
        from types import SimpleNamespace
        for hazard, reason in [('picked_up', 'body_unsafe'), ('upside_down', 'body_unsafe'),
                               ('cliff', 'cliff'), ('telemetry', 'state_stale'),
                               ('disconnected', 'disconnected'), ('stop', 'stop_latched')]:
            with self.subTest(hazard=hazard):
                self.c.robot_status = 0
                self.c.accel = SimpleNamespace(x=0, y=0, z=10300)
                self.c.conn.state = self.c.conn.CONNECTED
                self.s.state_at = self.now
                self.s.motion.resume(user=True)
                run = self.start_dock()
                def gap(_index):
                    if hazard == 'stop':
                        self.s.command('stop', {})
                    elif hazard == 'telemetry':
                        # A little more than the timeout: rounding can put the exact value just below it.
                        self.advance(self.s.TELEMETRY_TIMEOUT + .01, telemetry=False)
                    else:
                        if hazard == 'upside_down':
                            self.c.accel.z = -10300
                        elif hazard == 'disconnected':
                            self.c.conn.state = 1
                        else:
                            self.c.robot_status = 0x8 if hazard == 'picked_up' else 0x4000
                        self.s.motion.state_updated()
                self.drive_dock(run, gap)
                self.assertIsNone(self.s.fw_dock)
                self.assertIsNone(self.s.motion.origin)
                self.assertEqual(run['lease'].stopped_by, reason)
                self.assertTrue(any(type(p).__name__ == 'AbortDocking' for p in self.c.sent))

    def test_stop_during_docking_signal_renewal_never_sends_a_late_signal(self):
        from cozmonaute.firmware_dock import ErrorSignal
        renew = self.s.motion.renew
        for before_check in (False, True):
            with self.subTest(before_check=before_check):
                self.s.motion.resume(user=True)
                run = self.start_dock()
                stops = []
                def interrupted(lease):
                    if before_check:
                        self.s.command('stop', {})
                    result = renew(lease)
                    if not before_check:
                        self.s.command('stop', {})
                    stops.append(self.c.calls.count('stop'))
                    return result
                self.c.sent.clear()
                with patch('cozmonaute.firmware_dock.error_signal', return_value=ErrorSignal(150, 0, 22, 0)), \
                        patch.object(self.s, '_fw_record'), \
                        patch.object(self.s.motion, 'renew', side_effect=interrupted):
                    self.s._fw_dock_worker(run)
                self.assertTrue(stops)
                self.assertGreater(self.c.calls.count('stop'), stops[0])
                self.assertFalse(any(type(p).__name__ == 'DockingErrorSignal' for p in self.c.sent))
                self.assertIsNone(self.s.fw_dock)
                self.assertIsNone(self.s.motion.origin)
                self.assertTrue(self.s.motion.stop_latched)

    def test_firmware_docking_abort_releases_lease(self):
        run = self.start_dock()
        self.drive_dock(run, lambda _index: self.s._stop_fw_dock('Annulé'))
        self.assertIsNone(self.s.fw_dock)
        self.assertIsNone(self.s.motion.origin)
        self.assertFalse(run['lease'].active)

    def test_firmware_docking_refusal_ends_run_instead_of_marking_it_sent(self):
        from cozmonaute.firmware_dock import ErrorSignal
        run = self.start_dock()
        with patch('cozmonaute.firmware_dock.error_signal', return_value=ErrorSignal(150, 0, 22, 0)), \
                patch.object(self.s, '_fw_record', side_effect=lambda *_args: self.s.motion.stop(self.c)):
            self.s._fw_dock_worker(run)
        self.assertIsNone(self.s.fw_dock)
        self.assertFalse(run['sent'])
        self.assertIsNone(self.s.motion.origin)

    def test_firmware_docking_send_error_clears_run_and_owner(self):
        from cozmonaute.firmware_dock import ErrorSignal
        run = self.start_dock()
        send = self.c.conn.send
        def fail_motion(packet):
            if type(packet).__name__ == 'DockWithObject':
                raise OSError('fixture')
            return send(packet)
        with patch('cozmonaute.firmware_dock.error_signal', return_value=ErrorSignal(150, 0, 22, 0)), \
                patch.object(self.s, '_fw_record'), patch.object(self.c.conn, 'send', side_effect=fail_motion):
            self.s._fw_dock_worker(run)
        self.assertIsNone(self.s.fw_dock)
        self.assertIsNone(self.s.motion.origin)

    def test_stopping_program_still_cancels_animation_and_audio(self):
        audio_playing = [True]
        original = self.c.cancel_anim
        def cancel():
            audio_playing[0] = False
            original()
        self.c.cancel_anim = cancel
        self.start_program([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 300}])
        self.s.command('program_stop', {})
        self.assertFalse(audio_playing[0])
        self.assertIn('cancel', self.c.calls)
        self.assertIn('stop', self.c.calls)
        self.assertFalse(self.s.program.active)
        self.assertIsNone(self.s.motion.origin)

    def test_routine_wheel_expiry_preserves_head_and_lift(self):
        for duration in (None, 1.0):
            with self.subTest(duration=duration):
                deadline = self.now + duration if duration else None
                lease = self.s.motion.wheels('compagnon', self.c, 20, 20, deadline=deadline)
                self.s.motion.head('compagnon', self.c, .1)
                self.s.motion.lift('compagnon', self.c, 60)
                self.s.search_wheels_active = True
                self.s.drive_deadline = deadline or self.now + .6
                self.c.calls.clear()
                with patch.object(self.s, '_event') as event:
                    self.advance(1.01)
                self.assertEqual(lease.stopped_by, 'lease_expired')
                self.assertTrue(self.c.calls)
                self.assertTrue(all(call == ('drive', 0, 0) for call in self.c.calls))
                event.assert_not_called()

    def test_interrupting_firmware_docking_always_aborts_its_controller(self):
        from pycozmo.protocol_encoder import AbortDocking
        for action in ('halt', 'zero', 'drive', 'abort', 'result'):
            with self.subTest(action=action):
                run = self.start_dock()
                def interrupt(_index):
                    self.c.sent.clear()
                    if action == 'halt':
                        self.s.motion.halt(self.c)
                    elif action == 'zero':
                        self.s.motion.wheels('interface', self.c, 0, 0)
                    elif action == 'drive':
                        self.s.command('drive', {'left': 20, 'right': 20})
                    elif action == 'abort':
                        self.s.motion.send('interface', self.c, AbortDocking())
                    else:
                        run['done'] = 'résultat reçu'
                self.drive_dock(run, interrupt)
                self.assertIsNone(self.s.fw_dock)
                self.assertFalse(run['lease'].active)
                self.assertEqual(sum(type(p).__name__ == 'AbortDocking' for p in self.c.sent),
                                 0 if action == 'result' else 1)
                self.s.motion.halt(self.c)

    def test_refusals_fail_program_and_hand_move_and_reach_user(self):
        refusal = Refusal('body_unsafe', REASONS['body_unsafe'])
        with patch.object(self.s.motion, 'wheels', return_value=refusal):
            with self.assertRaisesRegex(RobotError, refusal.reason):
                self.start_program([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 300}])
        self.assertEqual(self.s.program.state, 'failed')
        self.assertFalse(any(r['evidence'] == 'elapsed' for r in self.s.program.results))
        self.s.hand_seen, self.s.hand_seen_at = (object(),), self.now
        with patch.object(self.s, '_hand_motor_safe', return_value=True), \
                patch.object(self.s.motion, 'wheels', return_value=refusal):
            self.assertFalse(self.s._hand_move(self.c, self.now, 'viens'))
        self.assertEqual(self.s.drive_deadline, 0)
        for action, data, adapter in [('drive', {'left': 20, 'right': 20}, 'wheels'),
                                      ('head', {'degrees': 5}, 'head'),
                                      ('lift', {'mm': 60}, 'lift'),
                                      ('animation', {'name': 'clip'}, 'play_clip')]:
            with self.subTest(action=action), \
                    patch.object(self.s.media, 'animation_names', return_value=['clip']), \
                    patch.object(self.s.media, 'build_animation', return_value=object()), \
                    patch.object(self.s.motion, adapter, return_value=refusal):
                with self.assertRaisesRegex(RobotError, refusal.reason):
                    self.s.command(action, data)

    def test_only_unexpected_revocations_and_unconfirmed_stops_are_journaled(self):
        with patch.object(self.s, '_event') as event:
            self.s.motion.stop(self.c)
            self.s.motion.stop(self.c, latch=False)
            self.s.motion.wheels('compagnon', self.c, 20, 20)
            self.s.motion.resume(user=True)
            self.s.motion.wheels('compagnon', self.c, 20, 20)
            self.s.motion.wheels('interface', self.c, 20, 20)
            self.advance(.61)
            event.assert_not_called()
            self.s.motion.wheels('compagnon', self.c, 20, 20, deadline=self.now + 2)
            self.c.robot_status = 0x8
            self.s.motion.tick()
            event.assert_called_once_with(REASONS['body_unsafe'], category='motion')
            event.reset_mock()
            with patch.object(self.c, 'stop_all_motors', side_effect=OSError('fixture')):
                self.s.motion.stop(self.c)
            event.assert_called_once_with(REASONS['stop_not_confirmed'], category='motion')
        self.c.robot_status = 0

    def test_sequence_drives_with_companion_wheels_disabled(self):
        self.s.companion_wheels = False
        self.start_program([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 300}])
        self.assertIn(('drive', 20, 20), self.c.calls)
        self.assertEqual(self.s.motion.origin, 'sequence')

    def test_sequence_face_search_turns_with_companion_wheels_disabled(self):
        self.s.companion_wheels = False
        detector = Mock()
        with patch('cozmonaute.vision.FaceVision', return_value=detector):
            self.start_program([{'op': 'search_face', 'ms': 3000}])
        self.s._program_tick(time.monotonic() + .1)
        self.assertIn(('drive', -20, 20), self.c.calls)
        self.assertEqual(self.s.motion.origin, 'sequence')
        self.s.vision = None

    def test_manual_and_navigation_origins_ignore_companion_wheel_setting(self):
        self.s.companion_wheels = False
        self.s.command('drive', {'left': 30, 'right': 20})
        self.assertIn(('drive', 30, 20), self.c.calls)
        self.assertEqual(self.s.motion.origin, 'interface')
        self.s.motion.halt(self.c)
        # Navigation emits this same interface command after its own path checks.
        lease = self.s.motion.wheels('interface', self.c, 40, 40)
        self.assertTrue(lease)
        self.assertIn(('drive', 40, 40), self.c.calls)

    def test_manual_charger_exit_keeps_interface_origin_with_companion_wheels_off(self):
        self.c.robot_status = 0x1000
        self.s.companion_wanted = True
        self.s.companion_wheels = False
        self.s.command('drive_off_charger', {})
        self.assertIn(('drive', 30, 30), self.c.calls)
        self.assertEqual(self.s.motion.origin, 'interface')
        self.assertEqual(self.s.charger_exit['motion_origin'], 'interface')

    def test_learning_session_requires_floor_for_the_entire_primitive(self):
        from support.robot import drive_path
        self.s.table.note_pose(0, 0, 0, 1)
        self.s.motion.start_learning_session(user=True)
        move = Motion(left=20, right=20, distance_mm=20, duration_s=1)
        result = self.s.motion.request('apprentissage', move)
        self.assertEqual(result.code, 'unknown_floor')
        drive_path(self.s, self.c, [(x, 0, 0) for x in range(0, 161, 5)])
        place(self.c)
        result = self.s.motion.request('apprentissage', move)
        self.assertTrue(result)
        self.assertEqual(result.origin, 'apprentissage')
        self.s.motion.finish(result)

    def test_learning_uses_current_imu_without_waiting_for_the_brain(self):
        from types import SimpleNamespace
        self.s.motion.start_learning_session(user=True)
        self.c.accel = SimpleNamespace(x=0, y=0, z=-10300)
        self.assertEqual(self.s.companion_orientation, 'upright')
        result = self.s.motion.request('apprentissage', Motion('head', value=0.1))
        self.assertEqual(result.code, 'body_unsafe')

    def test_stop_refuses_lifecycle_motors_and_keeps_latch(self):
        self.s.command('stop', {})
        self.c.play_anim_ppclip = Mock()
        for kind in ('wake', 'sleep'):
            clip = self.s.media.lifecycle_clip(kind)
            result = self.s.motion.play_clip('compagnon', self.c, clip, lifecycle=True)
            self.assertEqual(result.code, 'stop_latched')
            self.assertTrue(self.s.motion.stop_latched)
            self.c.play_anim_ppclip.assert_not_called()

    def test_stop_while_disconnected_cancels_wanted_companion(self):
        self.s.companion_wanted = True
        self.s.phase = 'disconnected'
        try:
            self.s.command('stop', {})
        except Exception:
            pass
        self.assertFalse(self.s.companion_wanted)
        self.assertTrue(self.s.motion.stop_latched)

    def test_resume_tick_never_resumes_under_stop_latch(self):
        self.s.command('stop', {})
        self.s.companion_wanted = True
        with patch.object(self.s, '_enable_companion') as enable:
            self.s._companion_resume_tick(time.monotonic())
        enable.assert_not_called()

    def test_stop_type_commands_do_not_lift_the_latch(self):
        self.s.command('stop', {})
        for action in ('program_stop', 'game_stop', 'navigation_stop'):
            try:
                self.s.command(action, {})
            except Exception:
                pass
            self.assertTrue(self.s.motion.stop_latched, action)

    def test_stop_before_session_lock_becomes_available(self):
        held, release = threading.Event(), threading.Event()
        finished = threading.Event()
        def hold():
            with self.s.lock:
                held.set()
                release.wait(2)
        def stop():
            self.s.command('stop', {})
            finished.set()
        owner = threading.Thread(target=hold)
        owner.start()
        self.assertTrue(held.wait(1))
        worker = threading.Thread(target=stop)
        worker.start()
        try:
            # The full command cleanup waits for the session, its motor stop does not.
            deadline = time.perf_counter() + 1
            while not self.s.motion.stop_latched and time.perf_counter() < deadline:
                finished.wait(.01)
            self.assertTrue(self.s.motion.stop_latched)
            self.assertIn('stop', self.c.calls)
        finally:
            release.set()
            owner.join(1)
            worker.join(1)
        self.assertTrue(finished.is_set())

    def test_stop_silences_audio_queued_between_early_stop_and_session_lock(self):
        sending, cancelled = threading.Event(), threading.Event()
        playing = [False]
        errors = []
        def audio(_packets):
            sending.set()
            if not cancelled.wait(2):
                raise RuntimeError('Stop did not reach the held session lock')
            playing[0] = True
        def cancel():
            playing[0] = False
            self.c.calls.append('cancel')
            cancelled.set()
        def speak():
            try:
                self.s.command('speech', {'text': 'Bonjour'})
            except Exception as exc:
                errors.append(exc)
        self.c.anim_controller.play_audio = audio
        self.c.cancel_anim = cancel
        with patch.object(self.s.media, 'synthesize', return_value=[b'audio']):
            worker = threading.Thread(target=speak)
            worker.start()
            try:
                self.assertTrue(sending.wait(1))
                self.s.command('stop', {})
            finally:
                cancelled.set()
                worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertFalse(playing[0])
        self.assertGreaterEqual(self.c.calls.count('cancel'), 2)
        self.assertTrue(self.s.motion.stop_latched)

    def test_stop_send_failure_is_reported_to_command_caller(self):
        self.c.stop_all_motors = Mock(side_effect=OSError('fixture'))
        with self.assertRaisesRegex(RobotError, 'not confirmed'):
            self.s.command('stop', {})
        self.assertTrue(self.s.motion.stop_latched)
        self.assertTrue(any(e['stopped_by'] == 'stop_not_confirmed' for e in self.s.motion.history))
        self.c.stop_all_motors = lambda: None

    def test_stop_during_manual_drive_renewal_cannot_dispatch_after_stop(self):
        renew = self.s.motion.renew
        for before_check in (False, True):
            with self.subTest(before_check=before_check):
                self.s.command('resume', {})
                self.s.command('drive', {'left': 20, 'right': 20})
                self.advance(.2)
                stops = []
                def interrupted(lease):
                    if before_check:
                        self.s.command('stop', {})
                    result = renew(lease)
                    if not before_check:
                        self.s.command('stop', {})
                    stops.append(self.c.calls.count('stop'))
                    return result
                self.c.calls.clear()
                with patch.object(self.s.motion, 'renew', side_effect=interrupted):
                    with self.assertRaisesRegex(RobotError, REASONS['stop_latched']):
                        self.s.command('drive', {'left': 30, 'right': 30})
                self.assertTrue(self.s.motion.stop_latched)
                self.assertIsNone(self.s.motion.origin)
                self.assertNotIn(('drive', 30, 30), self.c.calls)
                self.assertEqual(self.c.calls[-1], 'stop')
                self.assertGreater(self.c.calls.count('stop'), stops[0])

    def test_disconnect_plays_the_full_sleep_clip_without_latching_stop(self):
        clip = self.s.media.lifecycle_clip('sleep')
        played = []
        self.c.play_anim_ppclip = played.append
        with patch.object(self.s.media, 'lifecycle_clip', return_value=clip), \
                patch.object(self.s.media, 'lifecycle_audio', return_value=[]), \
                patch('cozmonaute.robot.time.sleep'):
            self.s.disconnect()
            self.s.lifecycle_worker.join(2)
        self.assertEqual(played, [clip])
        self.assertIs(played[0], clip)
        self.assertEqual(self.c.calls[0], 'stop')
        self.assertFalse(self.s.motion.stop_latched)
        self.assertEqual(self.s.phase, 'disconnected')

    def test_repeated_disconnect_does_not_cancel_sleep_in_progress(self):
        from types import SimpleNamespace
        played = threading.Event()
        self.s.closed.clear()
        self.c.anim_controller.queue = SimpleNamespace(lock=threading.Lock(), audio_queue=[])
        self.c.play_anim_ppclip = lambda _clip: played.set()
        try:
            self.s.disconnect()
            self.assertTrue(played.wait(2))
            cancels = self.c.calls.count('cancel')
            generation = self.s.lifecycle_generation
            self.assertEqual(self.s.phase, 'disconnecting')
            self.s.disconnect()
            self.assertEqual(self.c.calls.count('cancel'), cancels)
            self.assertEqual(self.s.lifecycle_generation, generation)
            self.assertEqual(self.s.phase, 'disconnecting')
        finally:
            self.s.closed.set()
            self.s.lifecycle_worker.join(2)

    def reconnect_and_resume(self):
        from pycozmo import event
        from cozmonaute.autoconnect import AutoConnector
        class ReadyClient(ProgramClient):
            def __init__(self, **_kwargs):
                super().__init__()
                self.handlers = {}
                place(self)
            def request_cliff_protection(client):
                receipt = threading.Event()
                receipt.set()
                # The connection also requires telemetry newer than the request.
                self.now += .01
                self.s._on_state(client)
                return receipt
            def add_handler(self, kind, callback):
                self.handlers.setdefault(kind, []).append(callback)
            def start(self): pass
            def connect(client):
                self.s.state_at = self.now
                for callback in client.handlers[event.EvtRobotReady]:
                    callback(client)
        class InlineThread:
            def __init__(self, target, args=(), **_kwargs):
                self.target, self.args = target, args
            def start(self): self.target(*self.args)
            def is_alive(self): return False
        self.s.companion_wanted = True
        self.s.brain.start(self.now)
        self.c.conn.state = 1
        auto = AutoConnector(self.s, reachable=lambda _ip: True, clock=lambda: self.now)
        wake = self.s.media.lifecycle_clip('wake')
        played = []
        def open_memory(*_args):
            self.s.memory_opening = False
        def status():
            return {'phase': 'lost' if self.s.phase == 'connected' and self.s.client.conn.state != 3
                    else self.s.phase}
        with patch.object(self.s, 'status', side_effect=status), \
                patch.object(self.s, 'client_factory', ReadyClient), \
                patch.object(self.s, '_open_memory', side_effect=open_memory), \
                patch.object(self.s, '_read_saved_cubes'), \
                patch.object(self.s, '_wake_variant', return_value='wake'), \
                patch.object(self.s.media, 'lifecycle_clip', return_value=wake), \
                patch.object(self.s.media, 'lifecycle_audio', return_value=[]), \
                patch.object(ReadyClient, 'play_anim_ppclip', side_effect=played.append), \
                patch('cozmonaute.robot.threading.Thread', InlineThread), \
                patch('cozmonaute.robot.time.sleep'):
            auto.tick()
            self.advance(auto.LOST_GRACE + .1, telemetry=False)
            auto.tick()
        self.assertEqual(self.s.phase, 'connected')
        self.assertFalse(self.s.motion.stop_latched)
        self.assertEqual(played, [wake])
        self.assertIs(played[0], wake)
        self.advance(.01)
        with patch('cozmonaute.vision.FaceVision', return_value=Mock()):
            self.s._companion_resume_tick(self.now)
        self.assertTrue(self.s.brain.enabled)
        self.s.vision = None

    def test_disabled_companion_wheels_survive_reconnect(self):
        self.s.companion_wheels = self.s.companion_explore = False
        self.reconnect_and_resume()
        self.s.command('companion_settings', {'wheels': True, 'explore': True})
        self.assertFalse(self.s.companion_wheels)
        self.assertFalse(self.s.companion_explore)

    def test_lost_link_auto_reconnect_wakes_fully_and_companion_can_move(self):
        self.reconnect_and_resume()
        self.s.face_follow_until = self.now + 2
        self.s._follow_face_with_body(self.s.client, .3, self.now)
        self.assertIn(('drive', 22.0, -22.0), self.s.client.calls)
        self.assertEqual(self.s.motion.origin, 'compagnon')

    def test_autonomous_search_does_not_release_stop_latch(self):
        self.s.command('stop', {})
        # The brain can initiate search through command(), but it is not a user resume.
        self.s.autonomy = True
        self.s.vision = Mock()
        self.s.camera_enabled = True
        self.s.face_time = time.monotonic()
        with self.assertRaises(RobotError):
            self.s.command('search', {'enabled': True}, _user=False)
        self.s._search_tick(time.monotonic() + 1)
        self.assertTrue(self.s.motion.stop_latched)
        self.assertFalse([c for c in self.c.calls if c[0] == 'drive' and c[1:] != (0, 0)])
        with self.assertRaises(RobotError):
            self.s.command('head', {'degrees': 5})
        self.assertTrue(self.s.motion.stop_latched)
        self.s.command('resume', {})
        self.s.command('head', {'degrees': 5})
        self.assertFalse(self.s.motion.stop_latched)
        self.assertIn(('head', __import__('math').radians(5)), self.c.calls)

    def test_refusal_and_command_error_clear_legacy_owner(self):
        gate = self.s.motion
        self.assertTrue(gate.wheels('compagnon', self.c, 20, 20))
        self.s.companion_wheels = False
        refusal = gate.wheels('compagnon', self.c, 20, 20)
        self.assertEqual(refusal.code, 'wheels_disabled')
        self.assertIsNone(gate.origin)
        self.c.drive_wheels = Mock(side_effect=OSError('fixture'))
        with self.assertRaises(OSError):
            gate.wheels('interface', self.c, 20, 20)
        self.assertIsNone(gate.origin)

    def test_failed_legacy_wheel_stop_is_reported(self):
        gate = self.s.motion
        gate.wheels('interface', self.c, 20, 20)
        self.c.drive_wheels = Mock(side_effect=OSError('fixture'))
        with self.assertRaises(OSError):
            gate.wheels('interface', self.c, 0, 0)
        self.assertIsNone(gate.origin)
        self.assertEqual(gate.history[-1]['stopped_by'], 'stop_not_confirmed')

    def test_disabled_companion_wheels_leave_other_actions_available(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimBody

        self.s.lifecycle = 'awake'
        self.s.companion_wheels = False
        gate = self.s.motion
        clip = PreprocessedClip({0: [AnimBody(speed=20)]})
        for origin in ('compagnon', 'apprentissage'):
            self.assertEqual(gate.wheels(origin, self.c, 20, 20).code, 'wheels_disabled')
            self.assertEqual(gate.request(origin, Motion('animation', value=clip)).code, 'wheels_disabled')
        self.assertTrue(gate.head('compagnon', self.c, .1))
        self.assertTrue(gate.lift('compagnon', self.c, 40))
        self.c.anim_controller.play_audio = Mock()
        with patch.object(self.s.media, 'synthesize', return_value=[b'audio']):
            self.s.command('speech', {'text': 'Hello'})
        self.c.anim_controller.play_audio.assert_called_once()
        self.drive(20, 20)
        self.assertIn(('drive', 20, 20), self.c.calls)

    def test_media_wheel_animation_lease_covers_clip_duration(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimBody
        gate = self.s.motion
        clip = PreprocessedClip({0: [AnimBody(speed=20)], 1000: [AnimBody(speed=0)]})
        with patch.object(self.s.media, 'build_animation', return_value=clip):
            lease = self.s.media.play_animation(self.c, 'wheel-clip', motion=True, gate=gate)
        self.assertIs(gate.active, lease)
        self.advance(.61)
        self.assertTrue(lease.active)
        self.advance(.43)
        self.assertEqual(lease.stopped_by, 'lease_expired')
        self.assertIn('cancel', self.c.calls)
        self.assertIn('stop', self.c.calls)

    def test_stalled_session_does_not_extend_lease(self):
        # The independent gate monitor remains effective while the session lock is held.
        c = FakeRobot()
        gate = MotionGate(c, migration=True, clock=time.perf_counter)
        gate.start_monitor()
        lease = gate.wheels('interface', c, 20, 20)
        try:
            with self.s.lock:
                deadline = time.perf_counter() + 1.2
                while lease.active and time.perf_counter() < deadline:
                    threading.Event().wait(.02)
            self.assertEqual(lease.stopped_by, 'lease_expired')
            self.assertEqual(c.commands, [('drive', 20, 20), ('drive', 0, 0)])
        finally:
            gate.close()
