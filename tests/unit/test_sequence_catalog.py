"""Resource loading and compatibility with the scripts before their extraction."""
from copy import deepcopy
import hashlib
from importlib.resources import files
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cozmonaute import i18n, sequences
from cozmonaute.sequence_catalog import SequenceCatalog


def signature(clip):
    digest = hashlib.sha256()
    for at, packets in sorted(clip.keyframes.items()):
        digest.update(str(at).encode() + b':')
        for packet in packets:
            digest.update(type(packet).__name__.encode() + b':' + packet.to_bytes())
    return digest.hexdigest()


class WireCompatibilityTests(unittest.TestCase):
    # Captured from f86f5c1 before the refactor, then again when clips moved from a 33 ms grid to PyCozmo's
    # frame timing (keyframes at round(i * 1000 / 30) ms): only slot times changed, by at most one frame, and the
    # long clips stopped losing audio packets. Contains hashes of our own scripts' packet bytes only; no Anki
    # keyframes, images or audio.
    def test_all_clips_still_clips_and_signals_keep_their_timing_and_packet_bytes(self):
        expected = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/sequences-v1-wire.json').read_text())
        self.assertEqual(set(expected['clips']),
                         (set(sequences.ANIMATIONS) | set(sequences.EXPRESSIVE)) - set(sequences.COMPANION))
        for kind in ('clips', 'still'):
            for name, want in expected[kind].items():
                with self.subTest(kind=kind, sequence=name):
                    render = sequences.animation if name in sequences.ANIMATIONS else sequences.expressive
                    self.assertEqual(signature(render(name, still=kind == 'still')), want)
        for name, want in expected['sounds'].items():
            with self.subTest(sound=name):
                actual = b''.join(packet.to_bytes() for packet in sequences.sound(name))
                self.assertEqual(hashlib.sha256(actual).hexdigest(), want)

    def test_companion_resources_preserve_develop_clips_without_exposing_them_in_the_studio(self):
        # Packet hashes captured from develop c2049a2 before merging the catalogue, then on PyCozmo's frame timing.
        expected = {
            'rea:cadeau': ('85378e6127ec4220483aa5dfdc3107895f6f384643700a5afbc43b1b45fb304d',
                           '9dd3260b1d5158f45f7f2983db5b418f0ee2d6dbfe0c75bd5b25389157dba9c3'),
            'rea:reponse': ('1445820f982cd07fe6053a0d20e3cdadf2eed5d32eea668c837c0816e84d9d83',
                            '1445820f982cd07fe6053a0d20e3cdadf2eed5d32eea668c837c0816e84d9d83'),
        }
        self.assertEqual(set(expected), set(sequences.COMPANION))
        for name, hashes in expected.items():
            self.assertNotIn(name, sequences.ANIMATIONS)
            for still, want in zip((False, True), hashes):
                with self.subTest(sequence=name, still=still):
                    self.assertEqual(signature(sequences.animation(name, still=still)), want)
                    self.assertEqual(signature(sequences.expressive(name, still=still)), want)


class SequenceCatalogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.document = {
            'version': 1, 'id': 'rea:fixture', 'label': 'New sequence',
            'kind': 'animation', 'face_renderer': 'procedural',
            'tracks': {'face': [{'at_ms': 0, 'params': {'lid': .5}}, {'at_ms': 400, 'params': {}}],
                       'head': [{'at_ms': 100, 'duration_ms': 200, 'angle_deg': 10}]}}
        self.manifest = {'version': 1, 'files': ['fixture.json'], 'aliases': []}

    def load(self):
        (self.root / 'catalogue.json').write_text(json.dumps(self.manifest), encoding='utf-8')
        (self.root / 'fixture.json').write_text(json.dumps(self.document), encoding='utf-8')
        return SequenceCatalog(self.root)

    def test_a_new_resource_supplies_its_label_and_choreography_without_a_python_script(self):
        from pycozmo import protocol_encoder as p
        catalog = self.load()
        self.assertEqual(catalog.labels('animation'), {'rea:fixture': 'New sequence'})
        with patch.object(sequences, 'CATALOG', catalog), patch.object(sequences, 'ANIMATIONS', catalog.labels('animation')):
            clip = sequences.animation('rea:fixture')
        heads = [(at, packet.angle_deg) for at, frame in clip.keyframes.items() for packet in frame
                 if isinstance(packet, p.AnimHead)]
        self.assertEqual(heads, [(100, 10)])    # frame 3 of PyCozmo's frame timing

    def test_packaged_index_contains_every_resource_and_lifecycle_mapping(self):
        root = files('cozmonaute').joinpath('resources', 'sequences')
        manifest = json.loads(root.joinpath('catalogue.json').read_text())
        self.assertEqual(set(manifest['files']), {path.name for path in root.iterdir()
                                                if path.name.endswith('.json') and path.name != 'catalogue.json'})
        catalog = SequenceCatalog()
        self.assertEqual(set(catalog.birth_variants), {'yeux', 'etincelle', 'voix', 'explorateur'})
        self.assertEqual(catalog.lifecycle_names['birth'], 'rea:naissance')
        self.assertEqual(catalog.lifecycle_names['birth:voix'], 'rea:naissance_voix')
        self.assertNotIn('rea:naissance_voix', catalog.labels('animation'))
        self.assertEqual(catalog.sequence('rea:naissance')['tracks'], catalog.sequence('rea:naissance_yeux')['tracks'])

    def test_returns_fresh_data_so_a_preview_cannot_mutate_later_playback(self):
        catalog = self.load()
        catalog.sequence('rea:fixture')['tracks']['head'][0]['angle_deg'] = 40
        self.assertEqual(catalog.sequence('rea:fixture')['tracks']['head'][0]['angle_deg'], 10)

    def test_unsafe_motion_and_unrecognized_tracks_are_rejected_before_compilation(self):
        original = deepcopy(self.document)
        cases = [lambda d: d['tracks']['head'][0].update(angle_deg=90),
                 lambda d: d['tracks']['head'][0].update(duration_ms=0),
                 lambda d: d['tracks'].update(lift=[{'at_ms': 0, 'duration_ms': 100, 'height_mm': 100}]),
                 lambda d: d['tracks'].update(body=[{'at_ms': 0, 'speed': 100}]),
                 lambda d: d['tracks']['face'][0]['params'].update(look=float('nan')),
                 lambda d: d['tracks']['face'][0]['params'].update(typo=.5),
                 lambda d: d['tracks']['face'][0]['params'].update(offset_y=1.5),
                 lambda d: d['tracks']['face'][0]['params'].update(left={'lid': 2}),
                 lambda d: d['tracks'].update(sound=[{'at_ms': 0, 'tone': {'start_hz': 440, 'end_hz': 660, 'ms': 60000}}])]
        for index, change in enumerate(cases):
            with self.subTest(case=index):
                self.document = deepcopy(original)
                change(self.document)
                with self.assertRaisesRegex(ValueError, 'fixture.json'):
                    self.load()

    def test_invalid_version_boolean_time_and_unsorted_frames_are_rejected(self):
        original = deepcopy(self.document)
        for change in (lambda d: d.update(version=2), lambda d: d.update(version=True),
                       lambda d: d['tracks']['head'][0].update(at_ms=True),
                       lambda d: d['tracks']['face'].append({'at_ms': 200, 'params': {}})):
            self.document = deepcopy(original)
            change(self.document)
            with self.assertRaises(ValueError):
                self.load()

    def test_missing_corrupt_duplicate_and_outside_resources_are_rejected(self):
        for names in (['missing.json'], ['fixture.json', 'fixture.json'], ['../fixture.json']):
            with self.subTest(files=names):
                self.manifest['files'] = names
                with self.assertRaises(ValueError):
                    self.load()
        self.manifest['files'] = ['fixture.json']
        self.load()
        (self.root / 'fixture.json').write_text('{broken')
        with self.assertRaisesRegex(ValueError, 'fixture.json'):
            SequenceCatalog(self.root)

    def test_duplicate_ids_and_missing_alias_targets_are_rejected(self):
        (self.root / 'second.json').write_text(json.dumps(self.document))
        self.manifest['files'].append('second.json')
        with self.assertRaisesRegex(ValueError, 'Duplicated identifier'):
            self.load()
        self.manifest['files'] = ['fixture.json']
        self.manifest['aliases'] = [{'id': 'rea:alias', 'target': 'rea:missing', 'label': 'Alias', 'lifecycle': 'birth'}]
        with self.assertRaisesRegex(ValueError, 'alias'):
            self.load()

    def test_unknown_names_and_well_typed_but_invalid_documents_are_rejected(self):
        catalog = self.load()
        for name in ('missing', None, {}):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    catalog.sequence(name)
        self.document = []
        with self.assertRaisesRegex(ValueError, 'Invalid document'):
            self.load()


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_unknown_sequence_is_reported_in_french(self):
        with self.assertRaisesRegex(ValueError, 'Séquence inconnue'):
            SequenceCatalog().sequence('rea:does-not-exist')
