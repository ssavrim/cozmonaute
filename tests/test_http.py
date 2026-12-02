import http.client
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from pathlib import Path
from http.server import ThreadingHTTPServer
from cozmonaute.__main__ import make_handler
from cozmonaute.media import MediaLibrary
from cozmonaute.llm import SequencePlanner
from cozmonaute.settings import ConnectionSettings


class Robot:
    def __init__(self): self.actions = []
    def status(self): return {'phase': 'disconnected'}
    def command(self, action, data): self.actions.append((action, data))
    def connect(self, ip): self.actions.append(('connect', ip))


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.robot = Robot()
        self.resources = tempfile.TemporaryDirectory()
        self.robot.media = MediaLibrary(self.resources.name, Path(self.resources.name) / 'creations')
        self.planner = SequencePlanner(Path(self.resources.name) / 'llm.json')
        self.settings = ConnectionSettings(Path(self.resources.name) / 'connection.json')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.robot, planner=self.planner, settings=self.settings))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.resources.cleanup()

    def test_cube_symbols_come_from_the_local_marker_catalog(self):
        import json
        from test_cube_symbols import catalog
        def get(path):
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
            c.request('GET', path, headers={'Host': f'127.0.0.1:{self.port}'})
            r = c.getresponse(); body = r.read(); c.close()
            return r.status, r.getheader('Content-Type'), body
        self.assertEqual(get('/api/cube-symbol/1.png')[0], 404)          # no local catalog selected
        root = Path(self.resources.name)
        (root / 'marker-catalog-local.json').write_text(json.dumps(catalog(lambda r, c: c < 16)))
        self.robot.media = MediaLibrary(self.resources.name, root / 'creations')
        status, kind, body = get('/api/cube-symbol/3.png')
        self.assertEqual((status, kind, body[:4]), (200, 'image/png', b'\x89PNG'))
        self.assertEqual(get('/api/cube-symbol/4.png')[0], 404)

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

    def test_face_enrollment_returns_retry_message_then_accepts_a_new_capture(self):
        import time
        from types import SimpleNamespace
        from cozmonaute.robot import RobotSession
        from test_robot import FakeRobot

        session = RobotSession()
        session.closed.set()
        session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        session.client, session.phase = FakeRobot(), 'connected'
        session.state_at = time.monotonic()
        session.ENROLL_TIMEOUT = 0
        saved = []
        session.vision = SimpleNamespace(latest_face=lambda _age: None, closed=threading.Event(),
                                         enroll=lambda name, crops: saved.append((name, crops)))
        self.robot.command = session.command

        def enroll():
            headers = {'Content-Type': 'application/json'}
            connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
            try:
                connection.request('POST', '/api/command/enroll_face', body='{"name":"Alice"}',
                                   headers=headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        status, payload = enroll()
        self.assertEqual(status, 400)
        self.assertRegex(payload['error'], 'Visage non enregistré.*réessaie')
        self.assertEqual(saved, [])

        session.ENROLL_TIMEOUT, session.ENROLL_SPACING = 4, 0
        frames = iter(range(3))
        start = time.monotonic() + 1
        session.vision.latest_face = lambda _age: ('crop', start + next(frames))
        self.assertEqual(enroll(), (200, {'ok': True}))
        self.assertEqual(saved, [('Alice', ['crop'] * 3)])

    def test_cube_bench_routes(self):
        import time
        from cozmonaute.banc_cubes import CubeBench
        from cozmonaute.robot import RobotSession
        from test_robot import FakeRobot
        session = RobotSession()
        self.addCleanup(session.close)
        session.bench = CubeBench(Path(self.resources.name) / 'bancs')
        session._bench_code_value = None
        for name in ('bench_view', 'bench_start', 'bench_stop', 'bench_reject', 'bench_new_session', 'bench_export'):
            setattr(self.robot, name, getattr(session, name))

        def call(method, path, body=None, origin=None):
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
            headers = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json'}
            if origin:
                headers['Origin'] = origin
            c.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
            r = c.getresponse(); data = r.read(); c.close()
            return r.status, r.getheader('Content-Disposition'), data
        status, _, body = call('GET', '/api/cube-bench')
        self.assertEqual((status, json.loads(body)['enregistrement']), (200, False))
        status, _, body = call('POST', '/api/cube-bench/start', {'geste': 'tape'})
        self.assertEqual((status, json.loads(body)['error']), (400, 'Robot non connecté.'))
        session.client, session.phase = FakeRobot(), 'connected'
        session.state_at = time.monotonic()
        session.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 1}}
        self.assertEqual(call('POST', '/api/cube-bench/start', {'geste': 'tape'}, 'https://example.com')[0], 403)
        self.assertFalse(session.bench.recording)
        status, _, body = call('POST', '/api/cube-bench/start', {'geste': 'tape', 'personne': 'A'})
        self.assertEqual((status, json.loads(body)), (200, {'numero': 1}))
        self.assertTrue(json.loads(call('GET', '/api/cube-bench')[2])['enregistrement'])
        status, _, body = call('POST', '/api/cube-bench/stop', {})
        self.assertEqual((status, json.loads(body)['seance']['total_essais']), (200, 1))
        status, disposition, body = call('GET', '/api/cube-bench/export')
        self.assertEqual(status, 200)
        self.assertRegex(disposition, r'^attachment; filename="banc-cubes-[0-9a-f-]+\.json"$')
        self.assertEqual(json.loads(body)['essais'][0]['personne'], 'A')
        self.assertEqual(json.loads(call('POST', '/api/cube-bench/reject', {})[2]), {'numero': 1})
        self.assertEqual(call('POST', '/api/cube-bench/reject', {})[0], 400)
        status, _, body = call('POST', '/api/cube-bench/new', {})
        self.assertEqual((status, json.loads(body)['seance']['total_essais']), (200, 0))

    def test_other_origin_and_host_rejected(self):
        self.assertEqual(self.request(f'127.0.0.1:{self.port}', 'https://example.com'), 403)
        self.assertEqual(self.request('example.com'), 403)
        self.assertEqual(self.robot.actions, [])

    def test_self_contained_interface_assets_are_served(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        for path in ('/', '/settings', '/settings.js', '/app.js', '/studio.js', '/brand.js', '/bench.js', '/style.css', '/console-mark.svg',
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
        self.assertEqual(len(catalog['animations']), 10)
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

    def json_request(self, method, path, data=None, origin=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        headers = {'Content-Type': 'application/json'}
        if origin: headers['Origin'] = origin
        c.request(method, path, json.dumps(data) if data is not None else None, headers)
        response = c.getresponse()
        result = response.status, json.loads(response.read())
        c.close()
        return result

    def test_llm_configuration_is_same_origin_and_masks_key(self):
        data = {'provider': 'api', 'base_url': 'http://localhost:1234/v1', 'model': 'test', 'api_key': 'secret-test'}
        code, _ = self.json_request('POST', '/api/llm', data, 'https://example.com')
        self.assertEqual(code, 403)
        self.assertFalse(self.planner.path.exists())
        code, result = self.json_request('POST', '/api/llm', data)
        self.assertEqual(code, 200)
        self.assertTrue(result['available'])
        self.assertNotIn('secret-test', json.dumps(result))
        code, result = self.json_request('GET', '/api/llm')
        self.assertEqual(code, 200)
        self.assertNotIn('secret-test', json.dumps(result))

    def test_studio_run_validates_then_dispatches_and_stop_cancels_planning(self):
        from test_llm import document
        self.planner.configure({'provider': 'api', 'base_url': 'http://localhost:1234/v1', 'model': 'test'})
        self.robot.status = lambda: {'phase': 'connected'}
        with patch.object(self.planner, '_api', return_value=json.dumps(document())):
            code, result = self.json_request('POST', '/api/studio/run', {'text': 'Avance et dis coucou'})
        self.assertEqual(code, 200)
        self.assertEqual(result['program'], document())
        self.assertEqual(self.robot.actions[-1][0], 'program_start')
        with patch.object(self.planner, 'cancel') as cancel:
            code, _ = self.json_request('POST', '/api/command/stop', {})
            self.assertEqual(code, 200)
            cancel.assert_called_once()

    def test_studio_rejects_foreign_origin_and_invalid_plan_without_commands(self):
        self.planner.configure({'provider': 'api', 'base_url': 'http://localhost:1234/v1', 'model': 'test'})
        self.robot.status = lambda: {'phase': 'connected'}
        with patch.object(self.planner, '_api', return_value='bad reply') as api:
            code, _ = self.json_request('POST', '/api/studio/run', {'text': 'Avance'}, 'https://evil.example')
            self.assertEqual(code, 403)
            api.assert_not_called()
            code, result = self.json_request('POST', '/api/studio/run', {'text': 'Avance'})
            self.assertEqual(code, 400)
            self.assertIn('JSON', result['error'])
        self.assertEqual(self.robot.actions, [])

    def test_connection_settings_mask_secrets_and_do_not_activate_wifi(self):
        config = {'robot_ip': '172.31.1.2', 'wifi_ssid': 'Cozmo_TEST', 'wifi_password': 'test-password'}
        with patch.object(self.settings, 'connect_wifi') as connect:
            code, _ = self.json_request('POST', '/api/settings', config, 'https://evil.example')
            self.assertEqual(code, 403)
            self.assertFalse(self.settings.path.exists())
            code, result = self.json_request('POST', '/api/settings', config)
            self.assertEqual(code, 200)
            self.assertNotIn('test-password', json.dumps(result))
            self.assertTrue(result['has_wifi_password'])
            connect.assert_not_called()
        code, result = self.json_request('GET', '/api/settings')
        self.assertEqual(code, 200)
        self.assertEqual(result['robot_ip'], '172.31.1.2')
        self.assertNotIn('test-password', json.dumps(result))
        code, _ = self.json_request('POST', '/api/connect', {})
        self.assertEqual(code, 200)
        self.assertEqual(self.robot.actions[-1], ('connect', '172.31.1.2'))

    def test_wifi_requires_explicit_same_origin_request_and_disconnected_robot(self):
        with patch.object(self.settings, 'connect_wifi', return_value={'wifi': {'state': 'connecting'}}) as connect:
            code, _ = self.json_request('POST', '/api/settings/wifi/connect', {}, 'https://evil.example')
            self.assertEqual(code, 403)
            self.robot.status = lambda: {'phase': 'connected'}
            code, result = self.json_request('POST', '/api/settings/wifi/connect', {})
            self.assertEqual(code, 400)
            self.assertIn('Déconnecte', result['error'])
            connect.assert_not_called()
            self.robot.status = lambda: {'phase': 'disconnected'}
            code, result = self.json_request('POST', '/api/settings/wifi/connect', {})
            self.assertEqual(code, 200)
            self.assertEqual(result['wifi']['state'], 'connecting')
            connect.assert_called_once()

    def test_connection_settings_update_automatic_reconnection(self):
        from cozmonaute.autoconnect import AutoConnector
        auto = AutoConnector(self.robot)
        self.server.RequestHandlerClass = make_handler(self.robot, auto=auto, planner=self.planner, settings=self.settings)
        code, _ = self.json_request('POST', '/api/settings', {'robot_ip': '172.31.1.9'})
        self.assertEqual(code, 200)
        self.assertEqual(auto.ip, '172.31.1.9')

    def test_wifi_temporarily_pauses_autoconnect_and_preserves_manual_pause(self):
        from cozmonaute.autoconnect import AutoConnector
        auto = AutoConnector(self.robot)
        self.server.RequestHandlerClass = make_handler(self.robot, auto=auto, planner=self.planner, settings=self.settings)
        callbacks = []
        def connect(on_finish=None):
            self.assertTrue(auto.paused)
            callbacks.append(on_finish)
            return self.settings.snapshot()
        with patch.object(self.settings, 'connect_wifi', side_effect=connect):
            code, _ = self.json_request('POST', '/api/settings/wifi/connect', {})
            self.assertEqual(code, 200)
            self.assertTrue(auto.paused)
            callbacks[-1]()
            self.assertFalse(auto.paused)
            auto.user_disconnected()
            code, _ = self.json_request('POST', '/api/settings/wifi/connect', {})
            self.assertEqual(code, 200)
            self.assertIsNone(callbacks[-1])
            self.assertTrue(auto.paused)

    def test_wifi_network_list_is_read_only_and_checks_host(self):
        listing = {'available': True, 'networks': [{'ssid': 'Cozmo_TEST', 'active': True, 'signal': 85}], 'error': None}
        with patch.object(self.settings, 'wifi_networks', return_value=listing) as networks:
            code, result = self.json_request('GET', '/api/settings/wifi/networks')
            self.assertEqual(code, 200)
            self.assertEqual(result, listing)
            networks.assert_called_once()
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
            c.request('GET', '/api/settings/wifi/networks', headers={'Host': 'example.com'})
            response = c.getresponse()
            self.assertEqual(response.status, 403)
            response.read(); c.close()
            networks.assert_called_once()
        self.assertEqual(self.robot.actions, [])
        self.assertFalse(self.settings.path.exists())

    def test_manual_http_connection_and_disconnection_coordinate_autoconnect(self):
        from cozmonaute.autoconnect import AutoConnector
        auto = AutoConnector(self.robot)
        auto.user_disconnected()
        self.server.RequestHandlerClass = make_handler(self.robot, auto=auto, planner=self.planner, settings=self.settings)
        code, _ = self.json_request('POST', '/api/connect', {})
        self.assertEqual(code, 200)
        self.assertFalse(auto.paused)
        self.assertEqual(self.robot.actions[-1], ('connect', '172.31.1.1'))
        with patch.object(self.robot, 'disconnect', create=True) as disconnect:
            code, _ = self.json_request('POST', '/api/disconnect', {})
            self.assertEqual(code, 200)
            disconnect.assert_called_once()
        self.assertTrue(auto.paused)

    def test_simultaneous_http_connect_requests_succeed_with_a_single_client_worker(self):
        from concurrent.futures import ThreadPoolExecutor
        from cozmonaute.robot import RobotSession
        session = RobotSession(); session.closed.set(); session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        self.server.RequestHandlerClass = make_handler(session, planner=self.planner, settings=self.settings)
        with patch.object(session, '_connect') as worker, ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(self.json_request, 'POST', '/api/connect', {}) for _ in range(2)]
            self.assertEqual([request.result()[0] for request in requests], [200, 200])
        worker.assert_called_once()
        self.assertEqual(session.phase, 'connecting')

if __name__ == '__main__': unittest.main()


class CreationHttpTests(unittest.TestCase):
    def setUp(self):
        from tests.test_media import fake_library
        self.tmp = tempfile.TemporaryDirectory()
        self.robot = Robot()
        self.robot.media = fake_library(self.tmp.name, Path(self.tmp.name) / 'creations')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.robot))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request(method, path, body=None if body is None else json.dumps(body),
                  headers={'Content-Type': 'application/json'})
        r = c.getresponse(); data = r.read(); headers = dict(r.getheaders()); c.close()
        return r.status, headers, data

    def save(self, document):
        return self.call('POST', '/api/creations', document)

    def test_save_list_catalog_delete(self):
        from tests.test_media import ANIMATION, SOUND
        self.assertEqual(json.loads(self.call('GET', '/api/creations')[2]), {'sounds': [], 'animations': []})
        self.assertEqual(self.save(SOUND)[0], 200)
        self.assertEqual(self.save({**SOUND, 'name': 'evt', 'variants': [{'event': 'Play__Fixture'}]})[0], 200)
        status, _, data = self.save(ANIMATION)
        self.assertEqual((status, json.loads(data)), (200, {'saved': 'combo'}))
        listed = json.loads(self.call('GET', '/api/creations')[2])
        self.assertEqual([d['name'] for d in listed['animations']], ['combo'])
        catalog = json.loads(self.call('GET', '/api/catalog')[2])
        self.assertIn('mine:combo', [a['id'] for a in catalog['animations'] if a['group'] == 'Mes créations'])
        self.assertIn('mine:hello', [v['id'] for v in catalog['voices'] if v['group'] == 'Mes créations'])
        self.assertEqual(json.loads(self.call('POST', '/api/creations/delete', {'kind': 'animation', 'name': 'combo'})[2]), {'deleted': True})
        self.assertEqual(json.loads(self.call('POST', '/api/creations/delete', {'kind': 'animation', 'name': 'combo'})[2]), {'deleted': False})

    def test_invalid_documents_are_refused(self):
        from tests.test_media import SOUND
        status, _, data = self.save({**SOUND, 'variants': [{'media': 'nope'}]})
        self.assertEqual(status, 400)
        self.assertIn('error', json.loads(data))
        self.assertEqual(self.save({**SOUND, 'name': 'Bad Name'})[0], 400)
        self.assertEqual(self.call('POST', '/api/creations/delete', {'kind': 'other', 'name': 'x'})[0], 400)
        big = {**SOUND, 'label': 'x' * 70000}
        self.assertEqual(self.save(big)[0], 400)

    def test_downloads(self):
        from tests.test_media import ANIMATION, SOUND
        self.save(SOUND); self.save({**SOUND, 'name': 'evt', 'variants': [{'event': 'Play__Fixture'}]}); self.save(ANIMATION)
        status, headers, data = self.call('GET', '/api/creations/animation/combo.bin')
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Disposition'], 'attachment; filename="combo.bin"')
        self.assertEqual(headers['Content-Type'], 'application/octet-stream')
        import io
        from pycozmo.anim_encoder import AnimClips
        self.assertEqual(AnimClips.from_fb_stream(io.BytesIO(data)).clips[0].name, 'combo')
        status, headers, data = self.call('GET', '/api/creations/sound/hello.wav')
        self.assertEqual((status, headers['Content-Type']), (200, 'audio/wav'))
        self.assertEqual(data[:4], b'RIFF')
        self.assertEqual(self.call('GET', '/api/creations/animation/combo.wav')[0], 200)

    def test_download_errors(self):
        from tests.test_media import SOUND
        self.save(SOUND)
        for path, code in (('/api/creations/sound/missing.wav', 404), ('/api/creations/sound/hello.bin', 400),
                           ('/api/creations/other/hello.wav', 400), ('/api/creations/sound/Hello.wav', 400),
                           ('/api/creations/sound/hello.mp3', 400), ('/api/creations/sound/..%2Fx.wav', 400),
                           ('/api/creations/sound/hello', 400)):
            self.assertEqual(self.call('GET', path)[0], code, path)
