"""Session adapter for the original policy and existing Companion controllers."""

import json
import math
import os
import random
import threading
import time
from dataclasses import dataclass

from ..i18n import _
from ..reactions import ImpactDetector, REACTIONS, orientation
from .clips import GROGGY_MOODS, LANDINGS, LANDING_FLAGS, _RETRY_LANDING
from .common import RobotError


@dataclass
class FeedWindow:
    event: object
    cube_id: int
    cube: dict
    color: str
    opened: float
    ends: float


class MoteurMixin:
    MOTEUR_ORIENTATION_SETTLE_S = .5
    MOTEUR_CHARGER_DEBOUNCE_S = .3
    MOTEUR_LANDING_INTERVAL_S = 2
    MOTEUR_CHARGE_INTERVAL_S = 60
    MOTEUR_MEDIA_GRACE_S = 3
    MOTEUR_IDLE_MEDIA_TIMEOUT_S = 20
    MOTEUR_LIFE_REACTIONS = frozenset({'first_face', 'reunion', 'reunion_known'})
    MOTEUR_HIKING_LOOK_BACK_S = 15.0   # Cozmonaute calibration; the run lasts FAMILIES['hiking'][3]
    MOTEUR_RELOCALISE_RETRY_S = 5.0     # Cozmonaute calibration: at most one automatic relocalisation start per 5 s
    MOTEUR_GROGGY_MOOD_SPACING_S = 60.0  # Cozmonaute calibration: at most one groggy mood hit per minute
    # A face glimpsed this recently still gets its greeting once the current
    # clip ends; _face_in_view's 1.2 s window starved it behind freeplay.
    MOTEUR_FACE_RECENT_S = 3.0
    MOTEUR_CUBE_INSPECT_FRESH_S = 10.0

    @staticmethod
    def _sparks_path():
        from ..paths import APP_NAME, data_home

        return data_home() / APP_NAME / 'sparks.json'

    def _load_sparks(self, enabled):
        """Saved balance, or a fresh one: a missing or corrupt file never stops the session."""
        from ..engine.activities import Sparks

        if not enabled:
            return Sparks(False)
        try:
            data = json.loads(self._sparks_path().read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = None
        return Sparks.from_dict(data, enabled)

    def _save_sparks(self, sparks, change):
        """Policy callback: journal the change, then write the file via a temporary sibling."""
        self._event(f'sparks {change} balance={sparks.balance}', category='robot.engine')
        path = self._sparks_path()
        temporary = path.with_name(path.name + '.tmp')
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(sparks.to_dict()), encoding='utf-8')
            os.replace(temporary, path)
        except OSError as exc:
            self._event(f'sparks not saved: {type(exc).__name__}', category='robot.engine')

    def _init_moteur_state(self):
        from ..engine.policy import Policy

        enabled = os.environ.get('COZMONAUTE_SPARKS') != '0'
        self.moteur = Policy(time.monotonic, random.Random(), self._moteur_journal,
                             sparks=self._load_sparks(enabled), on_sparks=self._save_sparks,
                             sparks_enabled=enabled)
        self._moteur_build = None
        self._moteur_media_busy_since = None
        self._moteur_media_timed_out = False
        self._moteur_flags = None
        self._moteur_body_sample_at = None
        self._moteur_orientation_candidate = None
        self._moteur_orientation_armed = True
        self._moteur_impact = ImpactDetector()
        self._moteur_charger_since = None
        self._moteur_put_down = False
        self._moteur_landing_due = -math.inf
        self._moteur_charge_due = None
        self._moteur_user_audio_until = 0.0
        self._moteur_face_due = 0
        self._moteur_shake_next = math.inf
        self._moteur_shake_repeats = 0
        self._moteur_exploration = None
        self._moteur_cube = None
        self._moteur_cube_deadline = math.inf
        self._moteur_feed = None
        self._moteur_interaction_at = 0.0
        self._moteur_face_present = False
        self._moteur_face_greeted = False
        self._moteur_groggy_mood_at = -math.inf
        self._moteur_docked_at = None
        self._moteur_notice_next = -math.inf
        self._moteur_relocalise_next = -math.inf
        self._moteur_cube_search_due = None   # (due, generation): look for a moved cube after its reaction

    def _moteur_journal(self, event, state, reason):
        detail = f' ({reason})' if reason else ''
        source = f' cube={event.key[1]}' if event.kind == 'cube_moved' else ''
        self._event(f'{event.id} {event.kind}/{event.situation}{source} {state}{detail}', category='robot.engine')

    def _cancel_moteur(self, reason):
        if self.moteur is None:
            return
        self._moteur_flags = None
        self._moteur_face_greeted = False
        self._moteur_orientation_candidate = None
        self._moteur_charger_since = None
        self._moteur_put_down = False
        if reason in ('stop', 'companion_unavailable'):
            self._moteur_user_audio_until = 0.0
        self._episode_cancel(reason)
        self._moteur_close_feed(reason)
        self._moteur_cube_search_due = None
        if self._moteur_cube is not None:
            self._moteur_end_cube(reason)
            self._stop_cube_play(_('Cube game interrupted'))
        if self.moteur is not None and hasattr(self.moteur, 'cancel'):
            self.moteur.cancel(reason)
        if self._moteur_build is not None:
            self.moteur.refuse(self._moteur_build, reason)
            self._moteur_build = None
        if self._moteur_exploration is not None:
            if self._moteur_exploration.state == 'reserved':
                self.moteur.refuse(self._moteur_exploration, reason)
            self._moteur_exploration = None
        self._moteur_shake_next = math.inf
        self._moteur_shake_repeats = 0
        self.moteur.groggy = 0
        self.moteur.shakes.clear()

    def _moteur_explore_result(self, result, now):
        event = self._moteur_exploration
        if event is None:
            return
        if result is not None and not result:
            if event.state == 'reserved':
                self.moteur.refuse(event, 'motion_gate:' + result.code)
            else:
                self.moteur.finish('motion_gate:' + result.code)
            self._moteur_exploration = None
            self.moteur.outcome(False)
            self._stop_explore(_('Exploration interrupted'))
        elif event.state == 'reserved':
            from ..engine.policy import FAMILIES

            self.moteur.admit(event, now + min(FAMILIES[event.family][3], 60))

    def _moteur_end_explore(self, reason=None):
        event, self._moteur_exploration = self._moteur_exploration, None
        if event is None:
            return
        if event.state == 'reserved':
            self.moteur.refuse(event, reason or 'exploration_not_started')
        else:
            self.moteur.finish(reason)
            self.moteur.freeplay.end(clean=reason is None)

    def _moteur_start_cube(self, event, client, now):
        from ..engine.episodes import BUDGETS

        try:
            reason = self._start_cube_play(client, now, game=event.situation)
        except (ValueError, RobotError) as exc:
            reason = str(exc)
        if reason:
            self.moteur.refuse(event, 'cube_start:' + reason)
        else:
            self._moteur_cube = event
            self._moteur_cube_deadline = now + BUDGETS['play']

    def _moteur_localized_cubes(self, now):
        """Fresh camera-localized cubes in the current frame (same filter as the stack snapshot)."""
        from ..engine.activities import CubeObservation, fresh_cubes

        if not self.world.camera_positions:
            return []
        pose = self._navigation_pose()
        if pose is None:
            return []
        return fresh_cubes((CubeObservation(*cube) for cube in self._stack_snapshot(now, pose).stack_cubes), now)

    def _moteur_refuse_cube_activity(self, event, cubes, now):
        """Pyramid and gather are planned, then refused: no executor is safe yet (see docs/specs/original-engine.md).

        Nothing moves: the policy journals the refusal and backs the family off."""
        from ..engine import activities

        if event.family == 'pyramid':
            plan = activities.plan_pyramid(cubes, now)
            reason = plan if isinstance(plan, str) else activities.high_placement_refusal()
        else:
            home = self._valid_home()
            pose = self._navigation_pose()
            zone = (home[0], home[1]) if home is not None else (pose.x_mm, pose.y_mm) if pose is not None else None
            plan = activities.plan_gather(cubes, zone, now) if zone is not None else 'gather_zone_unknown'
            reason = plan if isinstance(plan, str) else activities.GATHER_REFUSAL
        self._event(_('Freeplay {family} not started: {reason}', family=event.family, reason=reason),
                    category='robot.engine')
        self.moteur.refuse(event, reason)

    def _moteur_look_for_cube(self, event, client, now):
        """Objects family without a fresh sighting: a bounded, head-only search episode.

        Up to three viewpoints within 12 s, each judged on a frame captured
        after the head settled (session/episodes.py). Never the wheels."""
        if not self._episode_cube_hint(now):
            self.moteur.refuse(event, 'no_cube_hint')
            return
        from ..engine.episodes import SEARCH_HINT_FRESH_S

        recent = self.cube_seen and now - self.cube_seen['at'] <= SEARCH_HINT_FRESH_S
        target = self._marker_cube(self.cube_seen['name']) if recent else None
        self._episode_start_search(client, now, 'cube_not_fresh', target=target, event=event)

    def _moteur_cube_inspect_fresh(self, now):
        return bool(self.cube_seen and 0 <= now - self.cube_seen['at'] <= self.MOTEUR_CUBE_INSPECT_FRESH_S)

    def _moteur_inspect_stale(self, event, now):
        """A cube inspection whose sighting expired or was invalidated since it was queued."""
        return event.situation == 'cube_inspect' and not self._moteur_cube_inspect_fresh(now)

    def _moteur_charger_ineligible(self, event, client, now):
        """Docked (live contact flags) and ``event`` is not allowed in calm mode."""
        return bool(self._edge_flags(client, now) & 0x3000) and not self.moteur.charger_eligible(event)

    def _moteur_charger_status(self, now):
        """Original mode on the charger: calm mode and why it does not leave by itself."""
        since = self._moteur_docked_at
        return {'active': since is not None,
                'families': sorted(self.moteur.freeplay.CHARGER_FAMILIES) if since is not None else None,
                'boredom': self.moteur.boredom,
                'on_charger_s': round(now - since, 1) if since is not None else None,
                # The original engine has no charger-exit behaviour wired yet:
                # leaving is manual (interface) in this mode.
                'auto_exit': False}

    def _moteur_cube_motion(self, result):
        event = self._moteur_cube
        if event is None or result is None:
            return
        if not result:
            self._moteur_end_cube('motion_gate:' + result.code)
            self._stop_cube_play(_('Cube game interrupted'))
        elif event.state == 'reserved':
            self.moteur.admit(event, self._moteur_cube_deadline)

    def _moteur_end_cube(self, reason=None, *, success=None, clean=False, verified=False):
        event, self._moteur_cube = self._moteur_cube, None
        if event is None:
            return
        if event.state == 'reserved':
            self.moteur.refuse(event, reason or 'cube_motion_not_started')
        elif self.moteur.active is event:
            self.moteur.finish(reason)
            self.moteur.freeplay.end(clean=clean and reason is None)
            if verified:
                self._moteur_success('cube_task_verified', f'cube_play:{event.id}')
            elif success:
                self._event('cube task succeeded unverified (cube identity not proven)', category='robot.engine')
            elif success is False:
                self.moteur.outcome(False)

    def _moteur_open_feed(self, event, now):
        cube_id = self._target_cube_id()
        if cube_id not in self.cube_connections:
            cube_id = min(self.cube_connections, default=None)
        if cube_id is None or not self.moteur.feeding_needed():
            self.moteur.finish('feed_unavailable')
            return
        cube = self.cube_connections[cube_id]
        self._moteur_feed = FeedWindow(event, cube_id, cube, cube.get('color', 'off'), now, now + 20)
        try:
            self._cube_light(cube_id, 'blue', temporary=True)
        except Exception:
            self._moteur_close_feed('feed_light_failed')
        else:
            event.ends = math.inf
            event.media_deadline = None

    def _moteur_close_feed(self, reason=None):
        window, self._moteur_feed = self._moteur_feed, None
        if window is None:
            return
        if (self.client and self.cube_connections.get(window.cube_id) is window.cube
                and window.cube.get('color') == 'blue'):
            try:
                self._cube_light(window.cube_id, window.color, temporary=True)
            except Exception:
                self._moteur_journal(window.event, 'restore_failed', 'feed_light')
        if self.moteur.active is window.event:
            self.moteur.finish(reason)

    def _moteur_feed_tick(self, now):
        window = self._moteur_feed
        if window is None:
            return
        if self.cube_connections.get(window.cube_id) is not window.cube:
            self._moteur_close_feed('feed_cube_lost')
            return
        shaken = self.cube_shake_until.get(window.cube_id, -math.inf) - self.brain.CUBE_COOLDOWN
        if window.opened < shaken < window.ends:
            self._moteur_close_feed()
            self.moteur.needs.feed()
            self.moteur.receive('feed_success', situation='cube_win')
        elif now >= window.ends:
            self._moteur_close_feed('feed_timeout')

    def _moteur_absorb_own_cube(self):
        """A cube moved by Cozmo's own game is not a person interacting."""
        if not (self.cube_carried or self.fw_dock or self.put_down_run
                or getattr(self.cube_play, 'game', None) in ('pounce', 'push', 'carry', 'roll')):
            return
        target = self._target_cube_id()
        for ident in list(self.cube_pending_moves):
            if target is None or ident == target:
                del self.cube_pending_moves[ident]
        self._moteur_interaction_at = max(self._moteur_interaction_at, self.cube_signal_at)

    def _moteur_receive(self, kind, **kwargs):
        event = self.moteur.receive(kind, **kwargs)
        mood = self.REACTION_MOODS.get(event.situation)
        if mood is not None:
            self._mood_event(mood, apply_needs=not (
                self.cube_play is not None and event.situation in ('cube_win', 'cube_sad')))
        return event

    def _moteur_activity_busy(self, now, interruptible=False, exclude_cube=False):
        """Activity owners; soft ones (search, following, exploration) yield
        to an interruptive physical reaction, hard ones (game, program,
        docking, hands, safety) never do. ``exclude_cube`` drops only the
        moteur's own cube game, which an interruptive event may preempt."""
        lease = self.motion.active
        soft_lease = lease and (
            lease is self.follow_lease
            or lease.origin == 'compagnon' and (self.searching or self.explore is not None
                                                or now < max(self.face_follow_until,
                                                             self.object_follow_until))
            or self.searching and lease.origin == self.search_motion_origin)
        own_lease = lease and (
            lease.origin == 'secousse' and self.moteur.active is not None
            or lease.origin == 'compagnon' and self._moteur_exploration is not None
            or interruptible and soft_lease
        )
        hard = bool(
            lease and not own_lease
            or self.escape_lease or self.escape.steps
            or self.program.active or self.game.active or self._preparing_game() or self.navigation.active
            or self.docking or self.charger_search or self.charger_exit or self.pending_home
            or self.self_righting.active or self.self_right_back or self.cliff_retreat
            or not exclude_cube and (self.cube_play or self.cube_search)
            or self.put_down_run or self.fw_dock
            or self.learning_trial or self.learning_mode or self.cubes_multi_diagnostic
            or self._hand_owns_motion()
            or now < self._moteur_user_audio_until
        )
        # drive_deadline is only armed by cube search/play (hard owners
        # above) and soft owners, so it adds nothing when interruptible.
        if interruptible:
            return hard
        return bool(
            hard or self.drive_deadline and self._moteur_exploration is None
            or self.searching
            or self.explore is not None and self._moteur_exploration is None
            or self.follow_lease
        )

    def _moteur_face_missing(self, event, now):
        if event.kind == 'face':
            return not self._moteur_face_recent(now)
        needs_face = event.kind == 'fist_bump' or event.situation in self.MOTEUR_LIFE_REACTIONS
        needs_face |= event.situation in ('peekaboo', 'face_play')
        return needs_face and not self._face_in_view(now)

    def _moteur_face_recent(self, now):
        return bool(self.last_face_seen_at and now - self.last_face_seen_at < self.MOTEUR_FACE_RECENT_S)

    def _moteur_contact_blocked(self, event, client, now):
        if event.kind not in ('orientation', 'impact'):
            return False
        flags = self._edge_flags(client, now)
        falling, held = (self._moteur_flags or (False, False, False, False))[:2]
        if falling or held or flags & (0x8 | 0x20) or self.shake_detector.still_shaking:
            return True
        return (event.kind == 'orientation'
                and (flags & 0x3000 or self.companion_orientation != event.situation))

    def _moteur_playback_blocked(self, event, client, now):
        urgent = event.rank >= 65
        preempt_cube = urgent and self._moteur_cube is not None and self.moteur.can_interrupt(event)
        return (now >= event.expires
                or not self._episode_event_current(event, now)
                or event.kind == 'fist_bump' and not self._episode_fist_bump_ready(event, now)
                or self._moteur_contact_blocked(event, client, now)
                # Rechecked at playback: a build can outlive its sighting or start after docking.
                or self._moteur_inspect_stale(event, now)
                or self._moteur_charger_ineligible(event, client, now)
                or self._moteur_activity_busy(now, interruptible=urgent, exclude_cube=preempt_cube)
                or self._moteur_face_missing(event, now)
                # Held speech (a sentence the robot has not played yet) is never cut by a companion clip.
                or self.motion.speech_blocks('compagnon', client)
                or event.kind == 'needs_request' and not self.moteur.need_request_valid(event)
                or event.kind == 'feed_request' and not (self.cube_connections and self.moteur.feeding_needed())
                # An interruptive reaction interrupts whatever clip is
                # playing, including a greeting no moteur event owns; a
                # greeting cuts a background clip; other ordinary events
                # wait for the media channel.
                or not urgent and not self.moteur.can_preempt(event)
                and self._moteur_media_blocks_scheduling(now, self._moteur_media_busy(now, client)))

    def _moteur_body(self, c, now):
        """Capture physical edges on state delivery, including between policy ticks."""
        flags = self._edge_flags(c, now)
        accel = self._accel(c)
        falling = bool(flags & 0x20) or accel is not None and sum(a * a for a in accel) < 4000.0 ** 2
        held, cliff, charger = (bool(flags & mask) for mask in (8, 0x4000, 0x3000))
        previous = self._moteur_flags
        sample_at = self.state_at if self.state_at is not None else now
        was_falling, was_held, was_cliff, was_charger = previous or (falling, held, cliff, charger)
        stable_charger = was_charger
        if charger == was_charger:
            self._moteur_charger_since = None
        elif self._moteur_charger_since is None:
            self._moteur_charger_since = sample_at
        elif sample_at - self._moteur_charger_since >= self.MOTEUR_CHARGER_DEBOUNCE_S:
            stable_charger = charger
            self._moteur_charger_since = None
        self._moteur_flags = (falling, held, cliff, stable_charger)
        if not stable_charger:
            self._moteur_docked_at = None
        elif self._moteur_docked_at is None:
            self._moteur_docked_at = sample_at
        if not self.shake_detector.latched:
            head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
            pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', None)
            self.companion_orientation = orientation(accel, math.degrees(head), pitch,
                                                     self.companion_orientation)
        if sample_at != self._moteur_body_sample_at:
            if (self._moteur_body_sample_at is not None
                    and sample_at - self._moteur_body_sample_at >= self.TELEMETRY_TIMEOUT):
                self._moteur_orientation_candidate = None
            self._moteur_body_sample_at = sample_at
            shaking = self.shake_detector.still_shaking or self.robot_shaken_at is not None
            self._moteur_note_orientation(sample_at, accel is not None and not (
                held or falling or charger or stable_charger or shaking or self.self_righting.active
                or self.self_right_back))
            wheels_moving = any(abs(getattr(getattr(c, wheel, None), 'mmps', 0)) >= 1
                                for wheel in ('left_wheel_speed', 'right_wheel_speed'))
            driving = bool(flags & 0x8000 or wheels_moving or self.drive_deadline
                           or self.motion.own_body_motion(c, sample_at)
                           or sample_at < self._companion_body_until)
            if self._moteur_impact.update(sample_at, accel, self._gyro(c), held=held or was_held,
                                         falling=falling or was_falling, shaking=shaking, driving=driving):
                self._moteur_receive('impact')
        if held or falling or self.robot_shaken_at is not None:
            self._cancel_escape()
        if held:
            self.escape.blocked = False
        for kind, onset in (('fall', falling and not was_falling), ('pickup', held and not was_held),
                            ('cliff', cliff and not was_cliff and not held and not charger)):
            if onset:
                if kind == 'fall':
                    # A real fall ends the held shake expression at once.
                    self._release_shake_face()
                self._moteur_receive(kind)
        grounded = not held and not falling
        # Wait out uncertain charger contact without losing a real release edge.
        self._moteur_put_down = grounded and (self._moteur_put_down or was_held or was_falling)
        charger_landing = stable_charger and not was_charger
        put_down = self._moteur_put_down and (not charger or stable_charger)
        if grounded and (put_down or charger_landing):
            self._moteur_put_down = False
            if now >= self._moteur_landing_due:
                self._moteur_landing_due = now + self.MOTEUR_LANDING_INTERVAL_S
                situation = 'placed_on_charger' if charger and stable_charger else 'put_down'
                if situation == 'put_down':
                    self.episode_scan_due = (now + .5, self.brain_generation)
                self._moteur_receive('landing', situation=situation)
        return falling, held, cliff, charger

    def _moteur_note_orientation(self, sample_at, eligible):
        situation = self.companion_orientation
        candidate = self._moteur_orientation_candidate
        if not eligible:
            self._moteur_orientation_candidate = None
        elif candidate is None or candidate[0] != situation:
            self._moteur_orientation_candidate = (situation, sample_at)
        elif sample_at - candidate[1] >= self.MOTEUR_ORIENTATION_SETTLE_S:
            if situation == 'upright':
                self._moteur_orientation_armed = True
            elif self._moteur_orientation_armed:
                self._moteur_orientation_armed = False
                self._moteur_receive('orientation', situation=situation)

    def _moteur_interrupt_for_controller(self, reason):
        """An explicit controller (hand, sign) takes the robot: close the
        engine's current event with a journaled reason instead of leaving it
        thinking a cancelled clip or activity is still running."""
        if self._moteur_build is not None:
            self.moteur.refuse(self._moteur_build, reason)
            self._moteur_build = None
        if self._moteur_exploration is not None:
            self._moteur_end_explore(reason)
        if self._moteur_cube is not None:
            self._moteur_end_cube(reason)
        self._moteur_close_feed(reason)
        self._episode_cancel(reason, 'interrupted')
        if self.moteur.active is not None:
            self.moteur.finish(reason)

    def _moteur_hand_dispatch(self, c, now, hands):
        """Hands/signs are preserved controllers: they execute through their
        own guarded actions, they do not choose free play. Stop was already
        handled before this. True when an input was dispatched."""
        if not hands or self._shake_priority(now):
            return False
        voltage = c.battery_voltage if type(c.battery_voltage) in (int, float) else 0.0
        if 0 < voltage < self.brain.battery_critical:
            return False
        if 'colour_found' in hands:
            if now < self.companion_busy_until:
                return False
            self._companion_react('colour_found', c, now, {'couleur': hands['colour_found']})
            return True
        self._moteur_interrupt_for_controller('interrupted_by_hand')
        if 'sign' in hands:
            self._sign_action(c, now, hands['sign'])
        elif hands.get('gesture') in ('viens', 'tourne'):
            if self.companion_wheels and not c.robot_status & (0x1000 | 0x2000):
                self._hand_move(c, now, hands['gesture'])
        elif hands.get('high_five_ready'):
            self._start_high_five(c, now)
        elif 'hand_approach' in hands:
            self._hand_offer(c, now, hands['hand_approach'])
        elif hands.get('signing_noticed'):
            self._sign_attention(c, now)
        elif hands.get('signing_candidate'):
            self._sign_pause(c, now)
        else:
            return False
        return True

    def _moteur_name_dispatch(self, c, now):
        """A pending called-by-name command answers as soon as the robot is
        free and awake; it expires after NAME_VALID_S. Stop clears it."""
        if self.name_called_at is None:
            return False
        if now - self.name_called_at >= self.NAME_VALID_S:
            self.name_called_at = None
            return False
        if self._answer_name(c, now):
            self._episode_cancel('called_by_name', 'interrupted')
            self.name_called_at = None
            return True
        return False

    def _moteur_relocalisation_blocked(self, c, now):
        """An owner automatic relocalisation must not halt or cancel."""
        return bool(
            self._moteur_activity_busy(now)          # navigation/program/game/leases/hands/docking/...
            or self.moteur.active is not None or self._moteur_build is not None
            # A reserved exploration/cube has not moved yet and yields below;
            # an admitted one is a moving owner.
            or self._moteur_exploration is not None and self._moteur_exploration.state != 'reserved'
            or self._moteur_cube is not None and self._moteur_cube.state != 'reserved'
            or self._moteur_feed is not None or self._episode_live()
            or self.enrolling or self.hand_enrollment
            or now < self.companion_resume_after     # manual/interface control just used
            or self._moteur_media_busy(now, c))      # a clip/audio is playing or reserved

    def _moteur_cube_moves(self, now):
        """Cube movement is one engine event, always.

        No direct reaction bypass: the engine arbitrates rank, cooldown and
        shake priority (a shake outranks cube_moved and ordinary events wait
        out shake/groggy). A move owned by a game, cube play, game
        preparation or the feed window is that owner's input, not a
        companion event, and is dropped rather than replayed stale.
        """
        for ident, deadline in list(self.cube_pending_moves.items()):
            if now < deadline:
                continue
            self.cube_pending_moves.pop(ident, None)
            if (self.game.active or self._preparing_game() or self.cube_play is not None
                    or self._moteur_feed is not None):
                continue
            taken = self.world_taken or {}
            reaction = 'cube_again' if taken.get('count', 0) >= 2 else 'cube'
            self.brain.reason = _('Cube handled')
            self._moteur_receive('cube_moved', source=ident, situation=reaction)

    def _moteur_cube_search_tick(self, c, now):
        """Look for a moved cube once its engine reaction has played whole.

        Starting the search at admission would cut the reaction clip and
        block the event behind the search; sequential is the only order that
        keeps both. The search is a head-only reacquisition episode (FP2): the
        radio hint asks for a look, it never authorizes driving.
        """
        due = self._moteur_cube_search_due
        if due is None or now < due[0]:
            return
        if due[1] != self.brain_generation or now > due[0] + 15:
            self._moteur_cube_search_due = None
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
        target = due[2]
        if target is not None and self._episode_cube_ident(target) is None:
            # The moved cube disconnected while its reaction played: no search.
            self._moteur_cube_search_due = None
            self._event(f'episode reacquire_cube refused (target_disconnected:{target})', category='robot.engine')
            return
        cube_recent = bool(self.cube_seen and 0 <= now - self.cube_seen['at'] < 8
                           and (target is None or self._marker_cube(self.cube_seen['name']) == target))
        camera_off = not self.camera_enabled and self.camera_paused_until is None   # a duty-cycle pause wakes
        if (camera_off or flags & 0x3000
                or cube_recent or self.cube_search is not None):
            self._moteur_cube_search_due = None
            return
        if (self.motion.stop_latched or self.game.active or self._preparing_game()
                or self.cube_play is not None or self._moteur_feed is not None
                or self.moteur.active is not None or self._moteur_build is not None
                or self._episode_live()
                or self._shake_priority(now) or self._moteur_activity_busy(now)
                or self._moteur_media_busy(now, c)):
            return   # another owner first; retry until the deadline above
        self._moteur_cube_search_due = None
        self._episode_start_search(c, now, 'cube_moved', target=target)

    def _moteur_world_dispatch(self, c, now):
        """Explicit world/cube controllers: discovery, notice, cube shake/move,
        relocalisation. These facts are session-owned; the engine arbitrates
        free play, it does not invent or drop them. Returns True when this
        tick is consumed."""
        # Discovery deferred by memory opening/closed memory completes here.
        for conn in list(self.cube_connections.values()):
            name = self._cube_name(conn.get('type'))
            if name:
                self._discover_cube(name)
        relocalising = bool(self.charger_search and self.charger_search.get('relocalise'))
        if relocalising and self.poked_at and now - self.poked_at < 1.0:
            self._finish_charger_search('stopped', _('Interrupted by an interaction'))
            self._companion_react('poked', c, now)
            return True
        if self.cube_play is None and not self.game.active:
            if self.cube_shaken_at is not None and now - self.cube_shaken_at < 8:
                self.cube_shaken_at = None
                self.brain.reason = _('The cube was shaken')
                self._episode_cancel('cube_shaken', 'interrupted')
                self._companion_react('cube_startle', c, now)
                return True
            # A greeting or an engine event already queued/active wins this
            # tick; discovery/notice/move facts stay queued for the next one.
            if (self.moteur.pending or self.moteur.active is not None or self._face_in_view(now)
                    or self._episode_live()):
                return False
            if self.cube_discoveries:
                self.cube_discoveries.popleft()
                self.brain.reason = _("I'm discovering this cube for the first time")
                self._companion_react('cube_discovery', c, now)
                return True
            if self.world_changes and now >= self._moteur_notice_next:
                phrase = self.world_changes.popleft()
                self._moteur_notice_next = now + 30.0
                self.brain.reason = phrase
                self._companion_react('notice', c, now)
                return True
        # Frame lost after a pickup: look for the charger to relocalise.
        # Automatic relocalisation owns nothing yet: _start_charger_search
        # halts motion and cancels animation, so it must never preempt an
        # explicit owner (navigation, program, game, manual/interface or
        # sequence motion lease, hands, docking, charger exit, ...) or a
        # started engine event. It simply retries on a later tick; the
        # lost-frame state persists until then.
        # It also waits for the calm its search requires (the search would stop
        # at once otherwise), and retries are spaced: never a start/stop loop
        # at the tick rate (simulator, 2026-12-18).
        if (self.companion_wheels and self.charger_search is None
                and now >= self._moteur_relocalise_next
                and not self._moteur_relocalisation_blocked(c, now)
                and self.world.relocalisation(now)['etat'] == 'perdu'
                and not self._relocalisation_needs_calm()
                and not c.robot_status & (0x8 | 0x20 | 0x3000 | 0x4000)
                and self._turn_safe(now)):
            if self._moteur_exploration is not None:
                # Reserved, not started: end it cleanly so its later stop
                # cannot zero the relocalisation turn.
                self._moteur_end_explore('interrupted_by_relocalisation')
                self._stop_explore(_('Exploration interrupted'))
            self._moteur_relocalise_next = now + self.MOTEUR_RELOCALISE_RETRY_S
            try:
                self._start_charger_search(c, now, keep_companion=True)
            except RobotError:
                return False
            if self.charger_search is not None:
                self.charger_search['relocalise'] = True
                self.world.start_relocalisation()
                return True
        return False

    def _moteur_tick(self, now):
        engine, c = self.moteur, self.client
        link = bool(c and self.phase == 'connected' and c.conn.state == c.conn.CONNECTED
                    and self.state_at is not None and now - self.state_at < self.TELEMETRY_TIMEOUT)
        engine.needs.update(link)
        if not link or not c.robot_status & 0x2000:
            self._moteur_charge_due = None
        elif self._moteur_charge_due is None:
            self._moteur_charge_due = now + self.MOTEUR_CHARGE_INTERVAL_S
        elif now >= self._moteur_charge_due:
            engine.needs.replenish('charging')
            self._moteur_charge_due = now + self.MOTEUR_CHARGE_INTERVAL_S
        self._episode_sync_generation()
        if not link or self.lifecycle != 'awake' or self.motion.stop_latched:
            self._cancel_moteur('stop' if self.motion.stop_latched else 'companion_unavailable')
            self._world_changes_tick()
            return
        if not self.brain.enabled:
            self._cancel_moteur('companion_off')
            self._world_changes_tick()
            return

        hands = self._hand_brain_inputs(now)
        self.hand_events.clear()
        if hands.get('gesture') == 'stop' or hands.get('sign') in ('STOP', 'FINI', 'stop'):
            self.command('stop', {}, _stop_source='gesture_or_sign')
            return

        owner = self._control_owner(now)
        if self._episode_live() and owner != 'companion':
            self._episode_cancel('owner_' + owner, 'interrupted')
        face = self._face_in_view(now)
        self._moteur_absorb_own_cube()
        interaction_at = max(self.cube_signal_at or 0, self.poked_at or 0, self.cube_shaken_at or 0)
        if (face and not self._moteur_face_present) or interaction_at > self._moteur_interaction_at:
            engine.interacted()
        self._moteur_face_present = face
        self._moteur_interaction_at = max(interaction_at, self._moteur_interaction_at)
        self._memory_presence(face, now)
        self._mood_presence(face, now)
        self._world_changes_tick()
        self._cube_gesture_stream_tick()
        consumed = self._moteur_world_dispatch(c, now)
        self._moteur_cube_moves(now)
        self._moteur_cube_search_tick(c, now)
        if consumed:
            return

        falling, held, cliff, charger = self._moteur_body(c, now)
        if self.robot_shaken_at is not None:
            shake = engine.receive('shake', grade=self.shake_detector.grade)
            self.robot_shaken_at = None
            self._moteur_shake_next = now + shake.cooldown
            self._moteur_shake_repeats = 0
        elif (not falling and not charger and self.shake_detector.still_shaking
              and self.shake_detector.shaking_now and now >= self._moteur_shake_next
              and self._moteur_shake_repeats < 2):
            shake = engine.receive('shake', grade=self.shake_detector.grade)
            self._moteur_shake_repeats += 1
            self._moteur_shake_next = now + shake.cooldown
        if not held and not falling and self.shake_detector.ended and engine.groggy:
            engine.recover()
        face_key = ('face', None)
        face_due = max(self._moteur_face_due, engine.cooldowns.get(face_key, -math.inf))
        peekaboo = self._episode_live('peekaboo')
        if not face and not peekaboo:
            self._moteur_face_greeted = False
        if (face and not self._moteur_face_greeted and now >= face_due and not peekaboo
                and not any(event.kind == 'face' for event in engine.pending)
                and (self._moteur_build is None or self._moteur_build.kind != 'face')):
            situation = 'face'
            if self.first_face_pending:
                situation = 'first_face'
            elif self.reunion:
                known = (self.face_name and now - self.face_time < 2
                         and self._person(self.face_name) in self.reunion['people'])
                situation = 'reunion_known' if known else 'reunion'
            self._moteur_face_due = now + 5
            greeting = engine.receive('face', situation=situation)
            self._moteur_face_greeted = greeting.state == 'pending'
            # The greeting turns the body toward the face (gaze controller
            # keeps its own charger/edge/settle guards).
            self.face_follow_until = now + 3.0

        moods = self.humeurs.values()
        engine.mood.emotion_types['Happy'].set(moods['envie_de_jouer'])
        engine.mood.emotion_types['Confident'].set(moods['confiance'])
        explore = self._moteur_exploration
        if explore is not None and explore.state == 'reserved' and now >= explore.expires:
            self._moteur_end_explore('exploration_not_started')
            engine.outcome(False)
            self._stop_explore(_('Exploration interrupted'))

        if self._moteur_build is not None and now >= self._moteur_build.expires:
            engine.transition(self._moteur_build, 'expired', 'build_deadline')
            self._moteur_build = None
        raw_media_busy = self._moteur_media_busy(now, c)
        media_busy = self._moteur_media_blocks_scheduling(now, raw_media_busy)
        active = engine.active
        if media_busy and active is not None and active.media_deadline is not None:
            if now >= active.media_deadline:
                engine.finish('watchdog/media_busy_timeout')
                self._moteur_media_timed_out = True
                media_busy = False
            else:
                active.ends = min(active.media_deadline, max(active.ends, now + .1))
        engine.advance()
        if not raw_media_busy and not self.shake_detector.still_shaking:
            self._release_shake_face()
        if self._moteur_hand_dispatch(c, now, hands):
            return
        if self._moteur_name_dispatch(c, now):
            return

        if (self._moteur_cube is not None and self._moteur_cube.state == 'reserved'
                and now >= self._moteur_cube.expires):
            self._moteur_end_cube('cube_motion_not_started')
            self._stop_cube_play(_('Cube game interrupted'))

        blocked = self._moteur_activity_busy(now)
        ordinary_blocked = (held or falling or cliff or self.companion_orientation != 'upright'
                            or self.shake_detector.still_shaking or now < self._shake_hold_until
                            or self.enrolling)
        if not blocked and not ordinary_blocked and not media_busy and self._moteur_build is None:
            self._connect_available_cube(c, now)
        exploration_blocked = (charger or self.escape.blocked or not self.companion_explore or self.cube_carried
                               or 0 < c.battery_voltage < self.low_battery_voltage)

        cube_fresh = bool(self.cube_seen and 0 <= now - self.cube_seen['at'] <= 8)
        cube_game, cube_games = None, ()
        if (cube_fresh and self.companion_wheels and self.companion_explore and not self.cube_carried
                and not charger and not ordinary_blocked
                and not self.escape.blocked and not 0 < c.battery_voltage < self.low_battery_voltage):
            cube_games = tuple(game for game in ('carry', 'roll')
                               if self.stage_behavior is None or game in self.stage_behavior.unlocked_games)
            preferred = 'roll' if self.cube_play_last_game == 'carry' else 'carry'
            if cube_games:
                cube_game = preferred if preferred in cube_games else cube_games[0]
        # Pyramid/gather availability: only cubes localized by the camera within the freshness window.
        cube_ok = (self.companion_wheels and self.companion_explore and not self.cube_carried and not charger
                   and not ordinary_blocked and not self.escape.blocked
                   and not 0 < c.battery_voltage < self.low_battery_voltage)
        localized = self._moteur_localized_cubes(now) if cube_ok else []
        hiking_ok = bool(self.companion_wheels and not exploration_blocked)
        ready_feed = bool(self.cube_connections)
        urgent_pending = any(engine.can_interrupt(event) for event in engine.pending)
        if self._moteur_feed is not None:
            if blocked or (ordinary_blocked and not urgent_pending):
                self._moteur_close_feed('feed_activity_interrupted')
            elif not urgent_pending:
                self._moteur_feed_tick(now)

        hard_blocked = self._moteur_activity_busy(now, interruptible=True)
        hard_blocked_no_cube = self._moteur_activity_busy(now, interruptible=True, exclude_cube=True)

        def ready(event):
            urgent = event.rank >= 65
            episode = self.episodes.current
            if (episode is not None and event.episode != episode.token and not urgent
                    and event.rank <= episode.data.get('rank', self.EPISODE_CUE_RANK)
                    and event.kind != 'face'):
                return False
            preempt_cube = self._moteur_cube is not None and engine.can_interrupt(event)
            if (hard_blocked_no_cube if preempt_cube else hard_blocked if urgent else blocked):
                return False
            if media_busy and not engine.can_preempt(event) or self._moteur_face_missing(event, now):
                return False
            if event.kind == 'groggy' and (held or falling or cliff or self.shake_detector.still_shaking):
                return False
            if event.situation in LANDINGS and (held or falling or cliff or c.robot_status & LANDING_FLAGS):
                return False
            if self._moteur_contact_blocked(event, c, now):
                return False
            if event.kind == 'shake' and falling:
                return False
            if event.kind == 'pickup' and not held:
                return False
            # A 10 s expiry must not replay a cliff/fall once it is over.
            if event.kind == 'cliff' and not cliff:
                return False
            if event.kind == 'fall' and not (falling or held):
                return False
            if self._moteur_build is not None and event.rank <= self._moteur_build.rank:
                return False
            if event.kind == 'needs_request' and not engine.need_request_valid(event):
                return False
            if event.kind == 'feed_request' and not (ready_feed and engine.feeding_needed()):
                return False
            if event.family == 'cube_play' and event.situation not in cube_games:
                return False
            if event.family in ('exploration', 'hiking') and exploration_blocked:
                return False
            if event.family in ('pyramid', 'gather') and len(localized) < (3 if event.family == 'pyramid' else 2):
                return False
            return event.rank >= 65 or not ordinary_blocked

        if engine.face_waiting() and not self._moteur_face_recent(now):
            # Explicit, fast refusal instead of a silent 35 s expiry.
            engine.drop('face', 'face_lost')
        from ..engine.policy import BACKGROUND_KINDS

        engine.set_charger(charger)
        build = self._moteur_build
        if charger and build is not None and not engine.charger_eligible(build):
            # Reserved before docking, not started: calm mode refuses it.
            engine.transition(build, 'refused', engine.charger_refusal(build))
            self._moteur_build = build = None
        # A greeting preempts a background clip that is still being built
        # (reserved, not started); a started clip always plays whole.
        preempt_build = build is not None and build.kind in BACKGROUND_KINDS and engine.face_waiting()
        busy = (media_busy or build is not None and not preempt_build
                or self._moteur_exploration is not None or self._moteur_cube is not None)
        # Episode deadlines run even while media is busy; a live episode owns
        # the next step, so no unrelated background proposal meanwhile.
        self._episode_tick(c, now, unsafe=bool(held or falling or cliff),
                           free=not (blocked or ordinary_blocked or busy or engine.active is not None))
        if not blocked and not ordinary_blocked and not busy and not self._episode_live():
            unavailable = set()
            if exploration_blocked and self.companion_wheels:
                unavailable.add('exploration')
            if not (cube_fresh or ready_feed or self._episode_cube_hint(now)):
                unavailable.add('objects')
            engine.background(face, cube_fresh or ready_feed, cube_game=cube_game,
                              face_stable=self.episode_face_streak.stable(now),
                              feed_cube=ready_feed, exploration_wheels=self.companion_wheels,
                              localized_cubes=len(localized), hiking=hiking_ok, on_charger=charger,
                              cube_seen_fresh=self._moteur_cube_inspect_fresh(now),
                              unavailable=unavailable)
        event = engine.reserve(wheels=self.companion_wheels, busy=busy, ready=ready)
        if event is None:
            return
        live = self.episodes.current
        if live is not None and live.live and event.episode != live.token:
            # One owner: an unrelated reaction ends the episode before it plays.
            self._episode_cancel('interrupted_by_' + event.kind, 'interrupted')
        if event.episode is None:
            if event.kind == 'peekaboo' and not self._episode_begin_peekaboo(event, now):
                return
            if event.kind == 'fist_bump' and not self._episode_begin_fist_bump(event, now):
                return
        if self._moteur_inspect_stale(event, now):
            # Queued with a fresh sighting that has since expired: look for
            # the cube instead of inspecting nothing.
            engine.retarget(event, 'look_for_cube', 'cube_not_fresh:look_for_cube')
        build = self._moteur_build
        if build is not None:
            engine.refuse(build, 'superseded_by_' + event.kind)
            self._moteur_build = None
        if self._moteur_exploration is not None:
            self._moteur_end_explore('interrupted_by_' + event.kind)
            self._stop_explore(_('Exploration interrupted'))
        self._moteur_close_feed('interrupted_by_' + event.kind)
        if self._moteur_cube is not None:
            self._moteur_end_cube('interrupted_by_' + event.kind)
            self._stop_cube_play(_('Cube game interrupted'))
        if event.rank >= 65:
            # Soft owners yield the head and wheels to the reaction.
            if self.searching:
                self._stop_search(_('Interrupted by a physical reaction'))
            self._stop_following()
            self.face_follow_until = self.object_follow_until = 0.0
            if self.explore is not None and self._moteur_exploration is None:
                self._stop_explore(_('Exploration interrupted'))
        if event.family == 'cube_play':
            self._moteur_start_cube(event, c, now)
            return
        if event.family in ('pyramid', 'gather'):
            self._moteur_refuse_cube_activity(event, localized, now)
            return
        if event.situation == 'look_for_cube':
            self._moteur_look_for_cube(event, c, now)
            return
        if event.wheels:
            try:
                if event.family == 'hiking':
                    from ..engine.policy import FAMILIES

                    self._start_explore(c, now, duration=FAMILIES['hiking'][3],
                                        look_back_s=self.MOTEUR_HIKING_LOOK_BACK_S)
                else:
                    self._start_explore(c, now)
            except (ValueError, RobotError):
                engine.refuse(event, 'exploration_unavailable')
                engine.outcome(False)
            else:
                self._moteur_exploration = event
            return
        self._moteur_build = event
        if event.rank >= 65 and event.situation in self.FAST_REACTIONS:
            self._moteur_play(event, c, self.brain_generation, False)
        else:
            try:
                threading.Thread(target=self._moteur_play, args=(event, c, self.brain_generation, True),
                                 daemon=True, name='moteur-reaction').start()
            except RuntimeError:
                self._moteur_build = None
                engine.refuse(event, 'playback_worker_unavailable')

    def _moteur_media_busy(self, now, client):
        media = getattr(client, 'anim_controller', None)
        queue = getattr(media, 'queue', None)
        return (self.reactions.building[self.brain_generation] > 0
                or now < self.companion_busy_until or queue is not None and not queue.is_empty()
                or self.motion.speaking(client)
                or any(getattr(media, key, False)
                       for key in ('playing_animation', 'streaming_animation', 'playing_audio')))

    def _moteur_media_blocks_scheduling(self, now, busy):
        if not busy:
            self._moteur_media_busy_since = None
            self._moteur_media_timed_out = False
            return False
        if self._moteur_media_timed_out:
            return False
        if self.moteur.active is not None:
            self._moteur_media_busy_since = None
            return True
        if self._moteur_media_busy_since is None:
            self._moteur_media_busy_since = now
        if now - self._moteur_media_busy_since >= self.MOTEUR_IDLE_MEDIA_TIMEOUT_S:
            self._event('watchdog/media_busy_timeout (no active event)', category='robot.engine')
            self._moteur_media_timed_out = True
            return False
        return True

    def _moteur_play(self, event, client, generation, use_catalog):
        engine = self.moteur
        situation = event.situation
        member = None

        def admit():
            ends = self.companion_busy_until
            if event.hold:
                ends = max(ends, time.monotonic() + event.hold)
            engine.admit(event, ends, member, media_grace=self.MOTEUR_MEDIA_GRACE_S)
            self._moteur_build = None
            self._episode_event_admitted(event, ends)
            if event.kind == 'feed_request':
                self._moteur_open_feed(event, time.monotonic())
            if event.kind == 'landing' and situation == 'put_down' and self.episode_scan_due is not None:
                self.episode_scan_due = (max(ends, time.monotonic()) + .5, generation)
            if event.kind == 'cube_moved':
                ident = event.key[1]
                target = self._cube_name(self.cube_connections.get(ident, {}).get('type'))
                self._moteur_cube_search_due = (ends, generation, target)
            if situation in GROGGY_MOODS:
                # One mood hit per grogginess episode window: repeated
                # aftermaths must not drive calm to the floor (2026-12-18).
                at = time.monotonic()
                if at - self._moteur_groggy_mood_at >= self.MOTEUR_GROGGY_MOOD_SPACING_S:
                    self._moteur_groggy_mood_at = at
                    self._mood_event(GROGGY_MOODS[situation], apply_needs=False)
            if situation in self.MOTEUR_LIFE_REACTIONS:
                self._life_met(situation)

        retry = False
        try:
            reaction = REACTIONS[situation]
            name = reaction.sequence or reaction.fallback
            if use_catalog and reaction.triggers and (
                    event.kind not in ('fallback', 'groggy', 'frustration') or situation == 'bored'):
                triggers = {'fist_bump': ('FistBumpRequestOnce',), 'hiccup': ('Hiccup',)}.get(
                    event.kind, reaction.triggers)
                library = self._trigger_lib()
                if library is not None:
                    head = getattr(getattr(client, 'head_angle', None), 'radians', None)
                    members = library.members(triggers)
                    with self.lock:
                        member = engine.variants.choose(members, engine.mood.simple_mood(), head)
                    if member:
                        name = member.name
            # The fist bump is a stationary expression: no lift is presented
            # until a validated adapter exists (FP3).
            still = (event.kind in ('fall', 'cliff', 'orientation', 'impact', 'fist_bump')
                     or event.kind == 'episode_cue' and situation != 'peekaboo'
                     or bool(client.robot_status & 8)
                     or not self._turn_safe(time.monotonic()))
            played = self._try_play_companion_clip(
                name, None, generation, client, event.rank >= 65, situation, still=still,
                words=event.words, original_event=event, on_admitted=admit)
            retry = played is _RETRY_LANDING
            code = getattr(played, 'code', None)
            reason = 'motion_gate:' + code if code else 'playback_unavailable'
        except Exception as exc:
            reason = 'playback_error:' + type(exc).__name__
        with self.lock:
            if event is not self._moteur_build:
                if event.episode is not None and event.admitted_at is None:
                    self._episode_event_current(event, time.monotonic())
                return
            self._moteur_build = None
            if retry and event.episode is not None:
                engine.refuse(event, 'temporarily_blocked')
                self._episode_event_refused(event, 'temporarily_blocked')
            elif retry:
                now = time.monotonic()
                engine.requeue(event, 'cube_not_fresh' if self._moteur_inspect_stale(event, now)
                               else 'on_charger' if self._moteur_charger_ineligible(event, client, now)
                               else 'temporarily_blocked')
            else:
                engine.refuse(event, reason)
                self._episode_event_refused(event, reason)
