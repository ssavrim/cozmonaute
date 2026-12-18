"""The companion loop: one tick into the original engine, and the intentions of explicit homing.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import time
from .. import expression
from .. import i18n
from ..i18n import _
from .common import RobotError


class BrainLoopMixin:
    """The companion loop: one tick into the original engine, and the intentions of explicit homing."""

    def _init_brain_loop_state(self):
        self.name_called_at = None
        self.positive_social = {}          # person label -> last praise/shared-game time
        self.intentions = set()
        self.brain_generation = 0

    def _face_in_view(self, now):
        return bool(self.last_face_seen_at and now - self.last_face_seen_at < 1.2)

    INVITATIONS = frozenset(('face_play', 'face_known_play', 'face_known_replay', 'sign_play',
                             'game_invite', 'invite_game', 'reunion', 'reunion_known'))

    def _invitation_game(self, words=None):
        """The game an invitation names (``words['jeu']``), Feu vert by default."""
        label = words.get('jeu') if isinstance(words, dict) else None
        return next((key for key in self.PLAYABLE_GAMES
                     if label in (self.GAME_LABELS[key], self.GAME_NAMES[key], key)), 'feu_vert')

    def _arm_game_invitation(self, game, now, *, generation=None, client=None):
        if (game in self.PLAYABLE_GAMES and not self.motion.stop_latched
                and (generation is None or generation == self.brain_generation)
                and (client is None or client is self.client)):
            self.game_invitation = (game, now + self.GAME_INVITATION_TAP_S)
            self._event(_('Invitation: {game}', game=i18n._(self.GAME_NAMES[game])))
            return True
        return False

    def _arm_invitation_if_played(self, situation, words, clip, generation, client):
        """Arm tap-to-accept only once the vocal invitation is admitted.

        Requesting, queueing or refusing an invitation reaction never arms
        it: a cube tap without a played vocal invitation must not start
        Feu vert. This is the single arming point, reached from clip
        admission for direct, queued and engine-played invitations alike;
        a silent clip (no audio track) does not arm either. Generation,
        client and Stop are rechecked at admission, under the session lock.
        """
        if situation not in self.INVITATIONS:
            return False
        if not any(type(packet).__name__ == 'OutputAudio'
                   for packets in clip.keyframes.values() for packet in packets):
            return False
        return self._arm_game_invitation(self._invitation_game(words), time.monotonic(),
                                         generation=generation, client=client)

    def _social_reaction(self, situation, client, now, *args):
        # Arming happens at clip admission (_arm_invitation_if_played), not
        # here: this reaction may be queued, refused or routed to the engine.
        self._companion_react(situation, client, now, *args)

    def _brain_tick(self, now):
        """The one decision point: the original engine arbitrates every free-play event."""
        self._retry_reactions(now)
        self._moteur_tick(now)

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
            self.motion.play_clip('compagnon', client, self._charger_calm_clip(client, PreprocessedClip(frames)))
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
        # One owner per event: if the engine (or the pending-reaction queue)
        # already owns this outcome situation, do not play it a second time.
        owned = (*self.moteur.pending, self.moteur.active, self._moteur_build)
        already_reacted = state == 'completed' and (
            self._landing_pending(outcome.reaction)
            or any(event is not None and event.situation == outcome.reaction for event in owned))
        self._mood_event(outcome.mood_event,
                         data=self._return_data(time.monotonic()) if intention == 'aller_chargeur' and state == 'completed' else None)
        if intention == 'aller_chargeur':
            self.home_purpose = None
        if not already_reacted and self.brain.enabled and self.client is client and self.phase == 'connected':
            self._companion_react(outcome.reaction, client, time.monotonic())
