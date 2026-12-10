import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import patch

from cozmonaute import i18n
from cozmonaute.llm import SequencePlanner, cli_environment, parse_plan
from cozmonaute.programs import compile_program


def document(steps=None):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Coucou',
            'steps': steps or [{'op': 'drive', 'left': 20, 'right': 20, 'ms': 500},
                               {'op': 'drive', 'left': -20, 'right': 20, 'ms': 500},
                               {'op': 'search_face', 'ms': 8000},
                               {'op': 'speech', 'text': 'Coucou ça va ?'}]}


class PlannerTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language('en')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'llm.json'
        self.planner = SequencePlanner(self.path)
        self.commands = []
        self.robot = SimpleNamespace(status=lambda: {'phase': 'connected'},
                                     command=lambda action, data: self.commands.append((action, data)),
                                     media=SimpleNamespace(speech_available=lambda: True))

    def configured(self):
        return self.planner.configure({'provider': 'api', 'base_url': 'http://localhost:1234/v1',
                                      'model': 'local-test', 'api_key': 'secret-test'})

    def test_proposal_can_be_prepared_offline_without_robot_commands(self):
        self.configured()
        self.robot.status = lambda: {'phase': 'disconnected'}
        with patch.object(self.planner, '_api', return_value=json.dumps(document())) as api:
            result = self.planner.run(self.robot, {'text': 'Dis bonjour'}, launch=False)
        self.assertEqual(result['program'], document())
        self.assertEqual(self.commands, [])
        self.assertNotIn('image', api.call_args.args[1])

    def test_request_context_selects_the_interface_language(self):
        self.configured()
        for code in ('en', 'fr'):
            with self.subTest(language=code):
                i18n.set_language(code)
                with patch.object(self.planner, '_api', return_value=json.dumps(document())) as api:
                    self.planner.run(self.robot, {'text': 'A short greeting'}, launch=False)
                prompt = api.call_args.args[1]
                context = json.loads(prompt.split('\nRequest context: ', 1)[1].split('\nUser request: ', 1)[0])
                self.assertEqual(context['interface_language'], code)
                self.assertTrue(context['capabilities']['speech_available'])
                self.assertIn('Use the interface', prompt)
                self.assertEqual(self.commands, [])

    def test_memory_episode_has_french_label_and_loss_phrase(self):
        i18n.set_language('fr')
        from cozmonaute.episodes import _GAMES, _LOSS_PHRASES
        self.assertEqual(i18n._(_GAMES['memoire_cubes']), 'Mémoire')
        self.assertEqual(i18n._(_LOSS_PHRASES['memoire_cubes']), 'à la Mémoire')

    def test_brain_memory_game_labels_are_bidirectional(self):
        import random
        from cozmonaute.brain import CompanionBrain, Observation
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.play_wish = True
        actions = brain.step(Observation(now=1, link_ok=True, face=True,
            people=(('Alice', 4, 'Mémoire'),), known_people=1, unlocked_games=('memoire_cubes',)))
        self.assertIn(('react', 'face_known_replay', {'nom': 'Alice', 'jeu': 'Mémoire'}), actions)

    def test_cube_connection_details_only_log_changes_or_diagnostics(self):
        from unittest.mock import Mock
        from cozmonaute.robot import RobotSession
        from pycozmo.protocol_encoder import ObjectConnectionState
        session = RobotSession()
        session.closed.set()
        session.watchdog.join(1)
        self.addCleanup(session.close)
        client = SimpleNamespace(conn=object())
        session.client = client
        session._event = Mock()
        session._cube_gesture_stream_tick = Mock()
        session._cube_light = Mock()
        session._discover_cube = Mock()
        def report(factory=10, connected=True):
            session._on_cube_connection(client.conn, ObjectConnectionState(
                object_id=1, factory_id=factory, object_type=1, connected=connected))
        def details():
            return [call for call in session._event.call_args_list if call.kwargs.get('category') == 'cubes.multi']
        report()
        self.assertEqual(len(details()), 1)
        report()
        self.assertEqual(len(details()), 1)
        report(factory=99, connected=False)
        self.assertEqual(len(details()), 1, 'a stale disconnect does not change the live slot')
        report(factory=20)
        self.assertEqual(len(details()), 2)
        self.assertIn('Cube replacement', details()[-1].args[0])
        session.cubes_multi_diagnostic = {'pending': None}
        report(factory=20)
        self.assertEqual(len(details()), 3)
        session.cubes_multi_diagnostic = None
        session.client = None

    def test_example_compiles_and_identifies_face_and_motion_requirements(self):
        _, plan = parse_plan(json.dumps(document()))
        self.assertTrue(plan.drives)
        self.assertTrue(plan.face_required)
        self.assertFalse(plan.cube_required)

    def test_invalid_model_output_never_dispatches(self):
        self.configured()
        for reply in ('not json', json.dumps(document([{'op': 'shell', 'command': 'bad'}])),
                      json.dumps(document([{'op': 'drive', 'left': 80, 'right': 0, 'ms': 300}])),
                      json.dumps(document([{'op': 'speech', 'text': 'x' * 141}])),
                      json.dumps({'error': 'Cette action n’est pas disponible.'}),
                      json.dumps(document([{'op': 'wait', 'ms': 10000}] * 6))):
            with self.subTest(reply=reply), patch.object(self.planner, '_api', return_value=reply):
                with self.assertRaises(ValueError): self.planner.run(self.robot, {'text': 'Fais ceci'})
        self.assertEqual(self.commands, [])
        self.assertFalse(self.planner.running)

    def test_configuration_persists_privately_and_never_returns_key(self):
        result = self.configured()
        self.assertTrue(result['has_api_key'])
        self.assertNotIn('secret-test', json.dumps(result))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(SequencePlanner(self.path).config['api_key'], 'secret-test')
        self.planner.configure({'model': 'another'})
        self.assertEqual(self.planner.config['api_key'], 'secret-test')
        self.planner.configure({'api_key': ''})
        self.assertFalse(self.planner.snapshot()['has_api_key'])

    def test_configuration_rejects_remote_http_credentials_and_bad_types(self):
        for data in ({'provider': 'unknown'}, {'provider': True},
                     {'base_url': 'https://user:password@example.org/v1'},
                     {'base_url': 'http://example.org/v1'}, {'base_url': 'file:///tmp/model'},
                     {'base_url': 'https://example.org:bad/v1'}, {'api_key': 'bad\nheader'}):
            with self.subTest(data=data), self.assertRaises(ValueError): self.planner.configure(data)
        self.assertFalse(self.path.exists())

    def test_auto_detection_and_explicit_unavailable_provider(self):
        with patch('cozmonaute.llm.shutil.which', side_effect=lambda name: '/bin/' + name if name == 'codex' else None):
            self.assertEqual(self.planner.snapshot()['selected'], 'codex')
            self.planner.configure({'provider': 'claude'})
            self.assertFalse(self.planner.snapshot()['available'])
        with patch('cozmonaute.llm.shutil.which', return_value=None):
            self.planner.configure({'provider': 'auto'})
            self.assertFalse(self.planner.snapshot()['available'])
            self.configured()
            self.assertEqual(self.planner.snapshot()['selected'], 'api')

    def test_validated_request_uses_robot_program_boundary(self):
        self.configured()
        with patch.object(self.planner, '_api', return_value=json.dumps(document())) as api:
            result = self.planner.run(self.robot, {'text': 'Avance puis dis coucou', 'object_id': 7})
        self.assertEqual(self.commands, [('program_start', {'program': document(), 'object_id': 7})])
        self.assertTrue(result['summary']['drives'])
        self.assertNotIn('secret-test', api.call_args.args[1])

    def test_cancellation_discards_late_reply_and_does_not_clobber_new_request(self):
        self.configured()
        started, release = threading.Event(), threading.Event()
        errors = []
        def delayed(*_args):
            started.set(); release.wait(3)
            return json.dumps(document())
        def run():
            try: self.planner.run(self.robot, {'text': 'Avance'})
            except ValueError as exc: errors.append(str(exc))
        with patch.object(self.planner, '_api', side_effect=delayed):
            worker = threading.Thread(target=run)
            worker.start(); self.assertTrue(started.wait(2))
            with self.assertRaisesRegex(ValueError, 'already being analyzed'): self.planner.run(self.robot, {'text': 'Autre'})
            self.planner.cancel()
            self.assertFalse(self.planner.running)
            # A second generation may start while the cancelled network request drains.
            second = threading.Event()
            self.planner.cancelled = second; self.planner.running = True
            release.set(); worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertTrue(self.planner.running)
            self.assertIs(self.planner.cancelled, second)
        self.assertEqual(self.commands, [])
        self.assertIn('cancelled', errors[0])

    def test_offline_and_unavailable_do_not_contact_llm(self):
        self.configured()
        self.robot.status = lambda: {'phase': 'disconnected'}
        with patch.object(self.planner, '_api') as api:
            with self.assertRaisesRegex(ValueError, 'Connect Cozmo'): self.planner.run(self.robot, {'text': 'Avance'})
            api.assert_not_called()

    def test_api_request_and_response_for_both_protocols(self):
        config = {'base_url': 'https://example.test/v1', 'model': 'test', 'api_key': 'secret-test'}
        for protocol, reply in (('openai', {'choices': [{'message': {'content': json.dumps(document())}}]}),
                                ('anthropic', {'content': [{'type': 'text', 'text': json.dumps(document())}]})):
            with self.subTest(protocol=protocol), patch('cozmonaute.llm.build_opener') as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.read.return_value = json.dumps(reply).encode()
                result = self.planner._api({**config, 'api_type': protocol}, 'prompt')
                self.assertEqual(json.loads(result), document())
                request = opener.return_value.open.call_args.args[0]
                self.assertTrue(request.full_url.endswith('/messages' if protocol == 'anthropic' else '/chat/completions'))
                self.assertEqual(json.loads(request.data)['model'], 'test')
                self.assertNotIn('secret-test', request.data.decode())

    def test_cli_protocols_use_stdin_and_isolated_directory(self):
        for provider in ('claude', 'codex'):
            executable = Path(self.tmp.name) / provider
            executable.write_text('#!/usr/bin/env python3\nimport json, sys\nfrom pathlib import Path\n'
                'prompt = sys.stdin.read()\nassert "Demande utilisateur" in prompt\n'
                'assert not (Path.cwd() / "cozmonaute").exists()\n'
                f'answer = {json.dumps(document())!r}\n'
                'if "-o" in sys.argv: Path(sys.argv[sys.argv.index("-o")+1]).write_text(answer)\n'
                'else: print(json.dumps({"result":answer}))\n')
            executable.chmod(0o700)
            with self.subTest(provider=provider), patch('cozmonaute.llm.shutil.which', return_value=str(executable)):
                result = self.planner._cli(provider, 'Demande utilisateur : "Avance"', threading.Event())
                self.assertEqual(json.loads(result), document())


class CliEnvironmentTests(unittest.TestCase):
    SHARED = ('HOME', 'PATH', 'USER', 'LOGNAME', 'SHELL', 'TERM', 'TMPDIR', 'LANG', 'LANGUAGE', 'LC_ALL', 'LC_CTYPE',
              'XDG_CONFIG_HOME', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy',
              'no_proxy', 'all_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'NODE_EXTRA_CA_CERTS', 'SYSTEMROOT',
              'APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'PATHEXT', 'COMSPEC', 'TEMP', 'TMP')
    OWN = {'claude': ('ANTHROPIC_API_KEY', 'CLAUDE_CONFIG_DIR'), 'codex': ('OPENAI_API_KEY', 'CODEX_HOME')}
    PRIVATE = ('AWS_SECRET_ACCESS_KEY', 'GITHUB_TOKEN', 'COZMO_RESOURCES', 'SSH_AUTH_SOCK', 'LD_PRELOAD', 'HOMEPAGE')

    def test_only_allowed_variables_and_the_providers_own_are_passed(self):
        every = self.SHARED + self.PRIVATE + self.OWN['claude'] + self.OWN['codex']
        with patch.dict(os.environ, {name: 'value' for name in every}, clear=True):
            for provider, own in self.OWN.items():
                with self.subTest(provider=provider):
                    self.assertEqual(set(cli_environment(provider)), set(self.SHARED + own))

    def test_cloud_credentials_pass_only_when_claude_is_configured_for_that_cloud(self):
        base = {'AWS_SECRET_ACCESS_KEY': 'x', 'GOOGLE_APPLICATION_CREDENTIALS': 'y'}
        with patch.dict(os.environ, base, clear=True):
            self.assertEqual(cli_environment('claude'), {})
        with patch.dict(os.environ, {**base, 'CLAUDE_CODE_USE_BEDROCK': '1'}, clear=True):
            self.assertIn('AWS_SECRET_ACCESS_KEY', cli_environment('claude'))
            self.assertNotIn('GOOGLE_APPLICATION_CREDENTIALS', cli_environment('claude'))
            self.assertNotIn('AWS_SECRET_ACCESS_KEY', cli_environment('codex'))

    def test_the_launched_process_does_not_inherit_other_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / 'claude'
            executable.write_text('#!/usr/bin/env python3\nimport json, os, sys\nsys.stdin.read()\n'
                                  'print(json.dumps({"result": json.dumps(sorted(os.environ))}))\n')
            executable.chmod(0o700)
            with patch.dict(os.environ, {'GITHUB_TOKEN': 'x', 'OPENAI_API_KEY': 'x', 'ANTHROPIC_API_KEY': 'x'}), \
                    patch('cozmonaute.llm.shutil.which', return_value=str(executable)):
                seen = json.loads(SequencePlanner._cli('claude', 'prompt', threading.Event()))
        self.assertIn('ANTHROPIC_API_KEY', seen)
        self.assertNotIn('GITHUB_TOKEN', seen)
        self.assertNotIn('OPENAI_API_KEY', seen)


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_plan_errors_keep_their_french_wording(self):
        with self.assertRaisesRegex(ValueError, 'Réponse LLM vide ou trop volumineuse'):
            parse_plan(None)
        with self.assertRaisesRegex(ValueError, 'Reformule la demande'):
            parse_plan('pas du JSON')

    def test_configuration_errors_keep_their_french_wording(self):
        with self.assertRaisesRegex(ValueError, 'Moteur LLM inconnu'):
            SequencePlanner.validate_config({'provider': 'inconnu'})


if __name__ == '__main__': unittest.main()
