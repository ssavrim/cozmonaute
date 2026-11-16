"""Optional playback of the user's local Anki animations, with their sounds.

Only used when a resource catalog is explicitly selected (COZMO_RESOURCES or
``--resources``). Nothing here is distributed with the console: the clips,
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
import random
from pathlib import Path

FRAME_MS = 33  # PyCozmo plays one frame per 33 ms (play_anim_ppclip).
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


def mix(sounds):
    """Sum overlapping sounds sample by sample, aligned on animation frames.

    ``sounds`` holds (trigger_ms, int16 PCM at 22,050 Hz, volume). Frame k of
    the animation plays samples k*744..; a sound starting at frame f is added
    from sample f*744, so a voice is never cut by an earlier sound effect.
    ``sounds`` PCM is at the robot rate. Returns (first frame time in ms, packets).
    """
    import numpy as np
    from .audio import FRAME_SAMPLES, pcm_to_packets
    starts = [round(at / FRAME_MS) for at, _, _ in sounds]
    first = min(starts)
    length = max((s - first) * FRAME_SAMPLES + len(pcm) for s, (_, pcm, _) in zip(starts, sounds))
    buffer = np.zeros(length, dtype=np.float64)
    for s, (_, pcm, volume) in zip(starts, sounds):
        offset = (s - first) * FRAME_SAMPLES
        buffer[offset:offset + len(pcm)] += np.asarray(pcm, dtype=np.float64) * max(0.0, min(1.0, volume))
    pcm = np.clip(np.round(buffer), -32768, 32767).astype(np.int16)
    return first * FRAME_MS, pcm_to_packets(pcm)


class OriginalCatalog:
    def __init__(self, root, decode, rng=None):
        self.root = Path(root)
        self.decode = decode            # callable(Path, params, rng) -> int16 PCM at the robot rate
        self._params = None
        self.rng = rng or random.Random()
        self._metadata = None
        self._media = None
        self._events = None
        self.last_audio = []            # [(trigger_ms, event_id, media name or error)]

    @property
    def animations_dir(self):
        return self.root / 'obb/assets/cozmo_resources/assets/animations'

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
            raise ValueError('Animation inconnue.')
        for clip in AnimClips.from_fb_file(meta.fspec).clips:
            if clip.name == name:
                return clip
        raise ValueError('Animation introuvable dans son fichier.')

    def pick_media(self, event_id):
        """One available source for a Wwise event, chosen like a random container."""
        sources = [s for action in self.events().get(str(event_id & 0xffffffff), ())
                   for s in action.get('source_ids', ())]
        available = [(str(s),) + self.media()[str(s)] for s in sources if str(s) in self.media()]
        return self.rng.choice(available) if available else None

    def clip(self, name, *, motion=True, sound=True, still=False):
        """PreprocessedClip with face, lights, head and lift (unless ``still``), optional treads and sound."""
        from pycozmo import anim, anim_encoder
        types = [anim_encoder.AnimProceduralFace, anim_encoder.AnimBackpackLights]
        if not still:
            types += [anim_encoder.AnimHeadAngle, anim_encoder.AnimLiftHeight]
        if motion:
            types += [anim_encoder.AnimBodyMotion, anim_encoder.AnimRecordHeading,
                      anim_encoder.AnimTurnToRecordedHeading]
        source = self.load(name)
        grid = on_grid(anim.PreprocessedClip.from_anim_clip(source, allowed_types=tuple(types)).keyframes)
        self.last_audio = []
        sounds = []
        if sound:
            for keyframe in source.keyframes:
                if not isinstance(keyframe, anim_encoder.AnimRobotAudio):
                    continue
                for event_id in keyframe.audio_event_ids:
                    choice = self.pick_media(event_id)
                    if choice is None:
                        self.last_audio.append((keyframe.trigger_time_ms, event_id & 0xffffffff, 'aucun média'))
                        continue
                    media_id, label, path = choice
                    try:
                        pcm = self.decode(path, self.wwise_params().get(media_id), self.rng)
                    except ValueError as exc:
                        self.last_audio.append((keyframe.trigger_time_ms, event_id & 0xffffffff, str(exc)))
                        continue
                    sounds.append((keyframe.trigger_time_ms, pcm, keyframe.volume))
                    self.last_audio.append((keyframe.trigger_time_ms, event_id & 0xffffffff, label))
        if sounds:
            start, packets = mix(sounds)
            add_audio(grid, start, packets)
        return anim.PreprocessedClip(grid)
