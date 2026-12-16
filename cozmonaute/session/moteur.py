"""Session adapter for the original policy and existing Companion controllers."""

import math
import random
import threading
import time

from ..i18n import _
from ..reactions import REACTIONS, orientation
from .clips import GROGGY_MOODS, LANDINGS, LANDING_FLAGS, _RETRY_LANDING
from .common import RobotError


class MoteurMixin:
    MOTEUR_CHARGER_DEBOUNCE_S = .3
    MOTEUR_LANDING_INTERVAL_S = 2
    MOTEUR_CHARGE_INTERVAL_S = 60
    MOTEUR_LIFE_REACTIONS = frozenset({'first_face', 'reunion', 'reunion_known'})

    def _init_moteur_state(self):
        from ..moteur import original_enabled

        self.moteur = None
        if original_enabled():
            from ..moteur.policy import Policy

            self.moteur = Policy(time.monotonic, random.Random(), self._moteur_journal)
            self._moteur_build = None
            self._moteur_flags = None
            self._moteur_charger_since = None
            self._moteur_put_down = False
            self._moteur_landing_due = -math.inf
            self._moteur_charge_due = None
            self._moteur_user_audio_until = 0.0
            self._moteur_face_due = 0
            self._moteur_shake_next = math.inf
            self._moteur_shake_repeats = 0
            self._moteur_exploration = None

    def _moteur_journal(self, event, state, reason):
        detail = f' ({reason})' if reason else ''
        source = f' cube={event.key[1]}' if event.kind == 'cube_moved' else ''
        self._event(f'{event.id} {event.kind}/{event.situation}{source} {state}{detail}', category='robot.moteur')

    def _cancel_moteur(self, reason):
        if self.moteur is None:
            return
        self._moteur_flags = None
        self._moteur_charger_since = None
        self._moteur_put_down = False
        if reason in ('stop', 'companion_unavailable'):
            self._moteur_user_audio_until = 0.0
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
            from ..moteur.policy import FAMILIES

            self.moteur.admit(event, now + min(FAMILIES[event.family][3], 60))

    def _moteur_end_explore(self, reason=None):
        event, self._moteur_exploration = self._moteur_exploration, None
        if event is None:
            return
        if event.state == 'reserved':
            self.moteur.refuse(event, reason or 'exploration_not_started')
        else:
            self.moteur.finish(reason)
            self.moteur.freeplay.end()

    def _moteur_receive(self, kind, **kwargs):
        event = self.moteur.receive(kind, **kwargs)
        mood = self.REACTION_MOODS.get(event.situation)
        if mood is not None:
            self._mood_event(mood, apply_needs=not (
                self.cube_play is not None and event.situation in ('cube_win', 'cube_sad')))
        return event

    def _moteur_activity_busy(self, now):
        lease = self.motion.active
        own_lease = lease and (
            lease.origin == 'secousse' and self.moteur.active is not None
            or lease.origin == 'compagnon' and self._moteur_exploration is not None
        )
        return bool(
            lease and not own_lease or self.drive_deadline and self._moteur_exploration is None
            or self.searching or self.escape_lease or self.escape.steps
            or self.program.active or self.game.active or self._preparing_game() or self.navigation.active
            or self.docking or self.charger_search or self.charger_exit or self.pending_home
            or self.self_righting.active or self.self_right_back or self.cliff_retreat
            or self.cube_play or self.cube_search or self.put_down_run or self.fw_dock
            or self.learning_trial or self.learning_mode or self.cubes_multi_diagnostic
            or self.explore is not None and self._moteur_exploration is None
            or self._hand_owns_motion() or self.follow_lease
            or now < max(self.face_follow_until, self.object_follow_until, self._moteur_user_audio_until)
        )

    def _moteur_face_missing(self, event, now):
        needs_face = event.kind in ('face', 'fist_bump') or event.situation in self.MOTEUR_LIFE_REACTIONS
        return needs_face and not self._face_in_view(now)

    def _moteur_playback_blocked(self, event, client, now):
        return (now >= event.expires or self._moteur_activity_busy(now) or self._moteur_face_missing(event, now)
                or (event.rank < 65 or self.moteur.active is None) and self._moteur_media_busy(now, client))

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
        if not self.shake_detector.latched:
            head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
            pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', None)
            self.companion_orientation = orientation(accel, math.degrees(head), pitch,
                                                     self.companion_orientation)
        if held or falling or self.robot_shaken_at is not None:
            self._cancel_escape()
        if held:
            self.escape.blocked = False
        for kind, onset in (('fall', falling and not was_falling), ('pickup', held and not was_held),
                            ('cliff', cliff and not was_cliff and not held and not charger)):
            if onset:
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
                self._moteur_receive('landing', situation=situation)
        return falling, held, cliff, charger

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
            self.command('stop', {})
            return

        face = self._face_in_view(now)
        self._memory_presence(face, now)
        self._mood_presence(face, now)
        self._world_changes_tick()
        self._cube_gesture_stream_tick()
        for ident, deadline in list(self.cube_pending_moves.items()):
            if now >= deadline:
                self.cube_pending_moves.pop(ident, None)
                self._moteur_receive('cube_moved', source=ident)

        falling, held, cliff, charger = self._moteur_body(c, now)
        if self.robot_shaken_at is not None:
            shake = engine.receive('shake', grade=self.shake_detector.grade)
            self.robot_shaken_at = None
            self._moteur_shake_next = now + shake.cooldown
            self._moteur_shake_repeats = 0
        elif (not falling and self.shake_detector.shaking_now and now >= self._moteur_shake_next
              and self._moteur_shake_repeats < 2):
            shake = engine.receive('shake', grade=self.shake_detector.grade)
            self._moteur_shake_repeats += 1
            self._moteur_shake_next = now + shake.cooldown
        if not held and not falling and self.shake_detector.ended and engine.groggy:
            engine.recover()
        face_key = ('face', None)
        face_due = max(self._moteur_face_due, engine.cooldowns.get(face_key, -math.inf))
        if (face and now >= face_due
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
            engine.receive('face', situation=situation)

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
        media_busy = self._moteur_media_busy(now, c)
        if engine.active and not engine.active.wheels and media_busy:
            engine.active.ends = max(engine.active.ends, now + .1)
        engine.advance()
        if not media_busy and not self.shake_detector.still_shaking:
            self._release_shake_face()

        blocked = self._moteur_activity_busy(now)
        ordinary_blocked = (held or falling or cliff or self.companion_orientation != 'upright'
                            or self.shake_detector.still_shaking or self.enrolling)
        if not blocked and not ordinary_blocked and not media_busy and self._moteur_build is None:
            self._connect_available_cube(c, now)
        exploration_blocked = (charger or self.escape.blocked or not self.companion_explore
                               or 0 < c.battery_voltage < self.low_battery_voltage)

        def ready(event):
            if blocked or media_busy and engine.active is None or self._moteur_face_missing(event, now):
                return False
            if event.kind == 'groggy' and (held or falling or cliff or self.shake_detector.still_shaking):
                return False
            if event.situation in LANDINGS and (held or falling or cliff or c.robot_status & LANDING_FLAGS):
                return False
            if event.kind == 'shake' and falling:
                return False
            if event.kind == 'pickup' and not held:
                return False
            if self._moteur_build is not None and event.rank <= self._moteur_build.rank:
                return False
            if event.wheels and exploration_blocked:
                return False
            return event.rank >= 65 or not ordinary_blocked

        busy = media_busy or self._moteur_build is not None or self._moteur_exploration is not None
        if not blocked and not ordinary_blocked and not busy:
            engine.background(face, bool(self.cube_connections),
                              unavailable=('exploration',) if exploration_blocked and self.companion_wheels else ())
        event = engine.reserve(wheels=self.companion_wheels, busy=busy, ready=ready)
        if event is None:
            return
        build = self._moteur_build
        if build is not None:
            engine.refuse(build, 'superseded_by_' + event.kind)
            self._moteur_build = None
        if self._moteur_exploration is not None:
            self._moteur_end_explore('interrupted_by_' + event.kind)
            self._stop_explore(_('Exploration interrupted'))
        if event.wheels:
            try:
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
                or any(getattr(media, key, False)
                       for key in ('playing_animation', 'streaming_animation', 'playing_audio')))

    def _moteur_play(self, event, client, generation, use_catalog):
        engine = self.moteur
        situation = event.situation
        member = None

        def admit():
            ends = self.companion_busy_until
            if event.hold:
                ends = max(ends, time.monotonic() + event.hold)
            engine.admit(event, ends, member)
            self._moteur_build = None
            if situation in GROGGY_MOODS:
                self._mood_event(GROGGY_MOODS[situation], apply_needs=False)
            if situation in self.MOTEUR_LIFE_REACTIONS:
                self._life_met(situation)

        retry = False
        try:
            reaction = REACTIONS[situation]
            name = reaction.sequence or reaction.fallback
            if use_catalog and event.kind not in ('fallback', 'groggy', 'frustration'):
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
            still = (event.kind in ('fall', 'cliff') or bool(client.robot_status & 8)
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
                return
            self._moteur_build = None
            if retry:
                engine.requeue(event, 'temporarily_blocked')
            else:
                engine.refuse(event, reason)
