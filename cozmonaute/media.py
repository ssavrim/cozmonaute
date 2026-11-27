"""Built-in media plus explicitly selected local resources."""
import csv
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import wave
from .sequences import BIRTH_VARIANTS


CREATION_PREFIX = 'mine:'
CREATION_GROUP = 'Mes créations'


class MediaLibrary:
    def __init__(self, root=None, creations_root=None):
        from .creations import CreationStore, VariantPicker
        from .voice import Voices
        self.speech = Voices()
        self.creations = CreationStore(creations_root or os.environ.get('COZMO_CREATIONS') or None)
        self.picker = VariantPicker()
        self._creation_info = {}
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
        mine = [{'id': CREATION_PREFIX + doc['name'], 'name': str(doc.get('label') or doc['name']),
                 'group': CREATION_GROUP, 'source': CREATION_PREFIX + doc['name']}
                for doc in self._stored('sound')]
        return own + sorted(local, key=lambda v: (v['group'], v['name'].lower())) + mine

    def animation_names(self):
        from .sequences import ANIMATIONS
        if self.animations is None:
            self.animations = {}
            if self.external_enabled:
                from pycozmo.anim_encoder import get_clip_metadata
                path = self.root / 'obb/assets/cozmo_resources/assets/animations'
                self.animations = get_clip_metadata(str(path)) if path.is_dir() else {}
        mine = {CREATION_PREFIX + doc['name'] for doc in self._stored('animation')}
        return sorted(set(ANIMATIONS) | self.animations.keys() | mine)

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
        from .sequences import ANIMATIONS, EXPRESSIVE, expressive_ms
        details = self.animation_details() if self.external_enabled else {}
        entries = []
        for name in self.animation_names():
            if name.startswith(CREATION_PREFIX):
                continue
            if name in ANIMATIONS:
                info = {'duration_ms': expressive_ms(name) if name in EXPRESSIVE else 1300, 'sound': name in EXPRESSIVE,
                        'motion': False, 'moves_head': name in EXPRESSIVE}
                label = ANIMATIONS[name]
            else:
                info = details.get(name, {'duration_ms': None, 'sound': False, 'motion': False, 'moves_head': False})
                label = animation_label(name)
            entries.append({'id': name, 'name': label, 'group': animation_group(name), **info})
        for doc in self._stored('animation'):
            info = self._creation_animation_info(doc)
            if info is not None:
                entries.append({'id': CREATION_PREFIX + doc['name'], 'name': str(doc.get('label') or doc['name']),
                                'group': CREATION_GROUP, **info})
        order = {g: i for i, (g, _) in enumerate(__import__('cozmonaute.catalog_labels', fromlist=['x']).ANIMATION_GROUPS)}
        return sorted(entries, key=lambda e: (order.get(e['group'], 99 if e['group'] != CREATION_GROUP else 100), e['name'].lower()))

    # --- User creations -------------------------------------------------------

    def _stored(self, kind):
        """Stored creation documents of one kind; none without a local catalog,
        since they could not be played."""
        if self.originals() is None:
            return []
        try:
            return self.creations.list()[kind + 's']
        except OSError:
            return []

    def parse_creation(self, document):
        """Validate a creation document against the local catalog."""
        from .creations import CreationError, parse_animation, parse_sound
        catalog = self.originals()
        if catalog is None:
            raise CreationError('Ressources d’origine non sélectionnées.')
        kind = document.get('kind') if isinstance(document, dict) else None
        event_id = catalog.event_ids().get
        if kind == 'animation':
            return parse_animation(
                document, catalog.has,
                lambda name: self.creations.get('sound', name) is not None, event_id)
        known_media = lambda ident: ident in catalog.media()
        return parse_sound(document, known_media, event_id)

    def _creation_recipe(self, kind, ident):
        from .creations import CreationError
        if not isinstance(ident, str) or not ident.startswith(CREATION_PREFIX):
            raise CreationError('Création inconnue.')
        document = self.creations.get(kind, ident[len(CREATION_PREFIX):])
        if document is None:
            raise CreationError('Création inconnue.')
        return self.parse_creation(document)

    def _compose(self, recipe):
        """Composed clip plus ``{audio id: SoundRecipe}`` for its sound parts."""
        from .creations import SOUND_ID_BASE, CreationError, compose
        names = []
        for part in recipe.parts:
            if 'sound' in part and part['sound'] not in names:
                names.append(part['sound'])
        ids = {name: SOUND_ID_BASE + i for i, name in enumerate(names)}
        sounds = {ids[name]: self._creation_recipe('sound', CREATION_PREFIX + name) for name in names}
        clip = compose(recipe, self.originals().load, ids.__getitem__)
        return clip, sounds

    def _creation_animation_info(self, document):
        from pycozmo import anim_encoder as enc
        # Composition also depends on the stored sounds the animation references.
        parts = document.get('parts') if isinstance(document, dict) else None
        names = sorted({part['sound'] for part in parts if isinstance(part, dict) and isinstance(part.get('sound'), str)}
                       if isinstance(parts, list) else set())
        try:
            deps = [self.creations.get('sound', name) for name in names]
        except (OSError, ValueError):
            deps = None
        key = json.dumps([document, deps], sort_keys=True)
        if key not in self._creation_info:
            try:
                clip, _ = self._compose(self.parse_creation(document))
            except (ValueError, OSError, KeyError):
                self._creation_info[key] = None
            else:
                frames = clip.keyframes
                end = max((f.trigger_time_ms + getattr(f, 'duration_ms', 0) for f in frames), default=0)
                self._creation_info[key] = {
                    'duration_ms': int(end),
                    'sound': any(isinstance(f, enc.AnimRobotAudio) for f in frames),
                    'motion': any(isinstance(f, enc.AnimBodyMotion) for f in frames),
                    'moves_head': any(isinstance(f, (enc.AnimHeadAngle, enc.AnimLiftHeight)) for f in frames)}
            if len(self._creation_info) > 256:
                self._creation_info.pop(next(iter(self._creation_info)))
        return self._creation_info[key]

    def _pick_resolver(self, sounds):
        def resolve(audio_id):
            recipe = sounds.get(audio_id)
            if recipe is None:
                return None
            variant = self.picker.pick(recipe)
            return variant.media, variant.event_id, variant.volume
        return resolve

    def _creation_pcm(self, recipe):
        import numpy as np
        variant = self.picker.pick(recipe)
        catalog = self.originals()
        if variant.media is not None and variant.media in self.media:
            # Played on its own, a sound media sounds like the same voice in the sound list
            # (decoded as is); the effects chain, quieter, stays for sounds inside animations.
            pcm = self._decode_wem_pcm(self.media[variant.media][1])
        elif variant.media is not None:
            pcm = catalog.media_pcm(variant.media)
        else:
            pcm = catalog.event_pcm(variant.event_id)
        return np.clip(np.round(np.asarray(pcm, dtype=np.float64) * variant.volume), -32768, 32767).astype(np.int16)

    def export_creation(self, kind, name, fmt):
        """(bytes, filename, content type) of a stored creation as .bin or .wav."""
        from .creations import SOUND_ID_BASE, CreationError
        from .original_media import clip_to_bin, pcm_to_wav
        from pycozmo import anim_encoder as enc
        if fmt not in ('bin', 'wav') or kind not in ('sound', 'animation') or (kind == 'sound' and fmt == 'bin'):
            raise CreationError('Format d’export invalide.')
        ident = CREATION_PREFIX + name
        recipe = self._creation_recipe(kind, ident)
        filename = f'{name}.{fmt}'
        if kind == 'sound':
            return pcm_to_wav(self._creation_pcm(recipe)), filename, 'audio/wav'
        clip, sounds = self._compose(recipe)
        if fmt == 'wav':
            track = self.originals().audio_track(clip, self._pick_resolver(sounds))
            if track is None:
                raise CreationError('Cette animation n’a pas de son.')
            import numpy as np
            from .audio import ROBOT_SAMPLE_RATE
            # Keep the sound aligned with the animation: leading silence up to its start.
            lead = np.zeros(int(round(track[0] * ROBOT_SAMPLE_RATE / 1000)), dtype=np.int16)
            return pcm_to_wav(np.concatenate([lead, np.asarray(track[1], dtype=np.int16)])), filename, 'audio/wav'
        kept = []
        for frame in clip.keyframes:
            if isinstance(frame, enc.AnimRobotAudio):
                ids = []
                probs = []
                originals = list(getattr(frame, 'probabilities', None) or [])
                for index, audio_id in enumerate(frame.audio_event_ids):
                    if audio_id < SOUND_ID_BASE:
                        ids.append(audio_id)
                        probs.append(originals[index] if index < len(originals) else 1.0)
                        continue
                    variant = self.picker.pick(sounds[audio_id])
                    if variant.event_id is not None:
                        ids.append(variant.event_id)
                        probs.append(1.0)
                        frame.volume *= variant.volume
                if not ids:
                    continue
                frame.audio_event_ids = ids
                frame.probabilities = probs
            kept.append(frame)
        clip.keyframes = kept
        return clip_to_bin(clip), filename, 'application/octet-stream'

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

    # The birth and the slow wake of a reunion are always ours: no original clip plays them.
    LIFECYCLE_NAMES = {'wake': 'rea:reveil', 'sleep': 'rea:sommeil', 'birth': 'rea:naissance',
                       'reunion': 'rea:reveil_lent',
                       **{'birth:' + ident: name for ident, (name, _label) in BIRTH_VARIANTS.items()}}

    def lifecycle_clip(self, kind):
        """Original wake/sleep clip (without treads) when a local catalog is selected,
        otherwise our own face/light transition; birth and reunion use our own."""
        from .sequences import animation, expressive
        names = self.LIFECYCLE_NAMES
        if kind not in names:
            raise ValueError('Transition inconnue.')
        original = self._original_lifecycle(kind) if kind in ('wake', 'sleep') else None
        if original:
            try:
                # Fresh each time: the voice is picked among the event's variants.
                return self.originals().clip(original, motion=False)
            except (ValueError, OSError):
                pass
        if kind in self.lifecycle_clips:
            return self.lifecycle_clips[kind]
        clip = animation(names[kind]) if kind in ('wake', 'sleep') else expressive(names[kind])
        self.lifecycle_clips[kind] = clip
        return clip

    def lifecycle_audio(self, kind):
        from .sequences import sound
        names = self.LIFECYCLE_NAMES
        if kind not in names:
            raise ValueError('Transition inconnue.')
        from .sequences import EXPRESSIVE
        if kind not in ('wake', 'sleep') or self._original_lifecycle(kind) or names[kind] in EXPRESSIVE:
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
            return animation(name, still=still)
        if isinstance(name, str) and name.startswith(CREATION_PREFIX):
            recipe = self._creation_recipe('animation', name)
            clip, sounds = self._compose(recipe)
            return self.originals().render(clip, motion=motion, sound=True, still=still,
                                           resolve=self._pick_resolver(sounds))
        catalog = self.originals()
        if catalog is not None and catalog.has(name):
            return catalog.clip(name, motion=motion, still=still)
        raise ValueError('Animation inconnue.')

    def play_animation(self, client, name, motion=False):
        client.play_anim_ppclip(self.build_animation(name, motion))

    def cube_symbol(self, cube):
        """
        PNG mask of a light cube's symbol (cached): from the marker library that PyCozmo prepares from the application,
        or else from the local marker catalog.
        """
        cache = self.__dict__.setdefault('_cube_symbols', {})
        if cube not in cache:
            from .cube_symbols import cube_symbol_png, cube_symbol_png_from_library
            library = self._marker_library()
            if library is not None:
                cache[cube] = cube_symbol_png_from_library(library, cube)
                return cache[cube]
            catalog = self.originals()
            path = catalog.root / 'marker-catalog-local.json' if catalog is not None else None
            if path is None or not path.is_file():
                raise ValueError('Catalogue des marqueurs absent.')
            import json
            cache[cube] = cube_symbol_png(json.loads(path.read_text(encoding='utf-8')), cube)
        return cache[cube]

    @staticmethod
    def _marker_library():
        """The marker library of the prepared resources of PyCozmo, or None when it was not prepared."""
        try:
            from pycozmo import markers, util
            return markers.load_marker_library(str(util.get_cozmo_asset_dir()))
        except (FileNotFoundError, ValueError, OSError):
            return None

    def decode_voice(self, ident):
        from .sequences import SOUNDS, sound
        if isinstance(ident, str) and ident in SOUNDS:
            return sound(ident)
        if isinstance(ident, str) and ident.startswith(CREATION_PREFIX):
            from .audio import pcm_to_packets
            return pcm_to_packets(self._creation_pcm(self._creation_recipe('sound', ident)))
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

    def espeak_available(self):
        return shutil.which(self._speech_command()[1]) is not None

    def speech_available(self):
        from .voice import CATALOG, installed, piper_available
        return self.espeak_available() or (piper_available() and any(installed(name) for name in CATALOG))

    def voice_usable(self, voice):
        """La voix est connue et utilisable maintenant (moteur présent, modèle installé)."""
        engine = self.speech.parse(voice)[0]
        return self.espeak_available() if engine == 'espeak' else self.speech.usable(voice)

    def voice_settings(self):
        return self.speech.snapshot(self.espeak_available())

    def synthesize(self, text, voice='fr'):
        if not isinstance(text, str) or not text.strip() or len(text) > 140:
            raise ValueError('Saisissez un texte de 1 à 140 caractères.')
        engine, name, _ = self.speech.parse(voice)
        if engine == 'piper':
            from .audio import pcm_to_packets, resample
            samples, rate = self.speech.synthesize(text, voice)
            return pcm_to_packets(resample(samples * 32768, rate))
        voice = name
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
