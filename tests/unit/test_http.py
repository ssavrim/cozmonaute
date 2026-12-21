import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from cozmonaute.__main__ import make_handler
from cozmonaute.llm import SequencePlanner
from cozmonaute.settings import ConnectionSettings
from support.http_robot import Robot


class GamePlayHttpTests(unittest.TestCase):
    def test_play_by_name_over_http_without_a_listening_socket(self):
        import io
        from types import SimpleNamespace

        class Request:
            def __init__(self, data):
                self.input = io.BytesIO(data)
                self.output = bytearray()

            def makefile(self, mode, buffering=None):
                return self.input

            def sendall(self, data):
                self.output.extend(data)

        robot = Robot()
        for name in ('feu_vert', 'memoire_cubes', 'reveille_moi'):
            with self.subTest(name=name):
                data = json.dumps({'name': name}).encode()
                request = Request(b'POST /api/command/game_play HTTP/1.0\r\n'
                                  b'Host: 127.0.0.1:41000\r\nContent-Type: application/json\r\n'
                                  + f'Content-Length: {len(data)}\r\n\r\n'.encode() + data)
                with tempfile.TemporaryDirectory() as directory:
                    handler = make_handler(robot, planner=SequencePlanner(Path(directory) / 'llm.json'),
                                           settings=ConnectionSettings(Path(directory) / 'connection.json'))
                    handler(request, ('127.0.0.1', 41001),
                            SimpleNamespace(server_address=('127.0.0.1', 41000)))
                self.assertIn(b'200 OK', request.output)
                self.assertIn(b'{"ok": true}', request.output)
                self.assertEqual(robot.actions[-1], ('game_play', {'name': name}))


class LeanHttpTests(unittest.TestCase):
    def test_removed_routes_and_retained_skills_without_a_listening_socket(self):
        import io
        from types import SimpleNamespace

        class Request:
            def __init__(self, data):
                self.input, self.output = io.BytesIO(data), bytearray()
            def makefile(self, mode, buffering=None):
                return self.input
            def sendall(self, data):
                self.output.extend(data)

        robot = Robot()
        with tempfile.TemporaryDirectory() as directory:
            handler = make_handler(robot, planner=SequencePlanner(Path(directory) / 'llm.json'),
                                   settings=ConnectionSettings(Path(directory) / 'connection.json'))
            def request(method, path):
                body = b'{}' if method == 'POST' else b''
                wire = Request(f'{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:41000\r\nOrigin: http://127.0.0.1:41000\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body)
                handler(wire, ('127.0.0.1', 41001), SimpleNamespace(server_address=('127.0.0.1', 41000)))
                head, result = bytes(wire.output).split(b'\r\n\r\n', 1)
                return int(head.split()[1]), json.loads(result)
            for method, path in (('POST', '/api/learning/body'), ('POST', '/api/learning/push'),
                                 ('POST', '/api/learning/stacking'), ('GET', '/api/cube-bench'),
                                 ('GET', '/api/cube-bench/export'), ('POST', '/api/cube-bench/start'),
                                 ('POST', '/api/cube-bench/stop'), ('POST', '/api/cube-bench/reject'),
                                 ('POST', '/api/cube-bench/new'), ('GET', '/api/monde'),
                                 ('POST', '/api/hands/fingerspell')):
                with self.subTest(path=path):
                    self.assertEqual(request(method, path)[0], 404)
            self.assertEqual(robot.actions, [])
            facts = {'apprentissage': {'competences': [{'nom': 'corps_head', 'depuis': 12.}]},
                     'regard': {'follower': 'driving', 'target_kind': 'cube'}}
            with patch.object(robot, 'status', return_value={'phase': 'connected', **facts}):
                code, body = request('GET', '/api/status')
            self.assertEqual(code, 200)
            self.assertEqual(body['phase'], 'connected')
            for key, value in facts.items():
                self.assertEqual(body[key], value)
            for removed in ('monde', 'bench', 'stacking'):
                self.assertNotIn(removed, body)


if __name__ == '__main__': unittest.main()


