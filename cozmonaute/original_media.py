"""Playback of animation clips the way PyCozmo plays them, and of the user's local Anki animations.

``ClipPlayer`` turns a ``pycozmo.anim_encoder.AnimClip`` into a ``PreprocessedClip``: PyCozmo's
``pycozmo_ext.clips.preprocess()`` renders face, head, lift, lights and treads, and PyCozmo's
``wwise_audio.AnimAudioRenderer`` (the renderer of PyCozmo's ``Client.load_anims()``) mixes the
``AnimRobotAudio`` keyframes at the robot's 22,320 Hz. Original clips and the user's creations, compiled to
FlatBuffers clips (``creation_clips``), both play through it.

``OriginalCatalog`` adds the original resources: used only when installed in Settings or selected with
COZMO_RESOURCES or ``--resources``. Nothing here is distributed with the console: the clips, sound banks and WEM
files come from the user's own copy of the original resources. Its renderer reads the WWise sound banks (events,
random and sequence containers, volume, pitch, filters, effects, loops, stops). Without sound banks, a renderer
without banks still plays the creations' own sounds.

Sounds of the user's creations (audio ids from ``CREATION_SOUND_BASE`` on) are registered on the renderer
(``register_sound``) for the time of one mix, so PyCozmo mixes them with the clip's other sounds.

Frame timing is PyCozmo's: ``play_anim_ppclip`` plays one frame per 1000/30 ms and puts a keyframe at ``at`` ms in
frame ``round(at * 30 / 1000)``. Keyframes here sit at ``frame_time(i)``, the whole millisecond of frame ``i``, so
two slots never share a frame and no audio packet is overwritten.
"""
import io
import random
import wave
from pathlib import Path
from dataclasses import dataclass
from pycozmo.robot import FRAME_RATE
from .resource_install import assets_root
from .i18n import _

CREATION_SOUND_BASE = 1 << 40  # audio ids from this value on name a user creation sound
MAX_SOUNDBANKS_INFO = 32 << 20  # the reference SoundbanksInfo.xml weighs about 2 MiB
FRAME_MS = 1000 / FRAME_RATE  # PyCozmo plays one frame per 1000/30 ms (play_anim_ppclip).


def frame_index(ms):
    """The frame in which PyCozmo plays a keyframe at ``ms`` (``play_anim_ppclip``)."""
    return round(ms * FRAME_RATE / 1000)


def frame_time(index):
    """Whole milliseconds of frame ``index``: ``frame_index(frame_time(i)) == i``."""
    return round(index * FRAME_MS)


# The robot buffers frames ahead of playback and stops on the end-of-animation
# message: frames still buffered then, sound included, are lost. A clip whose
# sound reaches its end gets this much silence after it.
SOUND_TAIL_FRAMES = 20
SOUND_TAIL_MS = frame_time(SOUND_TAIL_FRAMES)
# Wake/sleep transitions on the charger: no tread motion (BodyMotion) keyframes.
LIFECYCLE_CLIPS = {'sleep': 'anim_gotosleep_getin_01', 'wake': 'anim_energy_wakeup_01'}


def on_grid(keyframes):
    """Snap keyframe times to the frame grid; keep the last image and the last backpack lights of a slot.

    The robot keeps the last lights of a frame: a lights keyframe that ends where the next one starts gives an
    "off" then an "on" packet in the same slot, and only the "on" one matters.
    """
    from pycozmo.protocol_encoder import AnimBackpackLights, DisplayImage
    grid = {}
    for at in sorted(keyframes):
        slot = frame_time(frame_index(at))
        packets = grid.setdefault(slot, [])
        for packet in keyframes[at]:
            for kind in (DisplayImage, AnimBackpackLights):
                if isinstance(packet, kind):
                    packets[:] = [p for p in packets if not isinstance(p, kind)]
            packets.append(packet)
    return grid


def add_audio(grid, start_ms, packets):
    """Place audio packets one per frame from start_ms; earlier sounds keep their slots."""
    from pycozmo.protocol_encoder import OutputAudio
    index = frame_index(start_ms)
    for packet in packets:
        frame = grid.setdefault(frame_time(index), [])
        if not any(isinstance(p, OutputAudio) for p in frame):
            frame.append(packet)
        index += 1
    return grid


def clip_to_bin(clip):
    """FlatBuffers bytes of a single animation clip."""
    from pycozmo.anim_encoder import AnimClips
    out = io.BytesIO()
    AnimClips([clip]).to_fb_stream(out)
    return out.getvalue()


def pcm_to_wav(pcm):
    """Mono 16-bit WAV bytes at the robot sample rate."""
    import numpy as np
    from .audio import ROBOT_SAMPLE_RATE
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(ROBOT_SAMPLE_RATE)
        w.writeframes(np.asarray(pcm, dtype='<i2').tobytes())
    return out.getvalue()


def codebooks_present():
    """PyCozmo can decode the WWise Vorbis sounds (most original sounds need these codebooks)."""
    from cozmonaute.pycozmo_ext import wem
    return wem.codebooks_path().is_file()


def load_renderer(sound_dir, rng=None):
    """PyCozmo's renderer of animation sound for a ``sound`` directory, or None without usable sound banks.

    Same checks as PyCozmo's ``Client.load_anims()``: the banks must hold sound events.
    """
    import logging
    import struct
    from pycozmo import exception
    from cozmonaute.pycozmo_ext import wwise_audio
    from cozmonaute.pycozmo_ext import hierarchy
    log = logging.getLogger(__name__)
    if not sound_dir.is_dir() or next(sound_dir.rglob('*.bnk'), None) is None:
        return None
    try:
        renderer = wwise_audio.AnimAudioRenderer.from_audio_dir(sound_dir, rng=rng)
        if not any(isinstance(obj, hierarchy.Event) for obj in renderer.resolver.hierarchy.objects.values()):
            raise exception.ResourcesNotFound('no sound events')
        return renderer
    except (exception.PyCozmoException, AssertionError, struct.error, OSError, ValueError) as exc:
        # The sound bank reader asserts on unexpected values. Animations still play, silently.
        log.warning('Cannot read the sound banks in %s: %r. Original animations play without sound.', sound_dir, exc)
        return None


class BankMedia:
    """A media of the sound banks, read by PyCozmo's ``MediaStore``: a .wem file of the sound directory or a
    media embedded in a bank. Decoders read it like a file (``read_bytes()``)."""

    __slots__ = ('store', 'media_id')

    def __init__(self, store, media_id):
        self.store = store
        self.media_id = media_id

    def read_bytes(self):
        try:
            return self.store.read(self.media_id)
        except KeyError:
            raise FileNotFoundError(self.media_id) from None

    def __eq__(self, other):
        return isinstance(other, BankMedia) and (other.store, other.media_id) == (self.store, self.media_id)

    def __hash__(self):
        return hash(self.media_id)

    def __repr__(self):
        return f'BankMedia({self.media_id})'


def trim_silence(start_ms, pcm):
    """(start_ms, pcm) without the silent frames at either end, or None when all silent."""
    import numpy as np
    from .audio import FRAME_SAMPLES
    pcm = np.asarray(pcm, dtype=np.int16)
    pcm = np.concatenate([pcm, np.zeros((-len(pcm)) % FRAME_SAMPLES, np.int16)])
    loud = pcm.reshape(-1, FRAME_SAMPLES).any(axis=1).nonzero()[0]
    if not len(loud):
        return None
    first, last = int(loud[0]), int(loud[-1]) + 1
    return frame_time(frame_index(start_ms) + first), pcm[first * FRAME_SAMPLES:last * FRAME_SAMPLES]


@dataclass(frozen=True)
class CreationSound:
    """What a creation's audio id (from ``CREATION_SOUND_BASE``) plays: int16 PCM at the robot rate, a media of the
    sound banks (decoded as it is), or a sound event that takes the id's place in the clip. ``gain`` multiplies the
    keyframe's volume."""
    name: str = ''
    pcm: object = None
    media_id: object = None
    event_id: int | None = None
    gain: float = 1.0


# Ids that a creation's sounds take in the clip handed to the renderer, one per keyframe, for the time of one mix:
# above the ids stored in creations (CREATION_SOUND_BASE + 40 bits), below 2 ** 63.
TRANSIENT_SOUND_BASE = 1 << 62
# A sound fades out over 10 ms where a creation's sound is cut.
CUT_FADE_SAMPLES = 223


class ClipPlayer:
    """Plays ``AnimClip``s like PyCozmo: ``pycozmo_ext.clips.preprocess()`` and PyCozmo's sound renderer.

    Without sound banks (``renderer()`` is None), a renderer without banks plays the creations' own sounds.
    """

    def __init__(self, decode=None, rng=None):
        self.decode = decode            # callable(media) -> int16 PCM at the robot rate, for creation media
        self.rng = rng or random.Random()
        self._empty_renderer = None
        # [(trigger_ms, audio id, event or sound name, why nothing plays or '')] of the last rendering.
        self.last_audio = []
        # Limits applied to the sound of the last rendering (creations: cut at their end, peak limit).
        self.audio_messages = []

    def renderer(self):
        """PyCozmo's renderer of the sound banks, or None (none here)."""
        return None

    def media(self):
        """Media id (text) -> (source name, media) that ``decode`` reads; none here."""
        return {}

    def event_name(self, event_id):
        return str(event_id)

    def mixer(self):
        """The renderer that mixes: the sound banks' one, else one without banks for registered sounds."""
        renderer = self.renderer()
        if renderer is None:
            if self._empty_renderer is None:
                from cozmonaute.pycozmo_ext import wwise_audio
                self._empty_renderer = wwise_audio.AnimAudioRenderer.empty(rng=self.rng)
            renderer = self._empty_renderer
        return renderer

    @staticmethod
    def _creation_sound(target):
        if target is None or isinstance(target, CreationSound):
            return target
        media_id, event_id, gain = target      # (media id, event id, gain), as the resolvers of creations give
        return CreationSound(media_id=media_id, event_id=event_id, gain=gain)

    def _creation_pcm(self, at, audio_id, sound):
        """(name, int16 PCM) of a creation sound made of PCM or of a media, or None (``last_audio`` says why)."""
        if sound.pcm is not None:
            return sound.name or str(audio_id), sound.pcm
        entry = self.media().get(str(sound.media_id)) if sound.media_id is not None else None
        if entry is None:
            self.last_audio.append((at, audio_id, sound.name or str(sound.media_id or ''), _('no media')))
            return None
        try:
            return sound.name or entry[0], self.decode(entry[1])
        except ValueError as exc:
            self.last_audio.append((at, audio_id, sound.name or entry[0], str(exc)))
            return None

    def _sound_clip(self, source, resolve):
        """(clip of sound keyframes for the renderer, {transient id: (audio id, name, PCM)} to register).

        A creation sound made of a sound event becomes an ordinary keyframe of that event. One made of PCM or of a
        media gets a transient id, registered on the renderer for this mix only, with a keyframe of its own: each
        keyframe draws its own variant. Without ``resolve`` every id goes to the renderer as it is.
        """
        from pycozmo import anim_encoder
        keyframes, registered = [], {}
        end = 0
        for frame in source.keyframes:
            at = frame.trigger_time_ms
            end = max(end, at + getattr(frame, 'duration_ms', 0))
            if not isinstance(frame, anim_encoder.AnimRobotAudio):
                continue
            ids = list(frame.audio_event_ids)
            probs = list(frame.probabilities or [])
            mine = [i for i in ids if i >= CREATION_SOUND_BASE] if resolve is not None else []
            kept = [(i, probs[n] if n < len(probs) else 1.0) for n, i in enumerate(ids) if i not in mine]
            if kept:
                keyframes.append(anim_encoder.AnimRobotAudio(
                    at, [i for i, _p in kept], frame.volume,
                    [p for _i, p in kept] if probs else [], frame.has_alts))
            for audio_id in mine:
                sound = self._creation_sound(resolve(audio_id))
                if sound is None:
                    self.last_audio.append((at, audio_id, '', _('no media')))
                elif sound.event_id is not None:
                    keyframes.append(anim_encoder.AnimRobotAudio(
                        at, [sound.event_id], frame.volume * sound.gain, [1.0], False))
                else:
                    found = self._creation_pcm(at, audio_id, sound)
                    if found is not None:
                        transient = TRANSIENT_SOUND_BASE + len(registered)
                        registered[transient] = (audio_id, found[0], found[1])
                        keyframes.append(anim_encoder.AnimRobotAudio(
                            at, [transient], frame.volume * sound.gain, [1.0], False))
        keyframes.append(anim_encoder.AnimEvent(end, 'end'))
        return anim_encoder.AnimClip(source.name, keyframes), registered

    def _status(self, pick):
        """Why a keyframe played nothing, in the user's language ('' when it played)."""
        from cozmonaute.pycozmo_ext.wwise_audio import PickStatus
        if pick.status is PickStatus.PLAYED:
            return ''
        if pick.status is PickStatus.NOT_FOUND:
            return _('no sound banks') if self.renderer() is None else _('not in the sound banks')
        if pick.status is PickStatus.NO_CODEBOOKS:
            return _('The Wwise Vorbis codebooks are missing: run `uv run cozmonaute-resources download`.')
        if pick.status is PickStatus.SILENCE:
            return _('silent by chance')
        return pick.detail or pick.status.value

    def _mixed(self, clip, registered):
        """PyCozmo's mix of the clip (int16 from the clip start), with the creations' sounds registered for it."""
        from .audio import ROBOT_SAMPLE_RATE
        renderer = self.mixer()
        for transient, (_audio_id, _name, pcm) in registered.items():
            renderer.register_sound(transient, pcm, ROBOT_SAMPLE_RATE)
        try:
            mix = renderer.mix_with_picks(clip)
        finally:
            for transient in registered:
                renderer.unregister_sound(transient)
        for pick in mix.picks:
            if pick.event_id in registered:
                audio_id, name, _pcm = registered[pick.event_id]
            else:
                audio_id = pick.event_id if pick.event_id is not None else 0
                name = self.event_name(audio_id) if pick.event_id is not None else ''
            self.last_audio.append((pick.time_ms, audio_id, name, self._status(pick)))
        return mix.samples

    def _limited(self, pcm, audio_end_ms, peak):
        """A creation's mix cut at its end (10 ms fade) and limited to ``peak`` (int16), as the editor promises."""
        import numpy as np
        from .audio import FRAME_SAMPLES
        mixed = pcm.astype(np.float64)
        if audio_end_ms is not None:
            end = frame_index(audio_end_ms) * FRAME_SAMPLES
            if len(mixed) > end and mixed[end:].any():
                mixed = mixed[:end]
                fade = min(len(mixed), CUT_FADE_SAMPLES)
                if fade:
                    mixed[len(mixed) - fade:] *= np.linspace(1, 0, fade)
                self.audio_messages.append(_('Sound shortened to respect the maximum animation duration.'))
            mixed = mixed[:end]
        if peak is not None and len(mixed) and np.max(np.abs(mixed)) > peak:
            mixed *= peak / float(np.max(np.abs(mixed)))
            self.audio_messages.append(_('Mix volume limited to protect the speaker.'))
        return np.rint(mixed).astype(np.int16)

    def audio_track(self, source, resolve=None, *, audio_end_ms=None, peak=None):
        """(start_ms, int16 PCM) mix of the clip's sounds by PyCozmo's renderer, or None when silent.

        ``resolve(audio_id)`` maps creation sound ids to a ``CreationSound`` or (media id, event id, gain), or None.
        ``audio_end_ms`` and ``peak`` are a creation's limits (end of its sound, peak level of the mix).
        """
        self.last_audio = []
        self.audio_messages = []
        clip, registered = self._sound_clip(source, resolve)
        if len(clip.keyframes) == 1:    # only the end marker
            return None
        pcm = self._mixed(clip, registered)
        if audio_end_ms is not None or peak is not None:
            pcm = self._limited(pcm, audio_end_ms, peak)
        return trim_silence(0, pcm) if pcm.any() else None

    def render(self, source, *, motion=True, sound=True, still=False, resolve=None, end_ms=None,
               audio_end_ms=None, peak=None, interpolate_faces=True):
        """PreprocessedClip of an AnimClip; ``resolve(audio_id)`` maps creation sound ids (see ``audio_track``).

        Faces between two keyframes are interpolated like in the original application, unless ``interpolate_faces``
        is false (creations have a keyframe for each change of the face).

        ``end_ms`` keeps an empty slot at the clip's end (a creation that holds its last pose). The mixed track, as
        (start_ms, int16 PCM) or None, is kept as ``audio`` on the result.
        """
        from pycozmo import anim, anim_encoder
        from cozmonaute.pycozmo_ext import clips
        types = [anim_encoder.AnimProceduralFace, anim_encoder.AnimBackpackLights]
        if not still:
            types += [anim_encoder.AnimHeadAngle, anim_encoder.AnimLiftHeight]
        if motion:
            types += [anim_encoder.AnimBodyMotion, anim_encoder.AnimRecordHeading,
                      anim_encoder.AnimTurnToRecordedHeading]
        grid = on_grid(clips.preprocess(source, allowed_types=tuple(types), interpolate_faces=interpolate_faces).keyframes)
        self.last_audio = []
        self.audio_messages = []
        track = self.audio_track(source, resolve, audio_end_ms=audio_end_ms, peak=peak) if sound else None
        if track is not None:
            from .audio import pcm_to_packets
            from pycozmo.protocol_encoder import OutputAudio
            add_audio(grid, track[0], pcm_to_packets(track[1]))
            last_sound = max(at for at, packets in grid.items() if any(isinstance(p, OutputAudio) for p in packets))
            grid.setdefault(frame_time(frame_index(last_sound) + SOUND_TAIL_FRAMES), [])
        if end_ms is not None:
            grid.setdefault(frame_time(frame_index(end_ms)), [])
        clip = anim.PreprocessedClip(grid)
        clip.audio = track
        return clip


class OriginalCatalog(ClipPlayer):
    """The original resources: clips loaded by PyCozmo's library, sound banks, sound list."""

    def __init__(self, root, decode, rng=None, renderer=None):
        super().__init__(decode, rng)
        self.root = Path(root)
        self._renderer = renderer       # PyCozmo's AnimAudioRenderer, loaded on first use
        self._renderer_loaded = renderer is not None
        self._library = None            # PyCozmo's AnimationLibrary, loaded on first use
        self._names = None
        self._media = None
        self._sound_info = None
        self._event_ids = None
        self._event_names = None

    @property
    def animations_dir(self):
        return assets_root(self.root) / 'assets/animations'

    @property
    def sound_dir(self):
        """The sound banks and WEM files, where PyCozmo's ``Client.load_anims()`` looks for them."""
        return assets_root(self.root) / 'sound'

    def library(self):
        """PyCozmo's library of these resources (clips, animation groups, triggers), loaded once, or None
        without an animation directory. Both layouts work: ``cozmo_resources/`` and ``obb/assets/cozmo_resources/``."""
        if self._library is None and self.animations_dir.is_dir():
            from cozmonaute.pycozmo_ext.anim_library import AnimationLibrary
            self._library = AnimationLibrary(assets_root(self.root).parent, rng=self.rng)
        return self._library

    def sound_info(self):
        """``SoundbanksInfo.xml`` as PyCozmo reads it (id -> event, file or bank info), cached; {} without it."""
        if self._sound_info is None:
            import logging
            from cozmonaute.pycozmo_ext import resources
            from pycozmo.audiokinetic import soundbanksinfo
            self._sound_info = {}
            path = resources.audio_dir(assets_root(self.root).parent) / 'SoundbanksInfo.xml'
            try:
                if path.is_file() and path.stat().st_size <= MAX_SOUNDBANKS_INFO:
                    self._sound_info = soundbanksinfo.load_soundbanksinfo(str(path))
            except Exception as exc:    # malformed XML raises format errors, assertions or lookups
                logging.getLogger(__name__).warning('Cannot read %s: %r. No sound list.', path, exc)
        return self._sound_info

    def media(self):
        """Media id (text) -> (source name, ``BankMedia``): the media of the sound banks named in
        ``SoundbanksInfo.xml`` that PyCozmo can read (a .wem file, or a media embedded in a bank).
        The sound list (voices), ``decode_voice`` and the media of creations use it."""
        if self._media is None:
            from cozmonaute.pycozmo_ext import wwise_audio
            from pycozmo.audiokinetic import soundbanksinfo
            from cozmonaute.pycozmo_ext import hierarchy
            renderer = self.renderer()
            files = [info for info in self.sound_info().values() if isinstance(info, soundbanksinfo.FileInfo)]
            store = (renderer.store if renderer is not None
                     else wwise_audio.MediaStore(self.sound_dir, hierarchy.Hierarchy()) if files else None)
            self._media = {str(info.id): (info.name, BankMedia(store, info.id)) for info in files if info.id in store}
        return self._media

    def has_sound_banks(self):
        return self.sound_dir.is_dir() and next(self.sound_dir.rglob('*.bnk'), None) is not None

    def sound_available(self):
        """Original animations play their sound: sound banks present and the Vorbis codebooks downloaded."""
        return self.has_sound_banks() and codebooks_present()

    def renderer(self):
        """PyCozmo's renderer of animation sound for these resources (loaded once), or None without sound banks."""
        if not self._renderer_loaded:
            self._renderer = load_renderer(self.sound_dir, self.rng)
            self._renderer_loaded = True
        return self._renderer

    def clip_names(self):
        """Sorted names of the original clips."""
        if self._names is None:
            library = self.library()
            self._names = tuple(library.clip_names()) if library is not None else ()
            self._name_set = frozenset(self._names)
        return self._names

    def has(self, name):
        self.clip_names()
        return name in self._name_set

    def load(self, name):
        """The clip, as PyCozmo's library loads it (cached: callers copy what they change)."""
        if not self.has(name):
            raise ValueError(_('Unknown animation.'))
        try:
            return self.library().clip(name)
        except KeyError:
            raise ValueError(_('Animation not found in its file.')) from None

    def event_ids(self):
        """Sound event names -> ids, from ``SoundbanksInfo.xml`` (cached)."""
        if self._event_ids is None:
            from pycozmo.audiokinetic import soundbanksinfo
            self._event_ids = {info.name: info.id for info in self.sound_info().values()
                               if isinstance(info, soundbanksinfo.EventInfo)}
        return self._event_ids

    def event_name(self, event_id):
        if self._event_names is None:
            self._event_names = {ident: name for name, ident in self.event_ids().items()}
        return self._event_names.get(event_id, str(event_id))

    def media_pcm(self, media_id):
        """PCM of one media id, decoded as it is."""
        entry = self.media().get(str(media_id))
        if entry is None:
            raise ValueError(_('Unknown sound.'))
        return self.decode(entry[1])

    def event_pcm(self, event_id):
        """PCM of a sound event, rendered by PyCozmo with the settings of the sound banks."""
        from pycozmo import anim_encoder
        renderer = self.renderer()
        if renderer is not None:
            clip = anim_encoder.AnimClip('event', [anim_encoder.AnimRobotAudio(0, [event_id], 1.0, [1.0], False)])
            track = trim_silence(0, renderer.mix(clip))
            if track is not None:
                return track[1]
            if not codebooks_present():
                raise ValueError(_('The Wwise Vorbis codebooks are missing: run `uv run cozmonaute-resources download`.'))
        raise ValueError(_('No media for this event.'))

    def clip(self, name, *, motion=True, sound=True, still=False):
        """PreprocessedClip with face, lights, head and lift (unless ``still``), optional treads and sound."""
        return self.render(self.load(name), motion=motion, sound=sound, still=still)
