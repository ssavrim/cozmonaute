import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from email.message import Message
from types import SimpleNamespace

from cozmonaute.software import PROTOCOL_FILES, fingerprint_sources, runtime_software, _software_snapshot


class SoftwareTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory(prefix='PRIVATE_PATH_')
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name)
        for name in PROTOCOL_FILES:
            (self.path / name).write_text('# own fixture: ' + name)

    def test_fingerprint_identifies_each_source_and_changes_without_version_change(self):
        first = fingerprint_sources(self.path)
        self.assertEqual(first['state'], 'complete')
        self.assertEqual(len(first['files']), 6)
        self.assertEqual(first, fingerprint_sources(self.path))
        (self.path / PROTOCOL_FILES[0]).write_text('# different protocol fixture')
        second = fingerprint_sources(self.path)
        self.assertNotEqual(first['sha256'], second['sha256'])
        self.assertNotIn('PRIVATE_PATH_', json.dumps(second))

    def test_unavailable_missing_oversize_and_unrelated_files_are_distinguished(self):
        self.assertEqual(fingerprint_sources(None)['state'], 'unavailable')
        first = fingerprint_sources(self.path)
        (self.path / 'unrelated.py').write_text('PRIVATE_CONTENT')
        self.assertEqual(first, fingerprint_sources(self.path))
        (self.path / PROTOCOL_FILES[0]).unlink()
        partial = fingerprint_sources(self.path)
        self.assertEqual(partial['state'], 'incomplete')
        self.assertIsNone(partial['sha256'])
        self.assertEqual(partial['issues'], [PROTOCOL_FILES[0]])
        with patch('cozmonaute.software.MAX_SOURCE_BYTES', 1):
            self.assertEqual(len(fingerprint_sources(self.path)['issues']), 6)

    def test_cached_identity_is_returned_as_an_independent_report(self):
        _software_snapshot.cache_clear()
        self.addCleanup(_software_snapshot.cache_clear)
        with patch('cozmonaute.software.metadata.version', return_value='1.2.3') as version:
            first = runtime_software()
            count = version.call_count
            first['packages']['pycozmo'] = 'PRIVATE_MUTATION'
            second = runtime_software()
            self.assertEqual(version.call_count, count)
            self.assertEqual(second['packages']['pycozmo'], '1.2.3')
            self.assertNotIn('PRIVATE_MUTATION', json.dumps(second))





def library(needed=(), exports=(), imports=(), soname=()):
    return {'needed': list(needed), 'exports': [symbol(name) for name in exports],
            'imports': [symbol(name, False) for name in imports], 'soname': list(soname)}


