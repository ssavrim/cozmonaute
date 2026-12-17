"""Local symbolic snapshot. Confidence bands describe evidence, not probabilities.

1.0 direct current observation, 0.7 derived, remembered or recent evidence,
0.4 stale evidence, 0.0 unknown. Only Observation.now anchors elapsed time.
"""

import hashlib
import json
import math
import re
from collections.abc import Mapping
from itertools import islice

from .needs import NEEDS
from .brain import CompanionBrain, Observation
from .world_model import CUBES, UP_AXES

BRIEF_VERSION = 1
MAX_BRIEF_BYTES = 8192
# Mirror humeurs.MOODS without importing the robot SDK.
MOODS = ('confiance', 'envie_de_jouer', 'sociabilite', 'calme')
_POSTURES = ('upright', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right')
_STATES = {'observe': 'observed', 'connu': 'known', 'deplace': 'displaced', 'inconnu': 'unknown'}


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
