"""Local symbolic snapshot. Confidence bands describe evidence, not probabilities.

1.0 direct current observation, 0.7 derived, remembered or recent evidence,
0.4 stale evidence, 0.0 unknown. Only Observation.now anchors elapsed time.
"""

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from collections.abc import Mapping
from itertools import islice

from .needs import NEEDS
from .brain import CompanionBrain
from .world_model import CUBES, UP_AXES

BRIEF_VERSION = 1
MAX_BRIEF_BYTES = 8192
# Mirror humeurs.MOODS without importing the robot SDK.
MOODS = ('confiance', 'envie_de_jouer', 'sociabilite', 'calme')
_POSTURES = ('upright', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right')
_STATES = {'observe': 'observed', 'connu': 'known', 'deplace': 'displaced', 'inconnu': 'unknown'}

@dataclass(frozen=True)
class Observation:
    """The snapshot a caller summarizes: read-only evidence, never a decision input."""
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



def canonical_json(brief):
    return json.dumps(brief, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def brief_key(brief):
    return hashlib.sha256(canonical_json(brief).encode()).hexdigest()


def _number(value):
    if type(value) is int:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    return None


def _measurement(value):
    """Reject integers too large for mixed float arithmetic in CubeWorld."""
    if type(value) is int and value.bit_length() > 1023:
        return None
    return _number(value)


def _count(value):
    return int(max(0, min(value, 9999))) if _number(value) is not None else None


def _age(value):
    age = _number(value)
    if age is None:
        return None
    age = max(0, min(age, 31536000))
    step = 1 if age <= 60 else 10 if age <= 600 else 60
    return round(age / step) * step


def _mm(value):
    if _number(value) is not None and value >= 0:
        return round(min(value, 100000) / 10) * 10


def _choice(value, choices):
    return value if type(value) is str and value in choices else None


def _bool(value):
    return value if type(value) is bool else None


def _field(value, freshness='current', age=0, confidence=None):
    if value is None or freshness == 'unknown':
        freshness, age, confidence = 'unknown', None, 0.0
    elif confidence is None:
        confidence = {'current': 1.0, 'recent': 0.7, 'historical': 0.7, 'stale': 0.4}[freshness]
    return dict(value=value, freshness=freshness, age_s=age, confidence=confidence)


def _body(obs):
    linked = obs.link_ok is True
    body = {key: _field(_bool(getattr(obs, key)) if linked else None)
            for key in ('on_charger', 'charging', 'cliff', 'picked_up', 'falling')}
    body['link_ok'] = _field(_bool(obs.link_ok))
    body['camera_ok'] = _field(_bool(obs.camera_ok))
    body['posture'] = _field(_choice(obs.orientation, _POSTURES) if linked else None)
    voltage = _number(obs.battery_voltage if obs.battery_filtered is None else obs.battery_filtered)
    band = None
    if linked and obs.on_charger is False and voltage is not None:
        band = ('critical' if voltage < CompanionBrain.BATTERY_CRITICAL else
                'low' if voltage < CompanionBrain.BATTERY_LOW else 'ok')
    body['battery'] = _field(band, confidence=0.7)
    return body


def _people(obs, include_names):
    visible = obs.camera_ok is True
    people = dict(face_present=_field(_bool(obs.face) if visible else None),
                  face_close=_field(_bool(obs.face_close) if visible else None),
                  faces=_field(_count(obs.faces) if visible else None),
                  known_people=_field(_count(obs.known_people), confidence=0.7))
    if not visible or not isinstance(obs.people, (tuple, list)):
        people['people'] = _field(None)
        return people
    entries = []
    for person in islice(obs.people, 16):
        if not isinstance(person, (tuple, list)) or len(person) < 2:
            continue
        entry = dict(known=_field(True, confidence=0.7), visits=_field(_count(person[1]), confidence=0.7))
        if include_names is True and type(person[0]) is str:
            entry['name'] = _field(person[0][:32], confidence=0.7)
        entries.append(entry)
        if len(entries) == 4:
            break
    people['people'] = _field(entries)
    return people


def _levels(values, keys, minimum):
    levels = {}
    if isinstance(values, Mapping):
        for key in keys:
            if key in values:
                value = _number(values.get(key))
                if value is not None:
                    value = round(float(max(minimum, min(value, 1))), 2) or 0.0
                levels[key] = _field(value, confidence=0.7)
    return levels


def _cube(world, name, index, now, frame, linked):
    cube = world.cubes[name]
    seen = _measurement(cube.seen_at)
    elapsed = now - seen if now is not None and seen is not None and seen <= now else None
    age = _age(elapsed)
    state = _STATES[world.state(name, now)] if age is not None else 'unknown'
    if state == 'observed' and frame != 'valid':
        state = 'known'
    freshness = 'unknown' if state == 'unknown' else 'recent' if elapsed <= 60 else 'stale'
    result = dict(id=_field(index), state=_field(state, freshness, age),
                  connected=_field(_bool(cube.connected) if linked else None),
                  distance_mm=_field(_mm(cube.distance_mm) if state == 'observed' else None, freshness, age))
    if state != 'unknown':
        result['moved_since_seen'] = _field(state == 'displaced', freshness, age)
        uncertainty = world.uncertainty_mm(name) if cube.valid else None
        if uncertainty is not None:
            result['uncertainty_mm'] = _field(_mm(uncertainty), freshness, age)
    radio = world.radio(name)
    if _bool(radio['au_repos']) is not None:
        result['at_rest'] = _field(radio['au_repos'], 'historical', None)
    axis = _choice(radio['face_haut'], UP_AXES)
    if axis:
        result['up_axis'] = _field(axis, 'historical', None)
    return result


def _history(outcomes):
    records = []
    try:
        rows = iter(outcomes)
    except TypeError:
        return records
    for row in islice(rows, 50):
        if not isinstance(row, Mapping):
            continue
        data = row.get('donnees', row)
        if not isinstance(data, Mapping) or 'goal' not in data:
            continue
        age = _age(data.get('age_s'))
        if age is None:
            age = _age(data.get('ended_ago_s'))

        def historical(value):
            return _field(value, 'historical', age)

        record = {}
        for key in ('goal', 'reaction', 'predicted', 'observed', 'status', 'cause'):
            if key not in data:
                continue
            token = data.get(key)
            if type(token) is not str or not re.fullmatch('[a-z0-9_]{1,32}', token):
                token = None
            if key == 'status' and token not in ('success', 'interrupted', 'failed'):
                token = None
            record[key] = historical(token)
        duration = _number(data.get('duration_s'))
        if duration is not None:
            record['duration_s'] = historical(round(float(max(0, min(duration, 86400))), 1) or 0.0)
        context = data.get('context')
        if isinstance(context, Mapping):
            flags = {key: context.get(key)
                     for key in ('face', 'cube_seen_recently', 'cliff', 'on_charger', 'charger_known')
                     if _bool(context.get(key)) is not None}
            taken = _count(context.get('cube_taken'))
            if taken is not None:
                flags['cube_taken'] = taken
            if flags:
                record['context'] = historical(flags)
        records.append(record)
        if len(records) == 5:
            break
    return records


def _fit(brief):
    # Canonical JSON is ASCII. Preserve the newest summary even if its details go.
    def fits():
        return len(canonical_json(brief)) <= MAX_BRIEF_BYTES

    records = brief['outcomes']
    if fits():
        return
    while len(records) > 1:
        records.pop()
        if fits():
            return
    people = brief['people']['people']['value']
    while people:
        people.pop()
        if not people:
            brief['people']['people'] = _field(None)
        if fits():
            return
    if records:
        for key in ('context', 'duration_s', 'reaction', 'predicted', 'observed', 'cause'):
            if records[0].pop(key, None) is not None and fits():
                return
    for key in ('up_axis', 'at_rest', 'uncertainty_mm', 'moved_since_seen', 'connected'):
        for cube in reversed(brief['cubes']):
            if cube.pop(key, None) is not None and fits():
                return
    records.clear()
    if not fits():
        raise RuntimeError('World brief exceeds its byte limit')


def build_world_brief(observation: Observation, cube_world=None, *, moods=None, needs=None,
                      outcomes=(), include_names=False) -> dict:
    """Summarize caller-owned snapshots and at most five newest-first outcome rows."""
    obs = observation
    now = _measurement(obs.now)
    relocation = cube_world.relocalisation(now)['etat'] if cube_world is not None and now is not None else None
    frame = ('relocalising' if obs.relocalising is True or relocation == 'en cours' else
             'lost' if obs.frame_lost is True or relocation == 'perdu' else 'valid')
    linked = obs.link_ok is True
    cubes = [] if cube_world is None else [
        _cube(cube_world, name, index, now, frame, linked)
        for index, name in enumerate(CUBES, 1)]
    records = _history(outcomes)
    newest = records[0] if records else {}
    brief = {
        'version': BRIEF_VERSION,
        'body': _body(obs),
        'place': dict(frame=_field(frame if linked else None, confidence=0.7),
                      charger_known=_field(_bool(obs.charger_known) if linked else None)),
        'cubes': cubes,
        'people': _people(obs, include_names),
        'self': dict(stage=_field(_choice(obs.stage, ('bebe', 'enfant', 'adulte'))),
                     day_phase=_field(_choice(obs.day_phase, ('matin', 'journee', 'soiree', 'nuit'))),
                     moods=_levels(obs.mood if moods is None else moods, MOODS, -1),
                     needs=_levels(obs.needs if needs is None else needs, NEEDS, 0)),
        'outcomes': records,
        'last_goal': newest.get('goal', _field(None)).copy(),
        'last_outcome': newest.get('status', _field(None)).copy(),
    }
    _fit(brief)
    return brief
