"""Voice and speech: saved voice choice, utterances and the voice tick.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

from dataclasses import replace
import random
from .. import speech_development, vocalizations
from ..memory import MemoryClosed
from ..reactions import REACTIONS
from ..i18n import _


class SpeakingMixin:
    """Voice and speech: saved voice choice, utterances and the voice tick."""

    def _init_speaking_state(self):
        self.vocalizations_enabled = True
        self._voice_setting_pending = None
        self._voice_erased = False
        self._companion_vocal_audio = ()
        self.voice_personality = vocalizations.Personality()
        self.vocabulary = speech_development.Vocabulary()
        self.voice_seed = 0
        self.last_utterance = None
        self._voice_pending = None
        self._speech_new_word = None

    def _restore_voice(self, serial=None, *, persist=True):
        try:
            saved = self.memoire.load_voice() if self.memoire.is_open else None
        except MemoryClosed:
            saved = None
        except (ValueError, TypeError, KeyError):
            self._event(_('Invalid voice state: vocabulary reset.'))
            saved = None
        self._voice_pending = None
        self.last_utterance = None
        self.speech_stage = speech_development.SPEECH_BABILLAGE
        self.vocabulary = speech_development.Vocabulary.from_dict(saved['vocabulary']) if saved else speech_development.Vocabulary()
        self._speech_new_word = next((word.key for word in self.vocabulary.words
                                      if word.sayable and word.first_use is None), None)
        if saved:
            self.voice_personality = vocalizations.Personality(**saved['personality'])
            self.vocalizations_enabled = saved['enabled']
        else:
            # Stable per robot even after an explicit rebirth; no global RNG draws.
            seed = serial if serial is not None else int(self.memoire.robot or '0', 16)
            rng = random.Random(seed)
            self.voice_personality = vocalizations.Personality(rng.uniform(330, 530), rng.uniform(.85, 1.2))
            self.vocalizations_enabled = True
        if self._voice_setting_pending is not None:
            self.vocalizations_enabled = self._voice_setting_pending
        if persist and self._save_voice():
            self._voice_setting_pending = None

    def _save_voice(self):
        if self.memoire.is_open and not self.life_paused and not self._voice_erased:
            from dataclasses import asdict
            try:
                self.memoire.save_voice(asdict(self.voice_personality), self.vocabulary.to_dict(),
                                       self.vocalizations_enabled)
                return True
            except MemoryClosed:
                pass
        return False

    def _observe_speech(self, event):
        if self.life_paused or self._voice_erased:
            return
        # Event sources can have descriptive multiword labels outside the speech lexicon.
        try:
            updated = speech_development.observe_event(self.vocabulary, event)
        except ValueError:
            return
        if updated != self.vocabulary:
            previous = {word.key for word in self.vocabulary.words if word.sayable}
            self._speech_new_word = next((word.key for word in updated.words
                                         if word.sayable and word.key not in previous), self._speech_new_word)
            self.vocabulary = updated
            self._save_voice()

    def _voice_status(self):
        return {'vocalisations': self.vocalizations_enabled, 'stade': self.speech_stage,
                'vocabulaire': sum(word.sayable for word in self.vocabulary.words),
                'derniere_parole': self.last_utterance}

    def _voice_tick(self, now):
        pending = self._voice_pending
        if pending is None:
            return
        if (self.motion.stop_latched or self.brain_generation != pending['generation']
                or self.client is not pending['client'] or self.lifecycle != 'awake'):
            self._voice_pending = None
            return
        if now < pending['end']:
            return
        controller = getattr(self.client, 'anim_controller', None)
        queue = getattr(controller, 'queue', None)
        if queue is not None and not queue.is_empty():
            return
        self._voice_pending = None
        self.vocabulary = speech_development.record_use(self.vocabulary, pending['utterance'], self.memoire.clock())
        if self._speech_new_word in pending['utterance'].word_keys:
            self._speech_new_word = None
        self._save_voice()

    def _reaction_utterance(self, situation, words=None):
        from ..reactions import SPEECH_SITUATIONS, voice_emotion
        if situation in ('battery_low', 'battery_critical') and not self.motion.stop_latched:
            # A need, said in full whatever words he has learnt so far.
            return speech_development.Utterance('sentence', REACTIONS[situation].phrase, emotion=voice_emotion(situation))
        context = SPEECH_SITUATIONS.get(situation, situation)
        labels = getattr(getattr(self.vision, 'registry', None), 'labels', {})
        known = labels.values() if isinstance(labels, dict) else ()
        people = tuple(self._person(name) for name in known if self._person(name))
        game = None
        if situation in self.INVITATIONS:
            # The game this invitation will arm at admission, named from its
            # own words: a previously armed invitation must not rename it.
            game = self._invitation_game(words)
        elif situation.startswith('game_') and (self.game.active or self.game_recorded):
            game = self.game_name
        elif situation.startswith('cube_') and self.cube_play is not None:
            game = self.cube_play.game
        new_word = self._speech_new_word
        if game is None and new_word and new_word.startswith('game:'):
            new_word = None
        utterance = speech_development.plan_utterance(self.vocabulary, context, self.speech_stage,
            rng=self.speech_rng, known_people=() if situation == 'robot_greeting' else people,
            person_id=None if situation == 'robot_greeting' else self._person(self.face_name),
            colour=(words or {}).get('couleur'), game=game,
            new_word_key=new_word,
            sign=(words or {}).get('sign', self.mains_status.get('dernier_signe')
                                    if situation.startswith('sign_') else None),
            gesture=(words or {}).get('gesture', self.hand_events.get('gesture')
                                       if situation.startswith('hand_') else None),
            stopped=self.motion.stop_latched)
        return replace(utterance, emotion=voice_emotion(situation))

    def select_voice(self, variant):
        """Choose the speech synthesis voice (usable without a connected robot) and remember it."""
        self.media.speech.parse(variant)                    # ValueError : voix inconnue
        refusal = self.media.voice_refusal(variant)
        if refusal:
            raise ValueError(refusal)
        self.voice_variant = variant
        from ..voice import save_choice
        save_choice(variant)

    def delete_voice(self, ident):
        """Delete a downloaded Piper voice; if it was the current voice, go back to eSpeak NG."""
        self.media.speech.remove(ident)
        if not self.media.voice_usable(self.voice_variant):
            from ..voice import save_choice
            self.voice_variant = 'espeak:fr'
            save_choice(self.voice_variant)
