"""The companion brain loop: observations, brain tick and intentions.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import threading
import time
from ..brain import Observation
from ..moods import MOODS
from .. import expression
from .. import i18n
from ..i18n import _
from ..navigation import charger_frame
from .common import RobotError


class BrainLoopMixin:
    """The companion brain loop: observations, brain tick and intentions."""

    def _init_brain_loop_state(self):
        self.cube_missing_since = None
        self.cube_missing_call = -math.inf
        self.name_called_at = None
        self.positive_social = {}          # person label -> last praise/shared-game time
        self.intentions = set()
        self._goals = {}
        self._goal_lock = threading.Lock()
        self.night_rest_return = None
        self.last_brain_state = 'off'
        self.brain_generation = 0
        self.learning_generation = 0       # bumped by every erasure: an outcome of an earlier one is not learned
        self._learning_warned = False

    # Controller slots, not brain states: a reaction may accompany a search,
    # and returning home can cross several controllers without a new goal.
    GOAL_CONTROLLERS = {
        'search': ('searching', 'face_found'),
        'explore': ('explore', 'exploration_finished'),
        'look_for_cube': ('cube_search', 'cube_found'),
        'play_cube': ('cube_play', 'game_won'),
        'discover_body': ('learning_trial', 'trial_measured'),
        'relocalise': ('charger_search', 'charger_located'),
        'leave_charger': ('charger_exit', 'charger_left'),
        'sleep': ('sleep', 'asleep'),
        'high_five': ('high_five', 'contact'),
        'hand_move': ('hand_move_until', 'movement_window_elapsed'),
        'back_away': ('drive_deadline', 'movement_window_elapsed'),
        'track_face': ('face_follow_until', 'face_in_view'),
        'turn_to_face': ('face_follow_until', 'face_in_view'),
        **dict.fromkeys(('find_charger', 'rest_on_charger', 'recharge'), ('home', 'on_charger')),
    }

    def _begin_goal(self, action, obs, *, suppressed=False):
        kind = action[0]
        if kind in ('consume_whim', 'halt', 'hand_stop', 'stop_search', 'stop_relocalise'):
            return None
        slot, prediction = self.GOAL_CONTROLLERS.get(kind, (kind, 'dispatched'))
        data = {'started_at': time.monotonic(), 'goal': kind, 'predicted': prediction,
                '_learning': self.learning_generation,
                'context': {'face': obs.face, 'cube_seen_recently': obs.cube_seen,
                            'cube_taken': obs.cube_taken, 'cliff': obs.cliff,
                            'on_charger': obs.on_charger, 'charger_known': obs.charger_known}}
        choice = self.brain.goal_choice
        if choice and choice.goal == kind:
            data['_choice'] = choice
        bandit = self.brain.bandit
        if bandit and bandit.curiosity and (data.get('_choice') or kind in ('look_for_cube', 'play_cube')):
            data['curiosity'] = bandit.curiosity.predict(obs, kind, data.get('_choice'))
        if kind == 'react':
            data['reaction'] = action[1]  # never the words, which may contain names
        if suppressed:
            # A skipped request must leave any live controller in this slot alone.
            self._record_goal(data, 'failed', 'suppressed')
            return None
        self._end_goal(slot, 'stopped', 'replaced')
        with self._goal_lock:
            self._goals[slot] = data
        return slot

    def _end_goal(self, slot, state, cause):
        # Claim before enqueueing. Later cleanup (including Stop) is a no-op.
        with self._goal_lock:
            data = self._goals.pop(slot, None)
        if data is None:
            return
        if 'revocation' in data:
            state, cause = 'stopped', data.pop('revocation')
        self._record_goal(data, state, cause)

    def _record_goal(self, data, state, cause):
        data['duration_s'] = time.monotonic() - data.pop('started_at')
        status = {'completed': 'success', 'failed': 'failed', 'stopped': 'interrupted'}[state]
        data.update(status=status, cause=cause, observed=cause if state == 'completed' else state)
        choice = data.pop('_choice', None)
        generation = data.pop('_learning', None)
        with self.lock:
            # An erasure that ran since this goal began has already emptied the policy and its memory: what this
            # goal learned belongs to the erased life and must neither repopulate nor be written back.
            if generation == self.learning_generation:
                if (self.brain.alive and data['goal'] in ('look_for_cube', 'play_cube', 'explore')
                        and status in ('success', 'failed') and cause != 'suppressed'):
                    self.brain.freeplay.outcome(time.monotonic(), data['goal'], status == 'success')
                if choice and self.brain.bandit is not None:
                    self.brain.bandit.observe(choice, status, cause)
                if 'curiosity' in data and self.brain.bandit and self.brain.bandit.curiosity:
                    self.brain.bandit.curiosity.observe(data)
                self._save_companion_learning()
        try:
            self._remember('objectif_termine', data=data)
        except Exception:
            # An unavailable outcome store cannot prevent controller cleanup.
            pass

    def _save_companion_learning(self):
        """Persist the opt-in bandit and curiosity state in the robot's memory (docs/specs/natural-behavior.md 4.5-4.6).

        Best effort and never on the motion path: the write is queued, and a failure only loses the learning."""
        bandit = self.brain.bandit
        if bandit is None or not self.memoire.is_open or self.life_paused:
            return
        try:
            self.memoire.save_companion_learning(bandit.export(), bandit.owned_prefixes)
        except Exception:
            # Never on the motion path, but never silent either: say it once per session.
            if not self._learning_warned:
                self._learning_warned = True
                self._event(_('Learning could not be saved: Cozmo will forget it at the next connection'))

    def _restore_companion_learning(self, *, erased=False):
        """Load the stored state, or start from nothing (Phase 0 scoring) when there is none or it cannot be trusted."""
        bandit = self.brain.bandit
        if bandit is None:
            return
        items = None
        if self.memoire.is_open and not erased:
            try:
                items = self.memoire.load_companion_learning()
            except Exception:
                items = None
        bandit.restore(items)
        self.brain.goal_choice = None

    def _interrupt_goals(self, cause):
        for slot in list(self._goals):
            self._end_goal(slot, 'stopped', cause)

    def _goal_motion_event(self, entry):
        # The gate monitor may own the gate lock. Never acquire the session
        # lock or write memory here. The session consumes the first cause.
        code = entry['stopped_by']
        if code == 'stop_latched':
            code = 'stop'
        if not entry.get('revoked') or code == 'finished':
            return
        # Wheel replacement can expire the previous command normally. The
        # learner also accepts a duration/budget limit at measurement time.
        if entry.get('origin') == 'compagnon' and code == 'lease_expired':
            return
        if entry.get('origin') == 'apprentissage' and code in ('duration_limit', 'learning_budget'):
            return
        with self._goal_lock:
            for slot, data in self._goals.items():
                origin = 'apprentissage' if slot == 'learning_trial' else 'compagnon'
                if entry.get('origin') == origin and data['predicted'] != 'dispatched' and slot != 'sleep':
                    data.setdefault('revocation', code)

    def _goal_tick(self, now):
        with self._goal_lock:
            revoked = [slot for slot, data in self._goals.items() if 'revocation' in data]
        for slot in revoked:
            self._end_goal(slot, 'stopped', 'revoked')
        if 'face_follow_until' in self._goals and now >= self.face_follow_until:
            seen = self._face_in_view(now)
            self._end_goal('face_follow_until', 'completed' if seen else 'failed',
                           'face_in_view' if seen else 'face_lost')
        if 'drive_deadline' in self._goals and not self.drive_deadline:
            self._end_goal('drive_deadline', 'stopped', 'drive_cancelled')

    def _brain_observation(self, c, now):
        from ..reactions import orientation
        self._cube_gesture_stream_tick()
        for ident, deadline in list(self.cube_pending_moves.items()):
            if now >= deadline:
                self.cube_pending_moves.pop(ident, None)
                if self.cube_shaken_at is None or now - self.cube_shaken_at >= self.CUBE_SHAKE_GRACE_S:
                    self.cube_signal_at = now
        link_ok = (self.phase == 'connected' and c.conn.state == c.conn.CONNECTED
                   and self.state_at is not None and now - self.state_at < self.TELEMETRY_TIMEOUT)
        flags = self._edge_flags(c)
        head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
        body_accel = self._accel(c)
        # Dynamic acceleration during a shake is not a reliable gravity direction.
        if not self.shake_detector.latched:
            self.companion_orientation = orientation(body_accel, math.degrees(head),
                                                     getattr(getattr(c, 'pose_pitch', None), 'radians', None),
                                                     self.companion_orientation)
        on_charger = bool(flags & (0x1000 | 0x2000))
        home = self._valid_home()
        charger_known = False
        if home is not None and not on_charger:
            pose = self._navigation_pose()
            charger_known = pose is not None and charger_frame((pose.x_mm, pose.y_mm), home)[0] >= 40
        voltage = getattr(c, 'battery_voltage', 0.0)
        face = self._face_in_view(now)
        behavior, phase = self.stage_behavior, self.day_phase
        night_id = self._night_id()
        moods = self.humeurs.values()
        moods['confiance'] = min(1.0, moods['confiance'] + self.besoins.confidence())
        # Candidates do not spend a budget: only a consume_whim action commits one.
        whim_available = self.besoins.whim_available(now)
        whims = {}
        for cube in self.cube_connections.values():
            if name := self._cube_name(cube['type']):
                self._discover_cube(name)
        self._world_changes_tick()
        games = behavior.unlocked_games if behavior else None
        if behavior:
            games = tuple(dict.fromkeys(g for g in games + self.SOCIAL_GAMES_BY_STAGE[behavior.stage]
                                        if g not in ('cache_cache', 'suite_couleurs', 'reveille_moi')))
        if whim_available:
            for activity in ('play_cube', 'look_for_cube', 'explore', 'search'):
                whim = self.besoins.whim(activity, moods, now=now, person_present=face, commit=False, maintenance_advisory=True)
                if whim:
                    whims[activity] = whim.to_dict()
        if self.name_called_at is not None and now - self.name_called_at >= self.NAME_VALID_S:
            self.name_called_at = None
        return Observation(
            now=now, link_ok=link_ok,
            body_discovery_ready=(self.learning_mode is None and not self.motion.stop_latched
                                  and now >= self.learning_next_at
                                  and (self.learning_budget is None or self.learning_budget.reason(now, duration_s=1.5) is None)
                                  and any(self.learning.body.model(a)['essais'] < 4 for a in ('head', 'lift'))),
            **self._hand_brain_inputs(now),
            camera_ok=bool(self.vision and self.camera_enabled and self.face_time and now - self.face_time < 2),
            robot_shaken=self.robot_shaken_at is not None,
            robot_still_shaking=self.shake_detector.still_shaking,
            robot_shaking_now=self.shake_detector.shaking_now,
            groggy_pending=self._groggy_pending(),
            robot_shake_ended=self.shake_detector.ended,
            robot_shake_strength=self.shake_detector.score,
            free_fall=(body_accel is not None and sum(a * a for a in body_accel) < 4000.0 ** 2),
            shake_count=sum(now - at <= 20 for at in self.robot_shake_times),
            picked_up=bool(flags & 0x8), falling=bool(flags & 0x20), cliff=bool(flags & 0x4000),
            orientation=self.companion_orientation, on_charger=on_charger,
            battery_voltage=voltage if type(voltage) in (int, float) else 0.0,
            poked=bool(self.poked_at and now - self.poked_at < 1.0),
            touch_count=sum(now - at <= self.brain.TOUCH_WINDOW_S for at in self.touch_times),
            called_by_name=self.name_called_at is not None and now - self.name_called_at < self.NAME_VALID_S,
            positive_social_at=max((self.positive_social[label] for label in self._labels_in_view(now)
                                    if label in self.positive_social), default=None) if face else None,
            cube_tapped=bool(self.cube_signal_at and now - self.cube_signal_at < 1.0),
            cube_shaken=self.cube_shaken_at is not None and now - self.cube_shaken_at < 8,
            cube_discovered=bool(self.cube_discoveries),
            world_change=self.world_changes[0] if self.world_changes else '',
            frame_lost=self.world.relocalisation(now)['etat'] == 'perdu',
            frame_loss_id=self.world.frame_loss_id,
            connected_cube=bool(self.cube_connections), connected_cube_count=len(self.cube_connections),
            curiosity_blocked=(self.motion.stop_latched or self.cliff_retreat is not None or self.life_paused),
            face=face,
            face_close=bool(self.face_close_at and now - self.face_close_at < 1.0),
            # Kept 8 s: a reaction playing when the cube shows up must not make it forgotten.
            cube_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 8 and self.cube_seen['distance'] < 600),
            cube_playing=self.game.active or self.cube_play is not None or self.cube_search is not None,
            cube_taken=(self.world_taken['count']
                        if self.world_taken and now - self.world_taken['at'] < self.CUBE_TAKEN_FOR else 0),
            cube_recently_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 10),
            motion=bool(self.motion_at and now - self.motion_at < 1.0),
            searching=self.searching, search_reason=self.search_reason, exploring=self.explore is not None,
            busy=(self.escape_lease is not None or self.learning_trial is not None
                  or bool(self.reactions.building[self.brain_generation]) or now < self.companion_busy_until
                  or now < self.object_follow_until), charger_known=charger_known,
            relocalising=bool(self.charger_search and self.charger_search.get('relocalise')),
            docking=self.docking is not None or self.charger_search is not None or self.pending_home is not None,
            charging=bool(flags & 0x2000), wheels_allowed=self.companion_wheels and not self.escape.blocked and self.escape_lease is None,
            rest_requested=now < self.rest_requested_until and self.besoins.values()['repos'] < self.REST_RECOVERED,
            charger_for=now - self.charger_since if self.charger_since is not None else None,
            charge_seen=self.charge_seen and self.charger_since is not None,
            charge_ended_for=(now - self.charge_ended_at if self.charge_ended_at is not None
                              and self.charger_since is not None else None),
            weak_stay=self.weak_stay,
            battery_filtered=None if on_charger else self._filtered_battery(),
            off_charger_for=None if on_charger else self._off_charger_for(now),
            can_explore=self.companion_explore and self.companion_wheels,
            can_find_charger=self.media.originals() is not None,
            mood=moods, mood_cause={name: self.humeurs.cause(name) for name in MOODS},
            activity_level=behavior.activity_level if behavior else 1.0,
            stage=behavior.stage if behavior else 'adulte',
            unlocked_games=games,
            day_energy=phase.energy_factor if phase else 1.0, day_phase=phase.phase if phase else 'journee',
            sleepy=phase.sleepy if phase else False, quiet=phase.quiet_reactions if phase else False,
            night_id=night_id, night_returned=bool(night_id and self.night_rest_return == night_id),
            needs=self.besoins.values(), availability=self.besoins.availability(), traits=self.besoins.trait_weights(),
            whims=whims, whim_available=whim_available, whim_propensity=self.besoins.whim_tendency,
            preferences={activity: self.besoins.activity_preference(activity)
                                      for activity in ('play_cube', 'look_for_cube', 'explore', 'search')},
            first_face=self.first_face_pending,
            faces=self.face_count if face else 0, known_people=self._known_people(),
            people=self._people_in_view(now, face),
            recall={label: self._familiar(label).get('recall', {}) for label in self._labels_in_view(now)} if face else {},
            reunion_days=self.reunion['days'] if self.reunion else 0.0,
            reunion_known=bool(self.reunion and self.face_name and now - self.face_time < 2
                               and self._person(self.face_name) in self.reunion['people']))

    def _face_in_view(self, now):
        return bool(self.last_face_seen_at and now - self.last_face_seen_at < 1.2)

    def _arm_game_invitation(self, game, now):
        if game in self.PLAYABLE_GAMES and not self.motion.stop_latched:
            self.game_invitation = (game, now + self.GAME_INVITATION_TAP_S)
            self._event(_('Invitation: {game}', game=i18n._(self.GAME_NAMES[game])))

    INVITATIONS = frozenset(('face_play', 'face_known_play', 'face_known_replay', 'sign_play',
                             'game_invite', 'invite_game', 'reunion', 'reunion_known'))

    def _social_reaction(self, situation, client, now, *args):
        self._companion_react(situation, client, now, *args)
        if situation in self.INVITATIONS:
            label = args[0].get('jeu') if args else None
            game = next((key for key in self.PLAYABLE_GAMES
                         if label in (self.GAME_LABELS[key], self.GAME_NAMES[key], key)), 'feu_vert')
            self._arm_game_invitation(game, now)

    def _brain_tick(self, now):
        self._retry_reactions(now)
        if self.moteur is not None:
            return self._moteur_tick(now)
        c = self.client
        if not self.brain.enabled or self.lifecycle != 'awake' or self.cube_connections:
            self.cube_missing_since = None
        elif self.cube_missing_since is None:
            self.cube_missing_since = now
        if not self.brain.enabled or c is None or self.lifecycle != 'awake':
            self._world_changes_tick()
            return
        from ..self_righting import on_back
        recovering = (self.self_right_back or self.self_righting.active
                      or on_back(self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None)))
        # The visit first: the people met are then known to the brain with their past visits.
        self._memory_presence(self._face_in_view(now), now)
        observation = self._brain_observation(c, now)
        if observation.picked_up:
            self.escape.blocked = False
        if observation.picked_up or observation.falling or observation.robot_shaken:
            self._cancel_escape()
        self._mood_presence(observation.face, now)
        if ((self.enrolling or self.hand_enrollment or self.colour_pending) and observation.link_ok and observation.orientation == 'upright'
                and not observation.picked_up and not observation.falling and not observation.robot_shaken):
            return          # learning a face: no idle reaction, game or move; physical events still count
        if (self._hand_lease_active() and observation.link_ok and not observation.robot_shaken and not observation.picked_up
                and not observation.falling and observation.orientation == 'upright'):
            self.hand_events.clear()
            return
        if (self.sign_pause_until and not observation.robot_shaken and observation.link_ok and observation.orientation == 'upright'
                and not observation.picked_up and not observation.falling
                and not observation.signing_noticed and not observation.sign
                and observation.gesture != 'stop'):
            self.hand_events.clear()
            return
        if not observation.link_ok:
            self._interrupt_goals('link_lost')
        elif observation.picked_up or observation.falling:
            self._interrupt_goals('picked_up' if observation.picked_up else 'falling')
        # One committed snapshot for all actions, even if a goal ends during step.
        try:
            history = self.memoire.recent_outcomes
        except Exception:
            history = None
        if self.brain.memory.picked_up and not observation.picked_up and not observation.falling:
            if self.motion.origin == 'secousse':
                self._end_shake_reaction()
        actions = self.brain.step(observation)
        if observation.robot_shaken and ('react', 'robot_shaken') not in actions:
            reason = 'stop' if ('hand_stop',) in actions else 'stale_telemetry' if not observation.link_ok else 'superseded'
            self._reaction_result('robot_shaken', 'refused:' + reason)
        if self.brain.alive and self.brain.freeplay.top:
            self._event(str(self.brain.freeplay.top), category='robot.freeplay')
        if recovering and self.self_righting.phase == 'help' and self.brain.enabled:
            self.brain.reason = _('Turn me over please!')
        if not self._shake_priority(now) or ('react', 'falling') in actions or not self.brain.enabled:
            self._release_shake_face()
        self.robot_shaken_at = None
        # Every input is single-use, even if the brain refuses a disallowed move.
        self.hand_events.clear()
        if self.brain.enabled and observation.link_ok and observation.orientation == 'upright' \
                and not observation.picked_up:
            self._connect_available_cube(c, now)
            if (self.cube_missing_since is not None and now - self.cube_missing_since >= 120
                    and now - self.cube_missing_call >= 600 and self.saved_cubes and not actions
                    and not (observation.busy or observation.sleepy or observation.quiet or observation.docking
                             or observation.falling or observation.cliff or self._shake_priority(now)
                             or self.game.active or self._preparing_game() or self.cube_slots.reserved)):
                self.cube_missing_call = now
                self._companion_react('cube_lost', c, now)
        if self.brain.state != self.last_brain_state:
            self.last_brain_state = self.brain.state
            self._event(self.brain.reason)
        for action in actions:
            kind = action[0]
            # Keep perception and brain memory running, but leave the recovery
            # controller's stillness window and lease free of ordinary motion.
            suppressed = recovering and kind not in ('react', 'halt', 'hand_stop', 'consume_whim')
            if (now < self.object_follow_until and kind not in self.OBJECT_FOLLOW_ACTIONS
                    and not (kind == 'react' and (action[1] in self.URGENT_REACTIONS
                                                  or action[1] in ('battery_low', 'battery_critical')))):
                suppressed = True
            slot = self._begin_goal(action, observation, suppressed=suppressed)
            if suppressed:
                if kind in ('react', 'invite_game'):
                    self._reaction_result(action[1] if kind == 'react' else kind, 'refused:superseded')
                continue
            if slot is not None:
                self.goal_journal.offer(kind, history, action[1] if kind == 'react' else None,
                                        observation.cube_taken, self.brain.goal_choice)
            if kind == 'discover_body':
                self._start_body_trial(now)
            elif kind == 'hand_stop':
                self.command('stop', {}, _stop_source='gesture_or_sign')
                return
            elif kind == 'hand_move':
                if not self._hand_move(c, now, action[1]):
                    self._end_goal(slot, 'failed', 'not_started')
            elif kind == 'hand_offer':
                self._hand_offer(c, now, action[1])
            elif kind == 'high_five':
                self._start_high_five(c, now)
            elif kind == 'sign_attention':
                self._sign_attention(c, now)
            elif kind == 'sign_pause':
                self._sign_pause(c, now)
            elif kind == 'sign_action':
                self._sign_action(c, now, action[1])
            elif kind == 'consume_whim':
                self.besoins.whim(action[1], observation.mood, now=now, person_present=observation.face, maintenance_advisory=True)
            elif kind == 'halt':
                self.brain_generation += 1
                self.autonomy = False
                self._stop_search(self.brain.reason)
                self.motion.halt(c)
            elif kind == 'stop_search':
                self._stop_search(self.brain.reason)
            elif kind == 'search':
                try:
                    self.command('search', {'enabled': True}, _user=False)
                except (ValueError, RobotError):
                    self._event(_('Search not possible for now'))
            elif kind == 'look_for_cube':
                self._start_cube_search(c, now)
            elif kind == 'play_cube':
                self._start_cube_play(c, now, autonomous=True)
            elif kind == 'invite_game':
                self._social_reaction('game_invite', c, now, {'jeu': self.GAME_LABELS[action[1]]})
            elif kind == 'stop_relocalise':
                self._finish_charger_search('stopped', _('I am staying with you; I will find my bearings later'))
            elif kind == 'relocalise':
                try:
                    self._start_charger_search(c, now, keep_companion=True)
                    self.charger_search['relocalise'] = True
                    self.world.start_relocalisation()
                except (ValueError, RobotError) as exc:
                    self._event(_('I cannot find my bearings yet: {error}', error=str(exc)))
            elif kind == 'back_away':
                if not self._back_away(c, now):
                    self._end_goal(slot, 'failed', 'not_started')
            elif kind == 'turn_to_face':
                self.face_follow_until = now + 3.0
            elif kind == 'answer_name':
                if self._answer_name(c, now):
                    self.name_called_at = None
                else:
                    self._end_goal(slot, 'failed', 'not_started')
            elif kind == 'gift_show':
                self._gift_show(c, now, action[1])
            elif kind == 'track_face':
                self.face_follow_until = now + float(action[1])
            elif kind == 'explore':
                try:
                    self._start_explore(c, now)
                    self.besoins.apply('exploration')
                    self.besoins.record_activity('explore')
                except (ValueError, RobotError) as exc:
                    self._event(str(exc))
            elif kind == 'find_charger':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot look for the charger: {error}', error=str(exc)))
            elif kind == 'rest_on_charger':
                self.night_rest_return = observation.night_id or self.night_rest_return
                try:
                    self.rest_requested_until = now + self.REST_REQUEST_MAX_S
                    self._go_home(c, now, keep_companion=True, purpose='rest')
                    self._event(self.brain.reason)
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot go back to rest: {error}', error=str(exc)))
            elif kind == 'sleep':
                self._mood_event('repos')
                self._stop_search(_('Cozmo is falling asleep on his charger'))
                self.companion_sleep_full_since = None
                self.companion_slept_at = now
                self._start_lifecycle('sleep', c)
                if self.lifecycle != 'sleeping':
                    self._end_goal(slot, 'failed', 'not_started')
                return
            elif kind == 'leave_charger':
                try:
                    self._start_charger_exit(c, now, origin='compagnon')
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot leave the charger: {error}', error=str(exc)))
            elif kind == 'recharge':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                    self._event(_('Low battery: returning to the charger'))
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot return to the charger: {error}', error=str(exc)))
            elif kind == 'react':
                self._social_reaction(action[1], c, now, *action[2:])
                if action[1] == 'cube_discovery' and self.cube_discoveries:
                    name = self.cube_discoveries.popleft()
                    if (self.companion_wheels and self.cube_seen and self._turn_safe(now)
                            and self._marker_cube(self.cube_seen['name']) == name):
                        self._start_cube_play(c, now, game='inspect')
                elif action[1] == 'cube_startle':
                    self.cube_shaken_at = None
                elif action[1] == 'notice' and self.world_changes:
                    self.world_changes.popleft()
            if slot is None:
                continue
            if kind not in self.GOAL_CONTROLLERS:
                self._end_goal(slot, 'completed', 'dispatched')
            elif slot == 'home':
                if self.pending_home is None and self.docking is None and self.charger_search is None:
                    self._end_goal(slot, 'failed', 'not_started')
            elif not getattr(self, slot):
                self._end_goal(slot, 'failed', 'not_started')

    # Physical situations interrupt a reaction in progress; others wait for it.
    URGENT_REACTIONS = frozenset({'robot_shaken', 'robot_dizzy', 'robot_annoyed', 'falling', 'picked_up', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right'})

    def _announce_intention(self, intention, client, now, phrase=None):
        """An eyes-only anticipation; wheel controllers keep their own safety checks."""
        if self._shake_priority(now):
            return
        self.intentions.add(intention)
        anticipation = expression.get_anticipation(intention)
        if self.brain.enabled and hasattr(client, 'play_anim_ppclip'):
            from pycozmo.anim import PreprocessedClip
            from pycozmo.image_encoder import ImageEncoder
            from pycozmo.protocol_encoder import DisplayImage
            from ..sequences import procedural_image
            frames = {}
            for at, shape in expression.transition_face({}, anticipation.face, duration_ms=anticipation.duration_ms):
                frames[round(at / 33) * 33] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**shape)).encode()))]
            client.enable_animations(True)
            self.motion.play_clip('compagnon', client, PreprocessedClip(frames))
        self._event(_('Intention: {what}', what=phrase or anticipation.phrase or intention))

    def _intention_tick(self, now):
        pending = self.pending_home
        if pending is None:
            return
        client, due, visual, generation = pending
        if (client is not self.client or self.phase != 'connected' or generation != self.brain_generation
                or not self.brain.enabled or not self.companion_wheels or self.lifecycle != 'awake'
                or client.conn.state != client.conn.CONNECTED or self.state_at is None
                or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE
                or self.motion.stop_latched
                or client.robot_status & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000)):
            self.pending_home = None
            self._end_goal('home', 'stopped', 'return_cancelled')
            self.intentions.discard('aller_chargeur')
            if self.home_purpose == 'rest' and not self.motion.stop_latched:
                self._set_rest_return_error(_('Return interrupted: put him down flat and check the link.'), now)
            self.home_purpose = None
            return
        if now < due:
            return
        self.pending_home = None
        try:
            self._begin_home(client, now, keep_companion=True, visual=visual)
        except (ValueError, RobotError) as exc:
            if self.home_purpose == 'rest':
                self._set_rest_return_error(str(exc), now)
                self.home_purpose = None
            self._event(str(exc))
            self._end_goal('home', 'failed', 'not_started')
            self._finish_intention('aller_chargeur', 'stopped', client)

    def _finish_intention(self, intention, state, client):
        if intention == 'aller_chargeur':
            self._end_goal('home', state, 'on_charger' if state == 'completed' else 'return_' + state)
        elif intention == 'chercher_cube':
            self._end_goal('cube_search', state, 'cube_found' if state == 'completed' else 'cube_not_found')
        if intention not in self.intentions:
            return
        self.intentions.discard(intention)
        if state not in ('completed', 'failed'):
            if intention == 'aller_chargeur':
                self.home_purpose = None
            return
        outcome = expression.get_outcome(intention, state == 'completed')
        already_reacted = state == 'completed' and (
            intention == 'aller_chargeur' and self.brain.memory.on_charger is True
            or intention == 'chercher_cube' and self.cube_search is not None
            and self.brain.memory.last.get('cube_seen', float('-inf')) >= self.cube_search['started'])
        self._mood_event(outcome.mood_event,
                         data=self._return_data(time.monotonic()) if intention == 'aller_chargeur' and state == 'completed' else None)
        if state == 'completed':
            if intention == 'aller_chargeur':
                self.brain.memory.on_charger = True
            elif intention == 'chercher_cube':
                self.brain.memory.last['cube_seen'] = time.monotonic()
        if intention == 'aller_chargeur':
            self.home_purpose = None
        if not already_reacted and self.brain.enabled and self.client is client and self.phase == 'connected':
            self._companion_react(outcome.reaction, client, time.monotonic())
