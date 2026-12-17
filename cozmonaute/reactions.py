"""Companion reactions: situation → animation from the local catalog, or a fallback.

With a local catalog, a reaction names an animation trigger of its trigger map
(``assets/animationGroupMaps/AnimationTriggerMap.json``); the trigger points to
a group (``assets/animationGroups/**/<group>.json``) of weighted clips, some
restricted to a head-angle range. Without a catalog, our own expressions and a
synthesized phrase are used instead. Nothing here is distributed with the
console: only the user's local files are read.
"""
import json
import math
import random
import time
from dataclasses import dataclass
from pathlib import Path
from .resource_install import assets_root
from .shake_detector import GYRO_RADPS_PROVISIONAL


@dataclass(frozen=True)
class Reaction:
    triggers: tuple          # tried in order; the first one with a playable clip wins
    fallback: str            # one of our sequences (rea:*)
    phrase: str | None = None
    speak: tuple = ()        # phrases said along with the clip (one at random), not only as fallback
    vary: bool = False       # try the triggers in random order: different clips each time
    sequence: str | None = None  # optional session-only authored sequence; fallback stays publicly playable


# spoken (French voice)
REACTIONS = {
    'sing': Reaction((), 'rea:chant'),
    'peekaboo': Reaction(('PeekABooShort',), 'rea:ravi'),
    'feed_request': Reaction(('FistBumpRequestOnce',), 'rea:curieux'),
    'needs_energy_mild': Reaction(('NeedsMildLowEnergyRequest',), 'rea:curieux'),
    'needs_energy_severe': Reaction(('NeedsSevereLowEnergyRequest',), 'rea:sommeil'),
    'bored_protest': Reaction(('FrustratedByFailure', 'DriveStartAngry'), 'rea:timide', vary=True),
    'frustrated': Reaction(('Shiver',), 'rea:timide'),
    'frustrated_strong': Reaction(('FrustratedByFailure',), 'rea:sursaut'),
    'escape_help': Reaction(('FrustratedByFailure', 'ReactToObstacle'), 'rea:sursaut'),
    'social_glance': Reaction(('LookInPlaceForFacesHeadMovePause',), 'rea:bonjour'),
    'startle': Reaction(('Surprise',), 'rea:sursaut', None),
    'robot_shaken': Reaction(('Surprise',), 'rea:sursaut', 'Oh !'),
    'robot_dizzy': Reaction(('DizzyReactionMedium', 'DizzyReactionSoft'), 'rea:curieux', 'Ça tourne…'),
    'robot_stunned': Reaction(('DizzyReactionSoft',), 'rea:curieux', None),
    'robot_groggy': Reaction(('DizzyReactionMedium', 'DizzyReactionSoft'), 'rea:curieux', None),
    'robot_groggy_strong': Reaction(('DizzyReactionHard', 'DizzyReactionMedium', 'DizzyReactionSoft'), 'rea:timide', None),
    'robot_recovery': Reaction(('DizzyReactionSoft',), 'rea:bonjour', None),
    'robot_annoyed': Reaction(('FrustratedByFailure', 'DriveStartAngry'), 'rea:timide', 'Doucement…'),
    'robot_greeting': Reaction(('AcknowledgeFaceUnnamed',), 'rea:bonjour', 'Salut, l’autre Cozmo !'),
    'hand_curious': Reaction(('CodeLabCurious',), 'rea:curieux', 'Bonjour petite main !'),
    'hand_wary': Reaction(('Shiver',), 'rea:timide', 'Doucement…'),
    'high_five_happy': Reaction(('MajorWin', 'CodeLabCelebrate'), 'rea:joie', 'Tape-m’en cinq !'),
    'high_five_timeout': Reaction(('Shiver',), 'rea:bonjour', 'Une autre fois !'),
    'sign_greet': Reaction(('AcknowledgeFaceUnnamed',), 'rea:bonjour', 'Bonjour !'),
    'sign_play': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:ravi', 'On joue ?'),
    'sign_praise': Reaction(('MajorWin', 'CodeLabCelebrate'), 'rea:joie', 'Bravo !'),
    'sign_yes': Reaction(('AcknowledgeFaceUnnamed',), 'rea:bonjour', 'Oui !'),
    'sign_no': Reaction(('AcknowledgeFaceUnnamed',), 'rea:curieux', 'D’accord.'),
    'colour_found': Reaction(('CodeLabCurious',), 'rea:ravi', 'Je reconnais le {couleur} !'),
    'gift_show': Reaction((), 'rea:joie', 'Un petit spectacle pour toi !', sequence='rea:cadeau'),
    'called_by_name': Reaction((), 'rea:bonjour', 'Oui ?', sequence='rea:reponse'),
    'touch_happy': Reaction(('OnWiggle',), 'rea:ravi', 'Hihi !'),
    'touch_annoyed': Reaction(('FrustratedByFailure', 'DriveStartAngry'), 'rea:timide', 'Doucement, s’il te plaît.'),
    'cube_discovery': Reaction(('ReactToNewBlockSmall',), 'rea:curieux', 'Tiens, je découvre ce cube !'),
    'cube_colour': Reaction(('CodeLabCurious',), 'rea:ravi', None),
    'cube_startle': Reaction(('Surprise',), 'rea:sursaut', 'Oh !'),
    'notice': Reaction(('ReactToNewBlockSmall',), 'rea:curieux', None),
    'game_invite': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:bonjour', 'On joue à {jeu} ?'),
    'game_sleep': Reaction(('IdleOnCharger',), 'rea:sommeil', None),
    'game_wake': Reaction(('Surprise',), 'rea:sursaut', None),
    'game_body_wake': Reaction(('Surprise',), 'rea:sursaut', None),
    'game_look': Reaction(('CodeLabCurious',), 'rea:curieux', None),
    'game_reset': Reaction(('AcknowledgeFaceUnnamed',), 'rea:bonjour', None),
    'game_win': Reaction(('MajorWin', 'CodeLabCelebrate'), 'rea:joie', 'Bravo !'),
    'game_encourage': Reaction(('AcknowledgeFaceUnnamed',), 'rea:bonjour', 'Bien essayé !'),
    'game_grumble': Reaction(('FrustratedByFailure', 'DriveStartAngry'), 'rea:curieux', 'Encore réveillé !'),
    'falling': Reaction(('ReactToFalling',), 'rea:curieux', 'Aaah !'),
    'picked_up': Reaction(('ReactToPickup',), 'rea:curieux', 'Hé ! Repose-moi !'),
    'held': Reaction(('ReactToPickup',), 'rea:curieux', 'On va où ?'),
    'put_down': Reaction(('ReactToUnexpectedMovement', 'DizzyReactionSoft'), 'rea:bonjour', 'Ouf !', vary=True),
    'upside_down': Reaction(('HiccupRobotOnBack', 'FlipDownFromBack'), 'rea:curieux', 'Au secours, je suis à l’envers !'),
    'on_back': Reaction(('FlipDownFromBack', 'HiccupRobotOnBack'), 'rea:curieux', 'Je suis sur le dos !'),
    'on_face': Reaction(('FacePlantRoll', 'FailedToRightFromFace'), 'rea:curieux', 'Aïe, mon nez !'),
    'on_left': Reaction(('ReactToOnLeftSide',), 'rea:curieux', 'Je suis tombé sur le côté !'),
    'on_right': Reaction(('ReactToOnRightSide',), 'rea:curieux', 'Je suis tombé sur le côté !'),
    'stuck_left': Reaction(('AskToBeRightedLeft', 'WaitOnSideLoop'), 'rea:curieux', 'Tu peux m’aider à me relever ?'),
    'stuck_right': Reaction(('AskToBeRightedRight', 'WaitOnSideLoop'), 'rea:curieux', 'Tu peux m’aider à me relever ?'),
    'stuck_over': Reaction(('FailedToRightFromFace', 'HiccupRobotOnFace'), 'rea:curieux', 'Retourne-moi s’il te plaît !'),
    'placed_on_charger': Reaction(('PlacedOnCharger',), 'rea:bonjour', 'Merci, je recharge !'),
    'cliff': Reaction(('ReactToCliff',), 'rea:curieux', 'Oh, un vide !'),
    'obstacle': Reaction(('ReactToObstacle',), 'rea:curieux', 'Oups, un obstacle !'),
    'poked': Reaction(('ReactToPokeStartled', 'ReactToPokeReaction', 'OnWiggle'), 'rea:curieux', 'Hihi !', vary=True),
    'cube': Reaction(('CubeMovedSense', 'BlockReact', 'AcknowledgeObject'), 'rea:curieux', 'Oh, un cube !', vary=True),
    # The cube was already taken out of view lately (world_model.py).
    'cube_again': Reaction(('CubeMovedUpset', 'CubeMovedSense', 'BlockReact'), 'rea:curieux', 'Encore !',
                           speak=('Encore !', 'Hé, mon cube !', 'Encore mon cube ?'), vary=True),
    'face': Reaction(('AcknowledgeFaceUnnamed', 'AcknowledgeFaceNamed'), 'rea:bonjour', 'Bonjour !'),
    # Three ways to meet a face, chosen by the brain so they do not repeat.
    'face_greet': Reaction(('OnSawNewUnnamedFace', 'AcknowledgeFaceUnnamed'), 'rea:bonjour', 'Coucou !',
                           speak=('Coucou !', 'Coucou toi !', 'Salut !'), vary=True),
    'face_track': Reaction(('InteractWithFacesInitialUnnamed', 'InteractWithFaceTrackingIdle'), 'rea:curieux', None),
    'face_play': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:bonjour', 'On joue ?',
                          speak=('On joue ?', 'Tape-m’en cinq !'), vary=True),
    # Life (docs/use-cases/a-birth-daily-life.md): always our own sequences, the same with or without a catalog.
    # The very first face after the birth: a start, then a long curious stare; a newborn does not talk yet.
    'first_face': Reaction((), 'rea:sursaut', None),
    # The first face after days without the robot: marked joy and a wish to play; never a reproach.
    'reunion': Reaction((), 'rea:joie', 'Te revoilà !',
                        speak=('Te revoilà ! On joue ?', 'Youpi, te revoilà ! On joue ?', 'Coucou ! On joue ?')),
    # Someone it remembers: stronger joy, with the name ({nom} is filled in by the session).
    'reunion_known': Reaction((), 'rea:joie_forte', 'Te revoilà !',
                              speak=('{nom} ! Te revoilà ! On joue ?', 'Youpi, {nom} est là ! On joue ?',
                                     'Coucou {nom} ! On joue ensemble ?')),
    # People (docs/use-cases/b-people.md); {nom} and {jeu} are filled in by the session.
    # Someone it knows (B1): eyes that widen, the name, an invitation to play, the last game played together.
    'face_known': Reaction(('AcknowledgeFaceNamed', 'NamedFaceInitialGreeting'), 'rea:ravi', 'Coucou !',
                           speak=('Coucou {nom} !', 'Salut {nom} !', 'Oh, {nom} !'), vary=True),
    'face_known_play': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:ravi', 'On joue ?',
                                speak=('{nom} ! On joue ?', 'On joue, {nom} ?', 'Tape-m’en cinq, {nom} !'), vary=True),
    'face_known_replay': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:ravi', 'On joue ?',
                                  speak=('{nom}, on rejoue au {jeu} ?', 'On rejoue au {jeu}, {nom} ?'), vary=True),
    # Calm is low: a quiet greeting, no invitation.
    'face_known_calm': Reaction(('AcknowledgeFaceNamed',), 'rea:bonjour', 'Bonjour.',
                                speak=('Ah, {nom}.', 'Bonjour {nom}.')),
    # A face it does not know yet (B2): a shy glance from where it stands, our own sequence, eyes only.
    'stranger_shy': Reaction((), 'rea:timide', None),
    # Making acquaintance (B3): an attentive look while the face is learned, then joy and the name.
    'acquaintance_study': Reaction((), 'rea:etude', None),
    'acquainted': Reaction((), 'rea:joie', 'Enchanté !',
                           speak=('Enchanté, {nom} !', '{nom} ! Je m’en souviendrai.',
                                  'Coucou {nom}, maintenant je te connais !')),
    # Someone was here a moment ago and left: ask for attention.
    'attention': Reaction(('NothingToDoBoredEvent', 'ComeHere_SearchForFace', 'LookInPlaceForFacesBodyPause'),
                          'rea:curieux', 'Hé ho !', speak=('Hé ho !', 'Tu es où ?', 'Coucou, tu reviens jouer ?'),
                          vary=True),
    'motion': Reaction(('Surprise', 'PounceInitial', 'ReactToNewBlockSmall'), 'rea:curieux', None, vary=True),
    'battery_low': Reaction(('NeedsMildLowEnergyRequest',), 'rea:curieux', 'Je suis fatigué.'),
    'battery_critical': Reaction(('NeedsSevereLowEnergyRequest',), 'rea:sommeil', 'Je suis très fatigué, je dois recharger.'),
    'bored': Reaction(('NothingToDoBoredIdle', 'NothingToDoBoredEvent', 'LookInPlaceForFacesHeadMovePause',
                       'Hiccup', 'CozmoSaysIdle', 'HikingLookAround', 'PetDetectionSneeze', 'CodeLabCurious',
                       'CodeLabSneeze', 'CodeLabIdle', 'OnboardingIdle', 'SparkIdle', 'PeekABooShort'), 'rea:curieux', None, vary=True),
    # Now and then, for fun.
    'fun': Reaction(('DanceMambo', 'OnWiggle', 'MajorWin', 'CodeLabCelebrate', 'CodeLabExcited', 'CodeLabHappy',
                     'OnboardingIdlePlay', 'FistBumpIdle'), 'rea:bonjour', None, speak=('Youpi !', 'Hihi !', 'Je danse !'),
                    vary=True),
    # A pause while exploring.
    'explore_look': Reaction(('LookInPlaceForFacesBodyPause', 'LookInPlaceForFacesHeadMovePause', 'AcknowledgeObject',
                              'HikingLookAround', 'CozmoSaysIdle', 'CodeLabCurious', 'PetDetectionSneeze'),
                             'rea:curieux', None, vary=True),
    'maintenance': Reaction(('CodeLabCurious',), 'rea:curieux', 'Un petit nettoyage me ferait du bien, quand tu voudras.'),
    # Cube play (cube_play.py).
    'cube_seen': Reaction(('ReactToNewBlockSmall', 'ReactToNewBlockBig', 'OnboardingReactToCube'), 'rea:curieux',
                          'Oh, un cube !', vary=True),
    'cube_ready': Reaction(('KnockOverEyes', 'RollBlockInitial', 'PounceInitial'), 'rea:curieux', None, vary=True),
    'cube_pounce': Reaction(('CubePouncePounceNormal', 'CubePouncePounceClose'), 'rea:curieux', None, vary=True),
    'cube_win': Reaction(('MajorWin', 'ReactToBlockPickupSuccess', 'KnockOverSuccess', 'RollBlockSuccess'),
                         'rea:bonjour', 'Youpi !', speak=('Youpi !', 'Gagné !', 'Trop bien !'), vary=True),
    'game_finish_win': Reaction(('MajorWin', 'ReactToBlockPickupSuccess', 'KnockOverSuccess'), 'rea:joie_forte',
                                'Bravo, tu as gagné !', speak=('Bravo, tu as gagné !', 'Bravo !', 'Tu as gagné !'), vary=True),
    'game_finish_lose': Reaction(('FrustratedByFailure', 'KnockOverFailure'), 'rea:curieux',
                                 'Perdu, on recommence ?', speak=('Perdu, on recommence ?', 'Presque !', 'Bien essayé !'),
                                 vary=True),
    'cube_sad': Reaction(('FrustratedByFailure', 'KnockOverFailure'), 'rea:curieux', 'Tant pis…',
                         speak=('Oh non…', 'Tant pis !'), vary=True),
    'cube_invite': Reaction(('ReactToNewBlockAsk', 'CubePounceGetReady'), 'rea:bonjour', 'Tape le cube !',
                            speak=('Tape le cube !', 'À toi, tape le cube !'), vary=True),
    'cube_inspect': Reaction(('AcknowledgeObject', 'ReactToNewBlockBig', 'BlockReact'), 'rea:curieux', None, vary=True),
    'cube_lost': Reaction(('LookInPlaceForFacesHeadMovePause', 'PounceFail'), 'rea:curieux', 'Où est passé le cube ?',
                          vary=True),
    # Someone too close or coming fast: scared (backs away), wary, or annoyed.
    'too_close_scared': Reaction(('Shocked', 'ReactToPokeStartled', 'Surprise'), 'rea:curieux', 'Oh là !',
                                 speak=('Oh là !', 'Tu m’as fait peur !', 'Aaah !'), vary=True),
    'too_close_wary': Reaction(('Shiver', 'Surprise'), 'rea:curieux', 'Hum…', vary=True),
    # Low confidence (moods.py) before a wheel activity: a doubtful pause.
    'hesitate': Reaction(('Shiver',), 'rea:curieux', 'Hum…', speak=('Hum…', 'Je ne suis pas sûr…', 'J’hésite…')),
    'too_close_annoyed': Reaction(('FrustratedByFailure', 'DriveStartAngry', 'CubeMovedUpset'), 'rea:curieux',
                                  'Pas si près !', speak=('Pas si près !', 'Hé, recule un peu !'), vary=True),
    # The app's IdleOnCharger is a sleep loop (snoring): awake on the charger, look around
    # instead; the companion really goes to sleep there after a while ('sleep' action).
    'idle_on_charger': Reaction(('NothingToDoBoredIdle',), 'rea:curieux', None),
}


class TriggerLibrary:
    """Resolves animation triggers to clip names available in the catalog."""

    def __init__(self, root, available, rng=None):
        self.root = Path(root)
        self.available = set(available)
        self.rng = rng or random.Random()
        self._groups = None
        self.mood = 'default'
        self.cooldowns = {}
        self._durations = {}
        self.last_clip = None
        self.alive = False

    def _load(self):
        assets = assets_root(self.root) / 'assets'
        groups = {}
        try:
            pairs = json.loads((assets / 'animationGroupMaps/AnimationTriggerMap.json').read_text(encoding='utf-8'))
            files = {p.stem: p for p in (assets / 'animationGroups').rglob('*.json')}
            for pair in pairs.get('Pairs', ()):
                path = files.get(pair.get('AnimName'))
                if path is None:
                    continue
                entries = json.loads(path.read_text(encoding='utf-8')).get('Animations', ())
                groups[pair['CladEvent']] = [e for e in entries if e.get('Name') in self.available]
        except (OSError, ValueError, KeyError):
            groups = {}
        self._groups = groups

    def members(self, triggers):
        """Adapt prepared local metadata for the fork's pure variant selector.

        The fork's file loader requires a fixed asset layout and a cooldown
        field. Our catalog already resolves the local layout and availability.
        """
        from pycozmo.anim import AnimationGroupMember

        if self._groups is None:
            self._load()
        members = {}
        for trigger in triggers:
            for entry in self._groups.get(trigger, ()):
                try:
                    member = AnimationGroupMember(
                        entry['Name'], entry.get('Weight', 1),
                        entry.get('CooldownTime_Sec', entry.get('Cooldown_s', 60)),
                        str(entry.get('Mood', 'Default')).capitalize(), entry.get('UseHeadAngle'),
                        entry.get('HeadAngleMin_Deg', -90), entry.get('HeadAngleMax_Deg', 90))
                except (TypeError, ValueError):
                    continue
                if (math.isfinite(member.weight) and member.weight >= 0
                        and math.isfinite(member.cooldown_time) and member.cooldown_time >= 0):
                    members.setdefault((member.name, member.mood), member)
        return tuple(members.values())

    def has(self, trigger):
        if self._groups is None:
            self._load()
        return bool(self._groups.get(trigger))

    def pick(self, trigger, head_deg=None):
        weights = self.variants(trigger, head_deg)
        if not weights:
            return None
        name = self.rng.choices(list(weights), list(weights.values()))[0]
        self.remember(name)
        return name

    def remember(self, name):
        if self.alive:
            self.last_clip = name
            self.cooldowns[name] = time.monotonic() + self._durations.get(name, 60.)

    def variants(self, trigger, head_deg=None):
        """Playable clip weights, so the session can avoid repeats across trigger groups."""
        if self._groups is None:
            self._load()
        entries = self._groups.get(trigger) or []
        if head_deg is not None:
            fitting = [e for e in entries if not e.get('UseHeadAngle')
                       or e.get('HeadAngleMin_Deg', -90) <= head_deg <= e.get('HeadAngleMax_Deg', 90)]
            entries = fitting or entries
        entries = ([e for e in entries if e.get('Mood', 'Default').lower() == self.mood]
                   or [e for e in entries if e.get('Mood', 'Default') == 'Default'] or entries)
        if self.alive:
            for entry in entries:
                seconds = entry.get('CooldownTime_Sec', entry.get('Cooldown_s', 60))
                if isinstance(seconds, (int, float)) and math.isfinite(seconds) and seconds >= 0:
                    self._durations[entry['Name']] = seconds
            entries = [e for e in entries if e['Name'] != self.last_clip] or entries
            now = time.monotonic()
            entries = [e for e in entries if self.cooldowns.get(e['Name'], 0) <= now] or entries
        return {e['Name']: max(float(e.get('Weight', 1.0)), .001) for e in entries}


def choose(situation, library=None, head_deg=None, *, chooser=None, moods=None, stage='adulte', traits=None):
    """(clip name or None, fallback sequence, phrase) for a companion situation."""
    reaction = REACTIONS[situation]
    rng = getattr(library, 'rng', None) or random
    spoken = (chooser.choose(situation + ':phrase', reaction.speak, moods, stage) if reaction.vary and chooser
              else rng.choice(reaction.speak)) if reaction.speak else None
    if reaction.sequence:
        return reaction.sequence, reaction.fallback, spoken or reaction.phrase
    if library is not None:
        if reaction.vary and chooser and hasattr(library, 'variants'):
            variants = {}
            for trigger in reaction.triggers:
                variants.update(library.variants(trigger, head_deg))
            if variants:
                for name in variants:
                    lower = name.lower()
                    trait = ('joueur' if any(word in lower for word in ('play', 'dance', 'fist', 'win'))
                             else 'prudent' if any(word in lower for word in ('shiver', 'shy', 'scared'))
                             else 'affectueux' if any(word in lower for word in ('greet', 'face', 'bonjour'))
                             else 'curieux')
                    variants[name] *= (traits or {}).get(trait, 1.0)
                if isinstance(library, TriggerLibrary) and library.alive:
                    now = time.monotonic()
                    variants = {k: v for k, v in variants.items() if k != library.last_clip} or variants
                    variants = {k: v for k, v in variants.items() if library.cooldowns.get(k, 0) <= now} or variants
                name = chooser.choose(situation + ':clip', variants, moods, stage)
                if isinstance(library, TriggerLibrary):
                    library.remember(name)
                return name, reaction.fallback, spoken
        triggers = list(reaction.triggers)
        if reaction.vary:
            rng.shuffle(triggers)
        for trigger in triggers:
            name = library.pick(trigger, head_deg)
            if name:
                return name, reaction.fallback, spoken
    return None, reaction.fallback, spoken or reaction.phrase


def body_gravity(accel, head_deg):
    """Accelerometer (in the head) rotated into the body frame: (x, y, z), z up when flat."""
    import math
    ax, ay, az = accel
    h = math.radians(head_deg)
    return ax * math.cos(h) - az * math.sin(h), ay, ax * math.sin(h) + az * math.cos(h)


def orientation(accel, head_deg, pitch_rad, previous='upright'):
    """'upright', 'upside_down', 'on_back', 'on_face', 'on_left' or 'on_right'.

    Measured on a robot (2026-11-13): flat, the body-frame z reads about
    +10,300 whatever the head angle. Thresholds keep a margin (hysteresis) so a
    tilted desk or a bump does not flicker the state.
    """
    if accel is None:
        return previous
    x, y, z = body_gravity(accel, head_deg)
    g = max((x * x + y * y + z * z) ** .5, 1.0)
    # Held between two faces the reading wavered and the reaction flipped every second
    # (nose/side, 2026-11-14): keep a lying orientation while its axis still dominates.
    still = {'upside_down': -z / g, 'on_left': y / g, 'on_right': -y / g, 'on_face': x / g, 'on_back': -x / g}
    if previous in still and still[previous] > .5 and (pitch_rad is None or abs(pitch_rad) <= 1.0
                                                         or previous in ('on_face', 'on_back')):
        return previous
    if pitch_rad is not None and pitch_rad > 1.0:
        return 'on_back'
    if pitch_rad is not None and pitch_rad < -1.0:
        return 'on_face'
    upright_limit = .55 if previous == 'upright' else .8
    if z / g > upright_limit:
        return 'upright'
    if z / g < -.7:
        return 'upside_down'
    if abs(y) / g > .7:
        return 'on_left' if y > 0 else 'on_right'
    if abs(x) / g > .7:
        return 'on_face' if x > 0 else 'on_back'
    return previous


class TapDetector:
    """Taps on the robot's body, from the head IMU in RobotState.

    The robot's own poke event was never received on firmware 2381 and its
    back touch value always read 0 (2026-11-13). Taps do show in the IMU: at
    rest the gyro reads exactly 0 rad/s and |accel| stays within ~±60 mm/s² of
    its mean; head and back taps gave gyro peaks of 0.06–0.36 rad/s and |accel|
    swings of 150–2,500 mm/s². Samples are only considered while the robot is
    still: no animation, head and lift in position, wheels stopped, not held.
    """
    GYRO = 0.04          # rad/s
    ACCEL = 300.0        # mm/s² away from the resting magnitude
    REFRACTORY = 1.0     # s: one tap reported per jolt
    SETTLE = 0.6         # s of stillness required after the robot moved itself

    def __init__(self):
        self.reset()

    def reset(self):
        self.baseline = None
        self.still_since = None
        self.last_tap = -1e9

    def update(self, now, accel, gyro, still):
        """Feed one RobotState sample; True when a tap is detected."""
        if accel is None or gyro is None:
            return False
        magnitude = sum(a * a for a in accel) ** .5
        if not still:
            self.still_since = None
            return False
        if self.still_since is None:
            self.still_since = now
            self.baseline = magnitude if self.baseline is None else self.baseline
            return False
        spin = sum(g * g for g in gyro) ** .5
        jolt = abs(magnitude - self.baseline) if self.baseline is not None else 0.0
        settled = now - self.still_since >= self.SETTLE
        if settled and (spin > self.GYRO or jolt > self.ACCEL) and now - self.last_tap >= self.REFRACTORY:
            self.last_tap = now
            return True
        if spin <= self.GYRO and jolt <= self.ACCEL:
            # Follow slow drift (temperature, desk tilt) only while nothing happens.
            self.baseline = magnitude if self.baseline is None else .98 * self.baseline + .02 * magnitude
        return False


class ImpactDetector:
    """Detect a grounded knock from a single acceleration magnitude sample.

    The provisional 3500 mm/s² deviation clears the measured touch range
    (up to 2500 mm/s²). Reject spin at the shake gyro onset (1.5 rad/s).
    Shake detection also uses sustained windowed energy.
    """

    ACCEL_DEVIATION = 3500.0  # mm/s² from nominal gravity
    REFRACTORY_S = 2.0

    def __init__(self):
        self.last_impact = -math.inf

    def update(self, now, accel, gyro, *, held=False, falling=False, shaking=False, driving=False):
        if (held or falling or shaking or driving or now - self.last_impact < self.REFRACTORY_S
                or accel is None or gyro is None or len(accel) != 3 or len(gyro) != 3
                or not all(math.isfinite(v) for v in (*accel, *gyro))):
            return False
        if (abs(math.hypot(*accel) - 9810.0) < self.ACCEL_DEVIATION
                or math.hypot(*gyro) >= GYRO_RADPS_PROVISIONAL):
            return False
        self.last_impact = now
        return True


# Off-charger battery voltage (V) → estimated charge (%), LiPo-like curve fitted
# to what this robot showed (2026-11-12/13): ~3.95 V after hours of use, the
# robot asks to recharge at 3.6 V and restarted at 3.4 V. Indicative only.
BATTERY_CURVE = ((3.45, 0), (3.55, 5), (3.60, 10), (3.65, 18), (3.70, 28), (3.75, 40), (3.80, 52),
                 (3.85, 63), (3.90, 72), (3.95, 80), (4.00, 87), (4.05, 93), (4.10, 98), (4.15, 100))


def gentle_touch(accel, gyro):
    """Classify a detected still contact from IMU samples, without side effects."""
    if not accel or not gyro or len(accel) != 3 or len(gyro) != 3:
        return False
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (*accel, *gyro)):
        return False
    return (max(abs(v) for v in gyro) <= .4
            and abs(math.sqrt(sum(v * v for v in accel)) - 9810.) <= 2500.)


def battery_percent(voltage):
    """Estimated charge in % from the off-charger voltage, or None when unknown."""
    if type(voltage) not in (int, float) or not 0 < voltage < 10:
        return None
    points = BATTERY_CURVE
    if voltage <= points[0][0]:
        return 0
    if voltage >= points[-1][0]:
        return 100
    for (v0, p0), (v1, p1) in zip(points, points[1:]):
        if v0 <= voltage <= v1:
            return round(p0 + (p1 - p0) * (voltage - v0) / (v1 - v0))
    return None


# Shared semantic mapping for the session voice planner; unknown reactions stay curious.
SPEECH_SITUATIONS = {
    **dict.fromkeys(('greet', 'greet_known', 'greet_unknown', 'first_face', 'reunion',
                     'reunion_known', 'sign_greet', 'face', 'face_greet', 'face_known', 'robot_greeting',
                     'face_known_calm', 'acquainted'), 'greeting'),
    **dict.fromkeys(('game_win', 'game_finish_win', 'cube_win', 'sign_praise', 'high_five_happy'), 'game_won'),
    **dict.fromkeys(('game_encourage', 'game_finish_lose', 'cube_sad'), 'game_lost'),
    **dict.fromkeys(('game_invite', 'sign_play', 'fun', 'gift_show', 'face_play', 'face_known_play',
                     'face_known_replay', 'cube_invite'), 'hungry_for_play'),
    **dict.fromkeys(('sleep', 'tired', 'game_sleep', 'battery_low', 'battery_critical', 'idle_on_charger'), 'tired'),
    **dict.fromkeys(('falling', 'picked_up', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right',
                     'hand_wary', 'too_close_scared', 'too_close_wary', 'stranger_shy', 'cliff',
                     'stuck_left', 'stuck_right', 'stuck_over'), 'scared'),
    **dict.fromkeys(('robot_shaken', 'robot_dizzy', 'cube_startle', 'game_wake', 'game_body_wake', 'startle', 'first_face', 'motion', 'obstacle', 'poked'), 'surprised'),
    **dict.fromkeys(('robot_annoyed', 'touch_annoyed', 'too_close_annoyed', 'cube_again', 'game_grumble'), 'angry'),
    'colour_found': 'colour_found',
}


def voice_emotion(situation):
    from .speech_development import EMOTIONS
    emotion = EMOTIONS.get(SPEECH_SITUATIONS.get(situation, situation), 'curiosité')
    if situation == 'first_face':
        emotion = 'surprise'
    if situation in ('touch_happy', 'gift_show', 'fun', 'cube_colour', 'put_down'):
        emotion = 'joie'
    return {'curiosité': 'curiosite', 'colère': 'colere'}.get(emotion, emotion)


# Provisional: three minutes between isolated caresses, pending hardware validation.
PROVISIONAL_CARESS_PRAISE_INTERVAL_S = 180.0


class CaressPraise:
    """Pure contact gate: wait for silence before rewarding a gentle isolated touch.

    IMU contacts cannot identify the exact head/back location. Repeated taps still
    reach the existing touch path; only their additional praise is suppressed.
    """
    ISOLATION_S = 3.0

    def __init__(self):
        self.last_touch = None
        self.pending = None
        self.last_praise = None
        self.last_caress = None

    def touch(self, now, *, gentle):
        isolated = self.last_touch is None or now - self.last_touch > self.ISOLATION_S
        self.last_touch = now
        self.pending = now if gentle and isolated else None

    def step(self, now, *, blocked=False):
        if blocked:
            self.pending = None
            self.last_touch = now
            return False
        if self.pending is None or now - self.pending <= self.ISOLATION_S:
            return False
        self.pending = None
        self.last_caress = now
        if self.last_praise is not None and now - self.last_praise < PROVISIONAL_CARESS_PRAISE_INTERVAL_S:
            return False
        self.last_praise = now
        return True
