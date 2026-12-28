"""Expression clips: building, fast reactions and companion clip playback.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import threading
import time
from ..games import ReveilleMoiGame
from .. import expression, vocalizations
from ..event_journal import Level
from ..reactions import REACTIONS
from ..reaction_ledger import Ledger, Pending
from .. import i18n
from ..i18n import _, N_

PHYSICAL_RETRY_S = 1.5
_RETRY_LANDING = object()
GROGGY_MOODS = {'robot_groggy': 'secoue_apres', 'robot_groggy_strong': 'secoue_fort'}
GROGGY = frozenset(GROGGY_MOODS)
LANDINGS = GROGGY | {'put_down', 'placed_on_charger'}
LANDING_FLAGS = 8 | 32 | 0x4000

SITUATION_LABELS = {
    'bored_protest': N_('bored'), 'frustrated': N_('frustrated'), 'frustrated_strong': N_('very frustrated'),
    'escape_help': N_('asking for help'), 'social_glance': N_('quick look'),
    'called_by_name': N_('called by my name'),
    'game_body_wake': N_('woken by a body shake'),
    'touch_happy': N_('touched, happy'), 'touch_annoyed': N_('gently'),
    'robot_shaken': N_('shaken'), 'robot_dizzy': N_('dizzy'), 'robot_annoyed': N_('annoyed by the shaking'), 'robot_recovery': N_('coming round'),
    'robot_stunned': N_('stunned in the hand'), 'robot_groggy': N_('groggy on the ground'),
    'robot_groggy_strong': N_('very groggy on the ground'),
    'falling': N_('fall'), 'picked_up': N_('picked up'), 'held': N_('held in arms'), 'put_down': N_('put down'),
    'upside_down': N_('upside down'), 'on_back': N_('on his back'), 'on_face': N_('on his face'), 'on_left': N_('on his side'),
    'on_right': N_('on his side'), 'stuck_left': N_('asking for help'), 'stuck_right': N_('asking for help'),
    'stuck_over': N_('asking for help'), 'placed_on_charger': N_('put on the charger'), 'cliff': N_('edge'),
    'poked': N_('touched'), 'cube': N_('cube'), 'cube_again': N_('cube, again'), 'face': N_('hello'), 'motion': N_('movement'), 'battery_low': N_('tiredness'),
    'battery_critical': N_('battery very low'), 'bored': N_('little life'), 'idle_on_charger': N_('resting on the charger'),
    'obstacle': N_('obstacle'), 'face_greet': N_('hi there'), 'face_track': N_('looking at you'), 'face_play': N_('shall we play?'),
    'attention': N_('call'), 'fun': N_('little dance'), 'explore_look': N_('quick look'),
    'too_close_scared': N_('fear'), 'too_close_wary': N_('wariness'), 'too_close_annoyed': N_('too close'),
    'cube_seen': N_('a cube!'), 'cube_ready': N_('ready'), 'cube_pounce': N_('lift swipe'), 'cube_win': N_('joy'),
    'cube_sad': N_('disappointment'), 'game_finish_win': N_('joy'), 'game_finish_lose': N_('disappointment'), 'cube_invite': N_('tap the cube'), 'cube_inspect': N_('inspection'), 'cube_lost': N_('cube lost'),
    'first_face': N_('first face'), 'reunion': N_('reunion'), 'reunion_known': N_('reunion'),
    'face_known': N_('hello by name'), 'face_known_play': N_('shall we play?'), 'face_known_replay': N_('play again?'),
    'face_known_calm': N_('quiet hello'), 'stranger_shy': N_('shy'), 'acquaintance_study': N_('studying the face'),
    'acquainted': N_('nice to meet you'),
    'hand_curious': N_('hand held out, curiosity'), 'hand_wary': N_('hand held out, caution'),
    'high_five_happy': N_('high five done'), 'high_five_timeout': N_('high five, another time'),
    'sign_greet': N_('hello in sign'), 'sign_play': N_('invitation to play in sign'),
    'sign_praise': N_('well done in sign'), 'sign_yes': N_('yes in sign'), 'sign_no': N_('no in sign'),
    'colour_found': N_('colour recognised'),
}



class ClipsMixin:
    """Expression clips: building, fast reactions and companion clip playback."""

    def _init_clips_state(self):
        self.reactions = Ledger()
        self._fast_reaction_cache = {}
        self._fast_reaction_worker = None
        self._fast_reaction_stop = threading.Event()

    def _build_expression_clip(self, name, still=False):
        """Modulate only our procedural scripts, preserving catalog timing and physical controllers."""
        if not name.startswith('rea:') or name in ('rea:bonjour', 'rea:curieux'):
            clip = self.media.build_animation(name, motion=False, still=still)
            if self.day_phase and self.day_phase.quiet_reactions:
                from pycozmo.anim import PreprocessedClip
                from pycozmo.protocol_encoder import OutputAudio
                return PreprocessedClip({at: [p for p in packets if not isinstance(p, OutputAudio)]
                                         for at, packets in clip.keyframes.items()})
            return clip
        from pycozmo.anim import PreprocessedClip
        from pycozmo.image_encoder import ImageEncoder
        from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage
        from ..original_media import add_audio, frame_index, frame_time, on_grid
        from ..sequences import EXPRESSIVE, procedural_image, packets_from
        with self.lock:
            stage = (self.life or {}).get('stade') or 'adulte'
            moods = self.humeurs.values()
            quiet = bool(self.day_phase and self.day_phase.quiet_reactions)
            if self.day_phase and self.day_phase.sleepy:
                moods['envie_de_jouer'] = min(moods['envie_de_jouer'], -.5)
            parameters = expression.modulate_parameters(moods, stage, self.variant_chooser.rng)
        if name in EXPRESSIVE:
            faces, head, lift, sounds, lights = EXPRESSIVE[name]()
        else:
            return self.media.build_animation(name, motion=False, still=still)
        speed, amplitude = parameters['speed_factor'], parameters['amplitude_factor']
        pause = parameters['pause_ms']
        frames = {}
        def at_ms(at):
            return round(pause + at / speed)
        previous, previous_at = {}, 0
        for at, shape in faces:
            # Spark coordinates are discrete decorations; interpolate numeric face controls only.
            simple = {key: value for key, value in shape.items() if isinstance(value, (int, float, dict))}
            simple['height'] = max(.1, simple.get('height', 1.0) + parameters['eye_scale_offset'])
            simple['lid'] = max(0.0, min(1.0, simple.get('lid', 0.0) - parameters['eye_openness_offset']))
            span = min(150, max(0, at_ms(at) - previous_at))
            for offset, face in expression.transition_face(previous, simple, duration_ms=span):
                when = max(previous_at, at_ms(at) - span) + offset
                frames[when] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**face)).encode()))]
            frames[at_ms(at)] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**dict(shape, **simple))).encode()))]
            previous, previous_at = simple, at_ms(at)
        if not still:
            for at, duration, degrees in head:
                frames.setdefault(at_ms(at), []).append(AnimHead(duration_ms=round(duration / speed),
                    angle_deg=max(-25, min(44, degrees * amplitude))))
            for at, duration, mm in lift:
                frames.setdefault(at_ms(at), []).append(AnimLift(duration_ms=round(duration / speed),
                    height_mm=max(32, min(48, 32 + (mm - 32) * amplitude))))
        for at, level in lights:
            frames.setdefault(at_ms(at), []).append(AnimBackpackLights(colors=(level,) * 5))
        grid = on_grid(frames)
        # Preserve scripted contours and silent fallbacks; night reactions have no audio.
        pitch = 2 ** (parameters['pitch_offset'] / 12)
        if sounds and not quiet:
            for at, samples in sounds:
                shifted = [samples[min(len(samples) - 1, int(i * pitch))]
                           for i in range(int(len(samples) / pitch))]
                add_audio(grid, at_ms(at), packets_from(shifted))
        clip = PreprocessedClip(grid)
        # Authored face accents exclude the interpolated transition frames.
        clip.voice_accents_ms = tuple(frame_time(frame_index(at_ms(at)))
                                      for index, (at, shape) in enumerate(faces)
                                      if index and shape != faces[index - 1][1])
        return clip

    def _robot_greeting_busy(self, now):
        """Called under the session lock, including after clip preparation."""
        return (any(run is not None for run in
                    (self.charger_exit, self.docking, self.charger_search, self.pending_home,
                     self.fw_dock, self.cube_play, self.cube_search, self.put_down_run,
                     self.learning_trial, self.learning_mode, self.explore, self.cliff_retreat))
                or bool(self.drive_deadline or self.enrolling or self.searching or self.motion.active)
                or self.program.active or self.game.active or self.navigation.active
                or now < self.companion_busy_until)

    SHAKE_REACTIONS = frozenset({'robot_shaken', 'robot_dizzy', 'robot_annoyed', 'robot_recovery',
                                  'robot_stunned', 'robot_groggy', 'robot_groggy_strong'})
    # Reactions an explicit controller has already decided (enrollment, name
    # call, hands/signs, games, colour, escape, intention outcomes) and the
    # immediate body/startle reactions play directly: queueing them behind
    # free play would delay or drop the controller's own answer. Everything
    # else is a free-play event and belongs to the engine alone. The engine's
    # own body events never come through here, so nothing plays twice.
    DIRECT_REACTIONS = frozenset({
        'robot_greeting', 'cube_colour', 'acquaintance_study', 'acquainted',
        'called_by_name', 'colour_found', 'escape_help', 'fun', 'invite_game',
        'placed_on_charger', 'cube_seen', 'cube_lost', 'hesitate',
        'falling', 'picked_up', 'held', 'put_down', 'startle', 'cube_startle',
        'cube_discovery', 'notice', 'poked', 'cube', 'cube_again',
    }) | SHAKE_REACTIONS
    DIRECT_REACTION_PREFIXES = ('game_', 'hand_', 'high_five_', 'sign_', 'stuck_')
    FAST_REACTIONS = {'picked_up': 'startle', 'held': 'recovery', 'robot_shaken': 'startle', 'robot_dizzy': 'dizzy',
                      'robot_annoyed': 'annoyed', 'robot_recovery': 'recovery',
                      'robot_stunned': 'stunned', 'robot_groggy': 'groggy', 'robot_groggy_strong': 'groggy_strong', 'cube_startle': 'startle',
                      'startle': 'startle', 'game_wake': 'startle', 'game_body_wake': 'startle'}

    def _warm_fast_reactions(self, client, generation):
        """Start one cancellable worker; synthesis waits for the wake to finish."""
        with self.lock:
            if (self.client is not client or self.connection_generation != generation
                    or self.phase != 'connected' or self.closed.is_set()
                    or self._fast_reaction_stop.is_set()
                    or self._fast_reaction_worker and self._fast_reaction_worker.is_alive()):
                return
            stop = self._fast_reaction_stop
            worker = threading.Thread(target=self._prepare_fast_reactions,
                                      args=(client, generation, stop), daemon=True,
                                      name='fast-reactions')
            self._fast_reaction_worker = worker
            worker.start()

    def _stop_fast_reactions(self):
        with self.lock:
            self._fast_reaction_stop.set()
            worker = self._fast_reaction_worker
        # A synthesis already in progress may finish, but no closed session retains
        # a CPU worker. Never join while holding the lock it needs for publication.
        if worker and worker is not threading.current_thread():
            worker.join()
        with self.lock:
            if self._fast_reaction_worker is worker:
                self._fast_reaction_worker = None
                self._fast_reaction_cache = {}

    def _prepare_fast_reactions(self, client, generation, stop):
        """Keep the current stage's three vocals and two derived grumbles; retain no PCM."""
        from ..sequences import with_voice
        from ..audio import pcm_to_packets
        try:
            while not stop.is_set():
                with self.lock:
                    if (self.client is not client or self.connection_generation != generation
                            or self.phase != 'connected' or self.closed.is_set()):
                        return
                    stage = (self.life or {}).get('stade') or 'bebe'
                    ready = (not self.memory_opening and self.lifecycle == 'awake'
                             and not self.pending_wake_after_put_down)
                    kinds = (('startle', 'surprise'), ('dizzy', 'surprise'), ('annoyed', 'colere'))
                    personality = self.voice_personality
                    missing = [(kind, emotion) for kind, emotion in kinds
                               if (stage, personality, kind) not in self._fast_reaction_cache]
                if not ready or not missing:
                    if stop.wait(.05):
                        return
                    continue
                kind, emotion = missing[0]
                silent = self._fast_reaction_silent[kind]
                if stop.is_set():
                    return
                vocal = vocalizations.synthesize(emotion, personality=personality, seed=7, stage=stage)
                if stop.is_set():
                    return
                audio = tuple(pcm_to_packets(vocal.samples))
                voiced = with_voice(silent, audio, vocal.timing, urgent=True)
                still_silent = self._fast_reaction_still_silent[kind]
                still_voiced = with_voice(still_silent, audio, vocal.timing, urgent=True)
                grumbles = {}
                if kind == 'annoyed':
                    # Derive a short wordless grumble off-lock, with a quiet tail.
                    import numpy as np
                    pcm = vocal.samples[:int(.22 * vocal.sample_rate)].copy()
                    fade = min(len(pcm), int(.04 * vocal.sample_rate))
                    pcm[-fade:] = (pcm[-fade:] * np.linspace(1, 0, fade)).astype(pcm.dtype)
                    grumble_audio = tuple(pcm_to_packets(pcm))
                    del pcm
                    for after in ('groggy', 'groggy_strong'):
                        quiet = self._fast_reaction_silent[after]
                        still = self._fast_reaction_still_silent[after]
                        grumbles[(stage, personality, after)] = (
                            quiet, with_voice(quiet, grumble_audio, urgent=True), grumble_audio,
                            still, with_voice(still, grumble_audio, urgent=True))
                del vocal
                with self.lock:
                    if (self.client is not client or self.connection_generation != generation
                            or self.closed.is_set() or stop.is_set()):
                        return
                    if (stage == ((self.life or {}).get('stade') or 'bebe')
                            and personality == self.voice_personality):
                        self._fast_reaction_cache = {key: value for key, value in self._fast_reaction_cache.items()
                                                     if key[:2] == (stage, personality)}
                        self._fast_reaction_cache[(stage, personality, kind)] = (silent, voiced, audio, still_silent, still_voiced)
                        self._fast_reaction_cache.update(grumbles)
        except Exception as exc:
            with self.lock:
                if self.client is client and self.connection_generation == generation:
                    self._event(_('Fast reaction preparation unavailable: {error}', error=type(exc).__name__))

    def _play_fast_reaction(self, situation, client, detected_at, *, original_event=None):
        """Reuse a prepared clip; Stop and transport/game state are checked at execution."""
        with self.lock:
            game_reaction = situation in ('game_wake', 'game_body_wake')
            if (self.motion.stop_latched or self.client is not client or self.phase != 'connected'
                    or client.conn.state != client.conn.CONNECTED or self.lifecycle != 'awake'
                    or self.state_at is None or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT
                    or self.program.active or self.navigation.active
                    or (not self.brain.enabled and not game_reaction)
                    or self.game.active and not game_reaction
                    or game_reaction and (not isinstance(self.game, ReveilleMoiGame) or self.game.state != 'waking')):
                return False
            stage = (self.life or {}).get('stade') or 'bebe'
            kind = self.FAST_REACTIONS[situation]
            if situation == 'robot_shaken':
                kind = {'medium': 'dizzy', 'hard': 'annoyed'}.get(self.shake_detector.grade, kind)
            prepared = self._fast_reaction_cache.get((stage, self.voice_personality, kind))
            voiced = bool(self.vocalizations_enabled and not (self.day_phase and self.day_phase.quiet_reactions))
            ground = situation in GROGGY
            handling = situation in ('picked_up', 'held')
            if handling and not client.robot_status & 8:
                return False
            if ground and client.robot_status & LANDING_FLAGS:
                return None  # Transient landing flags, retry with the original deadline.
            shake_motion = handling or situation in self.SHAKE_REACTIONS and not ground or situation == 'game_body_wake'
            if not self.cube_carried and (shake_motion or ground and self._turn_safe(time.monotonic())):
                clip = prepared[1 if voiced else 0] if prepared else self._fast_reaction_silent[kind]
            else:
                clip = (prepared[4 if voiced else 3] if prepared
                        else self._fast_reaction_still_silent[kind])
            refusal = self.motion.speech_refusal('secousse' if shake_motion else 'compagnon', client)
            if refusal is not None:
                # Held speech is not cut: the reaction is not played (its cancel would clear the sentence).
                return refusal if original_event is not None else False
            if original_event is not None:
                self.moteur.finish('interrupted_by_' + original_event.kind)
            # Invalidate an older, slower physical reaction worker before it can enqueue.
            self.brain_generation += 1
            client.cancel_anim()
            client.enable_animations(True)
            held_face = self._shake_face_hold is not None
            if situation in self.SHAKE_REACTIONS:
                self._hold_shake_face(client)
            # Catalog and ground playback never inherit an outstanding handling lease.
            if (shake_motion or ground) and self.motion.active and self.motion.origin == 'secousse':
                self.motion.finish(self.motion.active)
            clip = self._charger_calm_clip(client, clip)
            result = self.motion.play_clip('secousse' if shake_motion else 'compagnon', client,
                                           self._charger_calm_clip(client, clip))
            if (result is not None and not result) or self.motion.stop_latched:
                if not held_face:
                    self._release_shake_face()
                return result if original_event is not None and getattr(result, 'code', None) else False
            # Send the already encoded first face now, without waiting for the animation
            # controller's next 30 Hz tick. All motor tracks passed the common gate.
            first = next((p for at in sorted(clip.keyframes) for p in clip.keyframes[at]
                          if type(p).__name__ == 'DisplayImage'), None)
            if first is not None:
                client.conn.send(first)
                if self._shake_face_hold is not None:
                    # The animation's initial transport frame has no image. It
                    # must repeat this expression rather than the previous face.
                    self._shake_face_hold[0].last_image_pkt = first
                latency_ms = max(0.0, (time.monotonic() - detected_at) * 1000)
                self.reactions.latency[situation].append(round(latency_ms, 1))
                self._event(_('Fast reaction: detection → first packet {latency} ms', latency='{:.1f}'.format(latency_ms)),
                            category='robot.latence', level=Level.EVENT)
            self._companion_body_until = time.monotonic() + max(clip.keyframes) / 1000 if ground else 0.0
            if shake_motion:
                self._shake_motion_until = time.monotonic() + max(clip.keyframes, default=0) / 1000 + .35
            self.companion_busy_until = time.monotonic() + max(clip.keyframes, default=0) / 1000 + .1
            self._companion_vocal_audio = prepared[2] if prepared and voiced else ()
            self._voice_pending = None
            self.last_utterance = {'type': 'vocalization' if self._companion_vocal_audio else 'silence',
                                   'texte': '', 'emotion': 'colere' if kind == 'annoyed' else 'surprise'}
            self._event(_('Reaction: {label}', label=i18n._(SITUATION_LABELS[situation]) if situation in SITUATION_LABELS else situation))
            return True

    CHARGER_FLAGS = 0x1000 | 0x2000

    def _charger_calm_clip(self, client, clip):
        """On the charger a clip never carries a wheel track.

        A catalog clip may drive the wheels; sitting on the charger that advances the robot off it and the cliff
        reflex then retreats it. The only way off the charger is the formal charger exit (session/charger.py).
        Keyframe times are kept, so the expression is not shortened."""
        flags = client.robot_status if type(client.robot_status) is int else 0
        if not flags & self.CHARGER_FLAGS or not self.motion.has_wheels(clip):
            return clip
        from ..protection import WHEEL_PACKETS
        from pycozmo.anim import PreprocessedClip
        calm = PreprocessedClip({at: [p for p in packets if type(p).__name__ not in WHEEL_PACKETS]
                                 for at, packets in clip.keyframes.items()})
        self._event(_('Wheel tracks removed: on the charger'), category='robot.engine')
        return calm

    def _reaction_eyes(self, situation, client, detected, kind='startle'):
        """Send one prepared, motor-free face before slower catalog or speech work."""
        if (self.motion.stop_latched or self.client is not client or self.phase != 'connected'
                or self.lifecycle != 'awake' or self.state_at is None
                or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT):
            return False
        packet = self._fast_reaction_still_silent[kind].keyframes[0][0]
        try:
            client.conn.send(packet)
        except Exception:
            return False
        latency = max(0., (time.monotonic() - detected) * 1000)
        self.reactions.latency[situation].append(round(latency, 1))
        return True

    def _reaction_result(self, situation, outcome, latency_ms=None):
        self.reactions.record(situation, outcome, latency_ms)
        self._event(f'{situation} {outcome}', category='robot.reaction')

    def _reaction_block(self, client, now, *, allow_game=False, allow_companion_off=False):
        if self.motion.stop_latched:
            return 'stop'
        if (client is None or self.client is not client or self.phase != 'connected'
                or client.conn.state != client.conn.CONNECTED):
            return 'disconnected'
        if self.lifecycle != 'awake':
            return 'not_awake'
        if self.program.active or self.navigation.active:
            return 'sequence'
        if self.game.active and not allow_game:
            return 'game'
        if not self.brain.enabled and not allow_companion_off:
            return 'companion_off'
        if self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT:
            return 'stale_telemetry'

    def _landing_pending(self, situation):
        return ((self.brain_generation, situation) in self.reactions.groggy_builds
                or any(item.generation == self.brain_generation and item.situation == situation
                       for item in self.reactions.pending))

    def _groggy_pending(self):
        return any(self._landing_pending(kind) for kind in GROGGY)

    def _retry_reactions(self, now):
        queue = self.reactions.pending
        for _ in range(len(queue)):
            item = queue.popleft()
            game_cue = item.game_context is not None
            if game_cue and item.game_context != (self.game_generation, self.game.state):
                self._reaction_result(item.situation, 'refused:superseded')
                continue
            reason = self._reaction_block(
                self.client, now, allow_game=game_cue,
                allow_companion_off=game_cue or item.situation in ('cube_colour', 'robot_greeting'))
            if reason or item.generation != self.brain_generation:
                self._reaction_result(item.situation, 'refused:' + (reason or 'superseded'))
            elif now >= item.expires:
                self._reaction_result(item.situation, 'expired')
            else:
                self._companion_react(item.situation, self.client, now, item.words, pending=item)

    def _companion_react(self, situation, client, now, words=None, *, pending=None):
        from ..reactions import choose
        detected = pending.detected if pending else now
        # Remembered across retries: the game may be over when the reaction finally plays.
        from_cube = (pending.cube_game if pending else
                     self.cube_play is not None and situation in ('cube_win', 'cube_sad'))
        if client is None or self.client is not client:
            return self._reaction_result(situation, 'refused:disconnected')
        if situation.startswith('stuck_') and pending is None:
            pitch = getattr(getattr(client, 'pose_pitch', None), 'radians', None)
            self._event(f'{situation} accel={self._accel(client)} pitch={pitch} flags={client.robot_status}',
                        category='robot.reaction')
        if self.motion.stop_latched:
            return self._reaction_result(situation, 'refused:stop')
        direct = (situation in self.DIRECT_REACTIONS
                  or situation.startswith(self.DIRECT_REACTION_PREFIXES))
        if (pending is None and not direct and self._shake_priority(now)
                and situation not in ('falling', 'game_wake', 'game_body_wake')):
            # Slow reactions neither queue nor apply their mood while the
            # shake/groggy story owns the robot.
            return self._reaction_result(situation, 'refused:shake_priority')
        if (pending is None and self.brain.enabled and not self.game.active
                and not (self.cube_play is not None and situation in ('cube_win', 'cube_sad'))
                and not direct):
            return self._moteur_receive(situation, words=words)
        if (self.enrolling or self.hand_enrollment) and situation not in (
                'acquaintance_study', 'acquainted', 'falling', 'picked_up', 'put_down', 'held'
        ) and situation not in self.SHAKE_REACTIONS:
            return self._reaction_result(situation, 'refused:enrollment')
        if self.self_right_back or self.self_righting.active:
            if not self.self_righting.active and self.self_righting.phase != 'announcing':
                if situation in self.URGENT_REACTIONS or situation == 'stuck_over':
                    if self.self_righting.phase != 'help':
                        self._self_right_signal()
                    elif (self._self_right_help_at is None
                          or now - self._self_right_help_at >= self.brain.STUCK_REPEAT):
                        self._self_right_help()
            return self._reaction_result(situation, 'merged')
        flags = client.robot_status if type(client.robot_status) is int else 0
        shake = self._shake_priority(now) and situation not in self.SHAKE_REACTIONS and situation not in (
            'falling', 'game_wake', 'game_body_wake')
        if pending is None and situation in LANDINGS and self._landing_pending(situation):
            return self._reaction_result(situation, 'merged')
        landing_blocked = situation in LANDINGS and flags & LANDING_FLAGS
        edge = flags & 0x4000 and not flags & (0x1000 | 8)
        if edge and not landing_blocked and situation != 'cliff' and situation not in self.URGENT_REACTIONS | self.SHAKE_REACTIONS:
            return self._reaction_result(situation, 'refused:edge')
        if (landing_blocked or shake or situation == 'robot_greeting' and self._robot_greeting_busy(now)
                or situation == 'cliff' and (self.cliff_retreat or edge and self.companion_wheels)
                or (now < self.companion_busy_until or self.reactions.building[self.brain_generation])
                and situation not in self.URGENT_REACTIONS
                and situation not in self.FAST_REACTIONS and not situation.startswith('game_')):
            queue = self.reactions.pending
            if pending is None:
                if len(queue) >= 32:
                    return self._reaction_result(situation, 'refused:superseded')
                ttl = 3 if situation.startswith(('face', 'sign_', 'hand_', 'robot_greeting')) else PHYSICAL_RETRY_S
                game_context = ((self.game_generation, self.game.state)
                                if situation.startswith('game_')
                                and self.game.active else None)
                pending = Pending(situation, now, now + ttl, words, self.brain_generation, game_context, from_cube)
                self._reaction_result(situation, 'deferred')
            queue.append(pending)
            return
        if situation == 'falling' and self.motion.origin == 'secousse':
            self.motion.finish(self.motion.active)
        ground = situation in GROGGY
        head = math.degrees(getattr(getattr(client, 'head_angle', None), 'radians', 0.0))
        catalog = choose(situation, self._trigger_lib(), head)[0] if ground else None
        if situation in self.FAST_REACTIONS:
            if situation in self.REACTION_MOODS:
                self._mood_event(self.REACTION_MOODS[situation])
            if not catalog:
                self._play_companion_clip(REACTIONS[situation].fallback, None, self.brain_generation,
                                          client, True, situation, still=True, detected_at=detected)
                return
        if (situation in ('put_down', 'poked', 'touch_happy', 'touch_annoyed', 'cube', 'cube_again', 'cliff')
                or catalog):
            reason = self._reaction_block(client, now)
            if reason:
                return self._reaction_result(situation, 'refused:' + reason)
            self._reaction_eyes(situation, client, detected, 'groggy' if ground else 'startle')
        # Learning belongs to external facts, never to a reaction or its retries.
        if situation in self.REACTION_MOODS:
            self._mood_event(self.REACTION_MOODS[situation],
                             apply_needs=not from_cube, outcome=not from_cube)
        if catalog:
            name, fallback, phrase = catalog, REACTIONS[situation].fallback, None
        else:
            name, fallback, phrase = choose(situation, self._trigger_lib(), head, chooser=self.variant_chooser,
                                            moods=self.humeurs.values(), stage=(self.life or {}).get('stade') or 'adulte',
                                            traits=self.besoins.trait_weights())
        if situation in ('first_face', 'reunion', 'reunion_known'):
            self._life_met(situation)
        if phrase and '{' in phrase:
            # The name (and the game) of the person met; without them, the plain phrase.
            words = dict(words or {})
            if self.face_name:
                words.setdefault('nom', self.face_name)
            try:
                phrase = phrase.format(**words)
            except (KeyError, IndexError, ValueError):
                phrase = REACTIONS[situation].phrase
        if ((self.stage_behavior and self.stage_behavior.max_vocabulary == 0)
                or (self.day_phase and self.day_phase.quiet_reactions)):
            phrase = None
        # A meeting worker must see other reactions' reservations, not its own.
        if situation != 'robot_greeting':
            self.companion_busy_until = now + 1.0       # until the clip is ready
        generation = self.brain_generation
        if situation in GROGGY:
            # Reserve before starting the worker so even a delayed launch holds recovery.
            self.reactions.groggy_builds.add((generation, situation))
        urgent = situation in self.URGENT_REACTIONS
        threading.Thread(target=self._play_companion_clip, daemon=True,
                         args=(name or fallback, phrase, generation, client, urgent, situation,
                               # Studying a face: no head swing that would lose it.
                               situation.startswith(('game_', 'hand_', 'high_five_', 'sign_'))
                               or situation in ('cube_colour', 'colour_found') or bool(flags & 0x8)
                               or bool(edge) or situation == 'acquaintance_study' or not self._turn_safe(now)),
                         kwargs=({**({'detected_at': detected, 'reservation': self.companion_busy_until} if situation in LANDINGS else {}),
                                  **({'game_context': (self.game_generation, self.game.state)}
                                    if situation.startswith('game_') else {}),
                                  **({'words': dict(words)} if words and situation == 'colour_found' else {})})).start()

    def _play_companion_clip(self, name, phrase, generation, client, urgent, situation, still=False, game_context=None, words=None, detected_at=None, reservation=None):
        played = False
        if situation in LANDINGS and detected_at is None:
            detected_at = time.monotonic()
        with self.lock:
            self.reactions.building[generation] += 1
        try:
            played = self._try_play_companion_clip(name, phrase, generation, client, urgent, situation,
                                                  still=still, game_context=game_context, words=words, detected_at=detected_at)
        finally:
            with self.lock:
                self.reactions.building[generation] -= 1
                if not self.reactions.building[generation]:
                    del self.reactions.building[generation]
                if situation in GROGGY:
                    self.reactions.groggy_builds.discard((generation, situation))
                if played is _RETRY_LANDING:
                    now = time.monotonic()
                    reason = self._reaction_block(client, now)
                    if reason or generation != self.brain_generation or len(self.reactions.pending) >= 32:
                        self._reaction_result(situation, 'refused:' + (reason or 'superseded'))
                    elif now >= detected_at + PHYSICAL_RETRY_S:
                        self._reaction_result(situation, 'expired')
                    else:
                        # Release the build reservation and retain the original deadline.
                        if self.companion_busy_until == reservation:
                            self.companion_busy_until = now
                        self.reactions.pending.append(Pending(situation, detected_at, detected_at + PHYSICAL_RETRY_S,
                                                              words, generation))
                        self._reaction_result(situation, 'deferred')
                elif played:
                    if situation in GROGGY:
                        # Recovery must wait for the entire clip, including any delayed start.
                        self._shake_hold_until = max(self._shake_hold_until, self.companion_busy_until + 2)
                        self._mood_event(GROGGY_MOODS[situation], apply_needs=False)
                    self._reaction_result(situation, 'played')
                else:
                    reason = self._reaction_block(client, time.monotonic()) or (
                        'superseded' if generation != self.brain_generation else
                        'gate_refused' if played is False else 'clip_unavailable')
                    self._reaction_result(situation, 'refused:' + reason)

    def _try_play_companion_clip(self, name, phrase, generation, client, urgent, situation, still=False, game_context=None, words=None, detected_at=None,
                                 original_event=None, on_admitted=None):
        if original_event is None and self._shake_priority(time.monotonic()) and situation != 'falling' and not situation.startswith(('robot_', 'game_')):
            return False
        if (situation in self.FAST_REACTIONS and name == REACTIONS[situation].fallback
                and (original_event is None or original_event.rank >= 65)):
            with self.lock:
                if (original_event is not None and original_event is not self._moteur_build
                        or self.brain_generation != generation
                        or game_context is not None and game_context != (self.game_generation, self.game.state)):
                    return False
                now = time.monotonic()
                if original_event is not None and self._moteur_playback_blocked(original_event, client, now):
                    return _RETRY_LANDING
                detected = now if detected_at is None else detected_at
                played = (self._play_fast_reaction(situation, client, detected) if original_event is None
                          else self._play_fast_reaction(situation, client, detected, original_event=original_event))
                if played is True and on_admitted is not None:
                    on_admitted()
                return _RETRY_LANDING if played is None and situation in GROGGY else played
        still = still or self.cube_carried
        try:
            # Near a known edge: eyes and sound only, no head or lift swing to shift the weight.
            if situation == 'put_down' and name == REACTIONS[situation].fallback and not still:
                clip = self._fast_reaction_silent['recovery']
            else:
                clip = self._build_expression_clip(name, still=still)
        except Exception as exc:
            with self.lock:
                self._event(_('Reaction unavailable: {error}', error=str(exc) or type(exc).__name__))
                if situation in LANDINGS and self.brain_generation == generation:
                    if client.robot_status & LANDING_FLAGS:
                        return _RETRY_LANDING
                    if situation in GROGGY:
                        if original_event is None:
                            played = self._play_fast_reaction(situation, client, detected_at)
                        else:
                            if (original_event is not self._moteur_build
                                    or self._moteur_playback_blocked(original_event, client, time.monotonic())):
                                return _RETRY_LANDING
                            played = self._play_fast_reaction(
                                situation, client, time.monotonic(), original_event=original_event)
                            if played is True:
                                on_admitted()
                        return _RETRY_LANDING if played is None else played
                    cache = self._fast_reaction_still_silent if still else self._fast_reaction_silent
                    clip = cache['recovery']
                else:
                    return
        with self.lock:
            utterance = self._reaction_utterance(situation, words)
            quiet = bool(self.day_phase and self.day_phase.quiet_reactions)
            enabled = self.vocalizations_enabled
            personality, seed = self.voice_personality, self.voice_seed
            self.voice_seed += 1
            stage = (self.life or {}).get('stade') or 'bebe'
        audio, vocal = None, None
        spoken_text = ''
        # Automatic learned words use the installed Piper voice; manual speech keeps its existing choice.
        if utterance.text and not quiet:
            try:
                variant = self.voice_variant
                if self.media.speech.parse(variant)[0] != 'piper' or not self.media.voice_usable(variant):
                    from ..voice import CATALOG
                    variant = next(('piper:' + name + ':naturelle' for name in CATALOG
                                    if self.media.voice_usable('piper:' + name + ':naturelle')), None)
                if variant:
                    audio = self.media.synthesize(utterance.text, variant)
                    spoken_text = utterance.text
            except Exception:
                audio = None
        if not audio and enabled and not quiet and utterance.kind != 'silence':
            vocal = vocalizations.synthesize(utterance.emotion,
                babbling=bool(utterance.kind == 'babbling' or utterance.text),
                personality=personality, seed=seed, stage=stage,
                syllables=utterance.syllables or None)
            from ..audio import pcm_to_packets
            audio = pcm_to_packets(vocal.samples)
        from ..sequences import with_voice
        original_clip = clip
        if audio:
            clip = with_voice(clip, audio, vocal.timing if vocal else None, urgent=urgent or situation == 'cliff')
        if original_event is not None and original_event.kind == 'frustration' and enabled and not quiet:
            from pycozmo.anim import PreprocessedClip
            from ..audio import pcm_to_packets
            from ..original_media import add_audio, frame_index, frame_time
            sigh = vocalizations.synthesize('tristesse', intensity=.45, personality=personality,
                                       seed=seed, stage=stage, syllables=1)
            prefix = pcm_to_packets(sigh.samples)
            shift = len(prefix) + 2
            frames = {frame_time(frame_index(at) + shift): packets for at, packets in clip.keyframes.items()}
            add_audio(frames, 0, prefix)
            clip = PreprocessedClip(frames)
        with self.lock:
            game_reaction = situation.startswith('game_') and situation != 'game_invite'
            if game_context is not None and game_context != (self.game_generation, self.game.state):
                return
            if self.motion.stop_latched or self.lifecycle != 'awake':
                return
            if situation in LANDINGS:
                if client.robot_status & LANDING_FLAGS or not still and not self._turn_safe(time.monotonic()):
                    return _RETRY_LANDING
            if original_event is None and self._shake_priority(time.monotonic()) and situation != 'falling' and situation not in self.SHAKE_REACTIONS and not game_reaction:
                return False
            meeting_reaction = (situation == 'robot_greeting' and self.meeting_transport is not None
                                and self.meeting_channel is not None and self.meeting.phase == 'cooldown')
            if ((not self.brain.enabled and not game_reaction and situation != 'cube_colour' and not meeting_reaction)
                    or situation == 'robot_greeting' and not meeting_reaction
                    or self.brain_generation != generation or self.client is not client):
                return
            if self.state_at is None or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT:
                return
            if self.program.active or self.game.active and not game_reaction or self.navigation.active:
                return
            if situation == 'robot_greeting' and (self.motion.stop_latched
                    or self._robot_greeting_busy(time.monotonic())):
                return
            if spoken_text:
                current = {word.key: word for word in self.vocabulary.words if word.sayable}
                labels = getattr(getattr(self.vision, 'registry', None), 'labels', {})
                people = {self._person(label) for label in labels.values()} if isinstance(labels, dict) else set()
                if any(key not in current or current[key].category == 'name' and
                       (current[key].person_id not in people or current[key].text not in spoken_text)
                       for key in utterance.word_keys):
                    return False
            if (vocal or original_event is not None and original_event.kind == 'frustration') and not self.vocalizations_enabled:
                clip = original_clip
                vocal = None
                audio = None
            if original_event is not None:
                if original_event is not self._moteur_build:
                    return False
                if self._moteur_playback_blocked(original_event, client, time.monotonic()):
                    return _RETRY_LANDING
            refusal = self.motion.speech_refusal('compagnon', client)
            if refusal is not None:
                # Even an urgent reaction waits for held speech: its cancel would clear the sentence.
                return refusal if original_event is not None else False
            # A greeting cuts a background clip like an urgent reaction does.
            if urgent or original_event is not None and self.moteur.can_preempt(original_event):
                if original_event is not None:
                    self.moteur.finish('interrupted_by_' + original_event.kind)
                    if self.motion.origin == 'secousse':
                        self.motion.finish(self.motion.active)
                client.cancel_anim()
            duration = (max(clip.keyframes) / 1000.0 if clip.keyframes else 1.0) + .5
            if audio:
                duration = max(duration, len(audio) / 30.0 + .5)
            if original_event is not None and original_event.episode is not None:
                episode = self.episodes.current
                if episode is None or time.monotonic() + duration > episode.deadline:
                    return False
            self.companion_busy_until = time.monotonic() + duration
            self._companion_body_until = (time.monotonic() + duration if any(
                type(p).__name__ in ('AnimHead', 'AnimLift')
                for ps in clip.keyframes.values() for p in ps) and not self.motion.has_wheels(clip) else 0.0)
            client.enable_animations(True)
            clip = self._charger_calm_clip(client, clip)
            played = self.motion.play_clip('compagnon', client, self._charger_calm_clip(client, clip))
            if played is not None and not played:
                self._companion_body_until = 0.0
                self.companion_busy_until = time.monotonic()
                return played if original_event is not None else False
            self._companion_vocal_audio = tuple(audio) if vocal else ()
            if spoken_text and audio:
                # A sentence: later companion clips wait until the robot has played it.
                self.motion.hold_speech('compagnon', client, max(len(audio), max(clip.keyframes, default=0) * 30 / 1000))
            self.last_utterance = {'type': utterance.kind if spoken_text else
                                   ('babbling' if vocal and (utterance.text or utterance.kind == 'babbling') else
                                    'vocalization' if vocal else 'silence'),
                                   'texte': spoken_text, 'emotion': utterance.emotion}
            self._voice_pending = ({'utterance': utterance, 'generation': generation, 'client': client,
                                    'end': time.monotonic() + duration} if spoken_text else None)
            if situation == 'called_by_name' and self.name_look_until:
                self.name_look_until = time.monotonic() + duration + self.NAME_LOOK_S
            if situation == 'called_by_name' and self.name_focus_until:
                self.name_focus_until = time.monotonic() + duration + self.NAME_LOOK_S
            self._event(_('Reaction: {label}', label=i18n._(SITUATION_LABELS[situation]) if situation in SITUATION_LABELS else situation))
            # The vocal invitation is admitted and playing: publish it as a
            # display-only offer (direct, queued and engine paths alike). A
            # cube tap never accepts it; games start from the interface.
            self._publish_invitation_offer(situation, words, clip, generation, client)
            if on_admitted is not None:
                on_admitted()
            return True
