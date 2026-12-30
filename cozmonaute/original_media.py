"""Optional playback of the user's local Anki animations, with their sounds.

Only used for resources installed in Settings or selected with COZMO_RESOURCES
or ``--resources``. Nothing here is distributed with the console: the clips,
sound banks and WEM files come from the user's own copy of the original resources.

PyCozmo renders face, head, lift, lights and treads. The sound of the
``AnimRobotAudio`` keyframes comes from PyCozmo's ``wwise_audio.AnimAudioRenderer``,
the renderer that PyCozmo's ``Client.load_anims()`` uses: it reads the WWise sound
banks of the resources (events, random and sequence containers, volume, pitch,
filters, loops, stops) and mixes the clip's sounds at the robot's 22,320 Hz.
Sounds of the user's creations (audio ids from ``CREATION_SOUND_BASE`` on) are
mixed into that track, which is laid on PyCozmo's frame grid so image, motion
and voice stay in step.

Frame timing is PyCozmo's: ``play_anim_ppclip`` plays one frame per 1000/30 ms
and puts a keyframe at ``at`` ms in frame ``round(at * 30 / 1000)``. Keyframes
here sit at ``frame_time(i)``, the whole millisecond of frame ``i``, so two slots
never share a frame and no audio packet is overwritten.
"""
import io
import random
import wave
from pathlib import Path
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
    """Snap keyframe times to the frame grid; keep the last image of a slot."""
    from pycozmo.protocol_encoder import DisplayImage
    grid = {}
    for at in sorted(keyframes):
        slot = frame_time(frame_index(at))
        packets = grid.setdefault(slot, [])
        for packet in keyframes[at]:
            if isinstance(packet, DisplayImage):
                packets[:] = [p for p in packets if not isinstance(p, DisplayImage)]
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


def mix_pcm(sounds):
    """Sum overlapping sounds sample by sample, aligned on animation frames.

    ``sounds`` holds (trigger_ms, int16 PCM at the robot rate, volume). Frame k
    of the animation plays samples k*744..; a sound starting at frame f is added
    from sample f*744, so a voice is never cut by an earlier sound effect.
    Returns (first frame time in ms, int16 PCM).
    """
    import numpy as np
    from .audio import FRAME_SAMPLES
    starts = [frame_index(at) for at, _, _ in sounds]
    first = min(starts)
    length = max((s - first) * FRAME_SAMPLES + len(pcm) for s, (_, pcm, _) in zip(starts, sounds))
    buffer = np.zeros(length, dtype=np.float64)
    for s, (_, pcm, volume) in zip(starts, sounds):
        offset = (s - first) * FRAME_SAMPLES
        buffer[offset:offset + len(pcm)] += np.asarray(pcm, dtype=np.float64) * max(0.0, min(1.0, volume))
    return frame_time(first), np.clip(np.round(buffer), -32768, 32767).astype(np.int16)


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
    from pycozmo import util
    return util.get_wwise_codebooks_path().is_file()


def load_renderer(sound_dir, rng=None):
    """PyCozmo's renderer of animation sound for a ``sound`` directory, or None without usable sound banks.

    Same checks as PyCozmo's ``Client.load_anims()``: the banks must hold sound events.
    """
    import logging
    import struct
    from pycozmo import exception, wwise_audio
    from pycozmo.audiokinetic import hierarchy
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


class OriginalCatalog:
    def __init__(self, root, decode, rng=None, renderer=None):
        self.root = Path(root)
        self.decode = decode            # callable(media) -> int16 PCM at the robot rate, for creation media
        self.rng = rng or random.Random()
        self._renderer = renderer       # PyCozmo's AnimAudioRenderer, loaded on first use
        self._renderer_loaded = renderer is not None
        self._library = None            # PyCozmo's AnimationLibrary, loaded on first use
        self._names = None
        self._media = None
        self._sound_info = None
        self._event_ids = None
        self._event_names = None
        # [(trigger_ms, audio id, event name, media name or why nothing plays)] of the last rendering.
        self.last_audio = []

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
            from pycozmo.anim_library import AnimationLibrary
            self._library = AnimationLibrary(assets_root(self.root).parent, rng=self.rng)
        return self._library

    def sound_info(self):
        """``SoundbanksInfo.xml`` as PyCozmo reads it (id -> event, file or bank info), cached; {} without it."""
        if self._sound_info is None:
            import logging
            from pycozmo import resources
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
            from pycozmo import wwise_audio
            from pycozmo.audiokinetic import hierarchy, soundbanksinfo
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
                raise ValueError(_('The Wwise Vorbis codebooks are missing: run `uv run pycozmo_resources download`.'))
        raise ValueError(_('No media for this event.'))

    def _renderer_clip(self, source, resolve):
        """(clip of sound keyframes for PyCozmo's renderer, [(trigger_ms, event id)] of its events,
        [(trigger_ms, audio id, media id, volume)] of the creation media to mix with its track).

        A creation sound made of a sound event becomes an ordinary keyframe of that event; one made of a
        media is decoded here. Without ``resolve`` every id is a sound event.

        The renderer and the frame grid both count 1000/30 ms per frame: its track, laid from frame 0,
        plays each sound at the time of its keyframe.
        """
        from pycozmo import anim_encoder
        keyframes, events, media = [], [], []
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
            events += [(at, i & 0xffffffff) for i, _p in kept]
            if kept:
                keyframes.append(anim_encoder.AnimRobotAudio(
                    at, [i for i, _p in kept], frame.volume,
                    [p for _i, p in kept] if probs else [], frame.has_alts))
            for audio_id in mine:
                target = resolve(audio_id)
                media_id, event_id, gain = target if target is not None else (None, None, 0.0)
                if media_id is not None:
                    media.append((at, audio_id, media_id, frame.volume * gain))
                elif event_id is not None:
                    events.append((at, event_id))
                    keyframes.append(anim_encoder.AnimRobotAudio(
                        at, [event_id], frame.volume * gain, [1.0], False))
                else:
                    self.last_audio.append((at, audio_id, '', _('no media')))
        keyframes.append(anim_encoder.AnimEvent(end, 'end'))
        return anim_encoder.AnimClip(source.name, keyframes), events, media

    def _rendered_pcm(self, clip, events):
        """PyCozmo's mix of the clip's sound events (int16 from the clip start), or None."""
        from pycozmo.audiokinetic import hierarchy
        if not events:
            return None
        renderer = self.renderer()
        # mix() does not tell which event of a keyframe and which media it picked: list the keyframe's events.
        for at, event_id in events:
            if renderer is None:
                status = _('no sound banks')
            elif not isinstance(renderer.resolver.hierarchy.get(event_id), hierarchy.Event):
                status = _('not in the sound banks')
            elif not codebooks_present():
                status = _('The Wwise Vorbis codebooks are missing: run `uv run pycozmo_resources download`.')
            else:
                status = ''
            self.last_audio.append((at, event_id, self.event_name(event_id), status))
        return renderer.mix(clip) if renderer is not None else None

    def _media_sounds(self, media):
        """[(trigger_ms, pcm, volume)] of creation media, decoded as they are."""
        sounds = []
        for at, audio_id, media_id, volume in media:
            entry = self.media().get(str(media_id))
            if entry is None:
                self.last_audio.append((at, audio_id, str(media_id), _('no media')))
                continue
            try:
                sounds.append((at, self.decode(entry[1]), volume))
            except ValueError as exc:
                self.last_audio.append((at, audio_id, entry[0], str(exc)))
                continue
            self.last_audio.append((at, audio_id, entry[0], ''))
        return sounds

    def audio_track(self, source, resolve=None):
        """(start_ms, int16 PCM) mix of the clip's sounds, or None when silent.

        ``resolve(audio_id)`` maps creation sound ids to (media id, event id, gain), or None.
        """
        self.last_audio = []
        clip, events, media = self._renderer_clip(source, resolve)
        sounds = []
        rendered = self._rendered_pcm(clip, events)
        if rendered is not None and rendered.any():
            sounds.append((0, rendered, 1.0))
        sounds += self._media_sounds(media)
        return trim_silence(*mix_pcm(sounds)) if sounds else None

    def clip(self, name, *, motion=True, sound=True, still=False):
        """PreprocessedClip with face, lights, head and lift (unless ``still``), optional treads and sound."""
        return self.render(self.load(name), motion=motion, sound=sound, still=still)

    def render(self, source, *, motion=True, sound=True, still=False, resolve=None):
        """PreprocessedClip of an AnimClip; ``resolve(audio_id)`` maps creation sound ids."""
        from pycozmo import anim, anim_encoder
        types = [anim_encoder.AnimProceduralFace, anim_encoder.AnimBackpackLights]
        if not still:
            types += [anim_encoder.AnimHeadAngle, anim_encoder.AnimLiftHeight]
        if motion:
            types += [anim_encoder.AnimBodyMotion, anim_encoder.AnimRecordHeading,
                      anim_encoder.AnimTurnToRecordedHeading]
        grid = on_grid(anim.PreprocessedClip.from_anim_clip(source, allowed_types=tuple(types)).keyframes)
        self.last_audio = []
        track = self.audio_track(source, resolve) if sound else None
        if track is not None:
            from .audio import pcm_to_packets
            from pycozmo.protocol_encoder import OutputAudio
            add_audio(grid, track[0], pcm_to_packets(track[1]))
            last_sound = max(at for at, packets in grid.items() if any(isinstance(p, OutputAudio) for p in packets))
            grid.setdefault(frame_time(frame_index(last_sound) + SOUND_TAIL_FRAMES), [])
        return anim.PreprocessedClip(grid)
