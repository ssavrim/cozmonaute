"""Companion reactions: situation → animation from the local catalog, or a fallback.

With a local catalog, a reaction names an animation trigger of its trigger map
(``assets/animationGroupMaps/AnimationTriggerMap.json``); the trigger points to
a group (``assets/animationGroups/**/<group>.json``) of weighted clips, some
restricted to a head-angle range. Without a catalog, our own expressions and a
synthesized phrase are used instead. Nothing here is distributed with the
console: only the user's local files are read.
"""
import json
import random
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Reaction:
    triggers: tuple          # tried in order; the first one with a playable clip wins
    fallback: str            # one of our sequences (rea:*)
    phrase: str | None = None
    speak: tuple = ()        # phrases said along with the clip (one at random), not only as fallback
    vary: bool = False       # try the triggers in random order: different clips each time


REACTIONS = {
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
    # The cube was already taken out of view lately (monde.py).
    'cube_again': Reaction(('CubeMovedUpset', 'CubeMovedSense', 'BlockReact'), 'rea:curieux', 'Encore !',
                           speak=('Encore !', 'Hé, mon cube !', 'Encore mon cube ?'), vary=True),
    'face': Reaction(('AcknowledgeFaceUnnamed', 'AcknowledgeFaceNamed'), 'rea:bonjour', 'Bonjour !'),
    # Three ways to meet a face, chosen by the brain so they do not repeat.
    'face_greet': Reaction(('OnSawNewUnnamedFace', 'AcknowledgeFaceUnnamed'), 'rea:bonjour', 'Coucou !',
                           speak=('Coucou !', 'Coucou toi !', 'Salut !'), vary=True),
    'face_track': Reaction(('InteractWithFacesInitialUnnamed', 'InteractWithFaceTrackingIdle'), 'rea:curieux', None),
    'face_play': Reaction(('FistBumpRequestOnce', 'PeekABooShort'), 'rea:bonjour', 'On joue ?',
                          speak=('On joue ?', 'Tape-m’en cinq !'), vary=True),
    # Life (docs/use_cases/a-naissance-quotidien.md): always our own sequences, the same with or without a catalog.
    # The very first face after the birth: a start, then a long curious stare; a newborn does not talk yet.
    'first_face': Reaction((), 'rea:sursaut', None),
    # The first face after days without the robot: marked joy and a wish to play; never a reproach.
    'reunion': Reaction((), 'rea:joie', 'Te revoilà !',
                        speak=('Te revoilà ! On joue ?', 'Youpi, te revoilà ! On joue ?', 'Coucou ! On joue ?')),
    # Someone it remembers: stronger joy, with the name ({nom} is filled in by the session).
    'reunion_known': Reaction((), 'rea:joie_forte', 'Te revoilà !',
                              speak=('{nom} ! Te revoilà ! On joue ?', 'Youpi, {nom} est là ! On joue ?',
                                     'Coucou {nom} ! On joue ensemble ?')),
    # People (docs/use_cases/b-personnes.md); {nom} and {jeu} are filled in by the session.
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
    'battery_low': Reaction(('NeedsMildLowEnergyRequest',), 'rea:curieux', 'Je commence à fatiguer.'),
    'battery_critical': Reaction(('NeedsSevereLowEnergyRequest',), 'rea:sommeil', 'Je dois recharger mes batteries !'),
    'bored': Reaction(('NothingToDoBoredIdle', 'NothingToDoBoredEvent', 'LookInPlaceForFacesHeadMovePause',
                       'Hiccup'), 'rea:curieux', None, vary=True),
    # Now and then, for fun.
    'fun': Reaction(('DanceMambo', 'OnWiggle', 'MajorWin'), 'rea:bonjour', None, speak=('Youpi !', 'Hihi !', 'Je danse !'),
                    vary=True),
    # A pause while exploring.
    'explore_look': Reaction(('LookInPlaceForFacesBodyPause', 'LookInPlaceForFacesHeadMovePause', 'AcknowledgeObject'),
                             'rea:curieux', None, vary=True),
    # Cube play (cube_play.py).
    'cube_seen': Reaction(('ReactToNewBlockSmall', 'ReactToNewBlockBig', 'OnboardingReactToCube'), 'rea:curieux',
                          'Oh, un cube !', vary=True),
    'cube_ready': Reaction(('KnockOverEyes', 'RollBlockInitial', 'PounceInitial'), 'rea:curieux', None, vary=True),
    'cube_pounce': Reaction(('CubePouncePounceNormal', 'CubePouncePounceClose'), 'rea:curieux', None, vary=True),
    'cube_win': Reaction(('MajorWin', 'ReactToBlockPickupSuccess', 'KnockOverSuccess', 'RollBlockSuccess'),
                         'rea:bonjour', 'Youpi !', speak=('Youpi !', 'Gagné !', 'Trop bien !'), vary=True),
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
    # Low confidence (humeurs.py) before a wheel activity: a doubtful pause.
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

    def _load(self):
        assets = self.root / 'obb/assets/cozmo_resources/assets'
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

    def has(self, trigger):
        if self._groups is None:
            self._load()
        return bool(self._groups.get(trigger))

    def pick(self, trigger, head_deg=None):
        """A clip for ``trigger`` (weighted; head-angle variants matched when known), or None."""
        if self._groups is None:
            self._load()
        entries = self._groups.get(trigger) or []
        if head_deg is not None:
            fitting = [e for e in entries if not e.get('UseHeadAngle')
                       or e.get('HeadAngleMin_Deg', -90) <= head_deg <= e.get('HeadAngleMax_Deg', 90)]
            entries = fitting or entries
        default = [e for e in entries if e.get('Mood', 'Default') == 'Default'] or entries
        if not default:
            return None
        weights = [max(float(e.get('Weight', 1.0)), 0.0) or 1.0 for e in default]
        return self.rng.choices(default, weights)[0]['Name']


def choose(situation, library=None, head_deg=None):
    """(clip name or None, fallback sequence, phrase) for a companion situation."""
    reaction = REACTIONS[situation]
    rng = getattr(library, 'rng', None) or random
    spoken = rng.choice(reaction.speak) if reaction.speak else None
    if library is not None:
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


# Off-charger battery voltage (V) → estimated charge (%), LiPo-like curve fitted
# to what this robot showed (2026-11-12/13): ~3.95 V after hours of use, the
# robot asks to recharge at 3.6 V and restarted at 3.4 V. Indicative only.
BATTERY_CURVE = ((3.45, 0), (3.55, 5), (3.60, 10), (3.65, 18), (3.70, 28), (3.75, 40), (3.80, 52),
                 (3.85, 63), (3.90, 72), (3.95, 80), (4.00, 87), (4.05, 93), (4.10, 98), (4.15, 100))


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
