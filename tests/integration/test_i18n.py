"""Message catalogs and the language routes."""
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from cozmonaute import i18n
from cozmonaute.__main__ import make_handler


class RobotStub:
    def status(self):
        return {'phase': 'disconnected'}


class RouteTests(unittest.TestCase):
    def test_language_routes_switch_and_persist(self):
        self.addCleanup(i18n.set_language, 'en')
        with tempfile.TemporaryDirectory() as directory:
            preference = i18n.LanguagePreference(Path(directory) / 'language.json')
            server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(RobotStub(), language_preference=preference))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            def call(method, path, body=None):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                connection.request(method, path, json.dumps(body) if body is not None else None,
                                   {'Content-Type': 'application/json'})
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            status, body = call('GET', '/api/language')
            self.assertEqual((status, body['language']), (200, 'en'))
            self.assertEqual([item['code'] for item in body['supported']], ['en', 'fr'])
            self.assertEqual(call('POST', '/api/language', {'language': 'fr'})[1]['language'], 'fr')
            self.assertEqual(preference.load(), 'fr')
            self.assertEqual(call('GET', '/api/status')[1]['language'], 'fr')
            status, body = call('POST', '/api/language', {'language': 'de'})
            self.assertEqual(status, 400)
            self.assertEqual(body['error'], 'Langue non prise en charge.')
            self.assertEqual(i18n.language(), 'fr')
            self.assertEqual(call('GET', '/api/locale/xx')[0], 404)
            self.assertEqual(call('GET', '/api/locale/en')[1], {})


if __name__ == '__main__':
    unittest.main()
