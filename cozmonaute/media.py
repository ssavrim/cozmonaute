"""Built-in media plus explicitly selected local resources."""
from functools import wraps
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import threading

from .sequences import LIFECYCLE_NAMES as SEQUENCE_LIFECYCLE_NAMES
from . import i18n
from .i18n import _


CREATION_PREFIX = 'mine:'
# Original animation files weigh well under 1 MiB.
MAX_ANIMATION_FILE = 32 * 1024 * 1024


def creation_group():
    return _('My creations')


def catalog_read(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.catalog_lock:
            return method(self, *args, **kwargs)
    return locked


class MediaLibrary:
    def __init__(self, root=None, creations_root=None):
        from .creations import CreationStore, VariantPicker
        from .voice import Voices
        self.speech = Voices()
        self.creations = CreationStore(creations_root or os.environ.get('COZMO_CREATIONS') or None)
        from .studio_creations import StudioCreationStore
        self.studio_creations = StudioCreationStore(self.creations.root / 'studio')
        self.picker = VariantPicker()
        self.selected = root if root is not None else os.environ.get('COZMO_RESOURCES')
        self.catalog_lock = threading.RLock()
        self.select_resources()

    @catalog_read
    def select_resources(self):
        """Use the selected directory, or else PyCozmo's resource directory (shared with its tools).

        Without a selection, resources are used when Settings installed them or PyCozmo's tools prepared them.
        ``legacy_root`` is the former Settings location, which ``resource_install.status`` reports on.
        """
        from .resource_install import legacy_dir, locate, usable
        default = Path(__file__).resolve().parents[1] / 'resources'
        target = Path(self.selected or locate()).absolute()
        self.legacy_root = None if self.selected else legacy_dir().absolute()
        self.install_root = target.parent.resolve() / target.name
        enabled = bool(self.selected) or usable(self.install_root)
        self.reload_resources(self.install_root.resolve() if enabled else default, enabled)

    def reload_resources(self, root, enabled):
        """Drop the caches of the previous resources; the new ones load on first use."""
        self.__dict__.update(root=root, external_enabled=enabled,
                             lifecycle_clips={}, _creation_info={}, _originals=None, _details=None, _cube_symbols={})

    @property
    def media(self):
        """Media id -> (source name, media) of the sound banks (``OriginalCatalog.media``), or {}."""
        catalog = self.originals()
        return catalog.media() if catalog is not None else {}

    def voices(self):
        from .catalog_labels import sound_group, sound_label
        from .sequences import SOUNDS
        own = [{'id': ident, 'name': i18n._(name), 'group': _('Project signals'), 'source': ident} for ident, name in SOUNDS.items()]
        local = [{'id': ident, 'name': sound_label(name), 'group': sound_group(name), 'source': name}
                 for ident, (name, _path) in self.media.items() if 'robot_vo' in name.lower()]
        mine = [{'id': CREATION_PREFIX + doc['name'], 'name': str(doc.get('label') or doc['name']),
                 'group': creation_group(), 'source': CREATION_PREFIX + doc['name']}
                for doc in self._stored('sound')]
        return own + sorted(local, key=lambda v: (v['group'], v['name'].lower())) + mine

    @catalog_read
    def animation_names(self):
        from .sequences import ANIMATIONS
        catalog = self.originals()
        originals = catalog.clip_names() if catalog is not None else ()
        mine = {CREATION_PREFIX + doc['name'] for doc in self._stored('animation')}
        return sorted(set(ANIMATIONS) | set(originals) | mine)

    @catalog_read
    def animation_details(self):
        """Per clip: duration, sound, tread motion and head/lift motion, for the catalog.

        Reads only the keyframe counts and last times of the raw FlatBuffers (~0.1 s), not whole clips;
        files over ``MAX_ANIMATION_FILE`` are skipped. PyCozmo's library loads the clips that play.
        """
        if getattr(self, '_details', None) is None:
            details = {}
            catalog = self.originals()
            files = sorted(catalog.animations_dir.glob('*.bin')) if catalog is not None else []
            from pycozmo.CozmoAnim import AnimClips
            tracks = ('ProceduralFaceKeyFrame', 'HeadAngleKeyFrame', 'LiftHeightKeyFrame', 'BodyMotionKeyFrame',
                      'RobotAudioKeyFrame', 'BackpackLightsKeyFrame')
            for path in files:
                try:
                    with open(path, 'rb') as stream:
                        data = stream.read(MAX_ANIMATION_FILE + 1)
                    if len(data) > MAX_ANIMATION_FILE:
                        continue
                    clips = AnimClips.AnimClips.GetRootAsAnimClips(data, 0)
                    found = {}
                    for i in range(clips.ClipsLength()):
                        clip = clips.Clips(i)
                        frames = clip.Keyframes()
                        counts = {t: getattr(frames, t + 'Length')() for t in tracks}
                        end = max((getattr(frames, t)(n - 1).TriggerTimeMs() for t, n in counts.items() if n), default=0)
                        found[clip.Name().decode()] = {
                            'duration_ms': int(end), 'sound': counts['RobotAudioKeyFrame'] > 0,
                            'motion': counts['BodyMotionKeyFrame'] > 0,
                            'moves_head': counts['HeadAngleKeyFrame'] + counts['LiftHeightKeyFrame'] > 0}
                except Exception:   # Corrupt FlatBuffers can raise almost anything: skip the whole file.
                    continue
                details.update(found)
            self._details = details
        return self._details

    @catalog_read
    def animation_catalog(self):
        from .catalog_labels import animation_group, animation_label
        from .sequences import ANIMATIONS, EXPRESSIVE, expressive_ms
        details = self.animation_details() if self.external_enabled else {}
        # PyCozmo renders the audio keyframes from the sound banks; most sounds need the Vorbis codebooks.
        catalog = self.originals()
        audible = catalog is not None and catalog.sound_available()
        entries = []
        for name in self.animation_names():
            if name.startswith(CREATION_PREFIX):
                continue
            if name in ANIMATIONS:
                info = {'duration_ms': expressive_ms(name) if name in EXPRESSIVE else 1300, 'sound': name in EXPRESSIVE,
                        'motion': False, 'moves_head': name in EXPRESSIVE}
                label = i18n._(ANIMATIONS[name])
            else:
                info = details.get(name, {'duration_ms': None, 'sound': False, 'motion': False, 'moves_head': False})
                if not audible:
                    info = {**info, 'sound': False}
                label = animation_label(name)
            entries.append({'id': name, 'name': label, 'group': animation_group(name), **info})
        for doc in self._stored('animation'):
            info = self._creation_animation_info(doc)
            if info is not None:
                entries.append({'id': CREATION_PREFIX + doc['name'], 'name': str(doc.get('label') or doc['name']),
                                'group': creation_group(), **info})
        from .catalog_labels import animation_group_names
        order = {group: index for index, group in enumerate(animation_group_names())}
        mine = creation_group()
        return sorted(entries, key=lambda e: (order.get(e['group'], 99 if e['group'] != mine else 100), e['name'].lower()))

    # --- User creations -------------------------------------------------------

    def _stored(self, kind):
        """Stored documents; v1 needs a local catalog, standalone v2 does not."""
        try:
            documents = self.creations.list()[kind + 's']
            if self.originals() is None:
                return [doc for doc in documents if doc.get('version') == 2]
            return documents
        except OSError:
            return []

    @catalog_read
    def parse_creation(self, document):
        """Validate a creation document against the local catalog."""
        from .creations import CreationError, parse_animation, parse_sound
        if isinstance(document, dict) and document.get('version') == 2:
            from .animation_editor import parse_timeline
            return parse_timeline(document, self._known_timeline_sound)
        catalog = self.originals()
        if catalog is None:
            raise CreationError(_('Original resources not selected.'))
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
            raise CreationError(_('Unknown creation.'))
        document = self.creations.get(kind, ident[len(CREATION_PREFIX):])
        if document is None:
            raise CreationError(_('Unknown creation.'))
        return self.parse_creation(document)

    def _known_timeline_sound(self, name):
        from .sequences import SOUNDS
        if name in SOUNDS or name in self.media:
            return True
        stored = name[len(CREATION_PREFIX):] if name.startswith(CREATION_PREFIX) else name
        from .creations import NAME_RE
        if NAME_RE.fullmatch(stored) and self.creations.get('sound', stored) is not None:
            return True
        catalog = self.originals()
        return catalog is not None and name in catalog.event_ids()

    @catalog_read
    def _timeline_sound(self, name):
        """What a timeline's catalogue sound is, for the compiler: the console's signals as PCM (stored with the
        creation), stored sound creations and media of the sound banks (resolved at playback), or an original
        sound event (played by PyCozmo from the sound banks)."""
        from .sequences import SOUNDS, sound
        import numpy as np
        if name in SOUNDS:
            # Built-in signals are already encoded for the speaker; invert its companding.
            codes = np.frombuffer(b''.join(bytes(p.samples) for p in sound(name)), dtype=np.uint8).astype(np.int32)
            segment, mantissa = (codes >> 4) & 7, codes & 15
            magnitude = np.where(segment == 0, mantissa << 4, (16 + mantissa) << (segment + 3))
            return {'pcm': np.where(codes & 128, -magnitude - 1, magnitude).astype(np.int16), 'key': 'signal:' + name}
        stored = name[len(CREATION_PREFIX):] if name.startswith(CREATION_PREFIX) else name
        from .creations import NAME_RE
        if NAME_RE.fullmatch(stored) and self.creations.get('sound', stored) is not None:
            return {'sound': stored}
        catalog = self.originals()
        if catalog is not None:
            if name in catalog.media():
                return {'media': name}
            if name in catalog.event_ids():
                return {'event': catalog.event_ids()[name]}
        raise ValueError(_('Existing sound unavailable.'))

    @staticmethod
    def measured_pose(client):
        import math
        head = getattr(getattr(client, 'head_angle', None), 'radians', None)
        lift = getattr(getattr(getattr(client, 'lift_position', None), 'height', None), 'mm', None)
        if lift is None:
            lift = getattr(getattr(client, 'lift_height', None), 'mm', 32)
        return {'initial_head_deg': math.degrees(head) if isinstance(head, (int, float)) else 0,
                'initial_lift_mm': lift if isinstance(lift, (int, float)) else 32}

    def clip_player(self):
        """What plays clips: the original catalogue (its sound banks), else a player without sound banks."""
        catalog = self.originals()
        if catalog is not None:
            return catalog
        if getattr(self, '_standalone_player', None) is None:
            from .original_media import ClipPlayer
            self._standalone_player = ClipPlayer(self._decode_wem_pcm)
        return self._standalone_player

    def _compile(self, recipe):
        """Compile a parsed animation creation to a FlatBuffers clip (``creation_clips``)."""
        from .animation_editor import Timeline
        from .creation_clips import compile_recipe, compile_timeline
        if isinstance(recipe, Timeline):
            return compile_timeline(recipe, self._timeline_sound)
        catalog = self.originals()
        if catalog is None:
            from .creations import CreationError
            raise CreationError(_('Original resources not selected.'))
        return compile_recipe(recipe, catalog.load)

    def _stores(self, recipe, key):
        """The stored JSON of ``recipe``'s name is ``recipe`` (its compiled clip may be stored)."""
        from .creation_clips import recipe_key
        document = self.creations.get('animation', recipe.name)
        if document is None:
            return False
        try:
            return recipe_key(self.parse_creation(document)) == key
        except (ValueError, OSError, KeyError, AttributeError, TypeError):
            return False

    def _store_compiled(self, name, compiled):
        import logging
        try:
            self.creations.store_compiled(name, compiled)
        except OSError as exc:
            logging.getLogger(__name__).warning('Cannot store the compiled animation %s: %r.', name, exc)

    @catalog_read
    def _compiled(self, recipe):
        """The compiled clip of an animation creation: the stored one when it was compiled from this recipe by this
        compiler, else compiled now (and stored when the recipe is the stored creation)."""
        from .creation_clips import recipe_key
        key = recipe_key(recipe)
        compiled = self.creations.compiled(recipe.name, key)
        if compiled is None:
            compiled = self._compile(recipe)
            if self._stores(recipe, key):
                self._store_compiled(recipe.name, compiled)
        return compiled

    def _compiled_manifest(self, recipe):
        """The sidecar of the compiled clip, read without the clip or its sounds when it is up to date."""
        from .creation_clips import recipe_key
        manifest = self.creations.compiled_manifest(recipe.name)
        if manifest is not None and manifest.get('source') == recipe_key(recipe):
            return manifest
        return self._compiled(recipe).manifest

    @catalog_read
    def save_creation(self, document, recipe=None):
        """Validate and save a creation; an animation is also compiled and its ``.bin`` stored next to it."""
        recipe = recipe if recipe is not None else self.parse_creation(document)
        compiled = self._compile(recipe) if document.get('kind') == 'animation' else None
        self.creations.save(document)
        if compiled is not None:
            self._store_compiled(recipe.name, compiled)
        return recipe

    def _creation_resolver(self, compiled):
        """What each non-WWise audio id of a compiled creation plays (``original_media.CreationSound``)."""
        from .original_media import CreationSound
        sounds = {entry['id']: entry for entry in compiled.manifest.get('sounds', ())}

        def resolve(audio_id):
            entry = sounds.get(audio_id)
            if entry is None:
                return None
            if 'wav' in entry:
                pcm = compiled.pcm.get(audio_id)
                return CreationSound(name=entry.get('name', ''), pcm=pcm) if pcm is not None else None
            if 'media' in entry:
                return CreationSound(media_id=entry['media'])
            try:
                recipe = self._creation_recipe('sound', CREATION_PREFIX + entry['sound'])
            except ValueError:
                return None
            variant = self.picker.pick(recipe)
            return CreationSound(name=recipe.label, media_id=variant.media, event_id=variant.event_id,
                                 gain=variant.volume)
        return resolve

    @catalog_read
    def _compose(self, recipe, *, motion=False, still=False, initial_head_deg=0, initial_lift_mm=32):
        """(PreprocessedClip, compiled creation): the creation's FlatBuffers clip, read back by PyCozmo and played
        like an original clip. A timeline's head and lift speeds are limited from the given pose."""
        from .animation_editor import Timeline
        from .creation_clips import play
        compiled = self._compiled(recipe)
        clip = play(compiled, self.clip_player(), self._creation_resolver(compiled), motion=motion, still=still,
                    initial_head_deg=initial_head_deg, initial_lift_mm=initial_lift_mm)
        if isinstance(recipe, Timeline):
            clip.timeline = recipe
        return clip, compiled

    def _creation_animation_info(self, document):
        # The catalogue entry also depends on the stored sounds the animation references.
        parts = document.get('parts') if isinstance(document, dict) else None
        names = sorted({part['sound'] for part in parts if isinstance(part, dict) and isinstance(part.get('sound'), str)}
                       if isinstance(parts, list) else set())
        tracks = document.get('tracks') if isinstance(document, dict) else None
        audio = tracks.get('sound') if isinstance(tracks, dict) else None
        if isinstance(audio, list):
            names = sorted(set(names) | {frame['sound'].removeprefix(CREATION_PREFIX) for frame in audio
                                       if isinstance(frame, dict) and isinstance(frame.get('sound'), str)})
        from .creations import NAME_RE
        try:
            deps = [self.creations.get('sound', name) for name in names if NAME_RE.fullmatch(name)]
        except (OSError, ValueError):
            deps = None
        key = json.dumps([document, deps], sort_keys=True)
        if key not in self._creation_info:
            try:
                manifest = self._compiled_manifest(self.parse_creation(document))
            except (ValueError, OSError, KeyError, AttributeError, TypeError):
                self._creation_info[key] = None
            else:
                info = manifest['info']
                self._creation_info[key] = {'duration_ms': manifest['duration_ms'], 'sound': info['sound'],
                                            'motion': info['motion'], 'moves_head': info['moves_head']}
            if len(self._creation_info) > 256:
                self._creation_info.pop(next(iter(self._creation_info)))
        return self._creation_info[key]

    def _creation_pcm(self, recipe):
        import numpy as np
        from .creations import CreationError
        variant = self.picker.pick(recipe)
        catalog = self.originals()
        if variant.media is not None:
            if catalog is None:
                raise CreationError(_('Original resources not selected.'))
            # Played on its own, a sound media sounds like the same voice in the sound list (decoded as is).
            pcm = catalog.media_pcm(variant.media)
        else:
            if catalog is None:
                raise CreationError(_('Original resources not selected.'))
            pcm = catalog.event_pcm(variant.event_id)
        return np.clip(np.round(np.asarray(pcm, dtype=np.float64) * variant.volume), -32768, 32767).astype(np.int16)

    def _bundle_sounds(self, compiled):
        """[(audio id, name, int16 PCM)] of a compiled creation's non-WWise sounds, for an exported archive: one
        variant of each sound creation, the media decoded."""
        from .creations import CreationError
        sounds = []
        for entry in compiled.manifest.get('sounds', ()):
            try:
                if 'wav' in entry:
                    pcm = compiled.pcm[entry['id']]
                elif 'media' in entry:
                    catalog = self.originals()
                    if catalog is None:
                        raise CreationError(_('Original resources not selected.'))
                    pcm = catalog.media_pcm(entry['media'])
                else:
                    pcm = self._creation_pcm(self._creation_recipe('sound', CREATION_PREFIX + entry['sound']))
            except (KeyError, ValueError) as exc:
                raise CreationError(_('A sound of this animation is unavailable: {name}.',
                                      name=entry.get('name', entry['id']))) from exc
            sounds.append((entry['id'], entry.get('name', ''), pcm))
        return sounds

    @catalog_read
    def export_creation(self, kind, name, fmt):
        """(bytes, filename, content type) of a stored creation.

        Sounds export as .wav. Animations export as their FlatBuffers clip (.bin, the stored file), as a .zip of
        that clip with the WAV of each of its own sounds and ``sounds.json`` (their ids), or as their mixed
        soundtrack (.wav).
        """
        from .creations import CreationError
        from .creation_clips import bundle, pcm_to_wav
        if fmt not in ('bin', 'wav', 'zip') or kind not in ('sound', 'animation') or (kind == 'sound' and fmt != 'wav'):
            raise CreationError(_('Invalid export format.'))
        recipe = self._creation_recipe(kind, CREATION_PREFIX + name)
        filename = f'{name}.{fmt}'
        if kind == 'sound':
            return pcm_to_wav(self._creation_pcm(recipe)), filename, 'audio/wav'
        compiled = self._compiled(recipe)
        if fmt == 'bin':
            return compiled.data, filename, 'application/octet-stream'
        if fmt == 'zip':
            return bundle(name, compiled.data, self._bundle_sounds(compiled)), filename, 'application/zip'
        clip, _compiled = self._compose(recipe)
        if not clip.pcm.any():
            raise CreationError(_('This animation has no sound.'))
        return pcm_to_wav(clip.pcm), filename, 'audio/wav'

    @catalog_read
    def originals(self):
        """Local Anki clips with their sounds, only when a catalog was selected."""
        if not self.external_enabled:
            return None
        if self._originals is None:
            from .original_media import OriginalCatalog
            self._originals = OriginalCatalog(self.root, self._decode_wem_pcm)
        return self._originals

    def _original_lifecycle(self, kind):
        # Connection wake and sleep use our own clips: the original ones broke the character's
        # own style (user feedback, 3 December 2026). Set the variable to get them back.
        if os.environ.get('COZMONAUTE_ANIMATIONS_ORIGINE') != '1':
            return None
        from .original_media import LIFECYCLE_CLIPS
        catalog = self.originals()
        name = LIFECYCLE_CLIPS.get(kind)
        return name if catalog is not None and name and catalog.has(name) else None

    # The birth and the slow wake of a reunion are always ours: no original clip plays them.
    LIFECYCLE_NAMES = SEQUENCE_LIFECYCLE_NAMES

    @catalog_read
    def lifecycle_clip(self, kind):
        """Our own wake/sleep clip; the original ones only when explicitly requested and a
        local catalog is selected. Birth and reunion are always ours."""
        from .sequences import animation, expressive
        names = self.LIFECYCLE_NAMES
        if kind not in names:
            raise ValueError(_('Unknown transition.'))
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
            raise ValueError(_('Unknown transition.'))
        from .sequences import EXPRESSIVE
        if kind not in ('wake', 'sleep') or self._original_lifecycle(kind) or names[kind] in EXPRESSIVE:
            return []   # The clip carries its own sounds.
        return sound(names[kind])

    @catalog_read
    def build_animation(self, name, motion=False, still=False, *, initial_head_deg=0, initial_lift_mm=32):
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
            clip, _compiled = self._compose(recipe, motion=motion, still=still, initial_head_deg=initial_head_deg,
                                            initial_lift_mm=initial_lift_mm)
            return clip
        catalog = self.originals()
        if catalog is not None and catalog.has(name):
            return catalog.clip(name, motion=motion, still=still)
        raise ValueError(_('Unknown animation.'))

    def play_animation(self, client, name, motion=False, *, gate=None, origin='animation'):
        clip = self.build_animation(name, motion, **self.measured_pose(client))
        if gate is None:
            from .protection import MotionGate
            gate = MotionGate(client, migration=True)
            # Standalone media previews retain face/head/lift playback. Wheel clips
            # need a session-owned gate whose monitor can enforce their lease.
            if motion or gate.has_wheels(clip):
                raise ValueError(_('Animation with wheels: a motion controller is required.'))
        return gate.play_clip(origin, client, clip)

    @catalog_read
    def cube_symbol(self, cube):
        """PNG mask of a light cube's symbol (cached), from PyCozmo's marker library."""
        cache = self.__dict__.setdefault('_cube_symbols', {})
        if cube not in cache:
            from .cube_symbols import cube_symbol_png_from_library
            library = self.marker_library()
            if library is None:
                raise ValueError(_('The marker catalog is missing.'))
            cache[cube] = cube_symbol_png_from_library(library, cube)
        return cache[cube]

    def marker_library_path(self):
        """``markers.npz``, the marker library that PyCozmo prepares from the APK (``cozmonaute-resources prepare``,
        or an installation in Settings): in the resources in use (either layout), else in PyCozmo's resource
        directory. None when neither has one."""
        from cozmonaute.pycozmo_ext import markers, resources
        from .resource_install import assets_root
        candidates = [assets_root(self.root).parent / markers.LIBRARY_FILENAME] if self.external_enabled else []
        candidates.append(resources.resource_root() / markers.LIBRARY_FILENAME)
        return next((path for path in candidates if path.is_file()), None)

    def marker_library(self):
        """PyCozmo's marker library (``cozmonaute.pycozmo_ext.markers.MarkerLibrary``), or None when it was not prepared.

        It serves marker detection (charger search, docking, cube sightings, episodes) and the cube symbols.
        """
        path = self.marker_library_path()
        if path is None:
            return None
        try:
            from cozmonaute.pycozmo_ext import markers
            return markers.MarkerLibrary.load(str(path))
        except (KeyError, ValueError, OSError):
            return None

    @catalog_read
    def decode_voice(self, ident):
        from .sequences import SOUNDS, sound
        if isinstance(ident, str) and ident in SOUNDS:
            return sound(ident)
        if isinstance(ident, str) and ident.startswith(CREATION_PREFIX):
            from .audio import pcm_to_packets
            return pcm_to_packets(self._creation_pcm(self._creation_recipe('sound', ident)))
        name, media = self.media.get(str(ident), (None, None))
        if not media or 'robot_vo' not in name.lower():
            raise ValueError(_('Unknown vocal sound.'))
        return self._decode_wem(media)

    def _decode_wem_pcm(self, media):
        """Decode a WEM into mono int16 PCM at the robot rate, as it is."""
        samples, rate = self._decode_wem_raw(media)
        from .audio import resample
        return resample(samples, rate)

    def _decode_wem_raw(self, media):
        """Decode a WEM (a path, or a ``BankMedia`` of the sound banks) into (mono float samples, sample rate)
        with PyCozmo's decoder."""
        from cozmonaute.pycozmo_ext import wem
        from pycozmo.audiokinetic.exception import AudioKineticIOError
        try:
            data = media.read_bytes() if hasattr(media, 'read_bytes') else Path(media).read_bytes()
            samples, rate = wem.decode_wem(data)
        except AudioKineticIOError as exc:
            raise ValueError(_('The Wwise Vorbis codebooks are missing: run `uv run cozmonaute-resources download`.')) from exc
        except (ValueError, OSError) as exc:
            raise ValueError(_('This sound cannot be decoded.')) from exc
        if rate <= 0 or len(samples) > rate * 60:
            raise ValueError(_('Unsupported audio format or duration.'))
        return samples, rate

    def _decode_wem(self, media):
        from .audio import pcm_to_packets
        return pcm_to_packets(self._decode_wem_pcm(media))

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
        """The voice is known and usable now (engine available, model installed)."""
        engine = self.speech.parse(voice)[0]
        return self.espeak_available() if engine == 'espeak' else self.speech.usable(voice)

    def voice_refusal(self, voice):
        """Why ``voice`` cannot be selected now (None if it can)."""
        if self.voice_usable(voice):
            return None
        from .voice import piper_available
        if self.speech.parse(voice)[0] == 'piper' and not piper_available():
            return _('Piper is optional and not installed: run `uv sync --extra piper`.')
        return _('This voice is not installed: download it in Settings.')

    def voice_effective(self, voice):
        """The saved voice, or eSpeak NG when it is a Piper voice and the optional module is absent."""
        from .voice import piper_available
        if self.speech.parse(voice)[0] == 'piper' and not piper_available():
            return 'espeak:fr'
        return voice

    def voice_settings(self):
        return self.speech.snapshot(self.espeak_available())

    def synthesize(self, text, voice='fr'):
        if not isinstance(text, str) or not text.strip() or len(text) > 140:
            raise ValueError(_('Enter a text of 1 to 140 characters.'))
        engine, name, _preset = self.speech.parse(voice)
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
                raise ValueError(_('eSpeak NG speech synthesis is unavailable.')) from exc
            except (subprocess.SubprocessError, OSError) as exc:
                raise ValueError(_('Speech synthesis failed.')) from exc
            from .audio import load_wav
            return load_wav(str(wav))
