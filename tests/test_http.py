import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from cozmonaute.__main__ import make_handler
from cozmonaute.media import MediaLibrary


class Robot:
    def __init__(self): self.actions = []
    def status(self): return {'phase': 'disconnected'}
    def command(self, action, data): self.actions.append((action, data))


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.robot = Robot()
        self.resources = tempfile.TemporaryDirectory()
        self.robot.media = MediaLibrary(self.resources.name)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.robot))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.resources.cleanup()

    def request(self, host, origin=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        headers = {'Host': host, 'Content-Type': 'application/json'}
        if origin: headers['Origin'] = origin
        c.request('POST', '/api/command/stop', body=json.dumps({}), headers=headers)
        r = c.getresponse(); code = r.status; r.read(); c.close()
        return code

    def test_network_access_accepts_only_declared_machine_names(self):
        from cozmonaute.__main__ import LOOPBACK_NAMES, host_name, host_port
        self.server.RequestHandlerClass = make_handler(self.robot, LOOPBACK_NAMES | {'192.168.1.41', 'elfe'})
        for host in (f'192.168.1.41:{self.port}', f'ELFE:{self.port}', f'localhost:{self.port}'):
            self.assertEqual(self.request(host, 'http://' + host), 200, host)
        for host in (f'evil.example:{self.port}', '192.168.1.41:1', '192.168.1.41'):
            self.assertEqual(self.request(host), 403, host)
        # Same-origin rule still applies with a network address.
        self.assertEqual(self.request(f'192.168.1.41:{self.port}', 'http://evil.example'), 403)
        self.assertEqual((host_name('[::1]:8766'), host_port('[::1]:8766')), ('::1', '8766'))

    def test_same_origin_allowed(self):
        host = f'127.0.0.1:{self.port}'
        self.assertEqual(self.request(host, 'http://' + host), 200)
        self.assertEqual(self.robot.actions, [('stop', {})])

    def test_diagnostics_is_read_only_and_rejects_foreign_host(self):
        from cozmonaute.robot import RobotSession
        session = RobotSession()
        session.closed.set(); session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        self.robot.diagnostics = session.diagnostics
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        self.addCleanup(c.close)
        c.request('GET', '/api/diagnostics')
        response = c.getresponse()
        self.assertEqual(response.status, 200)
        report = json.loads(response.read())
        self.assertEqual(report['format'], 'cozmo-rea.diagnostics')
        self.assertEqual(report['firmware']['state'], 'unavailable')
        software = report['software']
        self.assertIn('opencv-contrib-python-headless', software['packages'])
        self.assertEqual(software['pycozmo_protocol_sources']['format'], 'cozmo-rea.pycozmo-protocol.v1')
        self.assertNotIn('site-packages', json.dumps(software))
        c.request('GET', '/api/diagnostics', headers={'Host': 'example.com'})
        response = c.getresponse()
        self.assertEqual(response.status, 403)
        response.read()
        self.assertEqual(self.robot.actions, [])

    def test_other_origin_and_host_rejected(self):
        self.assertEqual(self.request(f'127.0.0.1:{self.port}', 'https://example.com'), 403)
        self.assertEqual(self.request('example.com'), 403)
        self.assertEqual(self.robot.actions, [])

    def test_self_contained_interface_assets_are_served(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        for path in ('/', '/app.js', '/programs.js', '/brand.js', '/style.css', '/console-mark.svg',
                     '/fonts/nunito.woff2', '/fonts/inter.woff2', '/icons/icon-192.png', '/icons/icon-512.png',
                     '/icons/maskable-512.png', '/icons/apple-touch-icon.png'):
            c.request('GET', path)
            response = c.getresponse()
            self.assertEqual(response.status, 200)
            self.assertGreater(len(response.read()), 100)
        for path in ('/cozmo-icon.png', '/avenir-heavy.otf', '/avenir-medium.otf', '/fonts/OFL-Inter.txt'):
            c.request('GET', path)
            response = c.getresponse()
            self.assertEqual(response.status, 404)
            response.read()
        c.close()

    def test_manifest_names_the_app_from_the_page(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        c.request('GET', '/manifest.webmanifest')
        response = c.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader('Content-Type'), 'application/manifest+json')
        manifest = json.loads(response.read())
        c.close()
        page = (Path(__file__).resolve().parents[1] / 'cozmonaute/static/index.html').read_text(encoding='utf-8')
        self.assertIn(f'<meta name="application-name" content="{manifest["short_name"]}">', page)
        self.assertEqual(manifest['display'], 'standalone')
        self.assertEqual({icon['sizes'] for icon in manifest['icons']}, {'192x192', '512x512'})

    def test_catalog_exposes_usable_ids_and_readable_labels_without_assets(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        c.request('GET', '/api/catalog')
        response = c.getresponse()
        self.assertEqual(response.status, 200)
        catalog = json.loads(response.read())
        self.assertIsInstance(catalog['speech_available'], bool)
        self.assertEqual(len(catalog['animations']), 4)
        self.assertEqual(len(catalog['voices']), 3)
        for item in catalog['animations']:
            self.assertIn(item['id'], self.robot.media.animation_names())
            self.assertNotIn('rea:', item['name'])
        c.close()

    def test_program_validation_accepts_bounded_project_larger_than_command_limit(self):
        from test_programs import document
        payload = json.dumps({'program': document([{'op': 'drive', 'left': 10, 'right': 10, 'ms': 100}] * 100)})
        self.assertGreater(len(payload), 4096)
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        c.request('POST', '/api/program/validate', payload, {'Content-Type': 'application/json'})
        response = c.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read())['expanded_steps'], 100)
        self.assertEqual(self.robot.actions, [])
        c.close()

    def test_deeply_nested_or_oversized_program_payload_is_rejected(self):
        for body in ('{"program":' + '[' * 1100 + '0' + ']' * 1100 + '}', ' ' * 17000):
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
            c.request('POST', '/api/program/validate', body, {'Content-Type': 'application/json'})
            response = c.getresponse()
            self.assertEqual(response.status, 400)
            response.read(); c.close()

if __name__ == '__main__': unittest.main()
