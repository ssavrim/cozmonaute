from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cozmonaute.llm import parse_plan
from cozmonaute.programs import MAX_DOCUMENT_BYTES, compile_program
from cozmonaute.studio_creations import StudioCreationStore
from support.studio_creations import document


class StudioCreationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'studio'
        self.store = StudioCreationStore(self.root)

    def save(self, source=None):
        return self.store.save(json.dumps(source or document(), ensure_ascii=False))

    def test_roundtrip_unique_names_dates_and_delete_persist(self):
        first = self.save()
        second = self.save()
        self.assertEqual(second['name'], 'Bonjour (2)')
        self.assertEqual(first['step_count'], 2)
        self.assertIn('T', first['created_at'])
        reopened = StudioCreationStore(self.root)
        self.assertEqual(reopened.get(first['id']), document())
        self.assertEqual(len(reopened.list()), 2)
        self.assertTrue(reopened.delete(first['id']))
        self.assertEqual(len(reopened.list()), 1)
        with self.assertRaises(ValueError): reopened.get(first['id'])

    def test_hostile_names_are_labels_never_paths(self):
        for name in ('../../outside', '/tmp/escape', '<img src=x onerror=alert(1)>', 'Été / joie'):
            item = self.save(document(name))
            self.assertEqual(self.store.get(item['id'])['name'], name)
            self.assertEqual(self.root.joinpath(item['id'] + '.json').parent, self.root)
        self.assertEqual(len(list(Path(self.tmp.name).iterdir())), 1)
        for ident in ('../outside', '/tmp/escape', '', None, 'a' * 33, 'A' * 32):
            with self.assertRaises(ValueError): self.store.get(ident)
            with self.assertRaises(ValueError): self.store.delete(ident)

    def test_import_and_assistant_reject_the_same_hostile_documents(self):
        invalid = []
        for change in ({'extra': True}, {'steps': []}, {'version': 2}, {'name': 'x' * 81}, {'version': True}):
            invalid.append(json.dumps({**document(), **change}))
        for step in ({'op': 'shell', 'command': 'bad'}, {'op': 'wait', 'ms': 100, 'extra': 1},
                     {'op': 'drive', 'left': 51, 'right': 0, 'ms': 100},
                     {'op': 'face', 'name': 'mine:secret'}, {'op': 'speech', 'text': 'x' * 141},
                     {'op': 'repeat', 'count': 20, 'steps': [{'op': 'repeat', 'count': 20, 'steps': [{'op': 'wait', 'ms': 100}]}]}):
            invalid.append(json.dumps({**document(), 'steps': [step]}))
        invalid += ['[]', 'null', 'not json', json.dumps(document()).replace('"ms": 1000', '"ms": NaN'),
                    json.dumps(document()).replace('"cube": 2', '"cube": 1, "cube": 2'),
                    ' ' * (MAX_DOCUMENT_BYTES + 1), '[' * 2000,
                    json.dumps({**document(), 'steps': [{'op': 'wait', 'ms': 10000}] * 6}),
                    json.dumps(document('\ud800'))]
        for raw in invalid:
            with self.subTest(raw=raw[:80]):
                with self.assertRaises(ValueError): self.store.save(raw)
                with self.assertRaises(ValueError): parse_plan(raw)
        self.assertFalse(self.root.exists())

    def test_cube_number_is_optional_but_strict_on_both_operations(self):
        for op, args in (('cube', {'color': 'blue'}), ('wait_tap', {'ms': 100})):
            for number in (None, 1, 2, 3):
                step = {'op': op, **args, **({} if number is None else {'cube': number})}
                source = {**document(), 'steps': [step]}
                self.assertEqual(compile_program(source).cube_numbers, {number})
                self.save(source)
            for number in (True, False, 0, 4, 1.0, '2', None, {'var': 'x'}):
                with self.assertRaises(ValueError): compile_program({**document(), 'steps': [{'op': op, **args, 'cube': number}]})
        with self.assertRaises(ValueError): compile_program({**document(), 'steps': [{'op': 'wait', 'ms': 100, 'cube': 1}]})

    def test_disk_tampering_is_revalidated_and_oversize_reads_are_bounded(self):
        item = self.save()
        path = self.root / (item['id'] + '.json')
        for raw in ('{"op":"shell"}', ' ' * (MAX_DOCUMENT_BYTES + 1)):
            path.write_text(raw)
            with self.assertRaises(ValueError): self.store.get(item['id'])
            self.assertEqual(self.store.list(), [], 'a damaged file is skipped, not fatal')
            other = self.save()
            self.assertEqual([entry['id'] for entry in self.store.list()], [other['id']])
            self.store.delete(other['id'])
        self.assertTrue(self.store.delete(item['id']), 'a damaged entry can still be deleted')
        self.assertFalse(path.exists())
        target = Path(self.tmp.name) / 'outside.json'
        target.write_text(json.dumps(document()))
        path.symlink_to(target)
        with self.assertRaises(ValueError): self.store.get(item['id'])
        self.assertTrue(target.exists())

    def test_count_bound_and_failed_atomic_write_preserve_existing(self):
        first = self.save()
        with patch('cozmonaute.studio_creations.os.replace', side_effect=OSError('disque plein')):
            with self.assertRaises(OSError): self.save()
        self.assertEqual(self.store.get(first['id']), document())
        self.assertEqual(len(list(self.root.iterdir())), 1)
        with patch('cozmonaute.studio_creations.MAX_CREATIONS', 2):
            self.save()
            with self.assertRaises(ValueError): self.save()
        self.assertEqual(len(self.store.list()), 2)

    def test_concurrent_saves_have_distinct_ids_and_names(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = list(pool.map(lambda _: self.save(), range(8)))
        self.assertEqual(len({item['id'] for item in entries}), 8)
        self.assertEqual(len({item['name'] for item in entries}), 8)


