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

Life (docs/use-cases/a-birth-daily-life.md): just after its birth, the first face Cozmo sees makes it start,
then stare (``first_face``); after days without the robot, the first face is met with marked joy, stronger for
someone it remembers, followed by a wish to play (``reunion``). Never a reproach for the absence.

People (docs/use-cases/b-people.md): someone recognized is greeted by name once per visit, curious and playful,
reminded of the last game played together, more reserved when calm is low; with several people, each one is greeted
once, the best known first. Once at least one face is recorded, a face it does not recognize makes it shy: it keeps its
distance and glances at the person now and then, and after a few calm glances in the same visit it trusts them and
meets them as a friend. That trust lives only in this object and is forgotten when the visit ends. With nobody
recorded (``known_people`` 0), every face is met as before.

Moods (``Observation.mood``, docs/specs/character-states.md) tilt the choices: weights of the
variants, delays, hesitation before a wheel activity, calming down after being over-solicited.
With every mood at 0 (or none given), every factor is exactly 1 and the decisions are unchanged.
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from cozmonaute.besoins import MOOD_AGITATED_THRESHOLD
from dataclasses import dataclass, field
from .freeplay import Freeplay
import math
import random


@dataclass(frozen=True)
class Observation:
    now: float
    link_ok: bool
    camera_ok: bool = False
    picked_up: bool = False
    robot_shaken: bool = False
    robot_still_shaking: bool = False  # episode, including brief pauses and calm confirmation
    robot_shaking_now: bool = False    # recent strong IMU evidence, required for renewals
    robot_shake_ended: bool = False
    groggy_pending: bool = False
    robot_shake_strength: float = 1.0  # normalized onset score with fresh evidence
    free_fall: bool = False           # low-g IMU evidence, expression priority without delay
    shake_count: int = 0
    falling: bool = False
    cliff: bool = False
    orientation: str = 'upright'
    on_charger: bool = False
    battery_voltage: float = 4.0
    poked: bool = False
    touch_count: int = 0              # actual taps in the session's recent window
    called_by_name: bool = False     # explicit browser command, never an inferred sound
    positive_social_at: float | None = None  # praise/shared game with someone now in view
    cube_tapped: bool = False
    cube_shaken: bool = False
    cube_discovered: bool = False
    world_change: str = ''            # sentence supported by the world model
    frame_lost: bool = False
    frame_loss_id: float | None = None  # stable during retries
    relocalising: bool = False
    connected_cube: bool = False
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
    rest_requested: bool = False       # someone sent him to rest: stay until the rest need is met
    can_explore: bool = False          # companion may wander (setting, and wheels allowed)
    mood: dict = field(default_factory=dict)        # humeurs.MOODS -> value in [-1, 1]
    mood_cause: dict = field(default_factory=dict)  # mood -> short French explanation
    first_face: bool = False           # born, and no face seen yet
    reunion_days: float = 0.0          # days without the robot before this connection, until someone is met
    reunion_known: bool = False        # the face in view is someone remembered from before the absence
    faces: int = 0                     # how many faces are in view
    known_people: int = 0              # people whose face is recorded: an unrecognized face is a stranger only then
    people: tuple = ()                 # people recognized in view, best known first: (name, past visits, last game)
    recall: dict = field(default_factory=dict)  # label -> episodic deductions, internal only
    activity_level: float = 1.0
    stage: str = 'adulte'
    day_energy: float = 1.0
    day_phase: str = 'journee'
    sleepy: bool = False
    quiet: bool = False
    night_id: str | None = None       # local night, shared across midnight
    night_returned: bool = False      # already attempted a rest return this night
    unlocked_games: tuple | None = None  # None preserves the unrestricted legacy behaviour
    needs: dict = field(default_factory=dict)
    availability: float = 1.0
    traits: dict = field(default_factory=dict)  # relative weights, neutral = 1
    preferences: dict = field(default_factory=dict)
    whims: dict = field(default_factory=dict)   # activity -> {refused, reason, preference}
    whim_available: bool = False
    whim_propensity: float = 0.0
    gesture: str | None = None
    sign: str | None = None           # accepted personal action, never an uncertain candidate
    hand_approach: str | None = None  # curious / wary, evaluated by the session
    high_five_ready: bool = False
    signing_noticed: bool = False
    signing_candidate: bool = False   # pause driving before collecting still-camera evidence
    body_discovery_ready: bool = False  # Session owns the gate, evidence and budget.
    colour_found: str | None = None
    connected_cube_count: int = 0
    curiosity_blocked: bool = False


@dataclass
class _Memory:
    orientation: str = 'upright'
    picked_up: bool = False
    falling: bool = False
    falling_since: float | None = None
    free_fall_at: float = -float('inf')
    on_charger: bool | None = None
    charger_since: float | None = None
    full_since: float | None = None
    charge_seen: bool = False          # the charging flag was on during this stay
    low_since: float | None = None     # the voltage is under the low threshold since then
    critical_since: float | None = None
    disturbed: bool = False            # was held or flipped: react when put back
    shake_until: float = -float('inf')
    shake_next: float = float('inf')
    shake_renewals: int = 0
    shake_phase: str = ''
    shake_stunned_shown: bool = False
    shake_last_tick: float | None = None
    shake_last_motion: float = -float('inf')
    shake_quiet_at: float | None = None
    shake_ground_at: float | None = None
    shake_load: float = 0.0
    shake_peak: float = 1.0
    shake_finish_at: float = float('inf')
    called_at: float | None = None     # last tap or cube handling while on the charger
    last: dict = field(default_factory=dict)


class CompanionBrain:
    FACE_LOST_DELAY = 45.0
    GREETING_COOLDOWN = 45.0
    SEARCH_COOLDOWN = 90.0
    MAX_SEARCH_ATTEMPTS = 3
    HELD_REPEAT = 8.0
    POST_SHAKE_SECONDS_PROVISIONAL = 2.0
    SHAKE_PAUSE_SECONDS_PROVISIONAL = .45
    SHAKE_GROUND_SECONDS_PROVISIONAL = .35
    SHAKE_SET_DOWN_WINDOW_PROVISIONAL = 6.0
    SHAKE_FALL_EXPRESSION_SECONDS_PROVISIONAL = .35
    SHAKE_RENEW_SECONDS_PROVISIONAL = 1.5
    SHAKE_MAX_RENEWALS = 6
    STUCK_REPEAT = 8.0
    ORIENTATION_REPEAT = 5.0
    POKE_COOLDOWN = 6.0
    # Provisional: validate touch tolerance and gift frequency on the robot.
    TOUCH_HAPPY_ABOVE = .4
    TOUCH_ANNOYED_BELOW = -.3
    TOUCH_WINDOW_S = 20.0
    TOUCH_REPEATED_COUNT = 3
    NAME_COOLDOWN_S = 4.0
    GIFT_SOCIAL_ABOVE = .7
    GIFT_CALM_ABOVE = .3
    GIFT_RECENT_S = 180.0
    GIFT_COOLDOWN_S = 600.0
    GIFT_CHECK_S = 30.0
    GIFT_CHANCE = .25
    GIFT_WAIT_S = 12.0
    CUBE_COOLDOWN = 8.0
    NOTICE_COOLDOWN = 30.0
    BODY_DISCOVERY_COOLDOWN_S = 60.0  # Provisional: quiet time between body proposals.
    FRAME_LOST_TIMEOUT = 120.0  # PROVISIONAL: bound the influence on idle decisions.
    MOTION_COOLDOWN = 30.0
    IDLE_MIN, IDLE_MAX = 30.0, 60.0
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
    IDLE_WANDER_CHANCE = .5           # idle moments that become a stroll instead of an animation in place
    FUN_CHANCE = .3                   # idle moments that become a little dance or wiggle
    # Calmer pace (2026-11-14): with constant activity the battery went from 3.8 to 3.6 V in about
    # 30 min. Longer pauses between wheel activities stretch a session.
    CUBE_PLAY_COOLDOWN = 45.0
    CUBE_SEEK_COOLDOWN = 90.0          # going to look for a connected cube that is out of sight
    # Between explorations: rest, look around, play an idle animation.
    EXPLORE_REST_MIN, EXPLORE_REST_MAX = 8.0, 25.0
    # Moods: weight of a variant times (1 + MOOD_WEIGHT × mood), kept within these factors of its weight.
    MOOD_WEIGHT = .5
    MOOD_WEIGHT_MIN, MOOD_WEIGHT_MAX = .1, 2.0
    CUBE_PLAY_COOLDOWN_MIN, CUBE_PLAY_COOLDOWN_MAX = 25.0, 90.0
    EXPLORE_REST_MOOD = .3
    EXPLORE_REST_FACTOR_MIN, EXPLORE_REST_FACTOR_MAX = .7, 1.5
    # Low confidence: hesitate before a wheel activity; lower still, give it up for a while.
    HESITATE_BELOW, GIVE_UP_BELOW = -.3, -.6
    HESITATE_POSTPONE = 60.0
    # Over-solicited: no wandering nor looking for people, annoyed by touches, until calmer.
    AGITATED_BELOW, CALMED_ABOVE = -.5, -.35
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
    CALL_REFUSED = N_('You called me, but I need to charge a little longer')
    CALL_WEAK = N_("My battery is still low: I'm charging")
    # Charging: fall asleep after this long without anything happening (as the app does).
    SLEEP_AFTER = 45.0
    REST_RETRY_DELAYS = (90.0, 150.0, 240.0)
    # Reunion: a moment for the face to be recognized, then the invitation to play comes this long after the joy.
    REUNION_NAME_WAIT = 1.5
    REUNION_PLAY_AFTER = 12.0
    # People (docs/use-cases/b-people.md). A visit ends after this long without any face, as in RobotSession.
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

    def __init__(self, rng=None, battery_low=None, battery_critical=None, *, bandit=None, alive=False):
        self.alive = alive
        self.freeplay = Freeplay(0)
        self.bandit = bandit
        self.goal_choice = None
        self.rng = rng or random.Random()
        # Adjustable per robot (companion_settings); kept across start/stop.
        self.battery_low = self.BATTERY_LOW if battery_low is None else battery_low
        self.battery_critical = self.BATTERY_CRITICAL if battery_critical is None else battery_critical
        self.enabled = False
        self.state = 'off'
        self.reason = _('Companion mode disabled')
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
        self.relocalise_loss = None
        self.relocalise_started_at = None
        self.relocalise_attempts = 0
        self.relocalise_retry_at = 0.0
        self.attention_calls = 0
        self.agitated = False
        self.reunion_face_since = None     # a face in view during a pending reunion, since then
        self.play_wish = False             # after a reunion: the next face meeting is an invitation to play
        self.visit = None                  # the people of the current visit (greeted, trust of a stranger), RAM only
        self.last_visit = None             # the visit that just ended
        self.face_since = None             # a face continuously in view since then
        self.rest_attempts = 0
        self.rest_retry_at = 0.0
        self.night_return_id = None
        self.touch_times = []
        self.gift_wait_until = None
        self.gift_started_at = None
        self.gift_previous_at = None

    def start(self, now):
        self.__init__(self.rng, self.battery_low, self.battery_critical, bandit=self.bandit, alive=self.alive)
        self.enabled = True
        self.started_at = now
        if self.alive:
            self.freeplay = Freeplay(now, social_at=now + self.rng.uniform(10, 20))
            self.next_idle_at = now + self.rng.uniform(15, 30)
        else:
            self.next_idle_at = now + self.rng.uniform(self.IDLE_MIN, self.IDLE_MAX)
        self.next_explore_at = now + self.rng.uniform(5.0, 15.0)
        self.state, self.reason = 'observing', _('Watching the surroundings')

    def woke(self, now):
        """The robot woke up (touched, lifted, charged): stay awake a while before sleeping again."""
        self.sleep_ready_at = now + self.SLEEP_AFTER

    def called(self, now):
        """Someone called the robot (the tap or the cube that woke it on its charger); step() decides."""
        self.memory.called_at = now

    def stop(self, reason=None):
        self.enabled = False
        self.state, self.reason = 'off', reason if reason is not None else _('Companion mode stopped')

    def _ready(self, key, now, cooldown, *, commit=True):
        last = self.memory.last.get(key)
        if last is None or now - last >= cooldown:
            if commit:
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
        return self.rng.choices([m for m, _unused in modes], [w for _unused, w in modes])[0]

    def _hesitant(self, obs, lead, activity, postpone):
        """A wheel activity chosen by the companion, after a hesitation when confidence is low."""
        whim = obs.whims.get(activity[0], {}) if obs.whim_available else {}
        # Seeking company or a cube remains useful when play is low; it is not fatigue.
        if whim.get('preference') == 'jeu':
            self.reason += _('; wanting to play')
            whim = {}
        if whim.get('preference') == 'attention' and self.rng.random() >= obs.whim_propensity:
            whim = {}
        if whim.get('refused'):
            postpone()
            self._set('resting', whim['reason'])
            return [action for action in lead if action[0] != 'react'] + [('consume_whim', activity[0]), ('react', 'hesitate')]
        if whim.get('preference') == 'attention':
            postpone()
            self._set('calling', whim['reason'])
            return [action for action in lead if action[0] != 'react'] + [('consume_whim', activity[0]), ('react', 'attention')]
        confidence = self._mood(obs, 'confiance')
        if confidence >= self.HESITATE_BELOW:
            return lead + [activity]
        stops = [action for action in lead if action[0] != 'react']
        if confidence < self.GIVE_UP_BELOW:
            postpone()
            self._set('hesitating', _("I don't dare") + self._why(obs, 'confiance'))
            return stops + [('react', 'hesitate')]
        self._set('hesitating', _('I hesitate') + self._why(obs, 'confiance'))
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
            self._set('reacting', _('My very first face!'))
            return stop_wheels + [('react', 'first_face'), ('track_face', self.TRACK_MAX)]
        if obs.reunion_days <= 0:
            return None
        if self.reunion_face_since is None:
            self.reunion_face_since = now
        if not obs.reunion_known and now - self.reunion_face_since < self.REUNION_NAME_WAIT:
            self._set('interacting', _('Face detected'))
            return stop_wheels                        # a moment to recognize who it is
        self._met(now)
        if obs.reunion_known:
            self._greeted(obs)
        self.memory.last['greet'] = now - self.GREETING_COOLDOWN + self.REUNION_PLAY_AFTER
        self.memory.last.pop('cube_seen', None)       # a cube in view: play at once
        self.play_wish = True
        days = int(obs.reunion_days)
        self._set('reacting', _("You're back! {days} days since we last met", days=days) if days >= 2 else _("You're back!"))
        return stop_wheels + [('turn_to_face',), ('react', 'reunion_known' if obs.reunion_known else 'reunion')]

    def _met(self, now):
        self.last_face_at = now
        self.search_attempts = self.attention_calls = 0
        self.reunion_face_since = None
        self.sleep_ready_at = now + self.SLEEP_AFTER
        self.next_explore_at = max(self.next_explore_at, now + self.rng.uniform(20.0, 40.0))

    # --- People (docs/use-cases/b-people.md) ---------------------------------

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
        who = _('I know {name} well', name=name) if well else _('I know {name}', name=name)
        recall = obs.recall.get(name, {})
        # Interpretations are display-only and can never become observations.
        if recall.get('nature') != 'déduction':
            recall = {}
        context = ''
        visit = recall.get('last_visit', {}).get('value')
        if visit:
            context += _('; last visit recorded on {date}', date=visit['at'][:10])
        labels = {'feu_vert': _('Green Light'), 'memoire_cubes': _('Memory')}
        # Historical games stay readable in memory, but cannot become invitations.
        # spoken (French voice): legacy game names also feed the French voice.
        spoken_labels = {'feu_vert': 'Feu vert', 'memoire_cubes': 'Mémoire'}
        game = {label: labels[key] for key, label in spoken_labels.items()}.get(game, game)
        game = labels.get(game, game) if game in labels or game in labels.values() else None
        losses = {v['game'] for v in recall.get('recently_lost_games', {}).get('value', [])
                  if v['game'] in labels}
        last = recall.get('last_shared_game', {}).get('value')
        replay = bool(last and last.get('outcome') == 'won'
                      and last.get('game') in labels and last['game'] not in losses)
        if replay:
            game = labels[last['game']]
            context += _('; remembering a successful shared game')
        if losses:
            context += _('; avoiding recently lost games: {games}', games=', '.join(labels[g] for g in sorted(losses) if g in labels))
        if game in losses or next((k for k, label in labels.items() if label == game), None) in losses:
            game = None
        words = {'nom': name}
        lead = stop_wheels + [('turn_to_face',)]
        if obs.quiet or self._mood(obs, 'calme') < self.KNOWN_RESERVED_BELOW:
            self.last_face_mode = 'greet'
            self._set('interacting', _('{who}, but I need quiet{cause}{context}', who=who, cause=self._why(obs, 'calme'), context=context))
            return lead + [('react', 'face_known_calm', words)]
        if self.play_wish:
            self.play_wish, mode = False, 'play'
        else:
            mode = self._choose(self.KNOWN_MODES, None,
                                {'play': self._play_factor(obs) * (1 + self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer'))
                                 * (self.FAMILIAR_PLAY if well else 1.0),
                                 'greet': obs.traits.get('affectueux', 1.0) * (1 + self.MOOD_WEIGHT * self._mood(obs, 'sociabilite'))})
        game_key = {label: key for key, label in labels.items()}.get(game, game)
        unlocked = obs.unlocked_games is None or game_key in obs.unlocked_games
        if replay and unlocked:
            mode = 'play'
        if obs.sleepy or (mode == 'play' and game and not unlocked):
            mode = 'greet'
        self.last_face_mode = mode
        if mode == 'play' and game and unlocked:
            self._set('interacting', _('{who}: shall we play {game} again?{context}', who=who, game=game, context=context))
            return lead + [('react', 'face_known_replay', dict(words, jeu=spoken_labels.get(game_key, game)))]
        if mode == 'play':
            self._set('interacting', _('{who}: shall we play?{context}', who=who, context=context))
            return lead + [('react', 'face_known_play', words)]
        self._set('interacting', _('{who}: hello!{context}', who=who, context=context))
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
            self._set('interacting', _("I'm starting to trust you"))
            return stop_wheels + [('turn_to_face',), ('react', 'face_greet')]
        v['calm'] += 1
        v['shy'] += 1
        why = (self._why(obs, 'calme') if self._mood(obs, 'calme') < self.WARY_BELOW
               else self._why(obs, 'confiance') if self._mood(obs, 'confiance') < self.WARY_BELOW else '')
        self._set('reacting', (_("I'm getting used to you…") if v['calm'] >= needed else _("I don't know you yet…")) + why)
        return stop_wheels + [('react', 'stranger_shy')]

    def studying(self, now):
        """B3: the person asked to be recorded; RobotSession stages it."""
        self._set('reacting', _("I'm learning your face…"))

    def study_failed(self):
        self._set('reacting', _("I didn't get a good look at your face"))

    def acquainted(self, now, name):
        """B3: the face is recorded; the joy is the greeting of this visit."""
        if self.visit is None:
            self.visit = self._new_visit(now)
        self.visit['greeted'].add(name)
        self.visit['known_at'] = now
        self.memory.last['greet'] = now
        self._met(now)
        self._set('reacting', _('Nice to meet you, {name}! Now I know you', name=name))

    def _interactions(self, obs, now, stop_wheels):
        """Touch, cube, face and motion reactions; None when nothing happened."""
        if obs.busy:
            return None
        if obs.called_by_name and self._ready('name', now, self.NAME_COOLDOWN_S):
            self._set('interacting', _('You called my name: {response}', response=_('I look at the visible face') if obs.face else _('I see no one, so I look around')))
            return stop_wheels + [('answer_name',)]
        meeting = self._life_meeting(obs, now, stop_wheels)
        if meeting is not None:
            return meeting
        if obs.poked or obs.cube_tapped or obs.face:
            self.sleep_ready_at = now + self.SLEEP_AFTER
            # Stay with whoever is there instead of wandering off right away.
            self.next_explore_at = max(self.next_explore_at, now + self.rng.uniform(20.0, 40.0))
        if obs.poked and self._ready('poke', now, self.POKE_COOLDOWN):
            self.touch_times = [t for t in self.touch_times if now - t <= self.TOUCH_WINDOW_S] + [now]
            repeated = max(obs.touch_count, len(self.touch_times)) >= self.TOUCH_REPEATED_COUNT
            calm = self._mood(obs, 'calme')
            if self.agitated or calm < self.TOUCH_ANNOYED_BELOW or repeated:
                self._set('reacting', _('Repeated taps: gently!') if repeated else
                          _('Touched, annoyed') + self._why(obs, 'calme'))
                return stop_wheels + [('react', 'too_close_annoyed' if self.agitated and not repeated else 'touch_annoyed')]
            if calm > self.TOUCH_HAPPY_ABOVE:
                self._set('reacting', _('Touched, happy') + self._why(obs, 'calme'))
                return stop_wheels + [('react', 'touch_happy')]
            self._set('reacting', _('Touched'))
            return stop_wheels + [('react', 'poked')]
        if obs.cube_shaken and not obs.cube_playing and self._ready('cube_shaken', now, self.CUBE_COOLDOWN):
            self._set('reacting', _('The cube was shaken'))
            return stop_wheels + [('react', 'cube_startle')]
        if obs.cube_discovered and not obs.cube_playing:
            self._set('reacting', _("I'm discovering this cube for the first time"))
            return stop_wheels + [('react', 'cube_discovery')]
        if (obs.world_change and not obs.cube_playing and not obs.cube_tapped
                and self._ready('notice', now, self.NOTICE_COOLDOWN)):
            self._set('observing', obs.world_change)
            return stop_wheels + [('react', 'notice')]
        if obs.cube_tapped and not obs.cube_playing and self._ready('cube', now, self.CUBE_COOLDOWN):
            reaction = 'cube'
            if obs.cube_taken >= 2:
                reaction = 'cube_again'
                self._set('reacting', _('My cube has already been taken {count} times this week', count=obs.cube_taken))
            else:
                self._set('reacting', _('Cube handled'))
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
                factors = {m: factors.get(m, 1.0) * self.STRANGER_CLOSE.get(m, 1.0) for m, _unused in self.CLOSE_MODES}
                self.visit['calm'] = max(0, self.visit['calm'] - 1)
            mode = self._choose(self.CLOSE_MODES, self.last_close_mode, factors)
            self.last_close_mode = mode
            self.memory.last['greet'] = now           # no greeting on top of it
            self._set('reacting', _("Too close! I don't know you yet") if stranger else _('Too close!'))
            actions = stop_wheels + [('react', 'too_close_' + mode)]
            if mode == 'scared' and obs.wheels_allowed and not obs.on_charger:
                actions.append(('back_away',))
            return actions
        if self.gift_wait_until is not None:
            waiting = self._gift(obs, now, stop_wheels)
            if waiting is not None:
                return waiting
        if obs.face:
            self.last_face_at = now
            self.search_attempts = self.attention_calls = 0
            meeting = self._people(obs, now, stop_wheels)
            if meeting is not None:
                return meeting
            gift = self._gift(obs, now, stop_wheels)
            if gift is not None:
                return gift
            self._set('interacting', _('Face detected'))
            if self._ready('greet', now, self.GREETING_COOLDOWN):
                mode = self._face_mode(obs)
                if self.alive:
                    self.freeplay.social_at = now + self.rng.uniform(10, 20)
                    self.freeplay.history = ['face_' + mode]
                if mode == 'track':
                    if obs.faces >= 2 and obs.people:
                        self._set('interacting', _('Watching everyone, with more time for {name}', name=obs.people[0][0]))
                    return stop_wheels + [('react', 'face_track'),
                                          ('track_face', self.rng.uniform(self.TRACK_MIN, self.TRACK_MAX))]
                if mode == 'play':
                    return stop_wheels + [('turn_to_face',), ('react', 'face_play')]
                return stop_wheels + [('turn_to_face',), ('react', 'face_greet')]
            # Already greeted: a cube in view can still be played with.
        cooldown = min(max(self.CUBE_PLAY_COOLDOWN / self._play_factor(obs) * (1 - self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer')),
                           self.CUBE_PLAY_COOLDOWN_MIN), self.CUBE_PLAY_COOLDOWN_MAX)
        if (obs.connected_cube and obs.face and obs.needs.get('jeu', 1) < .6 and not obs.sleepy
                and not obs.cube_playing and obs.unlocked_games is not None):
            games = tuple(g for g in ('feu_vert', 'memoire_cubes') if g in obs.unlocked_games)
            if games and self._ready('invite_game', now, 300 if self.alive else self.CUBE_PLAY_COOLDOWN):
                game = self.rng.choice(games)
                self._set('playing', _('Wanting to play together'))
                return stop_wheels + [('invite_game', game)]
        if obs.cube_seen and not obs.sleepy and not obs.cube_playing and obs.unlocked_games != () and self._ready('cube_seen', now, cooldown):
            self.next_explore_at = max(self.next_explore_at, now + 20.0)
            self._set('playing', _('A cube!') + (_(' I want to play') if obs.needs.get('jeu', 1) < .3 else ''))
            if obs.wheels_allowed and not obs.on_charger:
                def postpone():
                    self.memory.last['cube_seen'] = now - cooldown + self.HESITATE_POSTPONE
                return self._hesitant(obs, stop_wheels + [('react', 'cube_seen')], ('play_cube',), postpone)
            return [('react', 'cube_seen')]
        if obs.face:
            if self.alive and obs.needs.get('entretien', 1.) < .3 and self._ready('maintenance', now, 3600):
                return [('react', 'maintenance')]
            return self._micro_activity(obs) if self.alive else []
        if obs.motion and not obs.searching and self._ready('motion', now, self.MOTION_COOLDOWN):
            self._set('reacting', _('Visible movement'))
            return [('react', 'motion')]
        return None

    def tiredness(self, now):
        """0, 1 (low battery) or 2 (very low), as last confirmed by _battery."""
        for level, since in ((2, self.memory.critical_since), (1, self.memory.low_since)):
            if since is not None and now - since >= self.BATTERY_LOW_FOR:
                return level
        return 0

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

    @staticmethod
    def _play_factor(obs):
        return max(.1, min(2.0, obs.activity_level * obs.day_energy
                           * (2 - obs.needs.get('jeu', 1.0))
                           * obs.traits.get('joueur', 1.0)
                           * (1 + obs.preferences.get('play_cube', 0.0))))

    def _face_mode(self, obs):
        if obs.sleepy or obs.needs.get('repos', 1.0) < .3 or obs.unlocked_games == ():
            self.play_wish = False
            self.last_face_mode = 'track'
            return 'track'
        if self.play_wish:
            self.play_wish = False
            self.last_face_mode = 'play'
            return 'play'
        mode = self._choose(self.FACE_MODES, self.last_face_mode,
                            {'play': self._play_factor(obs) * (1 + self.MOOD_WEIGHT * self._mood(obs, 'envie_de_jouer'))
                             * (self.KNOWN_PLAY if obs.people else 1.0),
                             'greet': obs.traits.get('affectueux', 1.0) * (1 + self.MOOD_WEIGHT * self._mood(obs, 'sociabilite'))})
        self.last_face_mode = mode
        return mode

    def discard_gift(self):
        """Roll back an offer when the session could not play its show."""
        self.gift_wait_until = None
        if self.gift_started_at is not None and self.memory.last.get('gift') == self.gift_started_at:
            if self.gift_previous_at is None:
                self.memory.last.pop('gift', None)
            else:
                self.memory.last['gift'] = self.gift_previous_at
        self.gift_started_at = None

    def _gift(self, obs, now, stop_wheels):
        """Offer an authored show after greetings, then leave room for a response."""
        if self.gift_wait_until is not None:
            if obs.positive_social_at is not None and obs.positive_social_at > self.gift_started_at:
                self.gift_wait_until = None
                self._set('interacting', _('A response to my little show'))
                return stop_wheels + [('react', 'touch_happy')]
            if now < self.gift_wait_until:
                self._set('waiting', _("I'm waiting for a response to my little show"))
                return stop_wheels
            self.gift_wait_until = None
        last = self.memory.last.get('gift')
        if (not obs.people or obs.day_phase == 'nuit' or obs.quiet or obs.sleepy
                or obs.cube_playing or obs.cliff or obs.picked_up or obs.falling
                or self._mood(obs, 'sociabilite') <= self.GIFT_SOCIAL_ABOVE
                or self._mood(obs, 'calme') <= self.GIFT_CALM_ABOVE
                or obs.positive_social_at is None or not 0 <= now - obs.positive_social_at <= self.GIFT_RECENT_S
                or last is not None and now - last < self.GIFT_COOLDOWN_S
                or not self._ready('gift_check', now, self.GIFT_CHECK_S)):
            return None
        if self.rng.random() >= self.GIFT_CHANCE:
            return None
        self.gift_previous_at = last
        self.memory.last['gift'] = self.gift_started_at = now
        self.gift_wait_until = now + self.GIFT_WAIT_S
        self._set('giving', _('Very happy with {name}: a little show for you', name=obs.people[0][0]))
        return stop_wheels + [('gift_show', obs.people[0][0])]

    # Dropped while the battery is low: no games, roaming or showing off.
    TIRED_SKIPS = frozenset({'play_cube', 'look_for_cube', 'invite_game', 'explore', 'search', 'discover_body'})
    TIRED_SKIPPED_REACTIONS = frozenset({'fun', 'attention', 'cube_seen', 'cube_discovery', 'cube_invite',
                                         'face_play', 'face_known_play', 'face_known_replay'})

    def step(self, obs: Observation):
        self.goal_choice = None
        if self.alive:
            self.freeplay.top = []
            self.freeplay.update(obs)
        actions = self._step(obs)
        if self.tiredness(obs.now):
            kept = [a for a in actions if not (a[0] in self.TIRED_SKIPS
                    or a[0] == 'react' and a[1] in self.TIRED_SKIPPED_REACTIONS)]
            if len(kept) != len(actions):
                self._set('resting', _("I'm tired: no playing for now"))
                actions = kept
        voluntary = any(action[0] in ('explore', 'search', 'look_for_cube', 'play_cube')
                        or action[0] == 'react' and action[1].startswith('face_') for action in actions)
        if voluntary:
            context = []
            if obs.activity_level < 1:
                context.append(_('{stage} stage pace', stage={'bebe': _('baby'), 'enfant': _('child'), 'adulte': _('adult')}.get(obs.stage, obs.stage)))
            if obs.day_energy < 1:
                context.append(_('quiet evening') if obs.day_phase == 'soiree' else _('nighttime pace'))
            if obs.traits:
                trait = max(obs.traits, key=lambda name: obs.traits[name])
                if obs.traits[trait] > 1.001:
                    context.append(_('temperament: {trait}', trait=i18n._({'affectueux': N_('Affectionate'), 'joueur': N_('Playful'), 'curieux': N_('Curious'), 'prudent': N_('Cautious')}.get(trait, trait))))
            if context:
                self.reason += ' ; ' + ', '.join(context)
        if (self.enabled and obs.frame_lost and self.relocalise_started_at is not None
                and obs.now - self.relocalise_started_at < self.FRAME_LOST_TIMEOUT
                and _("I've lost my bearings") not in self.reason
                and not any(a[0] == 'relocalise' for a in actions)):
            self.reason += _("; I've lost my bearings, waiting to see my charger again to find them")
        return actions

    def _hand_interactions(self, obs):
        """Fresh hand events interrupt activity; neutral inputs leave decisions intact."""
        if obs.sign:
            self._set('attentive', _('Sign recognized: {sign}', sign=obs.sign))
            return [('sign_action', obs.sign)]
        if obs.gesture in ('viens', 'tourne') and obs.wheels_allowed and not obs.on_charger:
            self._set('attentive', _('Gesture recognized: {gesture}', gesture=obs.gesture))
            return [('hand_move', obs.gesture)]
        if obs.high_five_ready:
            self._set('attentive', _('A hand is offering a high five'))
            return [('high_five',)]
        if obs.hand_approach:
            self._set('attentive', _('Offered hand: {reaction}', reaction=_('curiosity') if obs.hand_approach == 'curious' else _('caution')))
            return [('hand_offer', obs.hand_approach)]
        if obs.signing_noticed:
            self._set('attentive', _("You're signing: I'm watching you"))
            return [('sign_attention',)]
        if obs.signing_candidate:
            self._set('attentive', _('Hand near a face: I stop to watch'))
            return [('sign_pause',)]
        if obs.colour_found and not obs.busy:
            self._set('reacting', _('I recognize {color}!', color=obs.colour_found))
            return [('react', 'colour_found', {'couleur': obs.colour_found})]
        return None

    def _shake_story(self, obs):
        """One pure story; pickup flicker never drives escalation or replays it."""
        mem, now = self.memory, obs.now
        fresh = obs.robot_still_shaking and obs.robot_shaking_now
        restart = (mem.shake_phase == 'groggy' and fresh)
        if obs.robot_shaken or restart:
            mem.shake_next = now + self.SHAKE_RENEW_SECONDS_PROVISIONAL
            mem.shake_renewals = 0
            mem.shake_phase, mem.shake_load = 'shaking', 0.0
            mem.shake_peak = max(1.0, min(5.0, obs.robot_shake_strength))
            mem.shake_stunned_shown = False
            mem.shake_last_tick = mem.shake_last_motion = now
            mem.shake_ground_at = mem.shake_quiet_at = None
            mem.shake_until = now + self.POST_SHAKE_SECONDS_PROVISIONAL
            mem.picked_up, mem.disturbed = obs.picked_up, obs.picked_up
            mem.last['held'] = now
            self._set('reacting', _('Cozmo shake detected'))
            return [('react', 'robot_shaken')]
        if not mem.shake_phase:
            return None
        if mem.shake_phase == 'stunned' and fresh:
            mem.shake_phase = 'shaking'
            mem.shake_ground_at = mem.shake_quiet_at = None
        if mem.shake_phase == 'shaking':
            if fresh:
                dt = min(.1, max(0, now - mem.shake_last_tick))
                strength = max(1.0, min(5.0, obs.robot_shake_strength))
                mem.shake_load += dt * strength
                mem.shake_peak = max(mem.shake_peak, strength)
                mem.shake_last_motion = now
            mem.shake_last_tick = now
            mem.shake_until = max(mem.shake_until, now + self.POST_SHAKE_SECONDS_PROVISIONAL)
            if fresh and now >= mem.shake_next:
                mem.shake_next = now + self.SHAKE_RENEW_SECONDS_PROVISIONAL
                if mem.shake_renewals < self.SHAKE_MAX_RENEWALS:
                    mem.shake_renewals += 1
                    self._set('reacting', _('Cozmo is still shaken'))
                    return [('react', 'robot_dizzy' if mem.shake_renewals == 1 else 'robot_annoyed')]
            if not fresh and (obs.robot_shake_ended or
                              now - mem.shake_last_motion >= self.SHAKE_PAUSE_SECONDS_PROVISIONAL):
                mem.shake_quiet_at = now
                mem.shake_phase = 'stunned'
                mem.shake_until = now + self.SHAKE_SET_DOWN_WINDOW_PROVISIONAL
                if obs.picked_up and not mem.shake_stunned_shown:
                    mem.shake_stunned_shown = True
                    self._set('reacting', _('Still dazed in your hand'))
                    return [('react', 'robot_stunned')]
        if mem.shake_phase == 'stunned':
            if obs.picked_up or fresh:
                mem.shake_ground_at = None
            elif mem.shake_ground_at is None:
                mem.shake_ground_at = now
            grounded = (mem.shake_ground_at is not None and
                        now - mem.shake_ground_at >= self.SHAKE_GROUND_SECONDS_PROVISIONAL)
            deadline = mem.shake_quiet_at + self.SHAKE_SET_DOWN_WINDOW_PROVISIONAL
            ground_in_window = mem.shake_ground_at is not None and mem.shake_ground_at <= deadline
            settled = ground_in_window and grounded and (obs.robot_shake_ended or not obs.robot_still_shaking)
            # A late put-down may need stability/IMU confirmation after the window.
            # Keep its expression priority until that confirmation, without replaying escalation.
            if ground_in_window:
                mem.shake_until = max(mem.shake_until, now + self.POST_SHAKE_SECONDS_PROVISIONAL)
            if settled or now >= deadline and not ground_in_window:
                # Calibrated against the three December recordings: a short peak
                # alone cannot make the aftermath hard; sustained load also matters.
                hard = mem.shake_load >= 10 or (mem.shake_load >= 6 and mem.shake_peak >= 4.5)
                mem.shake_phase = 'groggy'
                mem.shake_finish_at = now + (3.0 if hard else 1.5)
                mem.shake_until = mem.shake_finish_at + self.POST_SHAKE_SECONDS_PROVISIONAL
                if not settled:
                    mem.picked_up = mem.disturbed = obs.picked_up
                    mem.shake_phase = 'done'
                    mem.shake_until = now + self.POST_SHAKE_SECONDS_PROVISIONAL
                    self._set('reacting', _("I'm coming to my senses"))
                    return [('react', 'robot_recovery')]
                mem.picked_up = mem.disturbed = False
                self._set('reacting', _('Still groggy after being shaken'))
                return [('react', 'robot_groggy_strong' if hard else 'robot_groggy')]
        # A new pickup and landing supersede the previous aftermath, even at recovery time.
        if mem.shake_phase in ('groggy', 'done') and mem.picked_up and not obs.picked_up:
            mem.shake_until = now
        elif mem.shake_phase == 'groggy' and obs.groggy_pending:
            mem.shake_until = max(mem.shake_until, now + self.POST_SHAKE_SECONDS_PROVISIONAL)
        elif mem.shake_phase == 'groggy' and now >= mem.shake_finish_at:
            mem.shake_phase = 'done'
            self._set('reacting', _("I'm coming to my senses"))
            return [('react', 'robot_recovery')]
        if now < mem.shake_until:
            mem.picked_up, mem.orientation = obs.picked_up, obs.orientation
            mem.disturbed = obs.picked_up
            mem.on_charger = obs.on_charger
            if obs.picked_up:
                mem.last['held'] = now
            return []
        mem.shake_phase = ''
        return None

    def _micro_activity(self, obs):
        play, now = self.freeplay, obs.now
        if (now < (play.social_at if obs.face else self.next_idle_at) or obs.cliff or obs.docking
                or obs.rest_requested or obs.needs.get('repos', 1.) < .3 or obs.battery_voltage < self.battery_low):
            return []
        if obs.face:
            play.social_at = now + self.rng.uniform(10, 20)
        self.next_idle_at = now + self.rng.uniform(15, 30)
        quiet = self.agitated or obs.quiet or obs.sleepy or obs.day_phase == 'nuit'
        options = {'face_track': 1., 'social_glance': .9} if obs.face else {'bored': 1., 'explore_look': .9}
        if not quiet:
            options['fun'] = .6 + .2 * self._mood(obs, 'envie_de_jouer')
            if play.boredom >= .3:
                options['bored'] = 1.4
            if play.boredom >= .6:
                options['attention'] = 1.3
            if play.boredom >= .85 and now - play.last_outburst >= 600:
                options['bored_protest'] = 5.
            if (obs.connected_cube and obs.unlocked_games and 'feu_vert' in obs.unlocked_games
                    and (play.boredom >= .6 or obs.needs.get('jeu', 1) < .3)
                    and self._ready('invite_game', now, 300, commit=False)):
                options['face_play'] = 2.
        if play.history:
            options.pop(play.history[-1], None)
        selected = play.rank(options, self.rng)
        if selected == 'bored_protest':
            play.last_outburst = now
            play.boredom = .25
        elif selected == 'face_play':
            self.memory.last['invite_game'] = now
        return [('react', selected)]

    def _roaming_goal(self, obs, social, calm, low):
        """Keep legacy priority unless the optional policy can rank eligible goals."""
        now = obs.now
        if self.alive or self.bandit is not None:
            voltage = obs.battery_voltage if obs.battery_filtered is None else obs.battery_filtered
            if (low or voltage is None or not math.isfinite(voltage) or voltage < self.battery_low
                    or calm < MOOD_AGITATED_THRESHOLD or obs.quiet or obs.sleepy or obs.rest_requested
                    or obs.frame_lost or obs.cliff or obs.searching or obs.docking):
                return None

        # Test eligibility without spending cooldowns on unselected alternatives.
        candidates = []
        if (obs.connected_cube and not obs.cube_recently_seen and obs.camera_ok and obs.wheels_allowed
                and not obs.on_charger and not obs.face and not obs.searching and not obs.sleepy
                and not obs.quiet and not self.agitated and obs.unlocked_games != ()
                and now - self.started_at >= self.CUBE_SEEK_COOLDOWN
                and self._ready('seek_cube', now, self.CUBE_SEEK_COOLDOWN, commit=False)):
            candidates.append('look_for_cube')
        if (obs.can_explore and obs.wheels_allowed and not obs.on_charger and now >= self.next_explore_at
                and not self.agitated and obs.needs.get('repos', 1.0) >= .3):
            candidates.append('explore')
        if (not obs.searching and not self.was_searching and obs.camera_ok and obs.wheels_allowed
                and not obs.on_charger and not self.agitated and (self.bandit is not None or not candidates)):
            last_seen = self.last_face_at if self.last_face_at is not None else self.started_at
            lost = self.FACE_LOST_DELAY * (self.SOCIAL_FACE_LOST_FACTOR if social else 1.0)
            if (now - last_seen >= lost and self.search_attempts < self.MAX_SEARCH_ATTEMPTS
                    and (self.last_search_at is None or now - self.last_search_at >=
                         self.SEARCH_COOLDOWN / (1 + obs.preferences.get('search', 0.0)))):
                candidates.append('search')

        if self.alive and candidates:
            candidates = [arm for arm in candidates if not obs.whims.get(arm, {}).get('refused')]
            if not candidates:
                return None
            # Keep the UCB winner and its attribution intact. Compare that proposal with idle.
            if self.bandit:
                self.goal_choice = self.bandit.choose(obs, calm, candidates)
                if not self.goal_choice:
                    return None
                candidates = [self.goal_choice.goal]
            bases = dict.fromkeys(candidates, 1.)
            if now >= self.next_idle_at:
                bases['idle'] = 1.
            goal = self.freeplay.rank(bases, self.rng, choice=self.goal_choice)
            if goal == 'idle':
                self.goal_choice = None
                return None
            return goal
        if self.bandit is None:
            return candidates[0] if candidates else None
        candidates = [arm for arm in candidates if not obs.whims.get(arm, {}).get('refused')]
        if not candidates:
            return None
        self.goal_choice = self.bandit.choose(obs, calm, candidates)
        return self.goal_choice.goal if self.goal_choice else None

    def _step(self, obs: Observation):
        if not self.enabled:
            return []
        if not obs.link_ok:
            self.stop(_('Connection lost: Companion mode stopped'))
            return [('halt',)]
        if obs.gesture == 'stop' or obs.sign in ('STOP', 'FINI', 'stop'):
            self.stop(_('Stop requested by a gesture or sign'))
            return [('hand_stop',)]
        mem, now, actions, refused = self.memory, obs.now, [], None
        if obs.day_phase != 'nuit':
            self.night_return_id = None
        if obs.frame_loss_id != self.relocalise_loss:
            self.relocalise_loss = obs.frame_loss_id
            self.relocalise_started_at = now
            self.relocalise_attempts, self.relocalise_retry_at = 0, 0.0
        self._track_visit(obs, now)
        stop_wheels = [('stop_search',)] if obs.searching or obs.exploring else []
        calm = self._mood(obs, 'calme')
        if calm < self.AGITATED_BELOW:
            self.agitated = True
        elif calm > self.CALMED_ABOVE:
            self.agitated = False
        social = self._mood(obs, 'sociabilite') > self.SOCIAL_ABOVE

        # 1. Physical events, edge-triggered, highest priority (they interrupt anything).
        if obs.free_fall:
            mem.free_fall_at = now
        if obs.falling:
            if mem.falling_since is None:
                mem.falling_since = now
            # A brief firmware falling flag also occurs during a gentle put-down.
            # Only the expression is deferred; the transport safety uses raw flags.
            confirmed = (not mem.shake_phase or now >= mem.shake_until or now - mem.free_fall_at <= .5
                         or now - mem.falling_since >= self.SHAKE_FALL_EXPRESSION_SECONDS_PROVISIONAL)
            if confirmed and not mem.falling:
                mem.falling, mem.disturbed = True, True
                mem.shake_phase = ''
                mem.shake_until = -float('inf')
                self._set('reacting', _('Fall detected'))
                return stop_wheels + [('react', 'falling')]
            return stop_wheels
        mem.falling, mem.falling_since = False, None
        story = self._shake_story(obs)
        if story is not None:
            return stop_wheels + story
        if obs.orientation != 'upright':
            first = obs.orientation != mem.orientation
            if first and mem.orientation != 'upright' and not self._ready('orientation', now, self.ORIENTATION_REPEAT):
                first = False          # wavering between two lying positions: no new reaction yet
            elif first:
                self.memory.last['orientation'] = now
            mem.orientation, mem.disturbed = obs.orientation, True
            self._set('reacting', {'upside_down': _('Upside down'), 'on_back': _('On his back'), 'on_face': _('On his nose'),
                                   'on_left': _('On his side'), 'on_right': _('On his side')}[obs.orientation])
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
                self._set('reacting', _('Picked up'))
                return stop_wheels + [('react', 'picked_up')]
            self._set('held', _('In your arms'))
            if not obs.busy and self._ready('held', now, self.HELD_REPEAT):
                return stop_wheels + [('react', 'held')]
            return stop_wheels
        put_back = mem.disturbed
        mem.picked_up, mem.orientation, mem.disturbed = False, 'upright', False
        if put_back:
            if obs.on_charger and mem.on_charger is False:
                mem.on_charger = True
                self._set('reacting', _('Placed on the charger'))
                return [('react', 'placed_on_charger')]
            mem.on_charger = obs.on_charger
            self._set('reacting', _('Rested'))
            return [('react', 'put_down')]
        if obs.on_charger and mem.on_charger is False:
            mem.on_charger = True
            self._set('reacting', _('Placed on the charger'))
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
                refused = i18n._(self.CALL_WEAK if obs.weak_stay else self.CALL_REFUSED)
                mem.called_at, called = None, False
                self._set('charging', refused)
            rest_stay = obs.day_phase == 'nuit' or obs.needs.get('repos', 1.0) < .3 or obs.rest_requested
            if (called or (charged or long_charge) and not rest_stay) and obs.wheels_allowed and not obs.busy \
                    and self._ready('leave', now, self.RECHARGE_RETRY):
                mem.called_at = None
                self._set('leaving', _("Battery charged: I'm leaving the charger") if charged
                          else _("You called me: I'm leaving the charger") if called
                          else _("Long charge complete: I'm leaving the charger"))
                return [('leave_charger',)]
            if self.sleep_ready_at is None:
                self.sleep_ready_at = now + self.SLEEP_AFTER
            if (rest_stay or obs.charging and not charged and not long_charge) and not obs.busy \
                    and not obs.face and not called and not obs.called_by_name and now >= self.sleep_ready_at:
                self.sleep_ready_at = now + self.SLEEP_AFTER
                self._set('sleeping', _("I'm resting on the charger") if rest_stay else _("I'm sleeping while charging"))
                return [('sleep',)]
        else:
            mem.charger_since = mem.full_since = mem.called_at = None
            mem.charge_seen = False
            self.sleep_ready_at = None
        if obs.relocalising:
            interaction = self._interactions(obs, now, stop_wheels)
            if interaction is not None:
                return [('stop_relocalise',)] + interaction
            self._set('searching', _("I'm looking for my charger to find my bearings, without approaching it"))
            return []
        if obs.docking:
            self._set('recharging', _('Return to charger'))
            return []
        low, critical = self._battery(obs, now)
        if critical:
            if obs.charger_known and obs.wheels_allowed and self._ready('recharge', now, self.RECHARGE_RETRY):
                self._set('recharging', _('Very low battery: returning to charger'))
                return stop_wheels + [('react', 'battery_critical'), ('recharge',)]
            delay = self.SEARCH_RETRY_DELAYS[min(max(self.find_attempts - 1, 0), len(self.SEARCH_RETRY_DELAYS) - 1)]
            if (not obs.charger_known and obs.can_find_charger and obs.wheels_allowed
                    and self._ready('recharge', now, delay)):
                self.find_attempts += 1
                self._set('recharging', _("Very low battery: I'm looking for my charger"))
                return stop_wheels + [('react', 'battery_critical'), ('find_charger',)]
            self._set('resting', _('Very low battery: put me on my charger')
                      if not obs.charger_known else _('Very low battery'))
            if not obs.busy and self._ready('critical', now, self.CRITICAL_REPEAT):
                return stop_wheels + [('react', 'battery_critical')]
            # Still answers touches, cubes and faces, but no longer looks around or idles.
            interaction = self._interactions(obs, now, stop_wheels)
            return interaction if interaction is not None else stop_wheels
        hand_actions = self._hand_interactions(obs)
        if hand_actions is not None:
            return hand_actions
        if low and not obs.busy and self._ready('low', now, self.LOW_REPEAT):
            actions.append(('react', 'battery_low'))

        if obs.cube_playing:
            self._set('playing', _("I'm playing with a cube"))
            return actions
        if obs.busy:
            return actions
        # 3. Interactions.
        if self.alive and self.freeplay.feedback and not (obs.poked or obs.cube_tapped or obs.cube_shaken
                or obs.called_by_name or obs.face_close or obs.quiet or obs.sleepy or obs.cliff or actions):
            self.freeplay.feedback = False
            level = self.freeplay.frustration(self._mood(obs, 'confiance'))
            if level:
                return [('react', 'frustrated' if level == 1 else 'frustrated_strong')]
        interaction = self._interactions(obs, now, stop_wheels)
        if interaction is not None and refused:
            self.reason += ' ; ' + refused[0].lower() + refused[1:]
        if interaction is not None:
            return interaction or actions
        if actions:
            return actions

        # Rest returns have their own bounded budget, independent of battery recovery.
        tired = obs.needs.get('repos', 1.0) < .3
        night = obs.day_phase == 'nuit'
        if not tired:
            self.rest_attempts = 0
        if (tired or night) and not obs.on_charger:
            night_key = obs.night_id or 'nuit'
            already_returned = night and (obs.night_returned or self.night_return_id == night_key)
            allowed = (obs.wheels_allowed and obs.charger_known and not already_returned
                       and self.rest_attempts < len(self.REST_RETRY_DELAYS) and now >= self.rest_retry_at)
            if allowed:
                self.rest_retry_at = now + self.REST_RETRY_DELAYS[self.rest_attempts]
                self.rest_attempts += 1
                if night:
                    self.night_return_id = night_key
                self._set('resting', _("I'm tired: I'm going home to rest") if tired
                          else _("It's night: I'm going home to rest"))
                return stop_wheels + [('rest_on_charger',)]
            self._set('resting', _("I'm tired: I'm resting here") if tired else _("It's night: I'm staying quiet"))
            return stop_wheels

        if obs.frame_lost and self.relocalise_started_at is None:
            self.relocalise_started_at = now
        if (obs.frame_lost and now - self.relocalise_started_at < self.FRAME_LOST_TIMEOUT):
            if (obs.wheels_allowed and not obs.on_charger and obs.can_find_charger and not obs.docking
                    and not obs.sleepy and not obs.quiet and not self.agitated
                    and self.relocalise_attempts < len(self.SEARCH_RETRY_DELAYS)
                    and now >= self.relocalise_retry_at):
                self.relocalise_retry_at = now + self.SEARCH_RETRY_DELAYS[self.relocalise_attempts]
                self.relocalise_attempts += 1
                self._set('searching', _("I've been moved: I'm looking for my charger to find my bearings"))
                return stop_wheels + [('relocalise',)]

        if (obs.body_discovery_ready and obs.stage == 'bebe' and obs.day_phase in ('matin', 'journee')
                and not obs.on_charger and not obs.cliff and not obs.face and not obs.cube_seen
                and not obs.motion and not obs.exploring and not obs.searching
                and not obs.sleepy and not obs.quiet and not self.agitated
                and obs.needs.get('repos', 1.) >= .3 and self._ready('body_discovery', now, self.BODY_DISCOVERY_COOLDOWN_S)):
            self._set('learning', _("I'm discovering my head and arm"))
            return [('discover_body',)]

        # 4. Calling back someone who just left, then wandering, then looking for people.
        if (obs.camera_ok and not obs.exploring and not obs.searching and self.last_face_at is not None
                and self.ATTENTION_AFTER <= now - self.last_face_at <= self.ATTENTION_WINDOW
                and self.attention_calls < (self.SOCIAL_MAX_ATTENTION if social else self.MAX_ATTENTION)
                and not self._left_shy()
                and self._ready('attention', now, self.ATTENTION_COOLDOWN)):
            self.attention_calls += 1
            self._set('calling', _("I'm calling someone"))
            return [('react', 'attention')]
        if obs.exploring:
            self._set('exploring', 'Exploration')
            return []
        goal = self._roaming_goal(obs, social, calm, low)
        if goal == 'look_for_cube':
            mem.last['seek_cube'] = now
            self._set('searching', _("I'm going to look for my cube"))
            return [('look_for_cube',)]
        if goal == 'explore':
            rest = min(max(1 - self.EXPLORE_REST_MOOD * self._mood(obs, 'confiance'), self.EXPLORE_REST_FACTOR_MIN),
                       self.EXPLORE_REST_FACTOR_MAX)
            pace = max(.1, min(2.0, obs.activity_level * obs.day_energy * obs.traits.get('curieux', 1.0)
                               * (1 + obs.preferences.get('explore', 0.0))))
            self.next_explore_at = now + self.rng.uniform(self.EXPLORE_REST_MIN, self.EXPLORE_REST_MAX) * rest / pace
            self._set('exploring', _('Exploration{pace}', pace=_(' at a quiet pace') if pace < 1 else ''))

            def postpone():
                self.next_explore_at = now + self.HESITATE_POSTPONE
            return self._hesitant(obs, [], ('explore',), postpone)
        if obs.searching:
            self.was_searching = True
            self._set('searching', _('Looking for someone'))
            return []
        if self.was_searching:
            self.was_searching = False
            self.last_search_at = now
        if goal == 'search':
            self.search_attempts += 1
            self.last_search_at = now
            self._set('searching', _('Looking for someone'))
            return self._hesitant(obs, [], ('search',), lambda: None) if obs.whims.get('search') else [('search',)]

        # Maintenance is a gentle, infrequent suggestion, never an activity gate.
        if obs.needs.get('entretien', 1.0) < .3 and self._ready('maintenance', now, 3600.0):
            self._set('observing', _('A little cleaning would help, whenever you like'))
            return [('react', 'maintenance')]

        # 5. Idle life.
        if self.alive and now >= self.next_idle_at:
            self._set('idle', _('Quiet life at rest'))
            return self._micro_activity(obs)
        if now >= self.next_idle_at:
            self.next_idle_at = now + self.rng.uniform(self.IDLE_MIN, self.IDLE_MAX)
            if (self.bandit is None and obs.can_explore and obs.wheels_allowed and not obs.on_charger and not self.agitated
                    and obs.needs.get('repos', 1.0) >= .3 and self.rng.random() < self.IDLE_WANDER_CHANCE):
                # Rather than one more animation in place: go for a stroll.
                self.next_explore_at = now + self.rng.uniform(self.EXPLORE_REST_MIN, self.EXPLORE_REST_MAX)
                self._set('exploring', _('Exploration{pace}', pace=''))
                return self._hesitant(obs, [], ('explore',), lambda: None)
            self._set('idle', _('Quiet life at rest'))
            if self.rng.random() < self.FUN_CHANCE:
                return [('react', 'fun')]
            return [('react', 'idle_on_charger' if obs.on_charger else 'bored')]
        if self.agitated:
            self._set('observing', _("I'm calming down") + self._why(obs, 'calme'))
            return []
        if obs.needs.get('repos', 1.0) < .3:
            self._set('resting', _('I need a moment of rest'))
            return []
        self._set('observing', _('On the charger: keeping watch') if obs.on_charger else _('Watching the surroundings'))
        return []
