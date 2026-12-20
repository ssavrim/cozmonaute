"""Moon return protection and ephemeral camera metadata, without image processing."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock



class ScreenshotServerTests(unittest.TestCase):
    def test_configured_port_and_server_address_are_used_in_the_capture_url(self):
        # Execute only the server and URL assignments, without sockets or a browser.
        tree = ast.parse((Path(__file__).resolve().parents[2] / 'scripts/screenshots.py').read_text())
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        assignments = [node for node in main.body if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id in ('server', 'url')
                               for target in node.targets)]
        server_factory = Mock(return_value=Mock(server_address=('127.0.0.1', 41777)))
        handler_factory = Mock()
        namespace = {'ThreadingHTTPServer': server_factory, 'make_handler': handler_factory,
                     'demo': object(), 'DemoPlanner': Mock(),
                     'os': Mock(environ={'COZMO_SCREENSHOT_PORT': '41000'})}
        exec(compile(ast.Module(body=assignments, type_ignores=[]), '<screenshot server>', 'exec'), namespace)
        self.assertEqual(server_factory.call_args.args[0], ('127.0.0.1', 41000))
        self.assertEqual(namespace['url'], 'http://127.0.0.1:41777/')


