"""The companion brain loop: observations, brain tick and intentions.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import time
from ..brain import Observation
from ..humeurs import MOODS
from .. import expression
from .. import i18n
from ..i18n import _
from ..navigation import charger_frame
from .common import RobotError


class BrainLoopMixin:
    """The companion brain loop: observations, brain tick and intentions."""

    def _init_brain_loop_state(self):
        self.name_called_at = None
        self.positive_social = {}          # person label -> last praise/shared-game time
        self.intentions = set()
        self.night_rest_return = None
        self.last_brain_state = 'off'
        self.brain_generation = 0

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
            robot_shake_ended=self.shake_detector.ended,
            robot_shake_strength=self.shake_detector.rms / 5000.0,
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
            connected_cube=bool(self.cube_connections),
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
            busy=(self.learning_trial is not None or now < self.companion_busy_until
                  or now < self.object_follow_until), charger_known=charger_known,
            relocalising=bool(self.charger_search and self.charger_search.get('relocalise')),
            docking=self.docking is not None or self.charger_search is not None or self.pending_home is not None,
            charging=bool(flags & 0x2000), wheels_allowed=self.companion_wheels,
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

    def _brain_tick(self, now):
        c = self.client
        if not self.brain.enabled or c is None or self.lifecycle != 'awake':
            self._world_changes_tick()
            return
        from ..self_righting import on_back
        recovering = (self.self_right_back or self.self_righting.active
                      or on_back(self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None)))
        # The visit first: the people met are then known to the brain with their past visits.
        self._memory_presence(self._face_in_view(now), now)
        observation = self._brain_observation(c, now)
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
        actions = self.brain.step(observation)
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
        if self.brain.state != self.last_brain_state:
            self.last_brain_state = self.brain.state
            self._event(self.brain.reason)
        for action in actions:
            kind = action[0]
            # Keep perception and brain memory running, but leave the recovery
            # controller's stillness window and lease free of ordinary motion.
            if recovering and kind not in ('react', 'halt', 'hand_stop', 'consume_whim'):
                continue
            if (now < self.object_follow_until and kind not in self.OBJECT_FOLLOW_ACTIONS
                    and not (kind == 'react' and (action[1] in self.URGENT_REACTIONS
                                                  or action[1] in ('battery_low', 'battery_critical')))):
                continue
            if kind == 'discover_body':
                self._start_body_trial(now)
            elif kind == 'hand_stop':
                self.command('stop', {})
                return
            elif kind == 'hand_move':
                self._hand_move(c, now, action[1])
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
                self._companion_react('game_invite', c, now, {'jeu': self.GAME_LABELS[action[1]]})
                self.game_invitation = (action[1], now + self.GAME_INVITATION_TAP_S)
                self._event(_('Invitation: {game}', game=i18n._(self.GAME_NAMES[action[1]])))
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
                self._back_away(c, now)
            elif kind == 'turn_to_face':
                self.face_follow_until = now + 3.0
            elif kind == 'answer_name':
                if self._answer_name(c, now):
                    self.name_called_at = None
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
                self._companion_react(action[1], c, now, *action[2:])
                if action[1] == 'cube_discovery' and self.cube_discoveries:
                    name = self.cube_discoveries.popleft()
                    if (self.companion_wheels and self.cube_seen and self._turn_safe(now)
                            and self._marker_cube(self.cube_seen['name']) == name):
                        self._start_cube_play(c, now, game='inspect')
                elif action[1] == 'cube_startle':
                    self.cube_shaken_at = None
                elif action[1] == 'notice' and self.world_changes:
                    self.world_changes.popleft()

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
            self._finish_intention('aller_chargeur', 'stopped', client)

    def _finish_intention(self, intention, state, client):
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
