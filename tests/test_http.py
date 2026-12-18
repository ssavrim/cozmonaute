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

    def test_rich_memory_keeps_natures_and_erasure_result(self):
        from cozmonaute.memory import Memoire
        from cozmonaute.robot import RobotSession
        session = RobotSession(memoire=Memoire(Path(self.resources.name) / 'memoire'))
        session.closed.set(); session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        session.memoire.open(0x1234)
        session.memoire.record('jeu_fini', subject='personne:Léa', data={'jeu': 'feu_vert', 'gagne': False})
        session.memoire.flush()
        self.robot.memory_view = session.memory_view
        self.robot.memory_erase = session.memory_erase
        code, result = self.json_request('GET', '/api/memory')
        self.assertEqual(code, 200)
        episode, reflection = result['episodes'][0], result['reflections'][0]
        self.assertEqual((episode['nature'], episode['outcome']), ('déduction', 'lost'))
        self.assertIn('started_at', episode)
        self.assertEqual(reflection['nature'], 'interprétation')
        self.assertTrue(reflection['transient'])
        self.assertNotIn('Léa', json.dumps([episode, reflection], ensure_ascii=False))
        self.assertEqual(self.json_request('POST', '/api/memory/erase', {'portee': 'tout'}, 'https://evil.example')[0], 403)
        code, result = self.json_request('POST', '/api/memory/erase', {'portee': 'tout'})
        self.assertEqual((code, result['episodes'], result['reflections']), (200, [], []))

    def test_meeting_routes_require_same_origin_and_forward_explicit_commands(self):
        state = {'enabled': False, 'paired': False, 'state': 'off', 'visual_detection': False}
        with patch.object(self.robot, 'status', return_value={'phase': 'disconnected', 'rencontre': state}):
            self.assertEqual(self.json_request('GET', '/api/meeting'), (200, state))
            self.assertEqual(self.robot.actions, [])
        commands = [('interface', {'interface': '127.0.0.1', 'port': 41080}),
                    ('settings', {'enabled': True, 'interface': '127.0.0.1', 'port': 41080,
                                  'peer_address': '127.0.0.1', 'peer_port': 41081}),
                    ('code', {}), ('pair', {'code': '123456'}), ('seen', {}),
                    ('settings', {'enabled': False})]
        for operation, data in commands:
            with self.subTest(operation=operation, data=data):
                path = '/api/meeting/' + operation
                with patch.object(self.robot, 'command', return_value=state) as command:
                    self.assertEqual(self.json_request('POST', path, data, 'https://evil.example')[0], 403)
                    command.assert_not_called()
                    self.assertEqual(self.json_request('POST', path, data), (200, state))
                    command.assert_called_once_with('rencontre_' + operation, data)
        with patch.object(self.robot, 'command') as command:
            self.assertEqual(self.json_request('POST', '/api/meeting/unknown', {})[0], 404)
            command.assert_not_called()
        from cozmonaute.peer_meeting import ProtocolError
        from cozmonaute.robot import RobotError
        for error in (ProtocolError('code_mismatch'), RobotError('Arrêt actif.')):
            with patch.object(self.robot, 'command', side_effect=error):
                self.assertEqual(self.json_request('POST', '/api/meeting/pair', {'code': '000000'}),
                                 (400, {'error': str(error)}))

    def test_cube_color_and_game_routes_forward_session_commands(self):
        routes = [('/api/cubes/color', 'cube_color', {'object_id': 7, 'color': 'blue'}),
                  *[('/api/games/start', 'game_start', {'game': game, 'object_id': 7})
                    for game in ('feu_vert', 'cache_cache', 'reveille_moi', 'suite_couleurs')],
                  ('/api/games/start', 'game_start', {'game': 'memoire_cubes'}),
                  ('/api/command/cubes_diagnostic', 'cubes_diagnostic', {'explicit': True}),
                  ('/api/command/game_play', 'game_play', {'name': 'memoire_cubes'}),
                  ('/api/games/ready', 'game_ready', {}),
                  ('/api/games/color', 'game_color', {'color': 'red'}),
                  ('/api/games/stop', 'game_stop', {})]
        for path, action, body in routes:
            with self.subTest(path=path, body=body):
                before = len(self.robot.actions)
                self.assertEqual(self.json_request('POST', path, body, 'https://evil.example')[0], 403)
                self.assertEqual(len(self.robot.actions), before)
                self.assertEqual(self.json_request('POST', path, body), (200, {'ok': True}))
                self.assertEqual(self.robot.actions[-1], (action, body))
        with patch.object(self.robot, 'command', side_effect=ValueError('Choisissez un cube connecté.')):
            code, body = self.json_request('POST', '/api/games/start', {'object_id': 999})
            self.assertEqual((code, body), (400, {'error': 'Choisissez un cube connecté.'}))
        with patch.object(self.planner, 'cancel') as cancel:
            self.json_request('POST', '/api/games/stop', {})
            cancel.assert_called_once()

    def test_voice_status_has_only_sayable_words_with_persisted_dates(self):
        from types import SimpleNamespace
        from cozmonaute.speech_development import Vocabulary, Word
        self.robot.lock = threading.RLock()
        self.robot.vocabulary = Vocabulary((Word('bonjour', exposures=3),
            Word('Léa', category='name', person_id='personne:Léa', exposures=4),
            Word('bleu', category='colour', exposures=1)))
        facts = {'voix': [{'predicat': 'vocabulaire_vocal:00000', 'valeur': {'text': 'bonjour'},
                           'cree_a': '2026-11-22T10:00:00Z'}],
                 'personne:Léa': [{'predicat': 'vocabulaire_vocal:00001', 'valeur': {'exposures': 4},
                                  'cree_a': '2026-11-25T10:00:00Z'}]}
        self.robot.memoire = SimpleNamespace(is_open=True, facts=lambda subject: facts[subject])
        voice = {'vocalisations': True, 'stade': 'prenoms', 'vocabulaire': 2,
                 'derniere_parole': {'type': 'word', 'texte': 'bonjour', 'emotion': 'joie'}}
        with patch.object(self.robot, 'status', return_value={'phase': 'connected', 'voix': voice}):
            code, result = self.json_request('GET', '/api/status')
            self.assertEqual(code, 200)
            self.assertEqual([w['texte'] for w in result['voix']['mots']], ['bonjour', 'Léa'])
            self.assertEqual(result['voix']['mots'][0]['depuis'], '2026-11-22T10:00:00Z')
            self.assertEqual(result['voix']['mots'][1]['depuis'], '2026-11-25T10:00:00Z')
            self.assertEqual(result['voix']['derniere_parole'], voice['derniere_parole'])
            self.robot.memoire.is_open = False
            self.assertIsNone(self.json_request('GET', '/api/status')[1]['voix']['mots'][0]['depuis'])
        self.assertEqual(self.json_request('POST', '/api/command/voice_settings', {'vocalisations': False})[0], 200)
        self.assertEqual(self.robot.actions[-1], ('voice_settings', {'vocalisations': False}))

    def test_status_keeps_known_skills_and_driving(self):
        facts = {'apprentissage': {'competences': [{'nom': 'corps_head', 'depuis': 12.}]},
                 'regard': {'follower': 'driving', 'target_kind': 'cube'}}
        with patch.object(self.robot, 'status', return_value={'phase': 'connected', **facts}):
            code, body = self.json_request('GET', '/api/status')
        self.assertEqual(code, 200)
        for key, value in facts.items():
            self.assertEqual(body[key], value)

    def test_hands_routes_preserve_consent_owner_and_self_check(self):
        identity = {'person': 'Léa', 'label': 'JOUER', 'consent': True}
        commands = [*(('gesture_' + suffix, dict(identity)) for suffix in
                       ('enroll_start', 'enroll_sample', 'enroll_finish', 'delete')),
                    ('sign_enroll_start', dict(identity, action='JOUER')),
                    ('sign_enroll_sample', dict(identity, self_check=True)),
                    ('sign_enroll_finish', identity),
                    ('sign_delete', identity),
                    ('sign_confirm', {'yes': True}), ('sign_confirm', {'yes': False}),
                    ('colour_learn', dict(identity, label='rouge')),
                    ('colour_delete', {'person': 'Léa', 'label': 'rouge'})]
        for action, data in commands:
            with self.subTest(action=action):
                before = len(self.robot.actions)
                path = '/api/hands/' + action
                self.assertEqual(self.json_request('POST', path, data, 'https://evil.example')[0], 403)
                self.assertEqual(len(self.robot.actions), before)
                self.assertEqual(self.json_request('POST', path, data), (200, {'ok': True}))
                self.assertEqual(self.robot.actions[-1], (action, data))
        before = len(self.robot.actions)
        self.assertEqual(self.json_request('POST', '/api/hands/drive', {})[0], 404)
        self.assertEqual(len(self.robot.actions), before)
        with patch.object(self.robot, 'command', side_effect=ValueError('Consentement nécessaire.')):
            self.assertEqual(self.json_request('POST', '/api/hands/colour_learn', {}),
                             (400, {'error': 'Consentement nécessaire.'}))

    def test_hands_status_keeps_model_reason_and_confirmation(self):
        hands = {'disponible': False, 'raison': 'Modèles absents.', 'confirmation': 'Tu as signé JOUER ?',
                 'couleurs': [{'personne': 'personne:Léa', 'nom': 'rouge', 'confiance': .4}]}
        with patch.object(self.robot, 'status', return_value={'phase': 'connected', 'mains': hands}):
            self.assertEqual(self.json_request('GET', '/api/status')[1]['mains'], hands)

    def test_hands_status_preserves_sign_owners(self):
        rows = [{'nom': 'A', 'action': 'recognize', 'personne': owner, 'type': kind}
                for owner in ('personne:Léa', 'personne:Alice') for kind in ('sign',)]
        hands = {'signes': rows}
        self.robot.lock = threading.RLock()
        self.robot.hand_templates = {
            (row['personne'], row['type'], row['nom']):
                {'owner': row['personne'], 'kind': row['type'], 'label': row['nom']} for row in rows}
        with patch.object(self.robot, 'status', return_value={'phase': 'connected', 'mains': hands}):
            self.assertEqual(self.json_request('GET', '/api/status')[1]['mains']['signes'], rows)

    def test_name_call_route_forwards_only_the_call_and_preserves_session_errors(self):
        path = '/api/command/called_by_name'
        self.assertEqual(self.json_request('POST', path, {}, 'https://evil.example')[0], 403)
        self.assertEqual(self.robot.actions, [])
        self.assertEqual(self.json_request('POST', path, {'transcript': 'private words'}), (200, {'ok': True}))
        self.assertEqual(self.robot.actions, [('called_by_name', {})])
        from cozmonaute.robot import RobotError
        with patch.object(self.robot, 'command', side_effect=RobotError('Active le mode compagnon.')):
            self.assertEqual(self.json_request('POST', path, {}), (400, {'error': 'Active le mode compagnon.'}))

    def test_gaze_status_preserves_target_and_follower(self):
        for kind, follower in [('face', 'head'), ('motion', 'eyes'),
                                ('cube', 'body'), (None, None)]:
            gaze = {'target_kind': kind, 'follower': follower, 'point': [.2, .8]}
            with self.subTest(kind=kind), patch.object(self.robot, 'status', return_value={'phase': 'connected', 'regard': gaze}):
                code, body = self.json_request('GET', '/api/status')
                self.assertEqual(code, 200)
                self.assertEqual(body['regard'], gaze)

    def test_network_access_accepts_only_declared_machine_names(self):
        from cozmonaute.__main__ import LOOPBACK_NAMES, host_name, host_port
        self.server.RequestHandlerClass = make_handler(self.robot, LOOPBACK_NAMES | {'192.0.2.10', 'demo-host'})
        for host in (f'192.0.2.10:{self.port}', f'DEMO-HOST:{self.port}', f'localhost:{self.port}'):
            self.assertEqual(self.request(host, 'http://' + host), 200, host)
        for host in (f'evil.example:{self.port}', '192.0.2.10:1', '192.0.2.10'):
            self.assertEqual(self.request(host), 403, host)
        # Same-origin rule still applies with a network address.
        self.assertEqual(self.request(f'192.0.2.10:{self.port}', 'http://evil.example'), 403)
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
        for path in ('/', '/settings', '/i18n.js', '/settings.js', '/app.js', '/studio.js', '/brand.js', '/style.css', '/console-mark.svg',
                     '/fonts/nunito.woff2', '/fonts/inter.woff2', '/icons/icon-192.png', '/icons/icon-512.png',
                     '/icons/maskable-512.png', '/icons/apple-touch-icon.png'):
            c.request('GET', path)
            response = c.getresponse()
            self.assertEqual(response.status, 200)
            self.assertGreater(len(response.read()), 100)
        for path in ('/cozmo-icon.png', '/avenir-heavy.otf', '/avenir-medium.otf', '/fonts/OFL-Inter.txt', '/bench.js'):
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
        self.assertEqual(manifest['lang'], 'en')
        self.assertEqual({icon['sizes'] for icon in manifest['icons']}, {'192x192', '512x512'})

    def test_catalog_exposes_usable_ids_and_readable_labels_without_assets(self):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        c.request('GET', '/api/catalog')
        response = c.getresponse()
        self.assertEqual(response.status, 200)
        catalog = json.loads(response.read())
        self.assertIsInstance(catalog['speech_available'], bool)
        self.assertEqual(len(catalog['animations']), 11)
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

    def test_life_commands_and_memory_rhythm(self):
        from cozmonaute.memory import Memoire, iso
        from cozmonaute.robot import RobotSession
        session = RobotSession(memoire=Memoire(Path(self.resources.name) / 'memoire'))
        session.closed.set(); session.watchdog.join(timeout=1)
        self.addCleanup(session.close)
        for name in ('memory_view', 'start_holidays', 'stop_holidays', 'praise', 'declare_maintenance', 'status'):
            setattr(self.robot, name, getattr(session, name))
        for path in ('holidays', 'praise', 'maintenance'):
            body = {'enabled': True} if path == 'holidays' else {}
            self.assertEqual(self.json_request('POST', '/api/memory/' + path, body, 'https://example.com')[0], 403)
            code, result = self.json_request('POST', '/api/memory/' + path, body)
            self.assertEqual(code, 400)
            self.assertIn('Connect Cozmo', result['error'])
        session.memoire.open(0x1234)
        session.memoire.set_life(naissance_a=iso(session.memoire.clock()))
        session.memoire.flush()
        session.life = session.memoire.life()
        session._life_tick(force=True)
        code, result = self.json_request('GET', '/api/memory')
        self.assertEqual(code, 200)
        self.assertEqual(result['rythme']['stade'], 'bebe')
        for invalid in ({}, {'enabled': 'false'}, {'enabled': 1}):
            self.assertEqual(self.json_request('POST', '/api/memory/holidays', invalid)[0], 400)
        for enabled in (True, False):
            code, result = self.json_request('POST', '/api/memory/holidays', {'enabled': enabled})
            self.assertEqual(code, 200)
            self.assertEqual(result['rythme']['vacances'], enabled)
            self.assertEqual(bool(session.memoire.life()['vacances_depuis']), enabled)
        confidence_before = session.besoins.confidence()
        code, result = self.json_request('POST', '/api/memory/praise', {})
        self.assertEqual(code, 200)
        self.assertIn('renforcement', result)
        self.assertGreater(result['renforcement'], confidence_before)
        session.besoins.needs['entretien'] = .2
        code, result = self.json_request('POST', '/api/memory/maintenance', {})
        self.assertEqual(code, 200)
        self.assertGreater(result['entretien']['valeur'], .2)
        self.assertIn('cleaning', result['entretien']['cause'])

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

    def test_studio_proposal_does_not_dispatch_and_can_launch_after_review(self):
        from test_llm import document
        self.planner.configure({'provider': 'api', 'base_url': 'http://localhost:1234/v1', 'model': 'test'})
        with patch.object(self.planner, '_api', return_value=json.dumps(document())), patch.object(self.robot, 'command') as command:
            code, result = self.json_request('POST', '/api/studio/plan', {'text': 'Dis bonjour'})
            self.assertEqual(code, 200)
            self.assertEqual(result['program'], document())
            command.assert_not_called()
            code, _ = self.json_request('POST', '/api/command/program_start', {'program': result['program']})
            self.assertEqual(code, 200)
            command.assert_called_once()
        self.assertEqual(self.json_request('POST', '/api/studio/plan', {'text': 'Bonjour'}, 'https://example.com')[0], 403)

    def test_old_cubes_and_games_urls_redirect_to_games_hash(self):
        for path in ('/cubes', '/jeux'):
            connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
            connection.request('GET', path)
            response = connection.getresponse()
            self.assertEqual(response.status, 302)
            self.assertEqual(response.getheader('Location'), '/#jeux')
            response.read()
            connection.close()

    def test_studio_assets_prefill_valid_timelines(self):
        from cozmonaute.animation_editor import parse_timeline
        for name in ('rea:bonjour', 'rea:curieux', 'rea:reveil', 'rea:sommeil'):
            code, result = self.json_request('POST', '/api/studio/asset', {'name': name})
            self.assertEqual(code, 200, result)
            self.assertTrue(parse_timeline(result).tracks['face'])
        code, result = self.json_request('POST', '/api/studio/asset', {'name': 'rea:bonjour', 'op': 'sound'})
        self.assertEqual(code, 200)
        self.assertEqual(result['tracks']['sound'][0]['sound'], 'rea:bonjour')
        self.assertEqual(result['tracks']['face'], [])
        self.assertEqual(self.json_request('POST', '/api/studio/asset', {'name': '../bad'})[0], 400)

    def test_studio_copies_never_reuse_an_existing_creation_name(self):
        code, first = self.json_request('POST', '/api/studio/asset', {'name': 'rea:bonjour'})
        self.assertEqual(code, 200, first)
        taken = {first['name']}
        original = self.robot.media.creations.get
        self.robot.media.creations.get = lambda kind, name: {} if name in taken else original(kind, name)
        code, second = self.json_request('POST', '/api/studio/asset', {'name': 'rea:bonjour'})
        self.assertEqual(code, 200, second)
        self.assertNotEqual(first['name'], second['name'])
        self.assertRegex(second['name'], r'^[a-z0-9_]{1,40}$')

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
            self.assertIn('Disconnect Cozmo', result['error'])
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
        self.assertIn('mine:combo', [a['id'] for a in catalog['animations'] if a['group'] == 'My creations'])
        self.assertIn('mine:hello', [v['id'] for v in catalog['voices'] if v['group'] == 'My creations'])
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


class EditorHttpTests(CreationHttpTests):
    """Use the real session's offline creation commands through ephemeral HTTP."""

    def setUp(self):
        super().setUp()
        from cozmonaute.robot import RobotSession
        # Keep the test's isolated media store; no robot connection is required.
        self.robot._command = lambda action, data, **kw: RobotSession._command(self.robot, action, data, **kw)
        self.robot.command = lambda action, data: self.robot._command(action, data)

    def timeline(self):
        return {'version': 2, 'kind': 'animation', 'name': 'editor', 'label': 'Salut',
                'duration_ms': 2000, 'tracks': {
                    'face': [{'at_ms': 0, 'params': {'height': .8}, 'ease': 'doux'}],
                    'head': [{'at_ms': 1000, 'angle_deg': 100, 'ease': 'élan'}],
                    'lift': [{'at_ms': 1000, 'height_mm': 200, 'ease': 'rebond'}],
                    'lights': [{'at_ms': 0, 'color': [0, 120, 80], 'ease': 'linear'}],
                    'sound': [{'at_ms': 200, 'voice': {'emotion': 'joie', 'intensity': .6, 'pitch_hz': 430}}]}}

    def test_editor_preview_save_load_and_json_download(self):
        import base64
        document = self.timeline()
        code, _, raw = self.call('POST', '/api/creations/preview', {'document': document})
        self.assertEqual(code, 200, raw)
        preview = json.loads(raw)
        self.assertGreater(len(preview['frames']), 2)
        self.assertEqual(base64.b64decode(preview['frames'][0]['image'])[:8], b'\x89PNG\r\n\x1a\n')
        self.assertTrue(any('Head' in message for message in preview['messages']))
        self.assertLessEqual(max(f['head_deg'] for f in preview['frames']), 44)
        self.assertLessEqual(max(f['lift_mm'] for f in preview['frames']), 92)
        code, _, raw = self.call('POST', '/api/creations/save', {'document': document})
        self.assertEqual(code, 200, raw)
        saved = json.loads(raw)
        self.assertEqual(saved['tracks']['head'][0]['angle_deg'], 44)
        self.assertEqual(saved['tracks']['head'][0]['ease'], 'élan')
        self.assertEqual(self.call('POST', '/api/creations/load', {'name': 'editor'})[0], 200)
        loaded = json.loads(self.call('POST', '/api/creations/load', {'name': 'editor'})[2])
        self.assertEqual(loaded, saved)
        self.assertEqual(json.loads(self.call('GET', '/api/creations/animation/editor.json')[2]), saved)
        self.assertEqual(len(json.loads(self.call('GET', '/api/creations')[2])['animations']), 1)
        self.assertEqual(self.call('POST', '/api/creations/load', {'name': 'absent'})[0], 400)
        self.assertEqual(self.call('POST', '/api/creations/load', {'name': '../x'})[0], 400)

    def test_editor_accepts_large_documents_and_bounds_all_routes(self):
        from cozmonaute.creations import MAX_DOCUMENT_BYTES
        document = self.timeline()
        document['tracks']['face'] = [{'at_ms': round(i * 1000 / 30), 'params': {'height': .5 + i / 200}, 'ease': 'doux'} for i in range(60)]
        body = {'document': document}
        self.assertGreater(len(json.dumps(body)), 4096)
        for route in ('preview', 'save'):
            self.assertEqual(self.call('POST', '/api/creations/' + route, body)[0], 200)
        from cozmonaute.sequences import face_params
        large = self.timeline()
        large['duration_ms'] = 30000
        large['tracks']['face'] = [{'at_ms': round(i * 1000 / 15),
            'parameters': [i / 1000, *face_params()[1:]], 'ease': 'doux'} for i in range(400)]
        self.assertGreater(len(json.dumps(large)), 65536)
        self.assertEqual(self.call('POST', '/api/creations/save', {'document': large})[0], 200)
        self.assertEqual(self.call('POST', '/api/creations', large)[0], 200)
        # The original save route now has the same cap as the document store.
        self.assertEqual(self.call('POST', '/api/creations', document)[0], 200)
        for route in ('preview', 'save', 'load', 'play', 'sound'):
            code, _, raw = self.call('POST', '/api/creations/' + route, {'padding': 'x' * MAX_DOCUMENT_BYTES})
            self.assertEqual(code, 400, raw)
            self.assertIn('too large', json.loads(raw)['error'])
        for route in ('preview', 'save'):
            self.assertEqual(self.call('POST', '/api/creations/' + route, {'document': {'version': 999}})[0], 400)

    def test_editor_sound_is_validated_robot_rate_wav(self):
        from io import BytesIO
        import wave
        code, headers, raw = self.call('POST', '/api/creations/sound', {'emotion': 'joie', 'intensity': .6, 'pitch_hz': 430})
        self.assertEqual(code, 200, raw)
        self.assertEqual(headers['Content-Type'], 'audio/wav')
        with wave.open(BytesIO(raw)) as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getsampwidth()), (1, 22320, 2))
            self.assertGreater(audio.getnframes(), 0)
        self.assertEqual(self.call('POST', '/api/creations/sound', {'emotion': 'inconnue'})[0], 400)

    def test_editor_routes_keep_origin_protection_and_play_error(self):
        for action in ('preview', 'load', 'save', 'play', 'sound'):
            with patch.object(self.robot, 'command') as command:
                c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
                c.request('POST', '/api/creations/' + action, '{}',
                          {'Content-Type': 'application/json', 'Origin': 'https://evil.example'})
                response = c.getresponse()
                self.assertEqual(response.status, 403)
                response.read(); c.close(); command.assert_not_called()
        from cozmonaute.robot import RobotError
        with patch.object(self.robot, 'command', side_effect=RobotError('Robot non connecté.')) as command:
            self.assertEqual(self.call('POST', '/api/creations/play', {'document': self.timeline()})[0], 400)
            command.assert_called_once_with('creation_play', {'document': self.timeline()})
