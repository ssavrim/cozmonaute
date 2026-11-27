"""Companion supervisor: pure decisions from observations; RobotSession owns I/O.

``step`` returns a list of actions, each a tuple:
    ('react', situation)   play the reaction for that situation (reactions.REACTIONS)
    ('stop_search',)       stop any wheel motion started by the companion
    ('search',)            look around for a person (rotation in place)
    ('explore',)           wander for a while (explore.py): edges and obstacles handled there
    ('turn_to_face',)      turn head and body toward the face in view (a few seconds)
    ('track_face', s)      keep the face in view for s seconds
    ('back_away',)         back up a few centimetres (someone came too close)
    ('play_cube',)         go and play with the cube in view (cube_play.py)
    ('look_for_cube',)     turn around looking for the cube that just moved
    ('recharge',)          drive back to the charger (its pose is known)
    ('find_charger',)      look around for the charger, then dock
    ('leave_charger',)     drive off the charger once charged
    ('sleep',)             fall asleep on the charger while it charges (RobotSession wakes it)
    ('halt',)              stop everything (link lost)
Being lifted, flipped or put down is something to react to, not a reason to stop.

Energy: off the charger, the battery decisions use the voltage filtered by RobotSession (a median of the last seconds)
once it stayed under a threshold for a while; just after leaving the charger, only a clearly empty battery brings Cozmo
back. It leaves the charger once it charged during the stay and stopped, after a minimum stay, or after a long one;
back soon for a low battery, it charges longer the next time and says so when called.

Life (docs/use_cases/a-naissance-quotidien.md): just after its birth, the first face Cozmo sees makes it start,
then stare (``first_face``); after days without the robot, the first face is met with marked joy, stronger for
someone it remembers, followed by a wish to play (``reunion``). Never a reproach for the absence.

People (docs/use_cases/b-personnes.md): someone recognized is greeted by name once per visit, curious and playful,
reminded of the last game played together, more reserved when calm is low; with several people, each one is greeted
once, the best known first. Once at least one face is recorded, a face it does not recognize makes it shy: it keeps its
distance and glances at the person now and then, and after a few calm glances in the same visit it trusts them and
meets them as a friend. That trust lives only in this object and is forgotten when the visit ends. With nobody
recorded (``known_people`` 0), every face is met as before.

Moods (``Observation.mood``, docs/specs/etats-personnage.md) tilt the choices: weights of the
variants, delays, hesitation before a wheel activity, calming down after being over-solicited.
With every mood at 0 (or none given), every factor is exactly 1 and the decisions are unchanged.
"""
from dataclasses import dataclass, field
import math
import random


@dataclass(frozen=True)
class Observation:
    now: float
    link_ok: bool
    camera_ok: bool = False
    picked_up: bool = False
    falling: bool = False
    cliff: bool = False
    orientation: str = 'upright'
    on_charger: bool = False
    battery_voltage: float = 4.0
    poked: bool = False
    cube_tapped: bool = False
    face: bool = False
    face_close: bool = False           # a face very close, or coming fast
    cube_seen: bool = False            # a cube marker in view, within reach
    cube_playing: bool = False         # a cube game is running
    cube_taken: int = 0                # a cube was just taken out of view: how many times in the last 7 days
    cube_recently_seen: bool = False   # a cube was in view during the last few seconds
    motion: bool = False
    searching: bool = False
    search_reason: str | None = None
    exploring: bool = False            # an exploration run is moving the robot
    busy: bool = False                 # a reaction animation is still playing
    charger_known: bool = False        # return_to_charger is possible from here
    docking: bool = False              # a return to the charger (or a search for it) is running
    charging: bool = False             # the robot reports charging current
    charger_for: float | None = None   # seconds on the charger as the session measured it (survives restarts)
    charge_seen: bool = False          # the charging flag was on during this stay on the charger (session)
    charge_ended_for: float | None = None  # seconds since the charging flag went off after being on in this stay
    weak_stay: bool = False            # back on the charger for a low battery soon after leaving it: charge longer
    battery_filtered: float | None = None  # off the charger: median voltage of the last seconds; None: battery_voltage
    off_charger_for: float | None = None   # seconds since the robot left its charger, None when unknown
    can_find_charger: bool = False     # camera and marker catalog available for a visual search
    wheels_allowed: bool = True        # companion may rotate or drive
    can_explore: bool = False          # companion may wander (setting, and wheels allowed)
    mood: dict = field(default_factory=dict)        # humeurs.MOODS -> value in [-1, 1]
    mood_cause: dict = field(default_factory=dict)  # mood -> short French explanation
    first_face: bool = False           # born, and no face seen yet
    reunion_days: float = 0.0          # days without the robot before this connection, until someone is met
    reunion_known: bool = False        # the face in view is someone remembered from before the absence
    faces: int = 0                     # how many faces are in view
    known_people: int = 0              # people whose face is recorded: an unrecognized face is a stranger only then
    people: tuple = ()                 # people recognized in view, best known first: (name, past visits, last game)


@dataclass
class _Memory:
    orientation: str = 'upright'
    picked_up: bool = False
    falling: bool = False
    on_charger: bool | None = None
    charger_since: float | None = None
    full_since: float | None = None
    charge_seen: bool = False          # the charging flag was on during this stay
    low_since: float | None = None     # the voltage is under the low threshold since then
    critical_since: float | None = None
    disturbed: bool = False            # was held or flipped: react when put back
    called_at: float | None = None     # last tap or cube handling while on the charger
    last: dict = field(default_factory=dict)


class CompanionBrain:
    FACE_LOST_DELAY = 12.0
    GREETING_COOLDOWN = 45.0
    SEARCH_COOLDOWN = 20.0
    MAX_SEARCH_ATTEMPTS = 3
    HELD_REPEAT = 10.0
    STUCK_REPEAT = 8.0
    ORIENTATION_REPEAT = 5.0
    POKE_COOLDOWN = 6.0
    CUBE_COOLDOWN = 8.0
    MOTION_COOLDOWN = 30.0
    IDLE_MIN, IDLE_MAX = 20.0, 40.0
    # Meeting a face: greet, follow it with the eyes, or invite to play; never the same twice.
    FACE_MODES = (('greet', .45), ('track', .35), ('play', .20))
    TRACK_MIN, TRACK_MAX = 8.0, 15.0            # the app tracks a face 8–15 s
    # Someone was here and left: call them back now and then.
    ATTENTION_AFTER, ATTENTION_WINDOW = 20.0, 150.0
    ATTENTION_COOLDOWN = 35.0
    MAX_ATTENTION = 3
    # Too close: scared (backs away), wary or annoyed, varied.
    CLOSE_MODES = (('scared', .4), ('wary', .3), ('annoyed', .3))
    CLOSE_COOLDOWN = 12.0
    FUN_CHANCE = .2                   # idle moments that become a little dance or wiggle
    # Calmer pace (2026-11-14): with constant activity the battery went from 3.8 to 3.6 V in about
    # 30 min. Longer pauses between wheel activities stretch a session.
    CUBE_PLAY_COOLDOWN = 90.0
    # Between explorations: rest, look around, play an idle animation.
    EXPLORE_REST_MIN, EXPLORE_REST_MAX = 60.0, 150.0
    # Moods: weight of a variant times (1 + MOOD_WEIGHT × mood), kept within these factors of its weight.
    MOOD_WEIGHT = .5
    MOOD_WEIGHT_MIN, MOOD_WEIGHT_MAX = .1, 2.0
    CUBE_PLAY_COOLDOWN_MIN, CUBE_PLAY_COOLDOWN_MAX = 45.0, 180.0
    EXPLORE_REST_MOOD = .3
    EXPLORE_REST_FACTOR_MIN, EXPLORE_REST_FACTOR_MAX = .7, 1.5
    # Low confidence: hesitate before a wheel activity; lower still, give it up for a while.
    HESITATE_BELOW, GIVE_UP_BELOW = -.3, -.6
    HESITATE_POSTPONE = 60.0
    # Over-solicited: no wandering nor looking for people, annoyed by touches, until calmer.
    AGITATED_BELOW, CALMED_ABOVE = -.5, -.2
    # Wanting company: call people back more often and look for them sooner.
    SOCIAL_ABOVE = .5
    SOCIAL_MAX_ATTENTION = 5
    SOCIAL_FACE_LOST_FACTOR = .7
    # Battery thresholds (V) off the charger, on the filtered voltage (Observation.battery_filtered); a full battery
    # reads ~4.1–4.6 V on the charger, 3.73 V at rest after a charge that was not full (2026-11-27).
    BATTERY_LOW = 3.7
    BATTERY_CRITICAL = 3.6
    LOW_REPEAT = 120.0
    CRITICAL_REPEAT = 60.0
    RECHARGE_RETRY = 90.0
    # A dip under load (wheels, an animation) is not an empty battery: the filtered voltage must stay under a threshold
    # this long before it counts. Provisional, to be measured during the validation.
    BATTERY_LOW_FOR = 10.0
    # Just after leaving the charger the voltage sags under the load of the wheels (left at 3.73 V at rest and went
    # straight back on 2026-11-27): for this long, only a voltage this far under the critical threshold brings it back.
    # Provisional, to be measured during the validation (journal: voltage 10 s and 60 s after leaving).
    SETTLE_AFTER_LEAVE = 120.0
    SETTLE_MARGIN = .1
    # Leave the charger once charging was seen, then stopped for a while, after a minimum charge; or after a long charge.
    # "Not charging" alone does not mean full: this robot also stops charging with a weak battery.
    FULL_FOR = 30.0
    # The charging flag can stay on (top-up charging), or never show: leave after this much anyway.
    MAX_CHARGE = 1800.0
    # The charging flag sometimes drops early (left at 3.97 V on 2026-11-14): stay at least this long.
    MIN_CHARGE = 900.0
    # Back on the charger for a low battery soon after leaving it (RobotSession.QUICK_RETURN): this stay is longer, and
    # a call waits for WEAK_CALL_CHARGE. Provisional: to be compared with the time on the charger in the journal.
    WEAK_MIN_CHARGE = 2700.0
    WEAK_MAX_CHARGE = 5400.0
    WEAK_CALL_CHARGE = 900.0
    # A visual search that fails costs battery: wait longer after each failure.
    SEARCH_RETRY_DELAYS = (90.0, 150.0, 240.0, 360.0)
    # Called (a tap, a cube handled) while on the charger: leave it at once when it charged during this stay and then
    # stopped charging (FULL_FOR), otherwise after this minimum charge. The call counts for a while, so that a robot
    # that it wakes has the time to wake up.
    CALL_MIN_CHARGE = 120.0
    CALL_VALID = 30.0
    CALL_REFUSED = 'On m’appelle, mais je dois encore charger un peu'
    CALL_WEAK = 'Ma batterie est encore faible : je recharge'
    # Charging: fall asleep after this long without anything happening (as the app does).
    SLEEP_AFTER = 45.0
    # Reunion: a moment for the face to be recognized, then the invitation to play comes this long after the joy.
    REUNION_NAME_WAIT = 1.5
    REUNION_PLAY_AFTER = 12.0
    # People (docs/use_cases/b-personnes.md). A visit ends after this long without any face, as in RobotSession.
    VISIT_GAP = 60.0
    # Someone it knows, greeted by name once per visit: a greeting or an invitation to play.
    KNOWN_MODES = (('greet', .5), ('play', .5))
    KNOWN_PLAY = 1.3                   # later meetings in the visit: play a little more likely
    FAMILIAR_VISITS = 5                # past visits from which it knows someone well
    FAMILIAR_PLAY = 1.5                # and invites them to play more often
    KNOWN_RESERVED_BELOW = -.3         # calm lower than this: a quiet greeting, no invitation
    # A face it does not recognize, once someone is known: a moment to recognize it, then shy glances (no approach,
    # no game). TAME_AFTER calm glances in the same visit, one more for a low confidence and one for a low calm, and it
    # trusts the person; coming too close takes one glance back. Someone known recognized this recently makes an
    # unrecognized face probably theirs (recognition flickers), and a newcomer less scary.
    STRANGER_WAIT = 1.5
    STRANGER_COOLDOWN = 15.0
    TAME_AFTER = 3
    WARY_BELOW = -.3
    KNOWN_HOLD = 30.0
    STRANGER_CLOSE = {'scared': 1.5, 'annoyed': .5}

    def __init__(self, rng=None, battery_low=None, battery_critical=None):
        self.rng = rng or random.Random()
        # Adjustable per robot (companion_settings); kept across start/stop.
        self.battery_low = self.BATTERY_LOW if battery_low is None else battery_low
        self.battery_critical = self.BATTERY_CRITICAL if battery_critical is None else battery_critical
        self.enabled = False
        self.state = 'off'
        self.reason = 'Mode compagnon désactivé'
        self.started_at = 0.0
        self.last_face_at = None
        self.last_search_at = None
        self.search_attempts = 0
        self.was_searching = False
        self.memory = _Memory()
        self.next_idle_at = 0.0
        self.next_explore_at = 0.0
        self.sleep_ready_at = None
        self.last_face_mode = None
        self.last_close_mode = None
        self.find_attempts = 0
        self.attention_calls = 0
        self.agitated = False
        self.reunion_face_since = None     # a face in view during a pending reunion, since then
        self.play_wish = False             # after a reunion: the next face meeting is an invitation to play
        self.visit = None                  # the people of the current visit (greeted, trust of a stranger), RAM only
        self.last_visit = None             # the visit that just ended
        self.face_since = None             # a face continuously in view since then

    def start(self, now):
        self.__init__(self.rng, self.battery_low, self.battery_critical)
        self.enabled = True
        self.started_at = now
        self.next_idle_at = now + self.rng.uniform(self.IDLE_MIN, self.IDLE_MAX)
        self.next_explore_at = now + self.rng.uniform(5.0, 15.0)
        self.state, self.reason = 'observing', 'Observation de l’environnement'

    def woke(self, now):
        """The robot woke up (touched, lifted, charged): stay awake a while before sleeping again."""
        self.sleep_ready_at = now + self.SLEEP_AFTER

    def called(self, now):
        """Someone called the robot (the tap or the cube that woke it on its charger); step() decides."""
        self.memory.called_at = now

    def stop(self, reason='Mode compagnon arrêté'):
        self.enabled = False
        self.state, self.reason = 'off', reason

    def _ready(self, key, now, cooldown):
        last = self.memory.last.get(key)
        if last is None or now - last >= cooldown:
            self.memory.last[key] = now
            return True
        return False

    def _set(self, state, reason):
        self.state, self.reason = state, reason

    @staticmethod
    def _mood(obs, name):
        value = obs.mood.get(name, 0.0)
        return min(max(float(value), -1.0), 1.0) if type(value) in (int, float) and math.isfinite(value) else 0.0

    @staticmethod
    def _why(obs, name):
        cause = obs.mood_cause.get(name)
        return ' ({})'.format(cause) if cause else ''

    def _choose(self, modes, last, factors):
        """A weighted variant other than the last one; factors tilt the weights (1 when moods are neutral)."""
        modes = [(m, min(max(w * factors.get(m, 1.0), w * self.MOOD_WEIGHT_MIN), w * self.MOOD_WEIGHT_MAX))
                 for m, w in modes if m != last]
        return self.rng.choices([m for m, _ in modes], [w for _, w in modes])[0]

    def _hesitant(self, obs, lead, activity, postpone):
        """A wheel activity chosen by the companion, after a hesitation when confidence is low."""
        confidence = self._mood(obs, 'confiance')
        if confidence >= self.HESITATE_BELOW:
            return lead + [activity]
        stops = [action for action in lead if action[0] != 'react']
        if confidence < self.GIVE_UP_BELOW:
            postpone()
            self._set('hesitating', 'Je n’ose pas' + self._why(obs, 'confiance'))
            return stops + [('react', 'hesitate')]
        self._set('hesitating', 'J’hésite' + self._why(obs, 'confiance'))
        return stops + [('react', 'hesitate'), activity]

    def _life_meeting(self, obs, now, stop_wheels):
        """The first face of its life, or the first face after a long absence; None otherwise."""
        if not obs.face:
            self.reunion_face_since = None
            return None
        if obs.first_face:
            self._met(now)
            self._greeted(obs)
            self.memory.last['too_close'] = now       # the start is the reaction to this face
            self._set('reacting', 'Mon tout premier visage !')
            return stop_wheels + [('react', 'first_face'), ('track_face', self.TRACK_MAX)]
        if obs.reunion_days <= 0:
            return None
        if self.reunion_face_since is None:
            self.reunion_face_since = now
        if not obs.reunion_known and now - self.reunion_face_since < self.REUNION_NAME_WAIT:
            self._set('interacting', 'Visage détecté')
            return stop_wheels                        # a moment to recognize who it is
        self._met(now)
        if obs.reunion_known:
            self._greeted(obs)
        self.memory.last['greet'] = now - self.GREETING_COOLDOWN + self.REUNION_PLAY_AFTER
        self.memory.last.pop('cube_seen', None)       # a cube in view: play at once
        self.play_wish = True
        days = int(obs.reunion_days)
        self._set('reacting', 'Te revoilà ! {} jours sans se voir'.format(days) if days >= 2 else 'Te revoilà !')
        return stop_wheels + [('turn_to_face',), ('react', 'reunion_known' if obs.reunion_known else 'reunion')]

    def _met(self, now):
        self.last_face_at = now
        self.search_attempts = self.attention_calls = 0
        self.reunion_face_since = None
        self.sleep_ready_at = now + self.SLEEP_AFTER
        self.next_explore_at = max(self.next_explore_at, now + self.rng.uniform(20.0, 40.0))

    # --- People (docs/use_cases/b-personnes.md) ---------------------------------

    def _track_visit(self, obs, now):
        """Who is met during this visit, and how far a stranger is trusted; forgotten once the visit ends."""
        if self.visit is not None and now - self.visit['last'] > self.VISIT_GAP:
            self.last_visit, self.visit = self.visit, None
        if not obs.face:
            self.face_since = None
            return
        if self.face_since is None:
            self.face_since = now
        if self.visit is None:
            self.visit, self.last_visit = self._new_visit(now), None
        self.visit['last'] = now
        if obs.people:
            self.visit['known_at'] = now

    @staticmethod
    def _new_visit(now):
        return {'last': now, 'greeted': set(), 'known_at': None, 'calm': 0, 'shy': 0, 'tamed': False}

    def _greeted(self, obs):
        """A life reaction met the person in view: no second greeting by name in this visit."""
        if self.visit is not None and obs.people:
            self.visit['greeted'].add(obs.people[0][0])

    def _stranger(self, obs, now, waited=True):
        """A face it does not recognize, while someone is known and nobody known was recognized lately."""
        v = self.visit
        return (v is not None and obs.face and obs.known_people > 0 and not obs.people and not v['tamed']
                and (v['known_at'] is None or now - v['known_at'] > self.KNOWN_HOLD)
                and (not waited or now - self.face_since >= self.STRANGER_WAIT))

    def _left_shy(self):
        """The person who just left was a stranger it did not trust yet: no calling them back."""
        v = self.visit or self.last_visit
        return bool(v and v['shy'] and not v['tamed'] and v['known_at'] is None)

    def _tame_needed(self, obs):
        return (self.TAME_AFTER + (self._mood(obs, 'confiance') < self.WARY_BELOW)
                + (self._mood(obs, 'calme') < self.WARY_BELOW))

    def _people(self, obs, now, stop_wheels):
        """Someone known not yet greeted in this visit, or a stranger; None to meet the face as usual."""
        if self.visit is None:
            return None
        for name, visits, game in obs.people:
            if name not in self.visit['greeted']:
                return self._greet_known(obs, now, stop_wheels, name, visits, game)
        if obs.people or not self._stranger(obs, now, waited=False):
            return None
        if not self._stranger(obs, now):
            return stop_wheels                        # a moment to recognize who it is
        return self._stranger_meeting(obs, now, stop_wheels)

    def _greet_known(self, obs, now, stop_wheels, name, visits, game):
        """B1: curious and playful, by name; the last game played together; quiet when calm is low."""
        self.visit['greeted'].add(name)
        self.memory.last['greet'] = now
        well = visits >= self.FAMILIAR_VISITS
        who = ('Je connais bien ' if well else 'Je connais ') + name
        words = {'nom': name}
        lead = stop_wheels + [('turn_to_face',)]
        if self._mood(obs, 'calme') < self.KNOWN_RESERVED_BELOW:
            self.last_face_mode = 'greet'
            self._set('interacting', who + ', mais j’ai besoin de calme' + self._why(obs, 'calme'))
            return lead + [('react', 'face_known_calm', words)]
        if self.play_wish:
            self.play_wish, mode = False, 'play'
        else:
            mode = self._choose(self.KNOWN_MODES, None,
                                {'play': (1 + self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer'))
                                 * (self.FAMILIAR_PLAY if well else 1.0),
                                 'greet': 1 + self.MOOD_WEIGHT * self._mood(obs, 'sociabilite')})
        self.last_face_mode = mode
        if mode == 'play' and game:
            self._set('interacting', '{} : on rejoue au {} ?'.format(who, game))
            return lead + [('react', 'face_known_replay', dict(words, jeu=game))]
        if mode == 'play':
            self._set('interacting', who + ' : on joue ?')
            return lead + [('react', 'face_known_play', words)]
        self._set('interacting', who + ' : coucou !')
        return lead + [('react', 'face_known', words)]

    def _stranger_meeting(self, obs, now, stop_wheels):
        """B2: shy glances from where it stands, then trust after enough calm ones in this visit."""
        v = self.visit
        if not self._ready('stranger', now, self.STRANGER_COOLDOWN):
            return []                                 # keeps its distance: no greeting, no approach, no game
        needed = self._tame_needed(obs)
        if v['calm'] >= needed:
            v['tamed'] = True
            self.memory.last['greet'] = now
            self.last_face_mode = 'greet'
            self._set('interacting', 'Je commence à te faire confiance')
            return stop_wheels + [('turn_to_face',), ('react', 'face_greet')]
        v['calm'] += 1
        v['shy'] += 1
        why = (self._why(obs, 'calme') if self._mood(obs, 'calme') < self.WARY_BELOW
               else self._why(obs, 'confiance') if self._mood(obs, 'confiance') < self.WARY_BELOW else '')
        self._set('reacting', ('Je m’habitue à toi…' if v['calm'] >= needed else 'Je ne te connais pas encore…') + why)
        return stop_wheels + [('react', 'stranger_shy')]

    def studying(self, now):
        """B3: the person asked to be recorded; RobotSession stages it."""
        self._set('reacting', 'J’apprends ton visage…')

    def study_failed(self):
        self._set('reacting', 'Je n’ai pas bien vu ton visage')

    def acquainted(self, now, name):
        """B3: the face is recorded; the joy is the greeting of this visit."""
        if self.visit is None:
            self.visit = self._new_visit(now)
        self.visit['greeted'].add(name)
        self.visit['known_at'] = now
        self.memory.last['greet'] = now
        self._met(now)
        self._set('reacting', 'Enchanté, {} ! Maintenant je te connais'.format(name))

    def _interactions(self, obs, now, stop_wheels):
        """Touch, cube, face and motion reactions; None when nothing happened."""
        if obs.busy:
            return None
        meeting = self._life_meeting(obs, now, stop_wheels)
        if meeting is not None:
            return meeting
        if obs.poked or obs.cube_tapped or obs.face:
            self.sleep_ready_at = now + self.SLEEP_AFTER
            # Stay with whoever is there instead of wandering off right away.
            self.next_explore_at = max(self.next_explore_at, now + self.rng.uniform(20.0, 40.0))
        if obs.poked and self._ready('poke', now, self.POKE_COOLDOWN):
            if self.agitated:
                self._set('reacting', 'Touché, agacé' + self._why(obs, 'calme'))
                return stop_wheels + [('react', 'too_close_annoyed')]
            self._set('reacting', 'Touché')
            return stop_wheels + [('react', 'poked')]
        if obs.cube_tapped and self._ready('cube', now, self.CUBE_COOLDOWN):
            reaction = 'cube'
            if obs.cube_taken >= 2:
                reaction = 'cube_again'
                self._set('reacting', 'On m’a déjà pris mon cube {} fois cette semaine'.format(obs.cube_taken))
            else:
                self._set('reacting', 'Cube manipulé')
            if (obs.wheels_allowed and not obs.on_charger and not obs.cube_recently_seen and obs.camera_ok
                    and not obs.cube_playing):
                # It moved but it is out of view: go and look for it.
                return self._hesitant(obs, stop_wheels + [('react', reaction)], ('look_for_cube',), lambda: None)
            return stop_wheels + [('react', reaction)]
        if obs.face_close and self._ready('too_close', now, self.CLOSE_COOLDOWN):
            self.last_face_at = now
            factors = {'annoyed': 1 - self.MOOD_WEIGHT * self._mood(obs, 'calme'),
                       'wary': 1 - self.MOOD_WEIGHT * self._mood(obs, 'confiance')}
            stranger = self._stranger(obs, now)
            if stranger:
                # Someone it does not know yet: rather scared than annoyed, and a step back in its trust.
                factors = {m: factors.get(m, 1.0) * self.STRANGER_CLOSE.get(m, 1.0) for m, _ in self.CLOSE_MODES}
                self.visit['calm'] = max(0, self.visit['calm'] - 1)
            mode = self._choose(self.CLOSE_MODES, self.last_close_mode, factors)
            self.last_close_mode = mode
            self.memory.last['greet'] = now           # no greeting on top of it
            self._set('reacting', 'Trop près ! Je ne te connais pas encore' if stranger else 'Trop près !')
            actions = stop_wheels + [('react', 'too_close_' + mode)]
            if mode == 'scared' and obs.wheels_allowed and not obs.on_charger:
                actions.append(('back_away',))
            return actions
        if obs.face:
            self.last_face_at = now
            self.search_attempts = self.attention_calls = 0
            meeting = self._people(obs, now, stop_wheels)
            if meeting is not None:
                return meeting
            self._set('interacting', 'Visage détecté')
            if self._ready('greet', now, self.GREETING_COOLDOWN):
                mode = self._face_mode(obs)
                if mode == 'track':
                    if obs.faces >= 2 and obs.people:
                        self._set('interacting', 'Je regarde surtout ' + obs.people[0][0])
                    return stop_wheels + [('react', 'face_track'),
                                          ('track_face', self.rng.uniform(self.TRACK_MIN, self.TRACK_MAX))]
                if mode == 'play':
                    return stop_wheels + [('turn_to_face',), ('react', 'face_play')]
                return stop_wheels + [('turn_to_face',), ('react', 'face_greet')]
            # Already greeted: a cube in view can still be played with.
        cooldown = min(max(self.CUBE_PLAY_COOLDOWN * (1 - self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer')),
                           self.CUBE_PLAY_COOLDOWN_MIN), self.CUBE_PLAY_COOLDOWN_MAX)
        if obs.cube_seen and not obs.cube_playing and self._ready('cube_seen', now, cooldown):
            self.next_explore_at = max(self.next_explore_at, now + 20.0)
            self._set('playing', 'Un cube !')
            if obs.wheels_allowed and not obs.on_charger:
                def postpone():
                    self.memory.last['cube_seen'] = now - cooldown + self.HESITATE_POSTPONE
                return self._hesitant(obs, stop_wheels + [('react', 'cube_seen')], ('play_cube',), postpone)
            return [('react', 'cube_seen')]
        if obs.face:
            return []
        if obs.motion and not obs.searching and self._ready('motion', now, self.MOTION_COOLDOWN):
            self._set('reacting', 'Mouvement visible')
            return [('react', 'motion')]
        return None

    def _battery(self, obs, now):
        """(low, critical) off the charger, on the filtered voltage once it stayed under a threshold BATTERY_LOW_FOR;
        just after leaving the charger, the thresholds are SETTLE_MARGIN lower (sag under the load of the wheels)."""
        mem = self.memory
        voltage = obs.battery_filtered if obs.battery_filtered is not None else obs.battery_voltage
        if obs.on_charger or not 0 < voltage:
            mem.low_since = mem.critical_since = None
            return False, False
        margin = self.SETTLE_MARGIN if obs.off_charger_for is not None and obs.off_charger_for < self.SETTLE_AFTER_LEAVE \
            else 0.0
        mem.low_since = (mem.low_since if mem.low_since is not None else now) \
            if voltage < self.battery_low - margin else None
        mem.critical_since = (mem.critical_since if mem.critical_since is not None else now) \
            if voltage < self.battery_critical - margin else None
        return (mem.low_since is not None and now - mem.low_since >= self.BATTERY_LOW_FOR,
                mem.critical_since is not None and now - mem.critical_since >= self.BATTERY_LOW_FOR)

    def _face_mode(self, obs):
        if self.play_wish:
            self.play_wish = False
            self.last_face_mode = 'play'
            return 'play'
        mode = self._choose(self.FACE_MODES, self.last_face_mode,
                            {'play': (1 + self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer'))
                             * (self.KNOWN_PLAY if obs.people else 1.0),
                             'greet': 1 + self.MOOD_WEIGHT * self._mood(obs, 'sociabilite')})
        self.last_face_mode = mode
        return mode

    def step(self, obs: Observation):
        if not self.enabled:
            return []
        if not obs.link_ok:
            self.stop('Liaison perdue : mode compagnon arrêté')
            return [('halt',)]
        mem, now, actions, refused = self.memory, obs.now, [], None
        self._track_visit(obs, now)
        stop_wheels = [('stop_search',)] if obs.searching or obs.exploring else []
        calm = self._mood(obs, 'calme')
        if calm < self.AGITATED_BELOW:
            self.agitated = True
        elif calm > self.CALMED_ABOVE:
            self.agitated = False
        social = self._mood(obs, 'sociabilite') > self.SOCIAL_ABOVE

        # 1. Physical events, edge-triggered, highest priority (they interrupt anything).
        if obs.falling and not mem.falling:
            mem.falling, mem.disturbed = True, True
            self._set('reacting', 'Chute détectée')
            return stop_wheels + [('react', 'falling')]
        mem.falling = obs.falling
        if obs.orientation != 'upright':
            first = obs.orientation != mem.orientation
            if first and mem.orientation != 'upright' and not self._ready('orientation', now, self.ORIENTATION_REPEAT):
                first = False          # wavering between two lying positions: no new reaction yet
            elif first:
                self.memory.last['orientation'] = now
            mem.orientation, mem.disturbed = obs.orientation, True
            self._set('reacting', {'upside_down': 'À l’envers', 'on_back': 'Sur le dos', 'on_face': 'Sur le nez',
                                   'on_left': 'Sur le côté', 'on_right': 'Sur le côté'}[obs.orientation])
            if first:
                self.memory.last['stuck'] = now
                return stop_wheels + [('react', obs.orientation)]
            if not obs.busy and self._ready('stuck', now, self.STUCK_REPEAT):
                stuck = {'on_left': 'stuck_left', 'on_right': 'stuck_right'}.get(obs.orientation, 'stuck_over')
                return stop_wheels + [('react', stuck)]
            return stop_wheels
        if obs.picked_up:
            if not mem.picked_up:
                mem.picked_up, mem.disturbed = True, True
                self.memory.last['held'] = now
                self._set('reacting', 'Soulevé')
                return stop_wheels + [('react', 'picked_up')]
            self._set('held', 'Dans les bras')
            if not obs.busy and self._ready('held', now, self.HELD_REPEAT):
                return stop_wheels + [('react', 'held')]
            return stop_wheels
        put_back = mem.disturbed
        mem.picked_up, mem.orientation, mem.disturbed = False, 'upright', False
        if put_back:
            if obs.on_charger and mem.on_charger is False:
                mem.on_charger = True
                self._set('reacting', 'Posé sur le chargeur')
                return [('react', 'placed_on_charger')]
            mem.on_charger = obs.on_charger
            self._set('reacting', 'Reposé')
            return [('react', 'put_down')]
        if obs.on_charger and mem.on_charger is False:
            mem.on_charger = True
            self._set('reacting', 'Posé sur le chargeur')
            return [('react', 'placed_on_charger')]
        mem.on_charger = obs.on_charger

        # 2. Energy: leave the charger once charged; ask, then go back when low.
        if obs.on_charger:
            since = now - obs.charger_for if obs.charger_for is not None else now
            mem.charger_since = since if mem.charger_since is None else min(mem.charger_since, since)
            stay = now - mem.charger_since
            mem.charge_seen = mem.charge_seen or obs.charging or obs.charge_seen
            if obs.charging:
                mem.full_since = None
            else:
                ended = now - obs.charge_ended_for if obs.charge_ended_for is not None else now
                mem.full_since = ended if mem.full_since is None else min(mem.full_since, ended)
            # It charged during this stay, then stopped: the charge is over (not necessarily full).
            finished = mem.charge_seen and mem.full_since is not None and now - mem.full_since >= self.FULL_FOR
            charged = finished and stay >= (self.WEAK_MIN_CHARGE if obs.weak_stay else self.MIN_CHARGE)
            long_charge = stay >= (self.WEAK_MAX_CHARGE if obs.weak_stay else self.MAX_CHARGE)
            self.find_attempts = 0
            if obs.poked or obs.cube_tapped:
                self.called(now)
            called = mem.called_at is not None and now - mem.called_at <= self.CALL_VALID
            if called and (stay < self.WEAK_CALL_CHARGE if obs.weak_stay
                           else not finished and stay < self.CALL_MIN_CHARGE):
                # Too early in a charge: the call is answered by its reaction only, and forgotten.
                refused = self.CALL_WEAK if obs.weak_stay else self.CALL_REFUSED
                mem.called_at, called = None, False
                self._set('charging', refused)
            if (charged or long_charge or called) and obs.wheels_allowed and not obs.busy \
                    and self._ready('leave', now, self.RECHARGE_RETRY):
                mem.called_at = None
                self._set('leaving', 'Batterie chargée : je descends du chargeur' if charged
                          else 'On m’appelle : je descends du chargeur' if called
                          else 'Longue charge terminée : je descends du chargeur')
                return [('leave_charger',)]
            if self.sleep_ready_at is None:
                self.sleep_ready_at = now + self.SLEEP_AFTER
            if obs.charging and not charged and not long_charge and not obs.busy and now >= self.sleep_ready_at:
                self.sleep_ready_at = now + self.SLEEP_AFTER
                self._set('sleeping', 'Je dors pendant la charge')
                return [('sleep',)]
        else:
            mem.charger_since = mem.full_since = mem.called_at = None
            mem.charge_seen = False
            self.sleep_ready_at = None
        if obs.docking:
            self._set('recharging', 'Retour au chargeur')
            return []
        low, critical = self._battery(obs, now)
        if critical:
            if obs.charger_known and obs.wheels_allowed and self._ready('recharge', now, self.RECHARGE_RETRY):
                self._set('recharging', 'Batterie très basse : retour au chargeur')
                return stop_wheels + [('react', 'battery_critical'), ('recharge',)]
            delay = self.SEARCH_RETRY_DELAYS[min(max(self.find_attempts - 1, 0), len(self.SEARCH_RETRY_DELAYS) - 1)]
            if (not obs.charger_known and obs.can_find_charger and obs.wheels_allowed
                    and self._ready('recharge', now, delay)):
                self.find_attempts += 1
                self._set('recharging', 'Batterie très basse : je cherche mon chargeur')
                return stop_wheels + [('react', 'battery_critical'), ('find_charger',)]
            self._set('resting', 'Batterie très basse : pose-moi sur mon chargeur'
                      if not obs.charger_known else 'Batterie très basse')
            if not obs.busy and self._ready('critical', now, self.CRITICAL_REPEAT):
                return stop_wheels + [('react', 'battery_critical')]
            # Still answers touches, cubes and faces, but no longer looks around or idles.
            interaction = self._interactions(obs, now, stop_wheels)
            return interaction if interaction is not None else stop_wheels
        if low and not obs.busy and self._ready('low', now, self.LOW_REPEAT):
            actions.append(('react', 'battery_low'))

        if obs.cube_playing:
            self._set('playing', 'Je joue avec un cube')
            return actions
        if obs.busy:
            return actions
        # 3. Interactions.
        interaction = self._interactions(obs, now, stop_wheels)
        if interaction is not None and refused:
            self.reason += ' ; ' + refused[0].lower() + refused[1:]
        if interaction is not None:
            return interaction or actions
        if actions:
            return actions

        # 4. Calling back someone who just left, then wandering, then looking for people.
        if (obs.camera_ok and not obs.exploring and not obs.searching and self.last_face_at is not None
                and self.ATTENTION_AFTER <= now - self.last_face_at <= self.ATTENTION_WINDOW
                and self.attention_calls < (self.SOCIAL_MAX_ATTENTION if social else self.MAX_ATTENTION)
                and not self._left_shy()
                and self._ready('attention', now, self.ATTENTION_COOLDOWN)):
            self.attention_calls += 1
            self._set('calling', 'J’appelle quelqu’un')
            return [('react', 'attention')]
        if obs.exploring:
            self._set('exploring', 'Exploration')
            return []
        if (obs.can_explore and obs.wheels_allowed and not obs.on_charger and now >= self.next_explore_at
                and not self.agitated):
            rest = min(max(1 - self.EXPLORE_REST_MOOD * self._mood(obs, 'confiance'), self.EXPLORE_REST_FACTOR_MIN),
                       self.EXPLORE_REST_FACTOR_MAX)
            self.next_explore_at = now + self.rng.uniform(self.EXPLORE_REST_MIN, self.EXPLORE_REST_MAX) * rest
            self._set('exploring', 'Exploration')

            def postpone():
                self.next_explore_at = now + self.HESITATE_POSTPONE
            return self._hesitant(obs, [], ('explore',), postpone)
        if obs.searching:
            self.was_searching = True
            self._set('searching', 'Recherche d’une personne')
            return []
        if self.was_searching:
            self.was_searching = False
            self.last_search_at = now
        if obs.camera_ok and obs.wheels_allowed and not obs.on_charger and not self.agitated:
            last_seen = self.last_face_at if self.last_face_at is not None else self.started_at
            lost = self.FACE_LOST_DELAY * (self.SOCIAL_FACE_LOST_FACTOR if social else 1.0)
            if (now - last_seen >= lost and self.search_attempts < self.MAX_SEARCH_ATTEMPTS
                    and (self.last_search_at is None or now - self.last_search_at >= self.SEARCH_COOLDOWN)):
                self.search_attempts += 1
                self.last_search_at = now
                self._set('searching', 'Recherche d’une personne')
                return [('search',)]

        # 5. Idle life.
        if now >= self.next_idle_at:
            self.next_idle_at = now + self.rng.uniform(self.IDLE_MIN, self.IDLE_MAX)
            self._set('idle', 'Petite vie au repos')
            if self.rng.random() < self.FUN_CHANCE:
                return [('react', 'fun')]
            return [('react', 'idle_on_charger' if obs.on_charger else 'bored')]
        if self.agitated:
            self._set('observing', 'Je me calme' + self._why(obs, 'calme'))
            return []
        self._set('observing', 'Sur le chargeur : je surveille' if obs.on_charger else 'Observation de l’environnement')
        return []
