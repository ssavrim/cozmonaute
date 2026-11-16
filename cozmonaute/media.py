"""Built-in media plus explicitly selected local resources."""
import csv
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import wave


class MediaLibrary:
    def __init__(self, root=None):
        default = Path(__file__).resolve().parents[1] / 'resources'
        selected = root if root is not None else os.environ.get('COZMO_RESOURCES')
        self.external_enabled = selected is not None and str(selected) != ''
        self.root = Path(selected or default).resolve()
        self.media = {}
        self.animations = None
        self.lifecycle_clips = {}
        self._originals = None
        index = self.root / 'audio-index.csv'
        if self.external_enabled and index.exists():
            with index.open(encoding='utf-8', newline='') as f:
                for row in csv.DictReader(f):
                    target = (self.root / row['fichier_wem']).resolve()
                    if row['fichier_wem'] and target.is_relative_to(self.root) and target.is_file():
                        self.media[row['media_id']] = (row['nom_source'], target)

    def voices(self):
        from .catalog_labels import sound_group, sound_label
        from .sequences import SOUNDS
        own = [{'id': ident, 'name': name, 'group': 'Signaux du projet', 'source': ident} for ident, name in SOUNDS.items()]
        local = [{'id': ident, 'name': sound_label(name), 'group': sound_group(name), 'source': name}
                 for ident, (name, _) in self.media.items() if 'robot_vo' in name.lower()]
        return own + sorted(local, key=lambda v: (v['group'], v['name'].lower()))

    def animation_names(self):
        from .sequences import ANIMATIONS
        if self.animations is None:
            self.animations = {}
            if self.external_enabled:
                from pycozmo.anim_encoder import get_clip_metadata
                path = self.root / 'obb/assets/cozmo_resources/assets/animations'
                self.animations = get_clip_metadata(str(path)) if path.is_dir() else {}
        return sorted(set(ANIMATIONS) | self.animations.keys())

    def configure_animations(self, client):
        from .face_compat import install
        install()
        self.animation_names()
        client._clip_metadata = self.animations

    def animation_details(self):
        """Per clip: duration, sound, tread motion and head/lift motion (raw FlatBuffers, ~0.1 s)."""
        if getattr(self, '_details', None) is None:
            details = {}
            self.animation_names()
            files = {meta.fspec for meta in (self.animations or {}).values()}
            from pycozmo.CozmoAnim import AnimClips
            tracks = ('ProceduralFaceKeyFrame', 'HeadAngleKeyFrame', 'LiftHeightKeyFrame', 'BodyMotionKeyFrame',
                      'RobotAudioKeyFrame', 'BackpackLightsKeyFrame')
            for path in sorted(files):
                try:
                    clips = AnimClips.AnimClips.GetRootAsAnimClips(open(path, 'rb').read(), 0)
                except OSError:
                    continue
                for i in range(clips.ClipsLength()):
                    clip = clips.Clips(i)
                    frames = clip.Keyframes()
                    counts = {t: getattr(frames, t + 'Length')() for t in tracks}
                    end = max((getattr(frames, t)(n - 1).TriggerTimeMs() for t, n in counts.items() if n), default=0)
                    details[clip.Name().decode()] = {
                        'duration_ms': int(end), 'sound': counts['RobotAudioKeyFrame'] > 0,
                        'motion': counts['BodyMotionKeyFrame'] > 0,
                        'moves_head': counts['HeadAngleKeyFrame'] + counts['LiftHeightKeyFrame'] > 0}
            self._details = details
        return self._details

    def animation_catalog(self):
        from .catalog_labels import animation_group, animation_label
        from .sequences import ANIMATIONS, EXPRESSIVE
        details = self.animation_details() if self.external_enabled else {}
        entries = []
        for name in self.animation_names():
            if name in ANIMATIONS:
                info = {'duration_ms': 4600 if name in EXPRESSIVE else 1300, 'sound': name in EXPRESSIVE,
                        'motion': False, 'moves_head': name in EXPRESSIVE}
                label = ANIMATIONS[name]
            else:
                info = details.get(name, {'duration_ms': None, 'sound': False, 'motion': False, 'moves_head': False})
                label = animation_label(name)
            entries.append({'id': name, 'name': label, 'group': animation_group(name), **info})
        order = {g: i for i, (g, _) in enumerate(__import__('cozmonaute.catalog_labels', fromlist=['x']).ANIMATION_GROUPS)}
        return sorted(entries, key=lambda e: (order.get(e['group'], 99), e['name'].lower()))

    def originals(self):
        """Local Anki clips with their sounds, only when a catalog was selected."""
        if not self.external_enabled:
            return None
        if self._originals is None:
            from .original_media import OriginalCatalog
            self._originals = OriginalCatalog(self.root, self._decode_wem_pcm)
        return self._originals

    def _original_lifecycle(self, kind):
        from .original_media import LIFECYCLE_CLIPS
        catalog = self.originals()
        name = LIFECYCLE_CLIPS.get(kind)
        return name if catalog is not None and name and catalog.has(name) else None

    def lifecycle_clip(self, kind):
        """Original wake/sleep clip (without treads) when a local catalog is selected,
        otherwise our own face/light transition."""
        from .sequences import animation
        names = {'wake': 'rea:reveil', 'sleep': 'rea:sommeil'}
        if kind not in names:
            raise ValueError('Transition inconnue.')
        original = self._original_lifecycle(kind)
        if original:
            try:
                # Fresh each time: the voice is picked among the event's variants.
                return self.originals().clip(original, motion=False)
            except (ValueError, OSError):
                pass
        if kind in self.lifecycle_clips:
            return self.lifecycle_clips[kind]
        clip = animation(names[kind])
        self.lifecycle_clips[kind] = clip
        return clip

    def lifecycle_audio(self, kind):
        from .sequences import sound
        names = {'wake': 'rea:reveil', 'sleep': 'rea:sommeil'}
        if kind not in names:
            raise ValueError('Transition inconnue.')
        from .sequences import EXPRESSIVE
        if self._original_lifecycle(kind) or names[kind] in EXPRESSIVE:
            return []   # The clip carries its own sounds.
        return sound(names[kind])

    def build_animation(self, name, motion=False, still=False):
        """Playable clip for ``name``; tread keyframes only when ``motion`` is True.
        ``still`` also leaves out head and lift moves (face, lights and sound only).

        Catalog animations often drive the treads. The robot usually sits on a
        desk or its charger, so tread motion is opt-in. Building can take a few
        hundred milliseconds (sound decoding): do it before taking session locks.
        """
        from .sequences import ANIMATIONS, animation
        if name in ANIMATIONS:
            return animation(name)
        catalog = self.originals()
        if catalog is not None and catalog.has(name):
            return catalog.clip(name, motion=motion, still=still)
        raise ValueError('Animation inconnue.')

    def play_animation(self, client, name, motion=False):
        client.play_anim_ppclip(self.build_animation(name, motion))

    def decode_voice(self, ident):
        from .sequences import SOUNDS, sound
        if isinstance(ident, str) and ident in SOUNDS:
            return sound(ident)
        name, path = self.media.get(str(ident), (None, None))
        if not path or 'robot_vo' not in name.lower():
            raise ValueError('Son vocal inconnu.')
        return self._decode_wem(path)

    @staticmethod
    def decoder_command():
        bundled = Path(__file__).resolve().parents[1] / 'vendor/bin/vgmstream-cli'
        return os.environ.get('VGMSTREAM_CLI', str(bundled) if bundled.is_file() else 'vgmstream-cli')

    def decoder_available(self):
        return shutil.which(self.decoder_command()) is not None

    def _decode_wem_pcm(self, path, params=None, rng=None):
        """Decode a WEM into mono int16 PCM at the robot rate, through its static
        Wwise chain (volume, pitch, filters, compressor) when params are known."""
        samples, rate = self._decode_wem_raw(path)
        from .audio import resample, wwise_render
        return wwise_render(samples, rate, params, rng) if params else resample(samples, rate)

    def _decode_wem_raw(self, path):
        """Decode a WEM into (mono float samples, sample rate)."""
        decoder = self.decoder_command()
        with tempfile.TemporaryDirectory(prefix='cozmo-audio-') as tmp:
            wav = Path(tmp) / 'voice.wav'
            try:
                subprocess.run([decoder, '-o', str(wav), str(path)], check=True,
                               timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except FileNotFoundError as exc:
                raise ValueError('Décodeur vgmstream-cli introuvable.') from exc
            except (subprocess.SubprocessError, OSError) as exc:
                raise ValueError('Ce son ne peut pas être décodé.') from exc
            import numpy as np
            with wave.open(str(wav), 'rb') as source:
                rate, channels, width, frames = source.getframerate(), source.getnchannels(), source.getsampwidth(), source.getnframes()
                if width != 2 or channels not in (1, 2) or rate <= 0 or frames > rate * 60:
                    raise ValueError('Format ou durée audio non pris en charge.')
                samples = np.frombuffer(source.readframes(frames), dtype='<i2').reshape(-1, channels).astype(np.float32).mean(axis=1)
        return samples, rate

    def _decode_wem(self, path):
        from .audio import pcm_to_packets
        return pcm_to_packets(self._decode_wem_pcm(path))

    @staticmethod
    def _speech_command():
        bundled = Path(__file__).resolve().parents[1] / 'vendor/espeak'
        prefix = os.environ.get('COZMO_ESPEAK_PREFIX') or (str(bundled) if bundled.is_dir() else None)
        executable = str(Path(prefix) / 'usr/bin/espeak-ng') if prefix else 'espeak-ng'
        return prefix, executable

    def speech_available(self):
        return shutil.which(self._speech_command()[1]) is not None

    def synthesize(self, text, voice='fr'):
        if not isinstance(text, str) or not text.strip() or len(text) > 140:
            raise ValueError('Saisissez un texte de 1 à 140 caractères.')
        if voice not in ('fr', 'fr+m3', 'fr+f3', 'fr+croak'):
            raise ValueError('Voix inconnue.')
        prefix, executable = self._speech_command()
        env = os.environ.copy()
        args = [executable, '-v', voice, '-s', '145']
        if prefix:
            lib = str(Path(prefix) / 'usr/lib/x86_64-linux-gnu')
            env['LD_LIBRARY_PATH'] = lib + ':' + env.get('LD_LIBRARY_PATH', '')
            args.append('--path=' + lib)
        with tempfile.TemporaryDirectory(prefix='cozmo-speech-') as tmp:
            wav = Path(tmp) / 'speech.wav'
            try:
                subprocess.run(args + ['-w', str(wav), '--stdin'], input=text.encode('utf-8'),
                               check=True, timeout=15, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, env=env)
            except FileNotFoundError as exc:
                raise ValueError('Synthèse vocale eSpeak NG indisponible.') from exc
            except (subprocess.SubprocessError, OSError) as exc:
                raise ValueError('Échec de la synthèse vocale.') from exc
            from .audio import load_wav
            return load_wav(str(wav))
