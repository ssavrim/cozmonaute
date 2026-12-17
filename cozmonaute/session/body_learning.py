"""Body learning: motor discovery sessions and following.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import time
from collections import deque
from ..body_learning import LearningState, LearningSession, BodyTrial, BodyObservation, CubeObservation, BudgetExceeded
from ..protection import Motion, OBSERVATION_MAX_AGE_S
from ..i18n import _
from .common import RobotError


class BodyLearningMixin:
    """Body learning: motor discovery sessions and following."""

    # --- Body discovery ----------------------------------------------------

    # Provisional physical limits; these require measurements on the robot.
    LEARNING_PAUSE_S = 8.0
    LEARNING_CUBE_LOOK_PERIOD_S = .2
    FOLLOW_SPEED_MMPS = 25.0
    FOLLOW_PULSE_S = .35
    FOLLOW_MAX_DISTANCE_MM = 100.0
    FOLLOW_AWAY_MM = 15.0
    FOLLOW_MIN_CUBE_MM = 180.0
    FOLLOW_BASELINE_MIN_S = 1.0
    FOLLOW_BASELINE_MAX_S = 3.0
    FOLLOW_MIN_SAMPLES = 3
    FOLLOW_TREND_FRACTION = .75

    def _init_motor_learning(self, *, keep_budget=False):
        previous_budget = getattr(self, 'learning_budget', None) if keep_budget else None
        self.learning = LearningState()
        self.learning_budget = previous_budget
        self.learning_mode = None
        self.learning_trial = None
        self.learning_reason = None
        self.learning_next_at = 0.0
        self.follow_lease = None
        self.follow_until = 0.0
        self.follow_distance = 0.0
        self.follow_samples = {}
        self.follow_totals = {}
        self.follow_seen_at = {}
        self.follow_target = None
        self.raw_image_pose = None
        self.raw_image_head = None
        self.raw_image_reference = None

    def _save_motor_learning(self):
        if self.memoire.is_open and not self.life_paused:
            self.memoire.save_motor_learning({'learning': self.learning.to_dict()})

    def _restore_motor_learning(self):
        self._stop_motor_sessions(_('Memory reloaded'))
        self.learning = LearningState()
        if self.memoire.is_open:
            try:
                saved = self.memoire.load_motor_learning()
                if saved:
                    self.learning = LearningState.from_dict(saved['learning'])
            except (ValueError, KeyError, TypeError):
                self.learning_reason = _('Motor memories unreadable: new measurements needed.')

    def _learning_status(self, now):
        # Durable acquisition dates come only from measured body discovery.
        return {'competences': [{'nom': 'corps_' + name, 'depuis': model['depuis']}
                                for name, model in self.learning.progress()['corps'].items() if model['calibre']]}

    def _stop_following(self):
        if self.follow_lease:
            self.motion.finish(self.follow_lease)
        self.follow_lease = None

    def _stop_motor_sessions(self, reason, now=None):
        now = time.monotonic() if now is None else now
        self._stop_following()
        trial = self.learning_trial
        self._end_goal('learning_trial', 'stopped', 'trial_stopped')
        self.learning_trial = None
        self.learning_mode = None
        self.learning_reason = reason
        if trial and trial.get('lease'):
            self.motion.finish(trial['lease'])
        if self.learning_budget:
            self.learning_budget.finish(now=now)
        if trial:
            self._save_motor_learning()

    def _learning_open(self, mode, now):
        if self.learning_mode is not None:
            raise RobotError(_('A discovery is already running.'))
        if self.motion.stop_latched:
            raise RobotError(_('Stop requested: resume the controls explicitly.'))
        if self.learning_budget and self.learning_budget.reason(now) is not None:
            raise RobotError(self.learning_budget.reason(now))
        if self.learning_budget is None:
            if not self.motion.start_learning_session(autonomous=True):
                raise RobotError(_('A trial is still running.'))
            self.learning_budget = LearningSession(now)
        elif not self.motion.start_learning_session(autonomous=True):
            raise RobotError(_('Learning budget unavailable.'))
        self.learning_mode, self.learning_reason = mode, None
        self.learning_next_at = now

    def _camera_cube(self, name, now, *, after=None, max_age=OBSERVATION_MAX_AGE_S):
        position = self.world.camera_positions.get(name)
        pose = self._navigation_pose()
        if (position is None or pose is None or position.frame_id != (self.pose_reference, pose.origin_id)
                or not 0 <= now - position.at <= max_age
                or after is not None and position.at <= after):
            return None
        return CubeObservation(position.center_mm, str(position.frame_id), name, time.time() - now + position.at)

    def _begin_learning_trial(self, trial, motion, now, **extra):
        state = self._motion_state()
        known = state['known_floor'](motion) if callable(state['known_floor']) else state['known_floor']
        try:
            self.learning_budget.begin(trial, now=now, known_floor=known,
                                       clearance_mm=state['clearance_mm'], stopped=self.motion.stop_latched)
        except BudgetExceeded as exc:
            self._stop_motor_sessions(str(exc), now)
            return False
        # Reservation is visible before the transport checks the session budget.
        self.learning_trial = {'trial': trial, 'until': now + trial.duration_s,
                               'pose': self._navigation_pose(), 'started': now, **extra}
        lease = self.motion.request('apprentissage', motion, limites={'duration_s': trial.duration_s}, client=self.client)
        if not lease:
            self.learning_budget.finish(now=now)
            self.learning_trial = None
            if self.learning_mode == 'body':
                self.learning_mode = None
            self.learning_reason = lease.reason
            self.learning_next_at = now + self.LEARNING_PAUSE_S
            return False
        self.learning_trial['lease'] = lease
        return True

    def _start_body_trial(self, now):
        if not self._gaze_motor_safe(self.client, now) or self.motion.active or now < self.learning_next_at:
            return
        try:
            head = math.degrees(self.client.head_angle.radians)
            lift = self.client.lift_position.ratio
            # Tolerate rounding noise around the lift's end stops (seen as -2.6e-9 in the simulator).
            if not math.isfinite(head) or not math.isfinite(lift) or not -30 <= head <= 50 or not -.02 <= lift <= 1.02:
                return
            lift = max(0., min(1., lift))
            known = self._motion_state()['known_floor'](Motion(left=15., right=15., distance_mm=30., duration_s=2.))
            # The companion discovers its head and lift on its own, never its wheels.
            trial = self.learning.body.plan(head_deg=max(-10., min(20., head)),
                                           lift_height=max(.15, min(.55, lift)), known_floor=known,
                                           allow_wheels=False)
        except (AttributeError, ValueError):
            return
        if trial is None:
            return
        if self.learning_mode is None:
            try:
                self._learning_open('body', now)
            except RobotError:
                return
        preparation = (trial.actuator == 'head' and not -10 <= head <= 20
                       or trial.actuator == 'lift' and not .15 <= lift <= .55)
        if preparation:
            # Enter the planner's range in small unscored steps; do not pretend
            # a clamped initial pose was actually observed during calibration.
            if trial.actuator == 'head':
                target = head + max(-6., min(6., max(-10., min(20., head)) - head))
                trial = BodyTrial('head', 0., 0., 1.2)
                move = Motion(kind='head', value=math.radians(target), duration_s=1.2,
                              kwargs={'max_speed': math.radians(5.)})
            else:
                from pycozmo.robot import LiftPosition
                target = lift + max(-.08, min(.08, max(.15, min(.55, lift)) - lift))
                trial = BodyTrial('lift', .3, .3, 1.)
                move = Motion(kind='lift', value=LiftPosition(ratio=target).height.mm, duration_s=1.,
                              kwargs={'max_speed': .15})
        elif trial.actuator == 'head':
            move = Motion(kind='head', value=math.radians(trial.target), duration_s=trial.duration_s,
                          kwargs={'max_speed': math.radians(5.)})
        else:
            from pycozmo.robot import LiftPosition
            move = Motion(kind='lift', value=LiftPosition(ratio=trial.target).height.mm,
                          duration_s=trial.duration_s, kwargs={'max_speed': .15})
        self._begin_learning_trial(trial, move, now, preparation=preparation)

    def _learning_tick(self, now):
        run = self.learning_trial
        if self.learning_mode is None:
            return
        if self.motion.stop_latched or not self.client or self.phase != 'connected':
            self._stop_motor_sessions(_('Stop or link lost.'), now)
            return
        if run:
            lease = run['lease']
            if now < run['until']:
                if not lease.active or not self.motion.renew(lease):
                    self._stop_motor_sessions(lease.reason or _('Trial interrupted.'), now)
                return
            if lease.stop_not_confirmed:
                self._stop_motor_sessions(_('Motor stop not confirmed.'), now)
                return
            if not lease.active and lease.stopped_by not in ('duration_limit', 'learning_budget'):
                self._stop_motor_sessions(lease.reason, now)
                return
            if lease.active and not self.motion.finish(lease):
                self._stop_motor_sessions(_('Motor stop not confirmed.'), now)
                return
            try:
                if not run.get('preparation'):
                    trial = run['trial']
                    observation = (BodyObservation(head_deg=math.degrees(self.client.head_angle.radians))
                                   if trial.actuator == 'head' else
                                   BodyObservation(lift_height=self.client.lift_position.ratio))
                    self.learning.body.observe(trial, observation, at=time.time())
            except (ValueError, AttributeError) as exc:
                self._stop_motor_sessions(str(exc), now)
                return
            self.learning_budget.finish(now=now)
            self.learning_trial = None
            self.learning_next_at = now + self.LEARNING_PAUSE_S
            self._end_goal('learning_trial', 'completed', 'measurement')
            self.learning_reason = _('Trial measured.')
            self._save_motor_learning()
            self.learning_mode = None
            return
        if now < self.learning_next_at:
            return
        reason = self.learning_budget.reason(now)
        if reason:
            self._stop_motor_sessions(reason, now)
            return
        self._start_body_trial(now)

    @staticmethod
    def _person_follow_key(target):
        return 'personne:' + target.name if target.name else target.id

    def _observe_follow_targets(self, now):
        # Visibility, rather than gaze selection, controls when caps expire.
        visible = {'cube:' + name: position.at for name, position in self.world.camera_positions.items()
                   if self._camera_cube(name, now) is not None}
        visible.update({self._person_follow_key(target): at for target, at in self.gaze_faces
                        if 0 <= now - at <= OBSERVATION_MAX_AGE_S})
        for key, at in visible.items():
            previous = self.follow_seen_at.get(key)
            if previous is not None and at - previous > OBSERVATION_MAX_AGE_S:
                self.follow_samples.pop(key, None)
                self.follow_totals.pop(key, None)
            self.follow_seen_at[key] = max(at, previous if previous is not None else at)
        for key, at in list(self.follow_seen_at.items()):
            if now - at > OBSERVATION_MAX_AGE_S:
                self.follow_samples.pop(key, None)
                self.follow_totals.pop(key, None)
                del self.follow_seen_at[key]

    def _follow_held(self, now):
        return (self.gift_lights is not None or self.brain.gift_wait_until is not None
                or now < self.name_look_until or now < self.name_focus_until
                or now < self.face_follow_until or now - self.last_auto_move < self.GAZE_SETTLE_S)

    def _following_tick(self, now):
        self._observe_follow_targets(now)
        if self.follow_lease is not None:
            target_at = self.follow_target[1] if self.follow_target else 0.
            if (now >= self.follow_until or now - target_at > OBSERVATION_MAX_AGE_S
                    or not self._gaze_motor_safe(self.client, now) or self._follow_held(now) or self.motion.stop_latched):
                self._stop_following()
            elif not self.follow_lease.active or not self.motion.renew(self.follow_lease):
                self._stop_following()

    def _follow_driving(self, decision, now):
        """Only fresh, receding identified face/cube targets earn short pulses.

        Face width is a relative distance cue, never a metric range estimate.
        Gaze's head/body handoff always gets the direction before translation.
        """
        target = decision.target
        self._observe_follow_targets(now)
        if target is None or target.kind not in ('face', 'cube'):
            return False
        if target.kind == 'cube':
            name = self._marker_cube(target.id.removeprefix('cube:'))
            observation = self._camera_cube(name, now)
            pose = self._navigation_pose()
            if observation is None or pose is None:
                return False
            measure = math.hypot(observation.position_mm[0] - pose.x_mm, observation.position_mm[1] - pose.y_mm)
            at = self.world.camera_positions[name].at
            far = measure >= self.FOLLOW_MIN_CUBE_MM
        else:
            # Detector order matches gaze_faces; use this target's own size.
            index = next((i for i, (face, _) in enumerate(self.gaze_faces) if face.id == target.id), None)
            if index is None or not self.faces or index >= len(self.faces):
                return False
            _x, _y, width, _h = self.faces[index]
            measure = width / self.face_width
            at = self.face_capture_at
            far = measure < .25
        key = 'cube:' + name if target.kind == 'cube' else self._person_follow_key(target)
        if target.kind == 'cube':
            self.cube_look_wanted = True
        if not math.isfinite(measure) or measure <= 0 or not 0 <= now - at <= OBSERVATION_MAX_AGE_S:
            return False
        samples = self.follow_samples.setdefault(key, deque())
        if samples and at <= samples[-1][1]:
            return False
        if samples and at - samples[-1][1] > OBSERVATION_MAX_AGE_S:
            samples.clear()
        samples.append((measure, at))
        while samples and at - samples[0][1] > self.FOLLOW_BASELINE_MAX_S:
            samples.popleft()
        if self.follow_target and self.follow_target[0] == key:
            self.follow_target = key, at
        if (len(samples) < self.FOLLOW_MIN_SAMPLES or at - samples[0][1] < self.FOLLOW_BASELINE_MIN_S
                or self.motion.active or self.drive_deadline
                or not self.companion_wheels or not self._gaze_motor_safe(self.client, now)
                or self.client.robot_status & (0x1000 | 0x2000) or self.learning_mode
                or not self._turn_safe(now) or self.brain.state == 'resting' or self._follow_held(now)):
            return False
        baseline = samples[0][0]
        away = measure - baseline >= self.FOLLOW_AWAY_MM if target.kind == 'cube' else measure < baseline * .9
        sign = 1 if target.kind == 'cube' else -1
        changes = [sign * (new[0] - old[0]) for old, new in zip(samples, list(samples)[1:])]
        consistent = sum(change > 0 for change in changes) >= self.FOLLOW_TREND_FRACTION * len(changes)
        if not away or not consistent or not far:
            return False
        self.follow_target = key, at
        self.follow_distance = self.follow_totals.get(key, 0.)
        # A target near an edge of the image is first redirected by gaze_decisions.handoff.
        if decision.movement.body_deg or decision.movement.head_deg or not .3 <= target.point[0] <= .7:
            return False
        distance = self.FOLLOW_SPEED_MMPS * self.FOLLOW_PULSE_S
        if self.follow_distance + distance > self.FOLLOW_MAX_DISTANCE_MM:
            return False
        lease = self.motion.request('compagnon', Motion(left=self.FOLLOW_SPEED_MMPS, right=self.FOLLOW_SPEED_MMPS,
            distance_mm=distance, duration_s=self.FOLLOW_PULSE_S, observed_at=at, perception_guided=True),
            limites={'speed_mmps': self.FOLLOW_SPEED_MMPS, 'distance_mm': distance,
                     'duration_s': self.FOLLOW_PULSE_S}, client=self.client)
        if not lease:
            return False
        self.follow_lease, self.follow_until = lease, now + self.FOLLOW_PULSE_S
        self.follow_distance += distance
        self.follow_totals[key] = self.follow_distance
        self._note_gaze_follower('driving', now)
        return True
