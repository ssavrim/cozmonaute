import json
from pathlib import Path
import tempfile
import unittest

from cozmonaute.programs import MAX_DOCUMENT_BYTES
from support.studio_creations import document


class StudioHttpTests(unittest.TestCase):
    def setUp(self):
        import io
        from types import SimpleNamespace
        from cozmonaute.__main__ import make_handler
        from cozmonaute.llm import SequencePlanner
        from cozmonaute.media import MediaLibrary
        from cozmonaute.settings import ConnectionSettings
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.commands = []
        self.robot = SimpleNamespace(media=MediaLibrary(root, root / 'creations'),
                                     command=lambda action, data: self.commands.append((action, data)))
        self.handler = make_handler(self.robot, planner=SequencePlanner(root / 'llm.json'),
                                    settings=ConnectionSettings(root / 'connection.json'))

    def request(self, path, body=None):
        import io
        from types import SimpleNamespace
        class Request:
            def __init__(self, raw):
                self.input, self.output = io.BytesIO(raw), bytearray()
            def makefile(self, mode, buffering=None): return self.input
            def sendall(self, data): self.output.extend(data)
        raw = json.dumps(body).encode() if body is not None else b''
        method = 'POST' if body is not None else 'GET'
        request = Request(f'{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:41000\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n\r\n'.encode() + raw)
        self.handler(request, ('127.0.0.1', 41001), SimpleNamespace(server_address=('127.0.0.1', 41000)))
        header, payload = bytes(request.output).split(b'\r\n\r\n', 1)
        return int(header.split()[1]), header, json.loads(payload)

    def test_save_import_export_play_and_delete_use_the_program_boundary(self):
        code, _, first = self.request('/api/studio/creations/save', {'program': document()})
        self.assertEqual(code, 200)
        code, _, second = self.request('/api/studio/creations/import', {'json': json.dumps(document())})
        self.assertEqual((code, second['name']), (200, 'Bonjour (2)'))
        self.assertEqual(self.commands, [], 'save/import must never run robot commands')
        code, _, entries = self.request('/api/studio/creations')
        self.assertEqual((code, len(entries)), (200, 2))
        code, headers, exported = self.request('/api/studio/creations/' + first['id'] + '.json')
        self.assertEqual((code, exported), (200, document()))
        self.assertIn(b'attachment; filename="creation-', headers)
        code, _, _ = self.request('/api/studio/creations/play', {'id': first['id']})
        self.assertEqual(code, 200)
        self.assertEqual(self.commands, [('program_start', {'program': document()})])
        self.assertEqual(self.request('/api/studio/creations/delete', {'id': first['id']})[0], 200)
        self.assertEqual(self.request('/api/studio/creations/play', {'id': first['id']})[0], 400)

    def test_hostile_imports_extra_fields_and_ids_fail_without_commands(self):
        for path, body in (('/import', {'json': json.dumps({**document(), 'extra': 1})}),
                           ('/import', {'json': ' ' * (MAX_DOCUMENT_BYTES + 1)}),
                           ('/import', {'json': '{"version":1,"version":1}'}),
                           ('/save', {'program': document(), 'path': '../escape'}),
                           ('/play', {'id': '../escape'}), ('/delete', {'id': '../escape'})):
            self.assertEqual(self.request('/api/studio/creations' + path, body)[0], 400)
        self.assertEqual(self.commands, [])
