"""Versioned, packaged choreography: named clips with typed, timed tracks."""
from copy import deepcopy
from importlib.resources import files
import json
import math
import re

from .audio import ROBOT_SAMPLE_RATE
from .i18n import _


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, low, high, *, integer=False):
    _require(type(value) in ((int,) if integer else (int, float))
             and math.isfinite(value) and low <= value <= high, _('Numeric value out of range.'))


def _keys(value, required, optional=()):
    _require(isinstance(value, dict) and set(required) <= value.keys()
             and value.keys() <= set(required) | set(optional), _('Missing or unknown fields.'))


def _face(params, renderer):
    _require(isinstance(params, dict), _('Invalid face parameters.'))
    eye = {'lid': (0, 1), 'lower': (0, 1), 'droop': (-45, 45), 'look': (-1, 1),
           'height': (0, 2), 'width': (0, 2)}
    if renderer == 'rectangles':
        limits = {'openness': (0, 1), 'offset': (-64, 64)}
    else:
        limits = eye | {'shift_x': (-64, 64), 'shift_y': (-32, 32), 'offset_y': (-32, 32)}
    for key, value in params.items():
        if key in limits:
            _number(value, *limits[key], integer=key == 'offset_y')
        elif renderer == 'procedural' and key in ('left', 'right'):
            _require(isinstance(value, dict) and value.keys() <= eye.keys(), _('Invalid eye parameters.'))
            for field, number in value.items():
                _number(number, *eye[field])
        elif renderer == 'procedural' and key in ('dark', 'hide_left', 'hide_right'):
            _require(type(value) is bool, _('Invalid face indicator.'))
        elif renderer == 'procedural' and key == 'sparks':
            _require(isinstance(value, list) and len(value) <= 128, _('Invalid sparks.'))
            for point in value:
                _require(isinstance(point, list) and len(point) == 3, _('Invalid spark.'))
                for number, maximum in zip(point, (127, 31, 32)):
                    _number(number, 0, maximum, integer=True)
        else:
            raise ValueError(_('Unknown face parameter: {name}', name=key))


def _validate(document):
    _require(isinstance(document, dict), _('Invalid document.'))
    kind = document.get('kind')
    common = ('version', 'id', 'label', 'kind')
    if kind == 'sound':
        _keys(document, common + ('frequencies', 'tone_samples', 'silence_samples', 'level',
                                   'attack_samples', 'release_samples'))
        _require(isinstance(document['frequencies'], list) and 1 <= len(document['frequencies']) <= 16,
                 _('Frequencies missing or too many.'))
        for frequency in document['frequencies']:
            _number(frequency, 20, 10000)
        for field in ('tone_samples', 'attack_samples', 'release_samples'):
            _number(document[field], 1, ROBOT_SAMPLE_RATE, integer=True)
        _number(document['silence_samples'], 0, ROBOT_SAMPLE_RATE, integer=True)
        _number(document['level'], 0, 32767, integer=True)
    else:
        _require(kind in ('animation', 'lifecycle', 'companion'), _('Unknown sequence type.'))
        _keys(document, common + ('face_renderer', 'tracks'), ('lifecycle',))
        _require(document['face_renderer'] in ('procedural', 'rectangles'), _('Unknown face rendering.'))
        tracks = document['tracks']
        _keys(tracks, ('face',), ('head', 'lift', 'sound', 'lights'))
        _require(isinstance(tracks['face'], list) and bool(tracks['face'])
                 and isinstance(tracks['face'][0], dict) and tracks['face'][0].get('at_ms') == 0,
                 _('The face track must start at 0 ms.'))
        for track, frames in tracks.items():
            _require(isinstance(frames, list) and len(frames) <= 1000, _('Invalid or too long track.'))
            previous = -1
            fields = {'face': ('params',), 'head': ('duration_ms', 'angle_deg'),
                      'lift': ('duration_ms', 'height_mm'), 'sound': ('tone',), 'lights': ('level',)}[track]
            for frame in frames:
                _keys(frame, ('at_ms',) + fields)
                _number(frame['at_ms'], 0, 30000, integer=True)
                _require(frame['at_ms'] >= previous, _('Keyframes must be sorted.'))
                previous = frame['at_ms']
                if track == 'face':
                    _face(frame['params'], document['face_renderer'])
                elif track in ('head', 'lift'):
                    _number(frame['duration_ms'], 1, 30000 - previous, integer=True)
                    if track == 'head':
                        _number(frame['angle_deg'], -25, 44.5)
                    else:
                        _number(frame['height_mm'], 32, 92)
                elif track == 'lights':
                    _number(frame['level'], 0, 255, integer=True)
                else:
                    tone = frame['tone']
                    _keys(tone, ('start_hz', 'end_hz', 'ms'), ('level', 'vibrato', 'noise', 'seed'))
                    for field in ('start_hz', 'end_hz'):
                        _number(tone[field], 20, 10000)
                    _number(tone['ms'], 1, min(4000, 30000 - previous), integer=True)
                    for field, low, high in (('level', 0, 32767), ('vibrato', 0, 1), ('noise', 0, 1)):
                        if field in tone:
                            _number(tone[field], low, high)
                    if 'seed' in tone:
                        _number(tone['seed'], 0, 2**32 - 1, integer=True)
        if 'lifecycle' in document:
            _require(isinstance(document['lifecycle'], str)
                     and re.fullmatch(r'(wake|sleep|reunion|birth:[a-z0-9_]+)', document['lifecycle']),
                     _('Unknown lifecycle transition.'))
    _require(type(document['version']) is int and document['version'] == 1, _('Unsupported version.'))
    _require(isinstance(document['id'], str) and re.fullmatch(r'rea:[a-z0-9_]+', document['id']),
             _('Invalid sequence identifier.'))
    _require(isinstance(document['label'], str) and 0 < len(document['label'].strip()) <= 160,
             _('Label missing or too long.'))
    return document


class SequenceCatalog:
    def __init__(self, root=None):
        self.root = root if root is not None else files('cozmonaute').joinpath('resources', 'sequences')
        self._sequences, self._sounds = {}, {}
        manifest = self._read('catalogue.json')
        _keys(manifest, ('version', 'files', 'aliases'))
        _require(type(manifest['version']) is int and manifest['version'] == 1, _('Unknown catalog version.'))
        _require(isinstance(manifest['files'], list) and isinstance(manifest['aliases'], list), _('Invalid index.'))
        seen = set()
        for filename in manifest['files']:
            _require(isinstance(filename, str) and re.fullmatch(r'[a-z0-9_]+\.json', filename)
                     and filename not in seen, _('Invalid or duplicated resource name.'))
            seen.add(filename)
            try:
                document = _validate(self._read(filename))
                registry = self._sounds if document['kind'] == 'sound' else self._sequences
                _require(document['id'] not in registry, _('Duplicated identifier.'))
            except ValueError as exc:
                raise ValueError(_('Sequence {filename}: {error}', filename=filename, error=exc)) from exc
            registry[document['id']] = document
        for alias in manifest['aliases']:
            _keys(alias, ('id', 'target', 'label', 'lifecycle'))
            _require(isinstance(alias['id'], str) and re.fullmatch(r'rea:[a-z0-9_]+', alias['id'])
                     and alias['id'] not in self._sequences, _('Invalid or duplicated alias.'))
            _require(isinstance(alias['target'], str) and alias['target'] in self._sequences, _('Unknown alias target.'))
            _require(isinstance(alias['lifecycle'], str)
                     and re.fullmatch(r'(wake|sleep|reunion|birth|birth:[a-z0-9_]+)', alias['lifecycle'])
                     and isinstance(alias['label'], str)
                     and 0 < len(alias['label'].strip()) <= 160, _('Invalid alias transition or label.'))
            self._sequences[alias['id']] = self._sequences[alias['target']] | {k: v for k, v in alias.items() if k != 'target'}
        self.lifecycle_names = {}
        self.birth_variants = {}
        for name, document in self._sequences.items():
            if 'lifecycle' in document:
                key = document['lifecycle']
                _require(key not in self.lifecycle_names, _('Duplicated lifecycle transition.'))
                self.lifecycle_names[key] = name
                if key.startswith('birth:'):
                    self.birth_variants[key.split(':', 1)[1]] = (name, document['label'])

    def _read(self, filename):
        try:
            return json.loads(self.root.joinpath(filename).read_text(encoding='utf-8'))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(_('Unreadable sequence resource: {filename}.', filename=filename)) from exc

    def labels(self, kind):
        registry = self._sounds if kind == 'sound' else self._sequences
        return {name: doc['label'] for name, doc in registry.items() if doc['kind'] == kind}

    def sequence(self, name):
        return self._get(self._sequences, name)

    def sound(self, name):
        return self._get(self._sounds, name)

    @staticmethod
    def _get(registry, name):
        if not isinstance(name, str) or name not in registry:
            raise ValueError(_('Unknown sequence.'))
        return deepcopy(registry[name])


CATALOG = SequenceCatalog()
