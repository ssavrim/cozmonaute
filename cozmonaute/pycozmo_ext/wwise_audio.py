"""

Sound of original animations with the settings of their WWise containers and sounds (fork).

``Client`` plays animations with ``AnimAudioRenderer``, and falls back to upstream's ``anim_audio.AnimAudioMixer`` if
it cannot load the sound banks. ``AnimAudioMixer`` picks among the sounds of an event at random and
plays them as they are. ``AnimAudioRenderer`` also applies the weights, sequences, volumes, pitch, filters, loops,
stops, seeks and compressors of the sound banks, and plays sounds registered for event IDs that are not in them.
It has the same ``mix()``, so it can replace the mixer of a client:
``cli.anim_audio_mixer = AnimAudioRenderer.from_audio_dir(sound_dir)``. ``mix_with_picks()`` also tells what each
keyframe played.

Specification: ``docs/specs/pycozmo/animation-audio.md``.

1. ``choose_audio_event()``: a RobotAudio keyframe plays at most one of its events,
   drawn with its probabilities; it can also play nothing.
2. ``EventResolver``: a Wwise event becomes voices (Play), stops (Stop) and seeks (Seek),
   through random/sequence containers (weights, shuffle, avoid-repeat, sequence),
   switch and layer containers, with volume, pitch, filters, delays and loops.
3. ``AnimAudioRenderer``: voices are decoded (``wem.decode_wem()``), resampled to the
   robot rate (22,320 samples/s) with a band-limited filter, filtered and compressed
   (``wwise_dsp``), mixed through their buses and cut into one OutputAudio packet per animation frame.

"""

import collections
import dataclasses
import enum
import typing
import os
import pathlib
import random
import struct
import threading
from typing import Any, Callable, Deque, Dict, FrozenSet, Iterator, List, Optional, Sequence, Tuple, Union

import numpy as np

from pycozmo import anim_encoder
from pycozmo import audio
from pycozmo import protocol_encoder
from pycozmo.audiokinetic import exception as ak_exception
from pycozmo.logger import logger_animation

from . import hierarchy as wh
from . import wem
from . import wwise_dsp


__all__ = [
    "SAMPLE_RATE",
    "FRAME_SAMPLES",
    "WWISE_ID_MASK",

    "AudioEventError",
    "PickStatus",
    "AudioPick",
    "AudioMix",
    "CustomSoundSource",
    "choose_audio_event",
    "Segment",
    "Voice",
    "StopCommand",
    "SeekCommand",
    "ResolvedEvent",
    "EventResolver",
    "MediaStore",
    "AudioTrack",
    "SoundRegistry",
    "AnimAudioRenderer",
]


#: Robot audio rate: 744 samples per animation frame, 30 frames per second.
SAMPLE_RATE = 22320
FRAME_SAMPLES = 744
FRAME_MS = 1000.0 / 30
#: Fade applied when a voice is cut by a Stop without fade time or by the end of a clip.
DEFAULT_FADE_MS = 30
#: Maximum resolution depth of nested containers.
MAX_DEPTH = 8
#: WWise event IDs are 32-bit. Larger IDs are never looked up in the sound banks: they can name sounds registered with
#: ``AnimAudioRenderer.register_sound()``.
WWISE_ID_MASK = 0xffffffff

PathLike = Union[str, os.PathLike[str]]
#: Function that returns the samples and sample rate of a sound for an event ID that is not in the sound banks, or
#: None. Samples are int16, or floats in [-1, 1]; stereo samples (frames, channels) are mixed down.
CustomSoundSource = Callable[[int], Optional[Tuple[np.ndarray, float]]]


class AudioEventError(ValueError):
    """ A RobotAudio keyframe is invalid. """


class PickStatus(enum.Enum):
    """ What a RobotAudio keyframe played, or why it played nothing. """
    #: At least one sound played.
    PLAYED = "played"
    #: The probability draw chose no event.
    SILENCE = "silence"
    #: The keyframe is invalid (probabilities).
    INVALID = "invalid"
    #: The event is in no sound bank and no sound is registered for it.
    NOT_FOUND = "not found"
    #: The event plays nothing: only stops or seeks, empty containers, objects or source plugins that are not
    #: rendered.
    NO_SOUND = "no sound"
    #: A media of the event is neither a .wem file nor embedded in a bank.
    MEDIA_MISSING = "media missing"
    #: A media could not be decoded.
    DECODE_FAILED = "decode failed"
    #: WWise Vorbis media need the codebooks of ``cozmonaute-resources download``.
    NO_CODEBOOKS = "no codebooks"
    #: A media could not be read.
    READ_FAILED = "read failed"


@dataclasses.dataclass(frozen=True)
class AudioPick:
    """
    What a RobotAudio keyframe of a clip played.

    ``event_id`` is the event chosen by the probability draw (None if none). ``source_ids`` are the media that played,
    in order. ``custom`` tells that a registered sound played instead of the sound banks. ``detail`` explains a status
    other than PLAYED, or notes what was left out.
    """
    time_ms: int
    event_id: Optional[int]
    status: PickStatus
    source_ids: Tuple[int, ...] = ()
    custom: bool = False
    detail: str = ""


@dataclasses.dataclass
class AudioMix:
    """ The sound of a clip: int16 samples at SAMPLE_RATE in whole frames from clip time 0, and its picks. """
    samples: np.ndarray
    picks: List[AudioPick]
    log: List[str]


def choose_audio_event(keyframe: anim_encoder.AnimRobotAudio, rng: Optional[random.Random] = None) -> Optional[int]:
    """
    Event played by a RobotAudio keyframe, or None for silence.

    Without probabilities, each event has 1/N. Probabilities must match the events and
    add up to at most 1, otherwise the keyframe is invalid.
    """
    # Negative IDs are 32-bit WWise IDs stored as signed integers. IDs from 2 ** 32 are kept for registered sounds.
    ids = [int(i) & WWISE_ID_MASK if int(i) < 0 else int(i) for i in keyframe.audio_event_ids]
    if not ids:
        return None
    probs = [float(p) for p in typing.cast("list[float]", keyframe.probabilities or [])] or [1.0 / len(ids)] * len(ids)
    if len(probs) != len(ids):
        raise AudioEventError("{} probabilities for {} audio events".format(len(probs), len(ids)))
    if sum(probs) > 1.0 + 1e-6:
        raise AudioEventError("Audio event probabilities add up to {:.3f}".format(sum(probs)))
    r = (rng or random).random()
    acc = 0.0
    for event_id, p in zip(ids, probs):
        acc += p
        if r < acc:
            return event_id
    return None


# ---------------------------------------------------------------------------
# Resolution

@dataclasses.dataclass(frozen=True)
class Segment:
    """ One media played once or looped, with the effects inserted on its sound or the sound's parents. """
    source_id: int
    volume_db: float = 0.0
    pitch_cents: float = 0.0
    lpf: float = 0.0
    hpf: float = 0.0
    loops: int = 1              # 0: until stopped
    plugin_id: int = 0          # source plugin (tone, silence...) instead of a media
    effects: Tuple[Tuple[wh.EffectSlot, Optional[wh.Effect]], ...] = ()


@dataclasses.dataclass
class Voice:
    """ Segments played one after the other from ``start_ms``. """
    start_ms: float
    segments: Iterator[Segment]
    targets: FrozenSet[int]     # object IDs a Stop or Seek can address
    gain: float = 1.0
    endless: bool = False       # loops until stopped
    bus_id: int = 0             # output bus
    keyframe: int = -1          # index of the keyframe in the clip's sorted RobotAudio keyframes
    custom: Optional[np.ndarray] = None     # samples at SAMPLE_RATE of a registered sound, instead of segments


@dataclasses.dataclass(frozen=True)
class StopCommand:
    at_ms: float
    target_id: int
    scope: int
    exceptions: Tuple[int, ...] = ()
    fade_ms: float = DEFAULT_FADE_MS


@dataclasses.dataclass(frozen=True)
class SeekCommand:
    at_ms: float
    target_id: int
    relative: bool
    value: float                # fraction of the duration if relative, else ms


@dataclasses.dataclass
class ResolvedEvent:
    voices: List[Voice] = dataclasses.field(default_factory=list)
    stops: List[StopCommand] = dataclasses.field(default_factory=list)
    seeks: List[SeekCommand] = dataclasses.field(default_factory=list)
    notes: List[str] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class _ContainerState:
    history: Deque[int] = dataclasses.field(default_factory=collections.deque)
    remaining: List[int] = dataclasses.field(default_factory=list)
    position: int = 0


class EventResolver:
    """
    Resolve Wwise events to voices. Keeps the state of containers (shuffle, avoid-repeat,
    sequence position) between calls; ``reset()`` clears it.
    """

    def __init__(self, hierarchy: wh.Hierarchy, rng: Optional[random.Random] = None) -> None:
        self.hierarchy = hierarchy
        self.rng = rng or random.Random()
        self._state = {}    # type: Dict[int, _ContainerState]

    def reset(self) -> None:
        self._state.clear()

    def _value(self, node: Union[wh.Node, wh.Action], prop: int, default: float = 0.0) -> float:
        value = float(node.props.get(prop, default))
        if prop in node.ranges:
            low, high = node.ranges[prop]
            value += self.rng.uniform(float(low), float(high))
        return value

    def _segment(self, sound: wh.Sound) -> Segment:
        volume = pitch = lpf = hpf = 0.0
        for node in self.hierarchy.parents(sound):
            volume += self._value(node, wh.PROP_VOLUME) + self._value(node, wh.PROP_MAKE_UP_GAIN)
            pitch += self._value(node, wh.PROP_PITCH)
            lpf += self._value(node, wh.PROP_LPF)
            hpf += self._value(node, wh.PROP_HPF)
        loops = int(sound.props.get(wh.PROP_LOOP, 1))
        plugin = sound.plugin_id if sound.plugin_id & 0x0f == 2 else 0
        return Segment(sound.source_id, volume, pitch, min(lpf, 100.0), min(hpf, 100.0), max(loops, 0), plugin,
                       tuple(self.hierarchy.effects(sound)))

    def _targets(self, path: Sequence[int]) -> FrozenSet[int]:
        ids = set(path)
        for obj_id in path:
            obj = self.hierarchy.get(obj_id)
            if isinstance(obj, wh.Node):
                ids.update(n.id for n in self.hierarchy.parents(obj))
        return frozenset(ids)

    def _pick(self, c: wh.RanSeqContainer) -> Optional[int]:
        items = list(c.playlist) or [(child, 1) for child in c.children]
        if not items:
            return None
        state = self._state.setdefault(c.id, _ContainerState())
        ids = [i for i, _ in items]
        if c.mode == 1:     # sequence
            chosen = ids[state.position % len(ids)]
            state.position += 1
            return chosen
        weights = dict(items)
        avoid = min(c.avoid_repeat_count, len(ids) - 1)
        pool = ids
        if c.random_mode == 1:      # shuffle: each item once before any repeats
            if not state.remaining:
                state.remaining = list(ids)
            pool = state.remaining
        candidates = [i for i in pool if i not in list(state.history)[-avoid:]] if avoid else list(pool)
        candidates = candidates or list(pool)
        total = sum(max(weights[i], 0) for i in candidates)
        if total <= 0:
            chosen = self.rng.choice(candidates)
        else:
            r = self.rng.random() * total
            chosen = candidates[-1]
            for i in candidates:
                r -= max(weights[i], 0)
                if r < 0:
                    chosen = i
                    break
        if c.random_mode == 1:
            state.remaining.remove(chosen)
        state.history.append(chosen)
        while len(state.history) > max(avoid, 1):
            state.history.popleft()
        return chosen

    def _expand(self, obj_id: int, path: Tuple[int, ...],
                notes: List[str]) -> List[Tuple[Iterator[Segment], Tuple[int, ...], bool]]:
        """ (segments, path, endless) of each simultaneous voice of an object. """
        if len(path) > MAX_DEPTH or obj_id in path:
            notes.append("container nesting too deep at {}".format(obj_id))
            return []
        obj = self.hierarchy.get(obj_id)
        path = path + (obj_id,)
        if isinstance(obj, wh.Sound):
            segment = self._segment(obj)
            return [(iter([segment]), path, segment.loops == 0)]
        if isinstance(obj, wh.RanSeqContainer):
            if obj.loop_count == 1:
                child = self._pick(obj)
                return self._expand(child, path, notes) if child is not None else []
            return [(self._loop(obj, path, notes), path, obj.loop_count == 0)]
        if isinstance(obj, wh.SwitchContainer):
            children = obj.switches.get(obj.default_switch) or obj.children[:1]
            notes.append("switch {} plays its default".format(obj_id))
            return [v for child in children for v in self._expand(child, path, notes)]
        if isinstance(obj, wh.LayerContainer):
            return [v for child in obj.children for v in self._expand(child, path, notes)]
        kind = "missing" if obj is None else "type {}".format(getattr(obj, "type", "?"))
        notes.append("object {} ({}) is not played".format(obj_id, kind))
        return []

    def _loop(self, c: wh.RanSeqContainer, path: Tuple[int, ...], notes: List[str]) -> Iterator[Segment]:
        """ Segments of a looping container: a new pick for each iteration. """
        iteration = 0
        while c.loop_count == 0 or iteration < c.loop_count:
            iteration += 1
            child = self._pick(c)
            voices = self._expand(child, path, notes) if child is not None else []
            if not voices:
                return
            yield from voices[0][0]

    def resolve(self, event_id: int) -> ResolvedEvent:
        """ Resolve an event; times are relative to the event. """
        result = ResolvedEvent()
        event = self.hierarchy.get(event_id)
        if not isinstance(event, wh.Event):
            result.notes.append("event {} not found".format(event_id))
            return result
        for action_id in event.action_ids:
            action = self.hierarchy.get(action_id)
            if not isinstance(action, wh.Action):
                result.notes.append("action {} not found".format(action_id))
                continue
            delay = max(self._value(action, wh.PROP_DELAY_TIME), 0.0)
            if action.action_type == wh.ACTION_PLAY:
                for segments, path, endless in self._expand(action.target_id, (), result.notes):
                    target = self.hierarchy.get(path[-1])
                    initial, bus = 0.0, 0
                    if isinstance(target, wh.Node):
                        initial = float(target.props.get(wh.PROP_INITIAL_DELAY, 0.0))
                        bus = self.hierarchy.output_bus(target)
                    result.voices.append(Voice(delay + initial * 1000.0, segments, self._targets(path),
                                               endless=endless, bus_id=bus))
            elif action.action_type == wh.ACTION_STOP:
                fade = action.props.get(wh.PROP_TRANSITION_TIME, DEFAULT_FADE_MS)
                result.stops.append(StopCommand(delay, action.target_id, action.scope, action.exceptions, float(fade)))
            elif action.action_type == wh.ACTION_SEEK:
                value = action.seek_value + self.rng.uniform(action.seek_min, action.seek_max)
                result.seeks.append(SeekCommand(delay, action.target_id, action.seek_relative,
                                                min(max(value, 0.0), 1.0) if action.seek_relative else value))
            else:
                result.notes.append("action {} of type {} ignored".format(action_id, action.action_type))
        return result


# ---------------------------------------------------------------------------
# Media

class MediaStore:
    """ Media of sound banks: .wem files of the audio directory (if any), or media embedded in banks. """

    def __init__(self, audio_dir: Optional[PathLike], hierarchy: wh.Hierarchy) -> None:
        self.audio_dir = pathlib.Path(audio_dir) if audio_dir is not None else None
        self.hierarchy = hierarchy
        self._files = {}    # type: Dict[int, pathlib.Path]
        for path in self.audio_dir.rglob("*.wem") if self.audio_dir is not None else ():
            if path.stem.isdigit():
                self._files.setdefault(int(path.stem), path)

    def __contains__(self, source_id: int) -> bool:
        return source_id in self._files or source_id in self.hierarchy.media

    def read(self, source_id: int) -> bytes:
        """ WEM data of a media. Raises KeyError if it is not available. """
        path = self._files.get(source_id)
        if path is not None:
            return path.read_bytes()
        media = self.hierarchy.media[source_id]
        with open(media.bank_path, "rb") as f:
            f.seek(media.offset)
            return f.read(media.size)


def _wem_loop(data: bytes) -> Optional[Tuple[int, int]]:
    """ Loop region (start, end) in samples of a WEM file, from the first loop of its smpl chunk, or None. """
    pos = 12
    while pos + 8 <= len(data):
        name, size = data[pos:pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        if name == b"smpl" and size >= 60 and pos + 68 <= len(data) and struct.unpack_from("<I", data, pos + 36)[0]:
            start, end = struct.unpack_from("<II", data, pos + 52)
            # The end sample is part of the loop.
            return (start, end + 1) if start <= end else None
        pos += 8 + size + (size & 1)
    return None


# ---------------------------------------------------------------------------
# Rendering

@dataclasses.dataclass
class AudioTrack:
    """ OutputAudio packets by clip time (ms), what happened to each keyframe, and the picks of the keyframes. """
    packets: Dict[int, protocol_encoder.OutputAudio]
    log: List[str]
    picks: List[AudioPick] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class _KeyframeOutcome:
    """ What the voices of a keyframe did, gathered while they are rendered. """
    time_ms: int
    event_id: Optional[int]
    status: Optional[PickStatus] = None     # set when the keyframe plays no voice
    custom: bool = False
    sources: List[int] = dataclasses.field(default_factory=list)
    failures: List[Tuple[PickStatus, str]] = dataclasses.field(default_factory=list)
    voices: int = 0
    played: bool = False

    def pick(self) -> AudioPick:
        if self.status is not None:
            status, detail = self.status, self.failures[0][1] if self.failures else ""
        elif self.played:
            status, detail = PickStatus.PLAYED, "; ".join(d for _, d in self.failures)
        elif self.failures:
            status, detail = self.failures[0]
        else:
            status, detail = PickStatus.NO_SOUND, "no voice" if not self.voices else "silent voices"
        return AudioPick(self.time_ms, self.event_id, status, tuple(self.sources), self.custom, detail)


def _as_samples(samples: np.ndarray) -> np.ndarray:
    """ Mono float32 samples in the 16-bit range, from int16 samples or floats in [-1, 1]; stereo is mixed down. """
    x = np.asarray(samples)
    floating = np.issubdtype(x.dtype, np.floating)
    if not floating and not np.issubdtype(x.dtype, np.integer):
        raise ValueError("Samples must be integers or floats.")
    if x.ndim == 2:
        x = x.astype(np.float64).mean(axis=1)
    elif x.ndim != 1:
        raise ValueError("Samples must be mono or (frames, channels).")
    out: np.ndarray = (x * 32767.0 if floating else x).astype(np.float32)
    return out


def _passes(samples: np.ndarray, loop: Optional[Tuple[int, int]], repeats: Optional[int]) -> Iterator[np.ndarray]:
    """
    Successive passes of a media played ``repeats`` times (None: until stopped). With a loop region, as in WWise,
    the first pass ends with the region, the next ones repeat it, and the last one plays on to the end.
    """
    done = 0
    while repeats is None or done < repeats:
        if loop is None:
            yield samples
        else:
            start = 0 if done == 0 else loop[0]
            end = len(samples) if repeats is not None and done == repeats - 1 else loop[1]
            yield samples[start:end]
        done += 1


class SoundRegistry:
    """
    Sounds registered for event IDs, which ``AnimAudioRenderer`` plays for RobotAudio keyframes instead of looking the
    IDs up in the sound banks: for instance user sounds named by IDs from 2 ** 40, which no 32-bit WWise ID can take.
    """

    def __init__(self) -> None:
        self._sounds: Dict[int, Tuple[np.ndarray, float]] = {}
        self._lock = threading.Lock()

    def register(self, event_id: int, samples: np.ndarray, sample_rate: float, volume: float = 1.0) -> None:
        """
        Register the sound of an event ID, replacing any sound registered for it. ``samples`` are int16, or floats in
        [-1, 1]; stereo samples (frames, channels) are mixed down. ``volume`` is a linear gain, applied with the
        keyframe's volume.
        """
        if int(event_id) < 0:
            raise ValueError("Event IDs must not be negative.")
        if not sample_rate > 0:
            raise ValueError("The sample rate must be positive.")
        if not 0.0 <= volume < float("inf"):
            raise ValueError("The volume must be a non-negative number.")
        pcm = wwise_dsp.resample(_as_samples(samples), float(sample_rate), SAMPLE_RATE)
        with self._lock:
            self._sounds[int(event_id)] = (pcm, float(volume))

    def unregister(self, event_id: int) -> None:
        """ Forget the sound of an event ID, if any. """
        with self._lock:
            self._sounds.pop(int(event_id), None)

    def get(self, event_id: int) -> Optional[Tuple[np.ndarray, float]]:
        """ Samples at SAMPLE_RATE and volume of the sound registered for an event ID, or None. """
        with self._lock:
            return self._sounds.get(int(event_id))

    def __contains__(self, event_id: object) -> bool:
        return isinstance(event_id, int) and self.get(event_id) is not None

    def __len__(self) -> int:
        return len(self._sounds)


def _extend(buffer: np.ndarray, samples: np.ndarray, start: int = 0) -> np.ndarray:
    """ ``buffer`` with ``samples`` added from ``start``, extended if needed. """
    if start + len(samples) > len(buffer):
        buffer = np.concatenate([buffer, np.zeros(start + len(samples) - len(buffer), np.float32)])
    buffer[start:start + len(samples)] += samples
    return buffer


class AnimAudioRenderer:
    """
    Render the RobotAudio track of a clip to OutputAudio packets.

    ``custom_sound`` is called for event IDs that are neither registered (``sounds``, ``register_sound()``) nor in the
    sound banks; it returns the samples and sample rate of a sound, or None. Registered sounds take precedence over
    the sound banks.
    """

    def __init__(self, resolver: EventResolver, store: MediaStore, rng: Optional[random.Random] = None,
                 max_seconds: float = 60.0, cache_size: int = 64, custom_sound: Optional[CustomSoundSource] = None,
                 sounds: Optional[SoundRegistry] = None) -> None:
        self.resolver = resolver
        self.store = store
        self.rng = rng or resolver.rng
        self.max_samples = int(max_seconds * SAMPLE_RATE)
        self.custom_sound = custom_sound
        self.sounds = sounds if sounds is not None else SoundRegistry()
        # Decoded media by source ID, and media at the robot rate by (source ID, pitched rate).
        self._decoded = collections.OrderedDict()       # type: collections.OrderedDict[Any, Any]
        self._resampled = collections.OrderedDict()     # type: collections.OrderedDict[Any, Any]
        self._compressors = {}      # type: Dict[int, wwise_dsp.Compressor]
        self._cache_size = cache_size
        # The picks and the cache are shared by the threads that play animations.
        self._lock = threading.Lock()
        self._warned = set()        # type: set[int | str]

    @classmethod
    def from_audio_dir(cls, audio_dir: PathLike, **kwargs: Any) -> "AnimAudioRenderer":
        """
        Renderer for the sound banks and media of a directory and its subdirectories, e.g. ``cozmo_resources/sound``,
        which has banks in ``AudioAssets`` and ``AudioAssets/English(US)``.
        """
        audio_dir = pathlib.Path(audio_dir)
        # When banks have the same object, the bank closest to audio_dir wins.
        banks = sorted(audio_dir.rglob("*.bnk"), key=lambda path: (len(path.parts), path))
        hierarchy = wh.Hierarchy.load(banks)
        rng = kwargs.pop("rng", None) or random.Random()
        return cls(EventResolver(hierarchy, rng=rng), MediaStore(audio_dir, hierarchy), rng=rng, **kwargs)

    @classmethod
    def empty(cls, **kwargs: Any) -> "AnimAudioRenderer":
        """ Renderer without sound banks: it plays only registered sounds and those of ``custom_sound``. """
        hierarchy = wh.Hierarchy()
        rng = kwargs.pop("rng", None) or random.Random()
        return cls(EventResolver(hierarchy, rng=rng), MediaStore(None, hierarchy), rng=rng, **kwargs)

    def register_sound(self, event_id: int, samples: np.ndarray, sample_rate: float, volume: float = 1.0) -> None:
        """ Play a sound for an event ID, see ``SoundRegistry.register()``. """
        self.sounds.register(event_id, samples, sample_rate, volume)

    def unregister_sound(self, event_id: int) -> None:
        """ Forget the sound registered for an event ID. """
        self.sounds.unregister(event_id)

    def _warn(self, message: str, cause: int | str) -> None:
        """ Log a warning, once per cause. """
        if cause not in self._warned:
            self._warned.add(cause)
            logger_animation.warning(message)

    def _cached(self, cache: "collections.OrderedDict[Any, Any]", key: Any) -> Any:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        return None

    def _store(self, cache: "collections.OrderedDict[Any, Any]", key: Any, value: Any) -> None:
        cache[key] = value
        while len(cache) > self._cache_size:
            cache.popitem(last=False)

    def _decode(self, source_id: int) -> Tuple[np.ndarray, int, Optional[Tuple[int, int]]]:
        """ Decoded media, its sample rate and its loop region, cached. """
        cached = self._cached(self._decoded, source_id)
        if cached is None:
            data = self.store.read(source_id)
            samples, rate = wem.decode_wem(data)
            cached = (samples, rate, _wem_loop(data))
            self._store(self._decoded, source_id, cached)
        return typing.cast("Tuple[np.ndarray, int, Optional[Tuple[int, int]]]", cached)

    def _source(self, source_id: int, pitch_cents: float = 0.0) -> Tuple[np.ndarray, Optional[Tuple[int, int]]]:
        """ Media at the robot rate, pitched, and its loop region, cached. """
        samples, rate, loop = self._decode(source_id)
        # A pitch of c cents plays the media 2^(c/1200) times faster: as if it had that much higher a rate.
        pitched_rate = rate * 2.0 ** (pitch_cents / 1200.0)
        key = (source_id, round(pitched_rate, 3))
        cached = self._cached(self._resampled, key)
        if cached is None:
            ratio = SAMPLE_RATE / pitched_rate
            resampled = wwise_dsp.resample(samples, pitched_rate, SAMPLE_RATE)
            cached = (resampled, (round(loop[0] * ratio), round(loop[1] * ratio)) if loop is not None else None)
            self._store(self._resampled, key, cached)
        return typing.cast("Tuple[np.ndarray, Optional[Tuple[int, int]]]", cached)

    def _segment_samples(self, seg: Segment) -> Tuple[np.ndarray, Optional[Tuple[int, int]]]:
        """ Samples of a segment at the robot rate, pitched and filtered, before its effects and volume. """
        samples, loop = self._source(seg.source_id, seg.pitch_cents)
        if seg.lpf > 0:
            samples = wwise_dsp.one_pole(samples, wwise_dsp.filter_cutoff_hz(seg.lpf, False), SAMPLE_RATE, False)
        if seg.hpf > 0:
            samples = wwise_dsp.one_pole(samples, wwise_dsp.filter_cutoff_hz(seg.hpf, True), SAMPLE_RATE, True)
        if loop is not None and not 0 <= loop[0] < min(loop[1], len(samples)):
            loop = None
        return samples, loop

    def _compressor(self, effect: wh.Effect) -> wwise_dsp.Compressor:
        compressor = self._compressors.get(effect.id)
        if compressor is None:
            compressor = self._compressors[effect.id] = wwise_dsp.Compressor.from_params(effect.params)
        return compressor

    def _apply_effects(self, effects: Sequence[Tuple[wh.EffectSlot, Optional[wh.Effect]]], samples: np.ndarray,
                       log: List[str], where: str) -> np.ndarray:
        """ Samples through the effects of a node or a bus. Only the WWise Compressor is rendered. """
        for slot, effect in effects:
            if slot.bypassed:
                continue
            if effect is None:
                log.append("effect {} of {} is not in the sound banks".format(slot.effect_id, where))
                continue
            if effect.plugin_id != wh.PLUGIN_COMPRESSOR:
                log.append("{} {} of {} not rendered".format(effect.name, effect.id, where))
                continue
            try:
                samples = self._compressor(effect).process(samples, SAMPLE_RATE)
            except ValueError as e:
                log.append("{} {} of {} not rendered ({})".format(effect.name, effect.id, where, e))
        return samples

    def _render_voice(self, voice: Voice, limit: int, offset: float, log: List[str],
                      outcome: "_KeyframeOutcome") -> np.ndarray:
        """ Samples of a voice, at most ``limit`` long; ``offset`` skips a fraction of the first segment. """
        if voice.custom is not None:
            outcome.custom = True
            custom: np.ndarray = voice.custom[int(len(voice.custom) * offset):][:limit] * np.float32(voice.gain)
            return custom
        parts = []
        length = 0
        first = True
        empty = 0
        for seg in voice.segments:
            if length >= limit:
                break
            samples, loop = np.zeros(0, np.float32), None
            if seg.plugin_id:
                note = "source plugin {:#x} not rendered".format(seg.plugin_id)
                log.append("{:.0f} ms: {}".format(voice.start_ms, note))
                outcome.failures.append((PickStatus.NO_SOUND, note))
            else:
                samples, loop = self._segment_samples(seg)
            if not len(samples):
                # A looping container of empty segments would never end.
                empty += 1
                if empty >= 8:
                    break
                continue
            empty = 0
            skip = int(len(samples) * offset) if first else 0
            first = False
            # The passes of a media play in one voice of WWise: its effects see them as one signal.
            passes = []
            played = 0
            for part in _passes(samples, loop, seg.loops if seg.loops > 0 else None):
                if length + played >= limit:
                    break
                part = part[skip:]
                skip = 0
                passes.append(part)
                played += len(part)
            if not passes:
                continue
            # WWise applies effects before the volume, which is applied when the voice is mixed into its bus.
            segment = np.concatenate(passes)[:limit - length]
            segment = self._apply_effects(seg.effects, segment, log, "media {}".format(seg.source_id))
            parts.append(segment * np.float32(10.0 ** (seg.volume_db / 20.0)))
            length += len(segment)
            outcome.sources.append(seg.source_id)
        if not parts:
            return np.zeros(0, np.float32)
        rendered: np.ndarray = np.concatenate(parts)[:limit] * np.float32(voice.gain)
        return rendered

    def mix(self, clip: anim_encoder.AnimClip, seed: int | None = None) -> np.ndarray:
        """
        Mix the sounds of a clip into whole frames of int16 samples at SAMPLE_RATE, like AnimAudioMixer.mix().

        seed makes the picks repeatable, for a renderer whose resolver shares its random generator. Unlike with
        render(), sounds that cannot be read, e.g. without the WWise Vorbis codebooks, are left out with a warning.
        """
        return self.mix_with_picks(clip, seed).samples

    def mix_with_picks(self, clip: anim_encoder.AnimClip, seed: int | None = None) -> AudioMix:
        """
        Like ``mix()``, and also tell, for each RobotAudio keyframe of the clip in time order, which event and which
        media it played, or why it played nothing.
        """
        with self._lock:
            if seed is not None:
                self.rng.seed(seed)
                self.resolver.reset()
            pcm, log, picks = self._mix(clip, skip_unreadable=True)
        for line in log:
            logger_animation.debug("{}: {}".format(clip.name, line))
        return AudioMix(pcm, picks, log)

    def render(self, clip: anim_encoder.AnimClip) -> AudioTrack:
        """ Render the sounds of a clip to OutputAudio packets by time in ms. Silent frames are left out. """
        with self._lock:
            pcm, log, picks = self._mix(clip)
        packets = {int(round(i * FRAME_MS)): pkt for i, pkt in enumerate(audio.encode_pcm(pcm))
                   if pcm[i * FRAME_SAMPLES:(i + 1) * FRAME_SAMPLES].any()}
        return AudioTrack(packets, log, picks)

    def _custom_voice(self, event_id: int, t: float, keyframe: anim_encoder.AnimRobotAudio, index: int,
                      outcome: "_KeyframeOutcome", log: List[str]) -> Optional[Voice]:
        """ Voice of a registered sound, or of ``custom_sound``, for an event ID, or None. """
        registered = self.sounds.get(event_id)
        if registered is None and self.custom_sound is not None \
                and not isinstance(self.resolver.hierarchy.get(event_id), wh.Event):
            try:
                found = self.custom_sound(event_id)
                if found is not None:
                    samples, rate = found
                    registered = (wwise_dsp.resample(_as_samples(samples), float(rate), SAMPLE_RATE), 1.0)
            except (ValueError, TypeError) as e:
                outcome.failures.append((PickStatus.DECODE_FAILED, "custom sound {}: {}".format(event_id, e)))
                log.append("{} ms: custom sound {} not played ({})".format(t, event_id, e))
        if registered is None:
            return None
        samples, volume = registered
        outcome.voices += 1
        log.append("{} ms: custom sound {}".format(t, event_id))
        return Voice(t, iter(()), frozenset(), gain=volume * float(keyframe.volume), keyframe=index, custom=samples)

    def _mix(self, clip: anim_encoder.AnimClip,
             skip_unreadable: bool = False) -> Tuple[np.ndarray, List[str], List[AudioPick]]:
        """ Mixed samples, in whole frames, a log of what was played and the picks of the keyframes. """
        log = []    # type: List[str]
        voices = []     # type: List[Voice]
        stops = []      # type: List[StopCommand]
        seeks = []      # type: List[SeekCommand]
        outcomes = []   # type: List[_KeyframeOutcome]
        end_ms = 0.0
        for keyframe in clip.keyframes:
            end_ms = max(end_ms, getattr(keyframe, "trigger_time_ms", 0) + getattr(keyframe, "duration_ms", 0))
        keyframes = sorted((k for k in clip.keyframes if isinstance(k, anim_encoder.AnimRobotAudio)),
                           key=lambda k: k.trigger_time_ms)
        for index, keyframe in enumerate(keyframes):
            t = keyframe.trigger_time_ms
            try:
                event_id = choose_audio_event(keyframe, self.rng)
            except AudioEventError as e:
                log.append("{} ms: keyframe ignored ({})".format(t, e))
                outcomes.append(_KeyframeOutcome(t, None, PickStatus.INVALID, failures=[(PickStatus.INVALID, str(e))]))
                continue
            if event_id is None:
                log.append("{} ms: silence (probability)".format(t))
                outcomes.append(_KeyframeOutcome(t, None, PickStatus.SILENCE))
                continue
            outcome = _KeyframeOutcome(t, event_id)
            outcomes.append(outcome)
            custom = self._custom_voice(event_id, t, keyframe, index, outcome, log)
            if custom is not None:
                voices.append(custom)
                continue
            if not isinstance(self.resolver.hierarchy.get(event_id), wh.Event):
                note = "event {} is in no sound bank".format(event_id)
                log.append("{} ms: {}".format(t, note))
                outcome.status = outcome.status or PickStatus.NOT_FOUND
                outcome.failures.append((PickStatus.NOT_FOUND, note))
                message = "Sound event {} of {} is not in the sound banks.".format(event_id, clip.name)
                if self.resolver.hierarchy.banks:
                    self._warn(message, event_id)
                continue
            resolved = self.resolver.resolve(event_id)
            log.extend("{} ms: event {}: {}".format(t, event_id, n) for n in resolved.notes)
            for v in resolved.voices:
                v.start_ms += t
                v.gain *= float(keyframe.volume)
                v.keyframe = index
                voices.append(v)
            stops.extend(dataclasses.replace(s, at_ms=s.at_ms + t) for s in resolved.stops)
            seeks.extend(dataclasses.replace(s, at_ms=s.at_ms + t) for s in resolved.seeks)
            outcome.voices = len(resolved.voices)
            if resolved.voices:
                log.append("{} ms: event {}: {} voice(s)".format(t, event_id, len(resolved.voices)))
            else:
                outcome.failures.append((PickStatus.NO_SOUND, "; ".join(resolved.notes) or "no Play action"))

        end_sample = int(end_ms * SAMPLE_RATE / 1000)
        fade_default = int(DEFAULT_FADE_MS * SAMPLE_RATE / 1000)
        buses = {}      # type: Dict[int, np.ndarray]
        for v in voices:
            outcome = outcomes[v.keyframe]
            start = int(round(v.start_ms * SAMPLE_RATE / 1000))
            cut = self._cut(v, stops)
            if cut is not None:
                cut_at, fade = cut[0] - start, cut[1]
            elif v.endless:
                # Loops end with the clip.
                cut_at, fade = end_sample - start, fade_default
            else:
                cut_at, fade = None, 0
            limit = self.max_samples if cut_at is None else min(self.max_samples, max(cut_at, 0) + fade)
            offset = 0.0
            for seek in seeks:
                if seek.target_id not in v.targets:
                    continue
                if seek.relative and seek.at_ms <= v.start_ms + FRAME_MS:
                    offset = seek.value
                else:
                    log.append("{:.0f} ms: seek of {} not applied".format(seek.at_ms, seek.target_id))
            try:
                samples = self._render_voice(v, limit, offset, log, outcome)
            except KeyError as e:
                log.append("{:.0f} ms: media not played (media {} not found)".format(v.start_ms, e))
                outcome.failures.append((PickStatus.MEDIA_MISSING, "media {} not found".format(e)))
                continue
            except ValueError as e:
                log.append("{:.0f} ms: media not played ({})".format(v.start_ms, e))
                outcome.failures.append((PickStatus.DECODE_FAILED, str(e)))
                continue
            except (ak_exception.AudioKineticIOError, OSError) as e:
                if not skip_unreadable:
                    raise
                self._warn("Failed to read a sound of {}: {}".format(clip.name, e), str(e))
                status = PickStatus.NO_CODEBOOKS if isinstance(e, ak_exception.AudioKineticIOError) \
                    else PickStatus.READ_FAILED
                outcome.failures.append((status, str(e)))
                continue
            if cut_at is not None and max(cut_at, 0) < len(samples):
                samples = samples[:max(cut_at, 0) + fade].copy()
                n = len(samples) - max(cut_at, 0)
                samples[max(cut_at, 0):] *= np.linspace(1.0, 0.0, n, dtype=np.float32)
            outcome.played = outcome.played or bool(samples.any())
            buses[v.bus_id] = _extend(buses.get(v.bus_id, np.zeros(0, np.float32)), samples, start)
        mix = self._mix_buses(buses, log)

        # Soft saturation above 80 % of full scale.
        knee = 0.8 * 32767
        over = np.abs(mix) > knee
        if over.any():
            mix[over] = np.sign(mix[over]) * (knee + (32767 - knee) * np.tanh((np.abs(mix[over]) - knee) /
                                                                              (32767 - knee)))
        pcm = np.clip(np.round(mix), -32768, 32767).astype(np.int16)
        pcm = np.concatenate([pcm, np.zeros((-len(pcm)) % FRAME_SAMPLES, np.int16)])
        return pcm, log, [o.pick() for o in outcomes]

    def _bus_depth(self, bus_id: int) -> int:
        bus = self.resolver.hierarchy.get(bus_id)
        return len(self.resolver.hierarchy.parents(bus)) if isinstance(bus, wh.Bus) else 0

    def _mix_buses(self, buffers: Dict[int, np.ndarray], log: List[str]) -> np.ndarray:
        """
        Mix the voices of each bus, through the effects of the bus, into its parent bus, from the deepest buses up to
        the master bus.
        """
        hierarchy = self.resolver.hierarchy
        pending = dict(buffers)
        mix = np.zeros(0, np.float32)
        while pending:
            bus_id = max(pending, key=self._bus_depth)
            samples = pending.pop(bus_id)
            bus = hierarchy.get(bus_id)
            parent = 0
            if isinstance(bus, wh.Bus):
                samples = self._apply_effects(hierarchy.bus_effects(bus), samples, log, "bus {}".format(bus_id))
                parent = bus.parent_id if isinstance(hierarchy.get(bus.parent_id), wh.Bus) else 0
            if parent:
                pending[parent] = _extend(pending.get(parent, np.zeros(0, np.float32)), samples)
            else:
                mix = _extend(mix, samples)
        return mix

    @staticmethod
    def _cut(voice: Voice, stops: Sequence[StopCommand]) -> Optional[Tuple[int, int]]:
        """ (sample, fade samples) of the first Stop addressing a voice after its start. """
        for stop in sorted(stops, key=lambda s: s.at_ms):
            if stop.at_ms < voice.start_ms:
                continue
            if stop.scope in wh.SCOPE_ALL:
                hit = True
            elif stop.scope in wh.SCOPE_ALL_EXCEPT:
                hit = not voice.targets & set(stop.exceptions)
            else:
                hit = stop.target_id in voice.targets
            if hit:
                return int(stop.at_ms * SAMPLE_RATE / 1000), int(stop.fade_ms * SAMPLE_RATE / 1000)
        return None
