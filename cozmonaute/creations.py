"""Validated local creation recipes and animation composition."""

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import tempfile

from pycozmo import anim_encoder as anim
from .i18n import _
from .paths import app_data_path

SOUND_ID_BASE = 1 << 40
MAX_DURATION_MS = 30000
MAX_KEYFRAMES = 2000
# Both limits apply: expanded faces can reach the byte cap before the frame cap.
MAX_DOCUMENT_BYTES = 256 * 1024
NAME_RE = re.compile(r'^[a-z0-9_]{1,40}$')
TRACKS = ('face', 'head', 'lift', 'lights', 'audio', 'wheels', 'events')


class CreationError(ValueError):
    """A recipe cannot be validated or composed."""


@dataclass(frozen=True)
class Variant:
    media: str | None
    event_id: int | None
    weight: float
    volume: float


@dataclass(frozen=True)
class SoundRecipe:
    name: str
    label: str
    variants: tuple[Variant, ...]


@dataclass(frozen=True)
class AnimationRecipe:
    name: str
    label: str
    motion: bool
    parts: tuple[dict, ...]


def _object(value, allowed, required=()):
    if not isinstance(value, dict):
        raise CreationError(_('An object is expected.'))
    if set(value) - set(allowed):
        raise CreationError(_('Unknown field.'))
    if set(required) - set(value):
        raise CreationError(_('Missing required field.'))


def _text(value):
    if not isinstance(value, str) or not value:
        raise CreationError(_('A non-empty text is expected.'))
    return value


def _name(value):
    if not isinstance(value, str) or NAME_RE.fullmatch(value) is None:
        raise CreationError(_('Invalid name: use 1 to 40 lowercase letters, digits or underscores.'))
    return value


def _number(value, low, high, integer=False):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or (integer and not isinstance(value, int))):
        raise CreationError(_('Invalid numeric type.'))
    if not low <= value <= high or not -1e100 < value < 1e100:
        raise CreationError(_('Numeric value out of range.'))
    return value


def _items(value, low, high):
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise CreationError(_('Invalid number of items.'))
    return value


def _header(document, kind, extra):
    _object(document, ('version', 'kind', 'name', 'label') + extra,
            ('version', 'kind', 'name'))
    if type(document['version']) is not int or document['version'] != 1:
        raise CreationError(_('Unknown creation version.'))
    if document['kind'] != kind:
        raise CreationError(_('Invalid creation type.'))
    name = _name(document['name'])
    label = _text(document.get('label', name))
    if len(label) > 60:
        raise CreationError(_('The label is longer than 60 characters.'))
    return name, label


def _event(name, event_id):
    value = event_id(_text(name))
    if type(value) is not int or not 0 <= value < (1 << 32):
        raise CreationError(_('Unknown or invalid sound event.'))
    return value


def parse_sound(document, known_media, event_id):
    _document_size(document)
    name, label = _header(document, 'sound', ('variants',))
    variants = []
    for item in _items(document.get('variants'), 1, 16):
        _object(item, ('media', 'event', 'weight', 'volume'))
        if ('media' in item) == ('event' in item):
            raise CreationError(_('Choose a media item or a sound event.'))
        media = None
        resolved = None
        if 'media' in item:
            media = _text(item['media'])
            if not known_media(media):
                raise CreationError(_('Unknown sound media.'))
        else:
            resolved = _event(item['event'], event_id)
        weight = _number(item.get('weight', 1), 0, 100)
        if weight == 0:
            raise CreationError(_('The weight must be strictly positive.'))
        volume = _number(item.get('volume', 1), 0, 1)
        variants.append(Variant(media, resolved, float(weight), float(volume)))
    return SoundRecipe(name, label, tuple(variants))


def _time(value):
    return _number(value, 0, MAX_DURATION_MS, integer=True)


def _manual_frame(item):
    _object(item, ('track', 'at_ms', 'duration_ms', 'angle_deg', 'height_mm', 'color'),
            ('track', 'at_ms', 'duration_ms'))
    track = item['track']
    if track not in ('head', 'lift', 'lights'):
        raise CreationError(_('Invalid keyframe track.'))
    field = {'head': 'angle_deg', 'lift': 'height_mm', 'lights': 'color'}[track]
    _object(item, ('track', 'at_ms', 'duration_ms', field), (field,))
    result = {'track': track, 'at_ms': _time(item['at_ms']),
              'duration_ms': _number(item['duration_ms'], 0, 5000, integer=True)}
    if track == 'lights':
        result[field] = [_number(v, 0, 255, integer=True)
                         for v in _items(item[field], 3, 3)]
    else:
        low, high = (-25, 44) if track == 'head' else (0, 92)
        result[field] = _number(item[field], low, high)
    return result


def parse_animation(document, known_clip, known_sound, event_id):
    _document_size(document)
    # Version 1 remains an assembly recipe; version 2 is an editor timeline.
    if isinstance(document, dict) and type(document.get('version')) is int and document['version'] == 2:
        from .animation_editor import parse_timeline
        return parse_timeline(document, known_sound=known_sound)
    name, label = _header(document, 'animation', ('motion', 'parts'))
    motion = document.get('motion', False)
    if type(motion) is not bool:
        raise CreationError(_('The motion option must be a boolean.'))
    parts = []
    for item in _items(document.get('parts'), 1, 64):
        _object(item, ('clip', 'keyframes', 'sound', 'event', 'tracks',
                       'from_ms', 'to_ms', 'at_ms', 'volume'))
        kinds = [key for key in ('clip', 'keyframes', 'sound', 'event') if key in item]
        if len(kinds) != 1:
            raise CreationError(_('Each part must have exactly one type.'))
        kind = kinds[0]
        if kind == 'clip':
            _object(item, ('clip', 'tracks', 'from_ms', 'to_ms', 'at_ms'), ('tracks',))
            clip = _text(item['clip'])
            if not known_clip(clip):
                raise CreationError(_('Unknown source animation.'))
            tracks = _items(item['tracks'], 1, len(TRACKS))
            if any(not isinstance(t, str) or t not in TRACKS for t in tracks):
                raise CreationError(_('Unknown track.'))
            if len(set(tracks)) != len(tracks):
                raise CreationError(_('Repeated track.'))
            if 'wheels' in tracks and not motion:
                raise CreationError(_('The wheels require motion to be enabled.'))
            start = _number(item.get('from_ms', 0), 0, math.inf, integer=True)
            end = None
            if 'to_ms' in item:
                end = _number(item['to_ms'], 0, math.inf, integer=True)
                if end <= start:
                    raise CreationError(_('The end must come after the start.'))
            parts.append({'clip': clip, 'tracks': list(tracks), 'from_ms': start,
                          'to_ms': end, 'at_ms': _time(item.get('at_ms', 0))})
        elif kind == 'keyframes':
            _object(item, ('keyframes',))
            parts.append({'keyframes': [_manual_frame(frame)
                          for frame in _items(item['keyframes'], 1, 200)]})
        else:
            _object(item, (kind, 'at_ms', 'volume'), ('at_ms',))
            reference = _text(item[kind])
            part = {kind: reference, 'at_ms': _time(item['at_ms']),
                    'volume': _number(item.get('volume', 1), 0, 1)}
            if kind == 'sound':
                _name(reference)
                if not known_sound(reference):
                    raise CreationError(_('Unknown sound creation.'))
            else:
                part['event_id'] = _event(reference, event_id)
            parts.append(part)
    return AnimationRecipe(name, label, motion, tuple(parts))


_TRACK_CLASSES = {
    'face': (anim.AnimProceduralFace, anim.AnimFaceAnimation),
    'head': (anim.AnimHeadAngle,), 'lift': (anim.AnimLiftHeight,),
    'lights': (anim.AnimBackpackLights,), 'audio': (anim.AnimRobotAudio,),
    'wheels': (anim.AnimBodyMotion, anim.AnimRecordHeading, anim.AnimTurnToRecordedHeading),
    'events': (anim.AnimEvent,),
}


def compose(recipe, load_clip, sound_id):
    """Compose a version 1 recipe into an AnimClip; ``sound_id(name)`` gives the audio id of a sound creation.

    ``creation_clips`` compiles recipes and timelines to FlatBuffers clips. Playback belongs to MotionGate.
    """
    frames = []

    def append(frame):
        end = frame.trigger_time_ms + getattr(frame, 'duration_ms', 0)
        if end > MAX_DURATION_MS:
            raise CreationError(_('The animation exceeds the maximum duration.'))
        if len(frames) >= MAX_KEYFRAMES:
            raise CreationError(_('The animation contains too many keyframes.'))
        frames.append(frame)

    for part in recipe.parts:
        if 'clip' in part:
            classes = tuple(cls for track in part['tracks'] for cls in _TRACK_CLASSES[track])
            for source in load_clip(part['clip']).keyframes:
                time = source.trigger_time_ms
                if (isinstance(source, classes) and time >= part['from_ms']
                        and (part['to_ms'] is None or time < part['to_ms'])):
                    frame = deepcopy(source)
                    frame.trigger_time_ms = part['at_ms'] + time - part['from_ms']
                    append(frame)
        elif 'keyframes' in part:
            for item in part['keyframes']:
                args = (item['at_ms'], item['duration_ms'])
                if item['track'] == 'head':
                    frame = anim.AnimHeadAngle(*args, item['angle_deg'], 0)
                elif item['track'] == 'lift':
                    frame = anim.AnimLiftHeight(*args, item['height_mm'], 0)
                else:
                    # The recipe gives components of 0 to 255; a clip holds fractions of the full intensity.
                    color = [value / 255 for value in item['color']]
                    lights = [anim.AnimLight(*color, 0) for _light in range(5)]
                    frame = anim.AnimBackpackLights(*args, *lights)
                append(frame)
        else:
            if 'sound' in part:
                audio_id = sound_id(part['sound'])
                if type(audio_id) is not int or not SOUND_ID_BASE <= audio_id < (1 << 63):
                    raise CreationError(_('Invalid sound creation identifier.'))
            else:
                audio_id = part['event_id']
            append(anim.AnimRobotAudio(part['at_ms'], [audio_id], part['volume'], [1.0], False))
    return anim.AnimClip(recipe.name, sorted(frames, key=lambda frame: frame.trigger_time_ms))


class VariantPicker:
    def __init__(self, rng=None):
        self.rng = rng if rng is not None else random.Random()
        self._previous = {}

    def pick(self, recipe):
        previous = self._previous.get(recipe.name)
        choices = [v for v in recipe.variants if len(recipe.variants) == 1 or v != previous]
        # Duplicate entries are distinct choices when no different value exists.
        if not choices:
            choices = [v for v in recipe.variants if v is not previous]
        if not choices:
            raise CreationError(_('The sound creation has no variant.'))
        threshold = self.rng.random() * sum(v.weight for v in choices)
        chosen = choices[-1]
        for variant in choices:
            threshold -= variant.weight
            if threshold < 0:
                chosen = variant
                break
        self._previous[recipe.name] = chosen
        return chosen


class CreationStore:
    def __init__(self, root=None):
        if root is None:
            root = app_data_path('creations')
        self.root = Path(root)

    def _path(self, kind, name):
        _name(name)
        if kind not in ('sound', 'animation'):
            raise CreationError(_('Invalid creation type.'))
        return self.root / (kind + 's') / (name + '.json')

    def get(self, kind, name):
        path = self._path(kind, name)
        try:
            with path.open(encoding='utf-8') as stream:
                payload = stream.read(MAX_DOCUMENT_BYTES + 1)
                if len(payload.encode('utf-8')) > MAX_DOCUMENT_BYTES:
                    return None
                document = json.loads(payload)
                _document_size(document)
        except (OSError, ValueError, RecursionError):
            return None
        if (not isinstance(document, dict) or document.get('kind') != kind
                or document.get('name') != name):
            return None
        return document

    def list(self):
        result = {}
        for kind in ('sound', 'animation'):
            documents = []
            try:
                paths = sorted((self.root / (kind + 's')).glob('*.json'))
            except OSError:
                paths = []
            for path in paths:
                if NAME_RE.fullmatch(path.stem) is None:
                    continue
                document = self.get(kind, path.stem)
                if document is not None:
                    documents.append(document)
            result[kind + 's'] = documents
        return result

    def save(self, document):
        """Save the JSON of a creation (``MediaLibrary.save_creation`` also stores an animation's compiled clip)."""
        if not isinstance(document, dict):
            raise CreationError(_('An object is expected.'))
        path = self._path(document.get('kind'), document.get('name'))
        _document_size(document)
        payload = json.dumps(document, ensure_ascii=False, indent=1, allow_nan=False)
        if len(payload.encode('utf-8')) > MAX_DOCUMENT_BYTES:
            raise CreationError(_('The creation exceeds the maximum size.'))
        _write_atomic(path, payload.encode('utf-8'))

    def delete(self, kind, name):
        path = self._path(kind, name)
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        finally:
            if kind == 'animation':
                self._remove_compiled(name)
        return True

    # --- Compiled clips: <name>.bin, its sidecar <name>.bin.json and the WAV of its sounds <name>.<id>.wav ---

    def _compiled_path(self, name, suffix):
        return self._path('animation', name).with_name(name + suffix)

    def _sound_files(self, name):
        folder = self._path('animation', name).parent
        pattern = re.compile(re.escape(name) + r'\.[0-9a-f]{1,16}\.wav')
        try:
            return [path for path in folder.glob(name + '.*.wav') if pattern.fullmatch(path.name)]
        except OSError:
            return []

    def compiled_manifest(self, name):
        """The sidecar of an animation's compiled clip when this compiler wrote it, else None."""
        from .creation_clips import COMPILER_VERSION, MANIFEST_FORMAT, MAX_MANIFEST_BYTES
        try:
            with self._compiled_path(name, '.bin.json').open('rb') as stream:
                raw = stream.read(MAX_MANIFEST_BYTES + 1)
            manifest = json.loads(raw) if len(raw) <= MAX_MANIFEST_BYTES else None
        except (OSError, ValueError, RecursionError):
            return None
        if (not isinstance(manifest, dict) or manifest.get('format') != MANIFEST_FORMAT
                or manifest.get('compiler') != COMPILER_VERSION or manifest.get('name') != name
                or not isinstance(manifest.get('sounds'), list)):
            return None
        for entry in manifest['sounds']:
            if (not isinstance(entry, dict) or type(entry.get('id')) is not int
                    or 'wav' in entry and entry['wav'] != f'{name}.{entry["id"]:x}.wav'):
                return None
        return manifest

    def compiled(self, name, source):
        """The stored compiled clip of an animation (``creation_clips.Compiled``) when it was compiled from the
        recipe whose fingerprint is ``source`` by this compiler, else None (missing, stale or damaged)."""
        from .creation_clips import MAX_BIN_BYTES, MAX_SOUND_SAMPLES, Compiled, wav_to_pcm
        manifest = self.compiled_manifest(name)
        if manifest is None or manifest.get('source') != source:
            return None
        try:
            with self._compiled_path(name, '.bin').open('rb') as stream:
                data = stream.read(MAX_BIN_BYTES + 1)
            pcm, total = {}, 0
            for entry in manifest['sounds']:
                if 'wav' in entry:
                    path = self._path('animation', name).with_name(entry['wav'])
                    with path.open('rb') as stream:
                        pcm[entry['id']] = wav_to_pcm(stream.read(2 * MAX_SOUND_SAMPLES + 1024))
                    total += len(pcm[entry['id']])
        except (OSError, ValueError):
            return None
        if (len(data) > MAX_BIN_BYTES or total > MAX_SOUND_SAMPLES
                or hashlib.sha256(data).hexdigest() != manifest.get('data')):
            return None
        return Compiled(data, manifest, pcm)

    def store_compiled(self, name, compiled):
        """Write an animation's compiled clip next to its JSON, each file atomically: the sounds, the clip, then the
        sidecar, which a reader checks first. Sounds of an earlier compilation are removed."""
        from .creation_clips import pcm_to_wav
        wanted = set()
        for entry in compiled.manifest['sounds']:
            if 'wav' in entry:
                path = self._path('animation', name).with_name(entry['wav'])
                _write_atomic(path, pcm_to_wav(compiled.pcm[entry['id']]))
                wanted.add(path.name)
        _write_atomic(self._compiled_path(name, '.bin'), compiled.data)
        _write_atomic(self._compiled_path(name, '.bin.json'),
                      json.dumps(compiled.manifest, ensure_ascii=False, indent=1, allow_nan=False).encode('utf-8'))
        for path in self._sound_files(name):
            if path.name not in wanted:
                path.unlink(missing_ok=True)

    def _remove_compiled(self, name):
        for path in [self._compiled_path(name, '.bin.json'), self._compiled_path(name, '.bin'),
                     *self._sound_files(name)]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def _write_atomic(path, payload):
    """Replace ``path`` with ``payload`` (bytes) atomically, through a temporary file in the same folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent, delete=False) as stream:
            temporary = stream.name
            stream.write(payload)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def _document_size(document):
    """Bound JSON trees before serialization, parsing tracks or allocating frames."""
    # A procedural face expands to 43 numbers per keyframe.
    remaining = MAX_KEYFRAMES * 48 + 100

    def visit(value, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 8:
            raise CreationError(_('The creation contains too many nested items.'))
        if isinstance(value, dict):
            if len(value) > MAX_KEYFRAMES:
                raise CreationError(_('The creation contains too many fields.'))
            for key, child in value.items():
                if not isinstance(key, str) or len(key) > 160:
                    raise CreationError(_('Invalid field name.'))
                visit(child, depth + 1)
        elif isinstance(value, list):
            if len(value) > MAX_KEYFRAMES:
                raise CreationError(_('The creation contains too many keyframes.'))
            for child in value:
                visit(child, depth + 1)
        elif isinstance(value, str):
            if len(value) > MAX_DOCUMENT_BYTES:
                raise CreationError(_('The text exceeds the maximum size.'))
        elif value is not None and type(value) not in (bool, int, float):
            raise CreationError(_('Invalid JSON type.'))
        elif type(value) in (int, float) and not -1e100 < value < 1e100:
            raise CreationError(_('Numeric value not finite or too large.'))

    visit(document, 0)
    try:
        size = len(json.dumps(document, ensure_ascii=False).encode('utf-8'))
    except UnicodeError as exc:
        raise CreationError(_('Invalid Unicode text.')) from exc
    if size > MAX_DOCUMENT_BYTES:
        raise CreationError(_('The creation exceeds the maximum size.'))
