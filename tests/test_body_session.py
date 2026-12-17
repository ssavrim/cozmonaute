"""Body discovery, cube and face following in the session; thresholds still need physical trials."""
import math
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cozmonaute.body_learning import BodyTrial
from cozmonaute.cube_stacks import CubePosition
from cozmonaute.protection import Motion
from cozmonaute.robot import RobotError, RobotSession
from test_robot import FakeRobot, drive_path, place


class BodyRobot(FakeRobot):
    def __init__(self):
        super().__init__()
        self.head_angle = SimpleNamespace(radians=0.)
        self.lift_position = SimpleNamespace(ratio=.3)
        self.accel = SimpleNamespace(x=0, y=0, z=10300)

    def enable_camera(self, enabled, **kwargs):
        self.commands.append(('camera', enabled))

    def set_head_angle(self, angle, **kwargs):
        self.commands.append(('head', angle))
        self.head_angle.radians = angle

    def set_lift_height(self, height, **kwargs):
        from pycozmo.robot import LiftPosition
        from pycozmo.util import Distance
        self.commands.append(('lift', height))
        self.lift_position.ratio = LiftPosition(height=Distance(mm=height)).ratio


class CorpsSessionTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.s.closed.set()
        self.s.watchdog.join(1)
        self.s.motion.close()
        self.c = BodyRobot()
        place(self.c)
        self.s.client, self.s.phase = self.c, 'connected'
        self.now = time.monotonic()
        self.s.state_at = self.now
        self.clock = patch('cozmonaute.robot.time.monotonic', side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.s.close)
        self.s.motion.clock = lambda: self.now
        self.s.camera_enabled = True
        self.s.cube_connections = {1: {'type': 'Block_LIGHTCUBE1'}}
        drive_path(self.s, self.c, [(x, 0, 0) for x in range(0, 201, 5)])
        place(self.c)
        self.camera(70)

    def camera(self, x, *, name='LIGHTCUBE1', y=0, z=22):
        self.s.world.seen_3d([CubePosition(name, (x, y, z), 3, 0, self.now,
                                          (self.s.pose_reference, 1))], self.now)

    def advance(self, seconds, *, x=0):
        self.now += seconds
        self.s.state_at = self.now
        place(self.c, x=x)
        self.s.motion.tick()
        self.s._learning_tick(self.now)

    def cube_decision(self, cube='LIGHTCUBE1', face='FRONT'):
        from cozmonaute import gaze_decisions
        family = next(f for f, name in self.s.CUBE_FAMILY_TYPES.items() if name == cube)
        target = gaze_decisions.Target(f'cube:MARKER_LIGHTCUBE{family}_{face}', 'cube', (.5, .5))
        return gaze_decisions.GazeDecision(target, target.point, gaze_decisions.Handoff())

    def receding_cube(self, decision, distance=200):
        followed = False
        for step in range(3):
            if step:
                self.now += .5
            self.s.state_at = self.now
            cube = self.s._marker_cube(decision.target.id.removeprefix('cube:'))
            self.camera(distance + 10 * step, name=cube)
            followed = self.s._follow_driving(decision, self.now)
        return followed

    def test_gradually_receding_face_triggers_following_but_one_noisy_frame_does_not(self):
        from cozmonaute import gaze_decisions
        self.s.brain.start(self.now)
        target = gaze_decisions.Target('face:1', 'face', (.5, .5))
        decision = gaze_decisions.GazeDecision(target, target.point, gaze_decisions.Handoff())
        self.s.face_width = 320
        for i, width in enumerate((60, 59, 58, 57, 56, 55, 54, 53)):
            self.now += .2
            self.s.state_at = self.s.face_capture_at = self.now
            self.s.gaze_faces = [(target, self.now)]
            self.s.faces = [(130, 80, width, width)]
            followed = self.s._follow_driving(decision, self.now)
            self.assertEqual(followed, i == 7)
        self.s._stop_following()
        self.s.follow_samples.clear()
        for width in (60, 60, 60, 60, 60, 50):
            self.now += .25
            self.s.state_at = self.s.face_capture_at = self.now
            self.s.faces = [(130, 80, width, width)]
            self.assertFalse(self.s._follow_driving(decision, self.now))

    def test_follow_caps_survive_marker_face_changes_and_alternating_targets(self):
        self.s.brain.start(self.now)
        self.assertTrue(self.receding_cube(self.cube_decision()))
        self.s._stop_following()
        self.s.follow_totals['cube:LIGHTCUBE1'] = self.s.FOLLOW_MAX_DISTANCE_MM
        other = self.cube_decision('LIGHTCUBE2')
        self.camera(200, name='LIGHTCUBE2')
        self.s._follow_driving(other, self.now)
        self.now += .1
        self.s.state_at = self.now
        self.camera(235)
        self.assertFalse(self.s._follow_driving(self.cube_decision(face='LEFT'), self.now))
        self.assertEqual(self.s.follow_totals['cube:LIGHTCUBE1'], self.s.FOLLOW_MAX_DISTANCE_MM)
        # Both targets stay visible during two seconds spent looking at cube 2.
        for step in range(5):
            self.now += .4
            self.s.state_at = self.now
            self.camera(240 + step * 5)
            self.camera(200, name='LIGHTCUBE2')
            self.s._follow_driving(other, self.now)
        self.now += .1
        self.camera(265)
        self.assertFalse(self.s._follow_driving(self.cube_decision(face='BACK'), self.now))
        self.assertEqual(self.s.follow_totals['cube:LIGHTCUBE1'], self.s.FOLLOW_MAX_DISTANCE_MM)
        self.now += 2
        self.s.state_at = self.now
        self.camera(200)
        self.assertFalse(self.s._follow_driving(self.cube_decision(), self.now))
        self.assertTrue(self.receding_cube(self.cube_decision(), 205))

    def test_body_autonomy_opens_a_distinct_budget_and_cannot_move_wheels(self):
        with patch.object(self.s.motion, 'start_learning_session', wraps=self.s.motion.start_learning_session) as opening:
            self.s.brain.start(self.now)
            self.s._start_body_trial(self.now)
        opening.assert_called_once_with(autonomous=True)
        self.assertTrue(self.s.motion.learning_autonomous)
        self.s._stop_motor_sessions('Fin')
        self.s._learning_open('body', self.now)
        wheel = BodyTrial('wheels', 0., 10., 1.)
        self.assertFalse(self.s._begin_learning_trial(wheel, Motion(left=10, right=10, duration_s=1), self.now))
        self.assertIn('head', self.s.learning_reason)

    def test_autonomous_body_planner_receives_real_floor_evidence(self):
        from cozmonaute.edges import TableMemory
        self.s.table = TableMemory()
        self.s.brain.start(self.now)
        with patch.object(self.s.learning.body, 'plan', wraps=self.s.learning.body.plan) as plan:
            self.s._start_body_trial(self.now)
        self.assertFalse(plan.call_args.kwargs['known_floor'])
        self.assertFalse(plan.call_args.kwargs['allow_wheels'])

    def test_known_floor_does_not_enable_autonomous_wheel_plans(self):
        from cozmonaute.body_learning import BodyObservation
        for actuator in ('head', 'lift'):
            for i in range(4):
                trial = (BodyTrial('head', 0., (-6., 6., -4., 4.)[i], 1.2) if actuator == 'head'
                         else BodyTrial('lift', .3, (.38, .22, .42, .18)[i], 1.5))
                observation = (BodyObservation(head_deg=trial.target) if actuator == 'head'
                               else BodyObservation(lift_height=trial.target))
                self.s.learning.body.observe(trial, observation, at=time.time())
        self.s.brain.start(self.now)
        self.s._start_body_trial(self.now)
        self.assertIsNone(self.s.learning_trial)
        self.assertFalse(self.s._brain_observation(self.c, self.now).body_discovery_ready)

    def test_body_readiness_includes_exhausted_and_expired_budget(self):
        from cozmonaute.body_learning import LearningSession
        self.s._learning_open('body', self.now)
        self.s._stop_motor_sessions('Fin')
        for _ in range(20):
            self.s.learning_budget.begin(BodyTrial('head', 0, 4, 1), now=self.now)
            self.s.learning_budget.finish(now=self.now)
        self.assertFalse(self.s._brain_observation(self.c, self.now).body_discovery_ready)
        self.s.learning_budget = LearningSession(self.now)
        self.assertTrue(self.s._brain_observation(self.c, self.now).body_discovery_ready)
        self.now += 601
        self.assertFalse(self.s._brain_observation(self.c, self.now).body_discovery_ready)

    def test_unknown_floor_refuses_wheels_but_head_is_allowed(self):
        from cozmonaute.edges import TableMemory
        self.s.table = TableMemory()
        self.s._learning_open('body', self.now)
        trial = BodyTrial('head', 0, 4, 1)
        self.assertTrue(self.s._begin_learning_trial(trial, Motion(kind='head', value=.05, duration_s=1), self.now))
        self.advance(.4)
        self.advance(.4)
        self.advance(.21)
        self.assertEqual(self.s.learning.body.model('head')['essais'], 1)
        self.s._stop_motor_sessions('Fin')
        self.s._learning_open('body', self.now)
        wheel = BodyTrial('wheels', 0, 10, 1)
        self.assertFalse(self.s._begin_learning_trial(wheel, Motion(left=10, right=10, duration_s=1), self.now))

    def test_stop_during_trial_never_records_success_or_restarts(self):
        self.s.brain.start(self.now)
        self.s._start_body_trial(self.now)
        self.assertEqual(self.s.learning_trial['trial'].actuator, 'head')
        self.s.command('stop', {})
        self.advance(2)
        self.assertTrue(self.s.motion.stop_latched)
        self.assertIsNone(self.s.learning_mode)
        self.assertEqual(self.s.learning.body.model('head')['essais'], 0)
        self.assertIn(('stop',), self.c.commands)
        self.s._start_body_trial(self.now)
        self.assertIsNone(self.s.learning_trial)

    def test_former_learning_session_commands_are_unknown(self):
        for action in ('push_learning', 'stacking', 'body_discovery'):
            with self.subTest(action=action), self.assertRaises((ValueError, RobotError)):
                self.s.command(action, {'action': 'start'})
        self.assertIsNone(self.s.learning_mode)

    def test_budget_does_not_reset_after_refusals(self):
        self.s._learning_open('body', self.now)
        for _ in range(20):
            self.s.learning_budget.begin(BodyTrial('head', 0, 4, 1), now=self.now)
            self.s.learning_budget.finish(now=self.now)
        self.s.learning_next_at = self.now
        self.s._learning_tick(self.now)
        self.assertIsNone(self.s.learning_mode)
        self.assertEqual(self.s.learning_budget.snapshot(self.now)['essais_restants'], 0)

    def test_stack_status_and_notice_are_based_on_recent_3d_evidence(self):
        self.camera(70, name='LIGHTCUBE2', z=66)
        world = self.s.world.snapshot(self.now)
        self.assertEqual(world['piles'][0]['phrase'], 'Cube 2 is on cube 1.')
        self.assertIn('pile', [row['type'] for row in world['changements']])
        self.assertEqual(self.s.world.snapshot(self.now + 4)['piles'], [])
        self.s.world.frame_lost(self.now)
        self.assertFalse(self.s.world.camera_positions)

    def test_following_is_strict_bounded_and_stop_wins(self):
        from cozmonaute import gaze_decisions
        self.s.brain.start(self.now)
        target = gaze_decisions.Target('cube:MARKER_LIGHTCUBE' + next(
            family for family, cube in self.s.CUBE_FAMILY_TYPES.items() if cube == 'LIGHTCUBE1') + '_FRONT', 'cube', (.5, .5))
        decision = gaze_decisions.GazeDecision(target, (.5, .5), gaze_decisions.Handoff())
        self.camera(200)
        self.assertFalse(self.s._follow_driving(decision, self.now))
        self.now += .5
        self.s.state_at = self.now
        self.camera(210)
        self.assertFalse(self.s._follow_driving(decision, self.now))
        self.now += .5
        self.s.state_at = self.now
        self.camera(225)
        self.assertTrue(self.s._follow_driving(decision, self.now))
        self.assertFalse(self.s.follow_lease.migration)
        self.assertEqual(self.s.motion.origin, 'compagnon')
        self.assertLessEqual(self.s.follow_distance, self.s.FOLLOW_MAX_DISTANCE_MM)
        self.s.command('stop', {})
        self.assertIsNone(self.s.follow_lease)

    def test_body_trial_is_actually_proposed_and_measured_in_session(self):
        self.s.brain.start(self.now)
        self.s._start_body_trial(self.now)
        self.assertEqual(self.s.learning_mode, 'body')
        self.assertEqual(self.s.learning_trial['trial'].actuator, 'head')
        for _ in range(4):
            self.advance(.31)
        self.assertEqual(self.s.learning.body.model('head')['essais'], 1)
        self.assertIsNone(self.s.learning_mode)

    def test_following_does_not_drive_for_side_handoff_or_stale_target(self):
        from cozmonaute import gaze_decisions
        self.s.brain.start(self.now)
        family = next(f for f, cube in self.s.CUBE_FAMILY_TYPES.items() if cube == 'LIGHTCUBE1')
        target = gaze_decisions.Target(f'cube:MARKER_LIGHTCUBE{family}_FRONT', 'cube', (.9, .5))
        decision = gaze_decisions.GazeDecision(target, target.point, gaze_decisions.Handoff(body_deg=-15))
        self.camera(200)
        self.s._follow_driving(decision, self.now)
        self.now += .2
        self.s.state_at = self.now
        self.camera(240)
        self.assertFalse(self.s._follow_driving(decision, self.now))
        self.assertIsNone(self.s.motion.active)
        self.now += 2
        self.assertFalse(self.s._follow_driving(decision, self.now))

    def test_body_prepares_a_lowered_lift_without_inventing_calibration(self):
        from cozmonaute.body_learning import BodyObservation
        self.s.brain.start(self.now)
        # After a head sample the planner proposes the lift; its default rest is
        # below the learning range, so the first lift movement only prepares it.
        self.s.learning.body.observe(BodyTrial('head', 0, -6, 1.2), BodyObservation(head_deg=-6), at=time.time())
        self.c.lift_position.ratio = 0.
        self.s._start_body_trial(self.now)
        self.assertTrue(self.s.learning_trial['preparation'])
        self.assertEqual(self.s.motion.origin, 'apprentissage')
        self.advance(.4)
        self.advance(.4)
        self.advance(.21)
        self.assertEqual(self.s.learning.body.model('lift')['essais'], 0)
        self.assertGreater(self.c.lift_position.ratio, 0.)
        self.assertEqual(self.s.learning_budget.snapshot(self.now)['essais'], 1)

    def test_reconnection_keeps_budget_and_does_not_keep_another_robot_model(self):
        self.s.brain.start(self.now)
        self.s._start_body_trial(self.now)
        budget = self.s.learning_budget
        self.s._stop_motor_sessions('Déconnexion')
        self.s._init_motor_learning(keep_budget=True)
        self.assertIs(self.s.learning_budget, budget)
        self.assertEqual(budget.snapshot(self.now)['essais'], 1)
        self.assertEqual(self.s.learning.body.model('head')['essais'], 0)
        self.assertEqual(self.s.motion.learning_trials, 1)

    def test_unconfirmed_motor_stop_cannot_be_scored(self):
        self.s._learning_open('body', self.now)
        self.s._begin_learning_trial(BodyTrial('head', 0, 4, 1),
                                     Motion(kind='head', value=.05, duration_s=1), self.now)
        lease = self.s.learning_trial['lease']
        self.advance(.4)
        self.advance(.4)
        with patch.object(self.c, 'stop_all_motors', side_effect=OSError('stop failed')):
            self.advance(.21)
        self.assertTrue(lease.stop_not_confirmed)
        self.assertIsNone(self.s.learning_mode)
        self.assertEqual(self.s.learning.body.model('head')['essais'], 0)

    def test_face_following_measures_the_selected_person(self):
        from cozmonaute import gaze_decisions
        self.s.brain.start(self.now)
        target = gaze_decisions.Target('face:1', 'face', (.5, .5))
        other = gaze_decisions.Target('face:2', 'face', (.2, .5))
        self.s.gaze_faces = [(target, self.now), (other, self.now)]
        self.s.face_width = 320
        self.s.face_capture_at = self.now
        self.s.faces = [(140, 100, 50, 50), (40, 100, 60, 60)]
        decision = gaze_decisions.GazeDecision(target, target.point, gaze_decisions.Handoff())
        self.assertFalse(self.s._follow_driving(decision, self.now))
        self.now += .2
        self.s.state_at = self.s.face_capture_at = self.now
        self.s.faces = [(140, 100, 50, 50), (40, 100, 30, 30)]
        with patch.object(self.s, '_focus_face', return_value=self.s.faces[1]):
            self.assertFalse(self.s._follow_driving(decision, self.now))
        self.assertIsNone(self.s.motion.active)

    def test_follow_pulses_wait_during_gift_name_face_and_settle_holds(self):
        self.s.brain.start(self.now)
        decision = self.cube_decision()
        holds = ((self.s.brain, 'gift_wait_until'), (self.s, 'gift_lights'),
                 (self.s, 'name_look_until'), (self.s, 'name_focus_until'),
                 (self.s, 'face_follow_until'), (self.s, 'last_auto_move'))
        for owner, field in holds:
            with self.subTest(field=field):
                self.s.follow_samples.clear()
                old = getattr(owner, field)
                setattr(owner, field, self.now if field == 'last_auto_move' else self.now + 10)
                if field == 'last_auto_move':
                    # Keep the settle guard live across all three observations.
                    setattr(owner, field, self.now + 1)
                self.assertFalse(self.receding_cube(decision))
                self.assertIsNone(self.s.motion.active)
                setattr(owner, field, old)
