"""Optional playback of the user's local Anki animations, with their sounds.

Only used for resources installed in Settings or selected with COZMO_RESOURCES
or ``--resources``. Nothing here is distributed with the console: the clips,
WEM files and the event→media index are prepared locally from the user's own
copy of the original resources.

PyCozmo renders face, head, lift, lights and treads but leaves
``AnimRobotAudio`` keyframes as TODO. Each such keyframe names Wwise events;
``wwiser-candidate-media.json`` lists candidate sources per event,
usually a random container. We pick one candidate present in
``audio-index.csv``, decode it with vgmstream-cli, apply its static Wwise
chain from ``wwise-media-params.json`` (volume, pitch, LPF/HPF and the
voice compressor), resample it
to the robot's 22,320 Hz, mix overlapping sounds and lay the result on the
animation's 33 ms frame grid so image, motion and voice stay in step.
"""
import csv
import json
import io
import random
import re
import wave
from pathlib import Path
from .resource_install import assets_root
from .i18n import _

CREATION_SOUND_BASE = 1 << 40  # audio ids from this value on name a user creation sound
FRAME_MS = 33  # PyCozmo plays one frame per 33 ms (play_anim_ppclip).
# The robot buffers frames ahead of playback and stops on the end-of-animation
# message: frames still buffered then, sound included, are lost. A clip whose
# sound reaches its end gets this much silence after it.
SOUND_TAIL_MS = 20 * FRAME_MS
# Wake/sleep transitions on the charger: no tread motion (BodyMotion) keyframes.
LIFECYCLE_CLIPS = {'sleep': 'anim_gotosleep_getin_01', 'wake': 'anim_energy_wakeup_01'}


def on_grid(keyframes):
    """Snap keyframe times to the frame grid; keep the last image of a slot."""
    from pycozmo.protocol_encoder import DisplayImage
    grid = {}
    for at in sorted(keyframes):
        slot = round(at / FRAME_MS) * FRAME_MS
        packets = grid.setdefault(slot, [])
        for packet in keyframes[at]:
            if isinstance(packet, DisplayImage):
                packets[:] = [p for p in packets if not isinstance(p, DisplayImage)]
            packets.append(packet)
    return grid


def add_audio(grid, start_ms, packets):
    """Place audio packets one per frame from start_ms; earlier sounds keep their slots."""
    from pycozmo.protocol_encoder import OutputAudio
    slot = round(start_ms / FRAME_MS) * FRAME_MS
    for packet in packets:
        frame = grid.setdefault(slot, [])
        if not any(isinstance(p, OutputAudio) for p in frame):
            frame.append(packet)
        slot += FRAME_MS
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
    starts = [round(at / FRAME_MS) for at, _, _ in sounds]
    first = min(starts)
    length = max((s - first) * FRAME_SAMPLES + len(pcm) for s, (_, pcm, _) in zip(starts, sounds))
    buffer = np.zeros(length, dtype=np.float64)
    for s, (_, pcm, volume) in zip(starts, sounds):
        offset = (s - first) * FRAME_SAMPLES
        buffer[offset:offset + len(pcm)] += np.asarray(pcm, dtype=np.float64) * max(0.0, min(1.0, volume))
    return first * FRAME_MS, np.clip(np.round(buffer), -32768, 32767).astype(np.int16)


def mix(sounds):
    """Like ``mix_pcm`` but returns (first frame time in ms, audio packets)."""
    from .audio import pcm_to_packets
    first, pcm = mix_pcm(sounds)
    return first, pcm_to_packets(pcm)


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


class OriginalCatalog:
    def __init__(self, root, decode, rng=None):
        self.root = Path(root)
        self.decode = decode            # callable(Path, params, rng) -> int16 PCM at the robot rate
        self._params = None
        self.rng = rng or random.Random()
        self._metadata = None
        self._media = None
        self._events = None
        self._event_ids = None
        self.last_audio = []            # [(trigger_ms, event_id, media name or error)]

    @property
    def animations_dir(self):
        return assets_root(self.root) / 'assets/animations'

    def metadata(self):
        if self._metadata is None:
            from pycozmo.anim_encoder import get_clip_metadata
            path = self.animations_dir
            self._metadata = get_clip_metadata(str(path)) if path.is_dir() else {}
        return self._metadata

    def media(self):
        if self._media is None:
            self._media = {}
            index = self.root / 'audio-index.csv'
            if index.is_file():
                with index.open(encoding='utf-8', newline='') as f:
                    for row in csv.DictReader(f):
                        target = (self.root / row['fichier_wem']).resolve()
                        if row['fichier_wem'] and target.is_relative_to(self.root.resolve()) and target.is_file():
                            self._media[row['media_id']] = (row['nom_source'], target)
        return self._media

    def events(self):
        if self._events is None:
            path = self.root / 'wwiser-candidate-media.json'
            data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
            self._events = data.get('events', {})
        return self._events

    def wwise_params(self):
        """Per-media static Wwise parameters, if the local index was generated."""
        if self._params is None:
            path = self.root / 'wwise-media-params.json'
            self._params = json.loads(path.read_text(encoding='utf-8')).get('media', {}) if path.is_file() else {}
        return self._params

    def has(self, name):
        return name in self.metadata()

    def load(self, name):
        from pycozmo.anim_encoder import AnimClips
        meta = self.metadata().get(name)
        if meta is None:
            raise ValueError(_('Unknown animation.'))
        for clip in AnimClips.from_fb_file(meta.fspec).clips:
            if clip.name == name:
                return clip
        raise ValueError(_('Animation not found in its file.'))

    def pick_media(self, event_id):
        """One available source for a Wwise event, chosen like a random container."""
        sources = [s for action in self.events().get(str(event_id & 0xffffffff), ())
                   for s in action.get('source_ids', ())]
        available = [(str(s),) + self.media()[str(s)] for s in sources if str(s) in self.media()]
        return self.rng.choice(available) if available else None

    def clip_names(self):
        return sorted(self.metadata())

    def event_ids(self):
        """Sound event names -> ids, from the local soundbanks info (cached)."""
        if self._event_ids is None:
            path = assets_root(self.root) / 'sound/AudioAssets/SoundbanksInfo.xml'
            self._event_ids = {}
            if path.is_file():
                text = path.read_text(encoding='utf-8', errors='replace')
                for found in re.finditer(r'<Event Id="(\d+)" Name="([^"]+)"', text):
                    self._event_ids[found.group(2)] = int(found.group(1))
        return self._event_ids

    def media_pcm(self, media_id):
        """PCM of one media id with its static Wwise parameters."""
        entry = self.media().get(str(media_id))
        if entry is None:
            raise ValueError(_('Unknown sound.'))
        return self.decode(entry[1], self.wwise_params().get(str(media_id)), self.rng)

    def event_pcm(self, event_id):
        """PCM of one source picked for a sound event."""
        choice = self.pick_media(event_id)
        if choice is None:
            raise ValueError(_('No media for this event.'))
        media_id, _event, path = choice
        return self.decode(path, self.wwise_params().get(media_id), self.rng)

    def _sounds(self, source, resolve=None):
        """[(trigger_ms, pcm, volume)] for every playable audio id of the clip."""
        from pycozmo import anim_encoder
        self.last_audio = []
        sounds = []
        for keyframe in source.keyframes:
            if not isinstance(keyframe, anim_encoder.AnimRobotAudio):
                continue
            at = keyframe.trigger_time_ms
            for audio_id in keyframe.audio_event_ids:
                volume = keyframe.volume
                chain = True
                if resolve is not None and audio_id >= CREATION_SOUND_BASE:
                    target = resolve(audio_id)
                    if target is None:
                        self.last_audio.append((at, audio_id, _('no media')))
                        continue
                    media_id, event_id, gain = target
                    volume *= gain
                    if media_id is not None:
                        entry = self.media().get(str(media_id))
                        if entry is None:
                            self.last_audio.append((at, audio_id, _('no media')))
                            continue
                        label, path, key = entry[0], entry[1], str(media_id)
                        # A chosen media plays as is, at the sound list's level; the
                        # effects chain (quieter) stays for sound events.
                        chain = False
                    else:
                        choice = self.pick_media(event_id) if event_id is not None else None
                        if choice is None:
                            self.last_audio.append((at, audio_id, _('no media')))
                            continue
                        key, label, path = choice
                    shown = audio_id
                else:
                    choice = self.pick_media(audio_id)
                    shown = audio_id & 0xffffffff
                    if choice is None:
                        self.last_audio.append((at, shown, _('no media')))
                        continue
                    key, label, path = choice
                try:
                    pcm = self.decode(path, self.wwise_params().get(key) if chain else None, self.rng)
                except ValueError as exc:
                    self.last_audio.append((at, shown, str(exc)))
                    continue
                sounds.append((at, pcm, volume))
                self.last_audio.append((at, shown, label))
        return sounds

    def audio_track(self, source, resolve=None):
        """(start_ms, int16 PCM) mix of the clip's sounds, or None when silent."""
        sounds = self._sounds(source, resolve)
        return mix_pcm(sounds) if sounds else None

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
        sounds = self._sounds(source, resolve) if sound else []
        if sounds:
            start, packets = mix(sounds)
            add_audio(grid, start, packets)
            from pycozmo.protocol_encoder import OutputAudio
            last_sound = max(at for at, packets in grid.items() if any(isinstance(p, OutputAudio) for p in packets))
            grid.setdefault(last_sound + SOUND_TAIL_MS, [])
        return anim.PreprocessedClip(grid)
