"""Contract tests using a deterministic clock and no network or real robot."""
import ast
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock

from cozmonaute.protection import (MotionGate, Motion, Limits, Lease, PRIORITIES,
                                  LEARNING_SESSION_S, LEARNING_TRIALS)


class MotionGateTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.client = Mock()
        self.state = dict(connected=True, state_at=self.now, edges_safe=True,
                          known_floor=True, clearance_mm=150, companion_wheels=True)
        self.gate = MotionGate(self.client, state=lambda: self.state, clock=lambda: self.now)
        self.gate.start_learning_session(user=True)

    def advance(self, seconds, *, telemetry=True):
        self.now += seconds
        if telemetry:
            self.state['state_at'] = self.now

    def request(self, origin='compagnon', **kwargs):
        return self.gate.request(origin, Motion(left=20, right=20, **kwargs))

    def test_held_reaction_allowance_is_bounded_and_revoked_by_safety(self):
        from cozmonaute.sequences import shake_reaction
        self.state.update(picked_up=True, upside_down=True, cliff=True, edges_safe=False,
                          battery_critical=True, companion_wheels=False)
        for kind in ('startle', 'dizzy', 'annoyed', 'recovery'):
            lease = self.gate.play_clip('secousse', self.client, shake_reaction(kind))
            self.assertTrue(lease, (kind, lease))
            self.assertIs(self.gate.active, lease)
            self.assertAlmostEqual(lease.deadline_at - lease.started_at, lease.motion.duration_s)
            # Renewing cannot extend the clip's hard deadline.
            deadline = lease.deadline_at
            self.advance(.1)
            self.assertTrue(self.gate.renew(lease))
            self.assertEqual(lease.deadline_at, deadline)
            self.gate.finish(lease)
        for changes, reason in (({'falling': True}, 'body_unsafe'),
                                ({'connected': False}, 'disconnected'),
                                ({'state_at': self.now - .7}, 'state_stale')):
            original = dict(self.state)
            lease = self.gate.play_clip('secousse', self.client, shake_reaction('startle'))
            self.state.update(changes)
            self.gate.tick()
            self.assertEqual(lease.stopped_by, reason)
            self.assertEqual(self.gate.play_clip('secousse', self.client, shake_reaction('startle')).code, reason)
            self.state = original
        lease = self.gate.play_clip('secousse', self.client, shake_reaction('startle'))
        self.gate.stop(self.client)
        self.assertEqual(lease.stopped_by, 'stop_latched')
        self.client.cancel_anim.assert_called()
        self.client.stop_all_motors.assert_called()
        self.assertEqual(self.gate.play_clip('secousse', self.client, shake_reaction('startle')).code,
                         'stop_latched')

    def test_held_allowance_rejects_wheels_unbounded_or_ordinary_motion(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimHead, AnimLift, AnimBody, MoveHead
        from cozmonaute.sequences import shake_reaction
        self.state['picked_up'] = True
        invalid = [PreprocessedClip({0: [AnimHead(duration_ms=350, angle_deg=20)]}),
                   PreprocessedClip({0: [MoveHead()]}),
                   PreprocessedClip({0: []})]
        for packet in (AnimBody(), AnimHead(duration_ms=350, angle_deg=40),
                       AnimHead(duration_ms=20, angle_deg=20), AnimLift(duration_ms=350, height_mm=70)):
            clip = shake_reaction('startle')
            clip.keyframes[0].append(packet)
            invalid.append(clip)
        clip = shake_reaction('startle')
        clip.keyframes[2100] = []
        invalid.append(clip)
        for clip in invalid:
            self.assertFalse(self.gate.play_clip('secousse', self.client, clip))
        self.assertEqual(self.gate.request('secousse', Motion(kind='head', value=.2)).code, 'invalid')
        self.assertEqual(self.gate.play_clip('compagnon', self.client, shake_reaction('startle')).code, 'body_unsafe')
        self.assertIsNone(self.gate.active)

    def test_priorities_and_preemption(self):
        self.assertEqual(list(PRIORITIES.values()), [0, 1, 1.5, 1.6, 2, 3, 4, 4, 5])
        low = self.request('apprentissage')
        for origin in ('compagnon', 'sequence', 'interface', 'securite'):
            new = self.request(origin)
            self.assertIsInstance(new, Lease)
            self.assertEqual(low.stopped_by, 'preempted')
            self.assertEqual(self.request(origin).code, 'busy')
            self.assertEqual(self.request('apprentissage').code, 'busy')
            low = new

    def test_every_check_on_acceptance_and_renewal_and_new_state(self):
        cases = [({'connected': False}, 'disconnected'),
                 ({'state_at': 99.39}, 'state_stale'),
                 ({'picked_up': True}, 'body_unsafe'),
                 ({'falling': True}, 'body_unsafe'),
                 ({'upside_down': True}, 'body_unsafe'),
                 ({'cliff': True}, 'cliff'),
                 ({'edges_safe': False}, 'edge'),
                 ({'battery_critical': True}, 'battery'),
                 ({'companion_wheels': False}, 'wheels_disabled')]
        for changes, code in cases:
            for trigger in ('request', 'renew', 'state'):
                with self.subTest(changes=changes, trigger=trigger):
                    original = dict(self.state)
                    lease = None if trigger == 'request' else self.request()
                    self.state.update(changes)
                    if trigger == 'request':
                        result = self.request()
                    elif trigger == 'renew':
                        result = self.gate.renew(lease)
                    else:
                        self.gate.state_updated()
                        result = None
                    if result is not None:
                        self.assertEqual(result.code, code)
                        self.assertFalse(result)
                        self.assertTrue(result.reason)
                    if lease:
                        self.assertEqual(lease.stopped_by, code)
                        self.client.stop_all_motors.assert_called()
                    self.assertIsNone(self.gate.origin)
                    self.state = original

    def test_stop_origin_never_dispatches_wheel_motion(self):
        previous = self.request()
        self.client.reset_mock()
        stop = self.request('arret')
        self.assertTrue(stop)
        self.assertTrue(self.gate.stop_latched)
        self.assertEqual(previous.stopped_by, 'stop_latched')
        self.assertIsNone(self.gate.origin)
        self.client.drive_wheels.assert_not_called()
        self.client.stop_all_motors.assert_called_once()

    def test_learning_checks_floor_and_clearance_again_during_motion(self):
        for changes, code in [({'known_floor': False}, 'unknown_floor'), ({'clearance_mm': 149}, 'clearance')]:
            lease = self.request('apprentissage')
            self.state.update(changes)
            self.gate.state_updated()
            self.assertEqual(lease.stopped_by, code)
            self.state.update(known_floor=True, clearance_mm=150)

    def test_integrated_distance_and_angle_limits_on_renewal(self):
        distance = self.gate.request('apprentissage', Motion(left=40, right=40))
        for _ in range(6):
            self.advance(.45)
            result = self.gate.renew(distance)
        self.assertEqual(result.code, 'distance_limit')
        self.assertEqual(distance.stopped_by, 'distance_limit')
        self.gate.start_learning_session(user=True)
        turn = self.gate.request('apprentissage', Motion(left=-40, right=40))
        self.advance(.5)
        self.assertTrue(self.gate.renew(turn))
        self.advance(.5)
        self.gate.state_updated()
        self.assertEqual(turn.stopped_by, 'angle_limit')

    def test_check_order(self):
        self.gate.stop()
        self.state.update(connected=False, picked_up=True, cliff=True, edges_safe=False,
                          battery_critical=True, companion_wheels=False)
        self.assertEqual(self.request().code, 'stop_latched')
        self.gate.resume(user=True)
        self.assertEqual(self.request().code, 'disconnected')
        self.state['connected'] = True
        self.assertEqual(self.request().code, 'body_unsafe')
        self.state['picked_up'] = False
        self.assertEqual(self.request().code, 'cliff')
        self.state['cliff'] = False
        self.assertEqual(self.request().code, 'edge')
        self.state['edges_safe'] = True
        self.assertEqual(self.request().code, 'battery')

    def test_only_safety_retreat_can_move_over_cliff(self):
        self.state['cliff'] = True
        for origin, left, right, retreat, accepted in [
            ('compagnon', -20, -20, True, False), ('securite', 20, 20, True, False),
            ('securite', -20, 20, True, False), ('securite', -20, -20, False, False),
            ('securite', -20, -20, True, True)]:
            result = self.gate.request(origin, Motion(left=left, right=right, retreat=retreat))
            self.assertEqual(bool(result), accepted)
            if accepted:
                self.gate.finish(result)

    def test_critical_battery_exceptions(self):
        self.state['battery_critical'] = True
        for origin in ('securite', 'interface'):
            result = self.request(origin)
            self.assertTrue(result)
            self.gate.finish(result)
        result = self.request(returning_to_charger=True)
        self.assertTrue(result)
        self.gate.finish(result)
        self.assertEqual(self.request('sequence').code, 'battery')

    def test_wheel_setting_only_applies_to_companion_and_learning(self):
        self.state['companion_wheels'] = False
        for origin in ('sequence', 'interface', 'animation', 'securite'):
            lease = self.request(origin)
            self.assertTrue(lease)
            self.gate.finish(lease)
        for origin in ('compagnon', 'apprentissage'):
            self.assertEqual(self.request(origin).code, 'wheels_disabled')
        head = self.gate.request('compagnon', Motion('head', value=0.1))
        self.assertTrue(head)

    def test_limits_cannot_be_relaxed(self):
        for origin, motion, code in [
            ('interface', Motion(left=221), 'speed_limit'),
            ('compagnon', Motion(left=101), 'speed_limit'),
            ('compagnon', Motion(duration_s=31), 'duration_limit'),
            ('sequence', Motion(distance_mm=201), 'distance_limit'),
            ('sequence', Motion(angle_deg=-181), 'angle_limit'),
            ('sequence', Motion(duration_s=61), 'duration_limit'),
            ('animation', Motion(duration_s=21), 'duration_limit'),
            ('apprentissage', Motion(left=41), 'speed_limit'),
            ('apprentissage', Motion(distance_mm=-101), 'distance_limit'),
            ('apprentissage', Motion(angle_deg=91), 'angle_limit'),
            ('apprentissage', Motion(duration_s=3.1), 'duration_limit')]:
            with self.subTest(origin=origin, code=code):
                result = self.gate.request(origin, motion, Limits())
                self.assertEqual(result.code, code)
                self.assertIsNone(self.gate.origin)
        self.assertEqual(self.gate.request('interface', Motion(left=21), {'speed_mmps': 20}).code, 'speed_limit')

    def test_observation_freshness_on_acceptance_and_while_active(self):
        for observed_at in (None, 98.49, 101):
            self.assertEqual(self.request(perception_guided=True, observed_at=observed_at).code, 'observation_stale')
        lease = self.request(perception_guided=True, observed_at=98.5)
        self.advance(.01)
        self.gate.tick()
        self.assertEqual(lease.stopped_by, 'observation_stale')

    def test_lease_expiry_and_explicit_renewal(self):
        lease = self.request()
        self.advance(.59)
        self.gate.tick()
        self.assertIs(self.gate.active, lease)
        self.gate.renew(lease)
        self.advance(.59)
        self.gate.tick()
        self.assertIs(self.gate.active, lease)
        self.advance(.02)
        self.gate.tick()
        self.assertEqual(lease.stopped_by, 'lease_expired')
        self.assertIsNone(self.gate.origin)
        self.assertEqual(self.gate.renew(lease).code, 'lease_expired')
        self.client.stop_all_motors.assert_called_once()

    def test_no_implicit_renewal_by_monitor_or_telemetry(self):
        lease = self.request()
        for _ in range(7):
            self.advance(.1)
            self.gate.state_updated()
        self.assertEqual(lease.renewed_at, 100)
        self.assertEqual(lease.stopped_by, 'lease_expired')

    def test_failed_migration_expiry_wheel_stop_falls_back_and_is_reported(self):
        self.gate.migration = True
        lease = self.gate.wheels('compagnon', self.client, 20, 20)
        self.client.drive_wheels.side_effect = OSError('fixture')
        self.advance(.61)
        self.gate.tick()
        self.client.stop_all_motors.assert_called_once()
        self.assertTrue(lease.stop_not_confirmed)
        self.assertIn('stop_not_confirmed', [e['stopped_by'] for e in self.gate.history])
        self.assertIsNone(self.gate.origin)

    def test_explicit_migration_wheel_replacement_has_no_intermediate_stop(self):
        self.gate.migration = True
        previous = self.gate.wheels('compagnon', self.client, 20, 20)
        self.advance(.7)
        replacement = self.gate.wheels('compagnon', self.client, 25, 25)
        self.assertTrue(replacement.active)
        self.assertEqual(previous.stopped_by, 'lease_expired')
        self.assertEqual(self.client.drive_wheels.call_args_list,
                         [unittest.mock.call(20, 20), unittest.mock.call(25, 25)])
        self.advance(.61)
        self.gate.tick()
        self.client.drive_wheels.assert_called_with(0, 0)

    def test_lease_durations_are_not_reset_by_renewal(self):
        lease = self.request('apprentissage', duration_s=3)
        for _ in range(30):
            self.advance(.101)
            if lease.active:
                self.gate.renew(lease)
        self.assertEqual(lease.stopped_by, 'duration_limit')

    def test_migration_deadlines_are_capped_and_never_extended_by_ticks(self):
        self.gate.migration = True
        for origin, maximum in [('compagnon', 30), ('sequence', 60)]:
            with self.subTest(origin=origin):
                started = self.now
                lease = self.gate.wheels(origin, self.client, 20, 20, deadline=started + 100)
                self.assertEqual(lease.deadline_at, started + maximum)
                self.advance(maximum - .1)
                self.gate.tick()
                self.assertTrue(lease.active)
                self.assertEqual(lease.renewed_at, started)
                self.advance(.11)
                self.gate.tick()
                self.assertEqual(lease.stopped_by, 'lease_expired')

    def test_migration_wheel_clip_is_capped_at_twenty_seconds(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import AnimBody
        self.gate.migration = True
        clip = PreprocessedClip({0: [AnimBody(speed=20)], 30000: [AnimBody(speed=0)]})
        lease = self.gate.play_clip('interface', self.client, clip)
        self.assertEqual(lease.deadline_at, self.now + 20)
        self.advance(19.9)
        self.gate.tick()
        self.assertTrue(lease.active)
        self.advance(.11)
        self.gate.tick()
        self.assertFalse(lease.active)
        self.client.cancel_anim.assert_called_once()

    def test_learning_cannot_use_migration_deadline_exception(self):
        self.gate.migration = True
        result = self.gate.wheels('apprentissage', self.client, 20, 20, deadline=self.now + 3)
        self.assertEqual(result.code, 'invalid')
        self.assertEqual(self.gate.learning_trials, 0)

    def test_learning_floor_clearance_and_budget(self):
        for key, value, code in [('known_floor', False, 'unknown_floor'), ('clearance_mm', 149, 'clearance')]:
            original = self.state[key]
            self.state[key] = value
            self.assertEqual(self.request('apprentissage').code, code)
            self.state[key] = original
        self.assertEqual(self.gate.learning_trials, 0)
        for _ in range(LEARNING_TRIALS):
            lease = self.request('apprentissage')
            self.assertTrue(lease)
            self.gate.finish(lease)
        self.assertEqual(self.request('apprentissage').code, 'learning_budget')
        self.assertFalse(self.gate.start_learning_session())
        self.assertTrue(self.gate.start_learning_session(user=True))
        self.advance(LEARNING_SESSION_S)
        self.assertEqual(self.request('apprentissage').code, 'learning_budget')

    def test_learning_session_budget_also_checked_during_motion(self):
        self.advance(599.9)
        lease = self.request('apprentissage')
        self.advance(.11)
        self.gate.state_updated()
        self.assertEqual(lease.stopped_by, 'learning_budget')

    def test_stop_latch_all_actuators_and_explicit_resume(self):
        lease = self.request()
        self.gate.stop()
        self.assertEqual(lease.stopped_by, 'stop_latched')
        self.client.cancel_anim.assert_called_once()
        for origin in ('interface', 'sequence', 'compagnon', 'animation', 'apprentissage'):
            for kind in ('wheels', 'head', 'lift'):
                self.assertEqual(self.gate.request(origin, Motion(kind, value=0)).code, 'stop_latched')
        self.assertTrue(self.request('securite'))
        self.assertFalse(self.gate.resume())
        self.assertTrue(self.gate.stop_latched)
        self.gate.stop()
        self.assertTrue(self.gate.resume(user=True))
        self.assertTrue(self.request())

    def test_stop_does_not_wait_for_internal_lock(self):
        held, release = threading.Event(), threading.Event()
        def owner():
            with self.gate.lock:
                held.set()
                release.wait(2)
        worker = threading.Thread(target=owner)
        worker.start()
        self.assertTrue(held.wait(1))
        try:
            self.gate.stop()
            self.assertTrue(self.gate.stop_latched)
            self.client.stop_all_motors.assert_called()
        finally:
            release.set()
            worker.join(1)

    def test_stop_during_send_rechecks_epoch_before_return(self):
        self.client.drive_wheels.side_effect = lambda *args: self.gate.stop()
        self.assertEqual(self.request().code, 'stop_latched')
        self.assertIsNone(self.gate.origin)

    def test_errors_clear_owner_and_report_failed_stop(self):
        self.client.drive_wheels.side_effect = OSError('transport')
        self.client.stop_all_motors.side_effect = OSError('transport')
        self.assertEqual(self.request().code, 'command_failed')
        self.assertIsNone(self.gate.origin)
        self.assertIn('stop_not_confirmed', [entry['stopped_by'] for entry in self.gate.history])
        self.client.drive_wheels.side_effect = None
        lease = self.request()
        self.gate.stop()
        self.assertTrue(lease.stop_not_confirmed)
        self.assertIsNone(self.gate.origin)

    def test_failed_preemption_stop_does_not_send_new_movement(self):
        self.request()
        self.client.stop_all_motors.side_effect = OSError('transport')
        self.assertEqual(self.request('interface').code, 'stop_not_confirmed')
        self.assertEqual(self.client.drive_wheels.call_count, 1)
        self.assertIsNone(self.gate.origin)

    def test_failed_motor_halt_marks_the_lease_and_journal(self):
        lease = self.request()
        self.client.stop_all_motors.side_effect = OSError('transport')
        with self.assertRaises(OSError):
            self.gate.halt(self.client)
        self.assertIsNone(self.gate.origin)
        self.assertTrue(lease.stop_not_confirmed)
        self.assertEqual(lease.stopped_by, 'stop_not_confirmed')
        self.assertEqual(self.gate.history[-1]['stopped_by'], 'stop_not_confirmed')

    def test_docking_signal_error_immediately_clears_owner(self):
        from pycozmo.protocol_encoder import DockWithObject, DockingErrorSignal
        self.gate.migration = True
        lease = self.gate.send('compagnon', self.client, DockWithObject())
        self.client.conn.send.side_effect = OSError('transport')
        with self.assertRaises(OSError):
            self.gate.send('compagnon', self.client, DockingErrorSignal())
        self.assertIsNone(self.gate.origin)
        self.assertEqual(lease.stopped_by, 'command_failed')
        self.client.stop_all_motors.assert_called()

    def test_failed_zero_wheel_command_attempts_motor_stop_and_reports_failure(self):
        self.gate.migration = True
        lease = self.gate.wheels('interface', self.client, 20, 20)
        self.client.drive_wheels.side_effect = OSError('transport')
        with self.assertRaises(OSError):
            self.gate.wheels('interface', self.client, 0, 0)
        self.assertIsNone(self.gate.origin)
        self.assertTrue(lease.stop_not_confirmed)
        self.assertEqual(lease.stopped_by, 'stop_not_confirmed')
        self.assertEqual(self.gate.history[-1]['stopped_by'], 'stop_not_confirmed')
        self.client.stop_all_motors.assert_called_once()

    def test_companion_face_and_audio_worker_cannot_restart_after_stop(self):
        from pycozmo.anim import PreprocessedClip
        clip = PreprocessedClip({0: []})
        self.gate.stop()
        self.assertEqual(self.gate.play_clip('compagnon', self.client, clip).code, 'stop_latched')
        self.assertEqual(self.gate.audio('compagnon', self.client, [b'audio']).code, 'stop_latched')
        self.client.play_anim_ppclip.assert_not_called()
        self.client.anim_controller.play_audio.assert_not_called()
        self.assertEqual(self.gate.play_clip('compagnon', self.client, clip, lifecycle=True).code, 'stop_latched')
        self.client.play_anim_ppclip.assert_not_called()

    def test_stop_during_companion_audio_send_cancels_late_packets(self):
        self.client.anim_controller.play_audio.side_effect = lambda packets: self.gate.stop()
        result = self.gate.audio('compagnon', self.client, [b'audio'])
        self.assertEqual(result.code, 'stop_latched')
        self.assertEqual(self.client.cancel_anim.call_count, 2)

    def test_explicit_speech_after_stop_keeps_the_latch_and_blocks_companion_audio(self):
        self.gate.stop()
        self.gate.audio('interface', self.client, [b'user speech'])
        self.client.anim_controller.play_audio.assert_called_once_with([b'user speech'])
        self.assertTrue(self.gate.stop_latched)
        self.assertEqual(self.gate.audio('compagnon', self.client, [b'late reaction']).code, 'stop_latched')
        self.client.anim_controller.play_audio.assert_called_once()

    def test_another_stop_during_explicit_speech_cancels_late_packets(self):
        self.gate.stop()
        self.client.anim_controller.play_audio.side_effect = lambda packets: self.gate.stop()
        result = self.gate.audio('interface', self.client, [b'user speech'])
        self.assertEqual(result.code, 'stop_latched')
        self.assertTrue(self.gate.stop_latched)
        self.assertEqual(self.client.cancel_anim.call_count, 3)

    def test_sensor_check_errors_stop_and_clear_owner(self):
        lease = self.request()
        self.gate._state = Mock(side_effect=RuntimeError('changing telemetry'))
        self.gate.tick()
        self.assertEqual(lease.stopped_by, 'check_failed')
        self.assertIsNone(self.gate.origin)
        self.client.stop_all_motors.assert_called_once()

    def test_packet_and_clip_cannot_hide_learning_speed(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import DriveWheels, DockWithObject, AnimBody
        for packet in (DriveWheels(lwheel_speed_mmps=50), DockWithObject(speed_mmps=50)):
            result = self.gate.request('apprentissage', Motion('packet', value=packet))
            self.assertEqual(result.code, 'speed_limit')
        clip = PreprocessedClip({0: [AnimBody(speed=50, curvature_radius_mm=0x7fff)]})
        self.assertEqual(self.gate.play_clip('apprentissage', self.client, clip).code, 'speed_limit')
        self.assertEqual(self.gate.learning_trials, 0)

    def test_learning_never_uses_migration_exceptions(self):
        self.gate.migration = True
        self.state['picked_up'] = True
        self.assertEqual(self.gate.request('apprentissage', Motion(), _migration=True).code, 'body_unsafe')

    def test_close_stops_an_active_lease(self):
        lease = self.request()
        self.gate.close()
        self.assertFalse(lease.active)
        self.assertIsNone(self.gate.origin)
        self.client.stop_all_motors.assert_called_once()

    def test_invalid_actuator_values_and_blocking_duration_are_refused(self):
        for motion in (Motion('head', value=float('nan')), Motion('lift', value=True),
                       Motion(kwargs={'duration': 5}), Motion(duration_s=-1)):
            self.assertEqual(self.gate.request('interface', motion).code, 'invalid')
        self.client.drive_wheels.assert_not_called()
        self.client.set_head_angle.assert_not_called()
        self.client.set_lift_height.assert_not_called()

    def test_migration_instant_moves_refuse_non_finite_values(self):
        self.gate.migration = True
        for value in (float('nan'), float('inf'), float('-inf'), None, 10 ** 400):
            for move in (self.gate.head, self.gate.lift, self.gate.lift_speed):
                with self.subTest(value=value, move=move.__name__):
                    self.assertEqual(move('interface', self.client, value).code, 'invalid')
        self.client.set_head_angle.assert_not_called()
        self.client.set_lift_height.assert_not_called()
        self.client.move_lift.assert_not_called()
        self.assertTrue(self.gate.head('interface', self.client, .2))
        self.assertTrue(self.gate.lift('interface', self.client, 40))
        self.client.set_head_angle.assert_called_once_with(.2)
        self.client.set_lift_height.assert_called_once_with(40)

    def test_invalid_requests_do_not_send(self):
        for origin, motion in [('bad', Motion()), ('compagnon', {}), ('compagnon', Motion(left=float('nan')))]:
            if motion == {}:
                motion = {'kind': 'bad'}
            self.assertEqual(self.gate.request(origin, motion).code, 'invalid')
        self.client.drive_wheels.assert_not_called()


MOTION_METHODS = {'drive_wheels', 'drive_straight', 'turn_in_place', 'go_to_pose',
                  'set_head_angle', 'set_lift_height', 'move_head', 'move_lift',
                  'play_anim', 'play_anim_group', 'play_anim_ppclip', 'stop_all_motors'}
MOTION_PACKETS = {'DriveWheels', 'DriveStraight', 'TurnInPlace', 'TurnInPlaceAtSpeed',
                  'TurnInPlaceAtAngularSpeed', 'SetHeadAngle', 'SetLiftHeight',
                  'DriveHead', 'DriveLift', 'AnimHead', 'AnimLift', 'AnimBody',
                  'AnimTreads', 'DockWithObject', 'DockingErrorSignal', 'AbortDocking',
                  'CheckLiftLoad', 'StopAllMotors', 'GotoPose', 'GoToPose', 'GoalPose',
                  'TurnToRecordedHeading', 'MoveHead', 'MoveLift'}


def unguarded_motion(source):
    """Conservative AST/data-flow guard: follow packet aliases through send sinks.

    Packet construction is allowed (clips are built outside the gate). Any raw
    actuator method reference is forbidden, including an alias invoked later.
    MediaLibrary playback must explicitly provide the session gate.
    """
    tree = ast.parse(source)
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.setdefault(node.name, []).append(node)
    aliases, tainted, senders = {}, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for name in node.names:
                aliases[name.asname or name.name] = name.name
    def key(node):
        return ast.dump(node, include_attributes=False)

    def taint_target(node):
        if isinstance(node, (ast.Name, ast.Attribute)):
            tainted.add(key(node))
        elif isinstance(node, (ast.Tuple, ast.List)):
            for item in node.elts:
                taint_target(item)

    def motion_value(node):
        if isinstance(node, (ast.Name, ast.Attribute)) and key(node) in tainted:
            return True
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id) in MOTION_PACKETS
        if isinstance(node, ast.Attribute):
            return node.attr in MOTION_PACKETS
        if isinstance(node, ast.Lambda):
            return motion_value(node.body)
        if isinstance(node, ast.Call):
            if (isinstance(node.func, ast.Name) and node.func.id == 'getattr' and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant) and node.args[1].value in MOTION_PACKETS):
                return True
            return motion_value(node.func) or any(motion_value(arg) for arg in node.args)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return any(motion_value(item) for item in node.elts)
        if isinstance(node, ast.Dict):
            return any(motion_value(item) for item in node.values)
        if isinstance(node, ast.Subscript):
            return motion_value(node.value)
        return False
    changed = True
    while changed:
        before = (set(tainted), set(senders))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and motion_value(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    # Store/load contexts refer to the same value.
                    taint_target(ast.parse(ast.unparse(target), mode='eval').body)
            if isinstance(node, (ast.For, ast.comprehension)) and motion_value(node.iter):
                taint_target(ast.parse(ast.unparse(node.target), mode='eval').body)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                value = node.value
                sender = (isinstance(value, ast.Attribute) and value.attr == 'send'
                          or isinstance(value, ast.Name) and value.id in senders)
                if sender:
                    senders.update(n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and any(
                    isinstance(ret, ast.Return) and ret.value is not None and motion_value(ret.value)
                    for ret in ast.walk(node)):
                taint_target(ast.Name(id=node.name, ctx=ast.Load()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ('append', 'extend') and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                    taint_target(node.func.value)
            if isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', None)
                for function in functions.get(name, []):
                    parameters = [*function.args.posonlyargs, *function.args.args]
                    if isinstance(node.func, ast.Attribute) and parameters and parameters[0].arg in ('self', 'cls'):
                        parameters = parameters[1:]
                    for parameter, argument in zip(parameters, node.args):
                        if motion_value(argument):
                            taint_target(ast.Name(id=parameter.arg, ctx=ast.Load()))
                    for keyword in node.keywords:
                        if keyword.arg and motion_value(keyword.value):
                            taint_target(ast.Name(id=keyword.arg, ctx=ast.Load()))
        changed = (tainted, senders) != before
    failures = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in MOTION_METHODS:
            failures.append(node.lineno)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == 'getattr' and len(node.args) > 1:
                if isinstance(node.args[1], ast.Constant) and node.args[1].value in MOTION_METHODS:
                    failures.append(node.lineno)
            if (isinstance(node.func, ast.Attribute) and node.func.attr == 'send'
                    # Peer datagrams have their own authenticated JSON protocol and no actuator sink.
                    # The conservative cross-function taint otherwise confuses their data/now arguments.
                    and not (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'meeting_transport')
                    and not (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'motion')
                    and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)])):
                failures.append(node.lineno)
            if isinstance(node.func, ast.Name) and node.func.id in senders and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                failures.append(node.lineno)
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'play_animation':
                if not any(k.arg == 'gate' and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                           for k in node.keywords):
                    failures.append(node.lineno)
    return sorted(set(failures))


class SourceGuardTests(unittest.TestCase):
    def test_all_application_motion_uses_gate(self):
        root = Path(__file__).resolve().parents[1] / 'cozmonaute'
        failures = {}
        for path in root.rglob('*.py'):
            if path == root / 'protection.py' or 'simulateur' in path.parts:
                continue
            lines = unguarded_motion(path.read_text())
            if lines:
                failures[str(path.relative_to(root))] = lines
        self.assertEqual(failures, {})

    def test_peer_protocol_transport_is_distinct_from_robot_actuators(self):
        source = '''
def robot_step(client):
    data = DriveWheels()
    client.motion.send(data)
def peer_step(self, data):
    self.meeting_transport.send(data)
'''
        self.assertEqual(unguarded_motion(source), [])
        self.assertTrue(unguarded_motion(source.replace('self.meeting_transport', 'client.conn')))
        self.assertTrue(unguarded_motion('self.meeting_transport.drive_wheels(1, 1)'))

    def test_catches_direct_indirect_packet_calls_and_media_wheel_animation(self):
        for source in [
            'client.drive_wheels(1, 1)', 'move = client.set_head_angle\nmove(1)',
            'client.conn.send(pe.DockWithObject())',
            'packet = pe.DriveWheels()\nalias = packet\nclient.conn.send(alias)',
            'from pycozmo.protocol_encoder import DriveWheels as Wheels\np = Wheels()\nc.conn.send(p)',
            'packets = [pe.AnimBody()]\nc.conn.send(packets[0])',
            'packet = pe.DriveWheels()\nsend = c.conn.send\nsend(packet)',
            'packet = pe.DriveWheels()\nc.conn.send(pkt=packet)',
            'packet = pe.TurnToRecordedHeading()\nc.conn.send(packet)',
            'getattr(client, "set_lift_height")(32)',
            'def packet():\n    return pe.DriveWheels()\nc.conn.send(packet())',
            'packets = []\npackets.append(pe.DriveWheels())\nc.conn.send(packets[0])',
            'packet = getattr(pe, "DriveWheels")()\nc.conn.send(packet)',
            'self.packet = pe.DriveWheels()\nc.conn.send(self.packet)',
            'for p in [pe.DriveWheels()]:\n    c.conn.send(p)',
            'def emit(packet):\n    c.conn.send(packet)\nemit(pe.DriveWheels())',
            'def emit(self, packet):\n    c.conn.send(packet)\nself.emit(packet=pe.DriveWheels())',
            'library.play_animation(client, "clip", motion=True)',
            'library.play_animation(client, "clip", True)',
            'library.play_animation(client, "clip", motion=True, gate=None)',
        ]:
            with self.subTest(source=source):
                self.assertTrue(unguarded_motion(source))
        for source in ['packet = pe.AnimBody()\nclip = PreprocessedClip({0: [packet]})',
                       'packet = pe.CubeLights()\nclient.conn.send(packet)',
                       'library.play_animation(c, "clip", gate=self.motion)',
                       'self.motion.send("compagnon", c, pe.DockWithObject())']:
            self.assertFalse(unguarded_motion(source))
