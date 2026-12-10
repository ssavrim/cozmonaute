import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from cozmonaute.__main__ import make_handler
from cozmonaute.access import AccessKey, is_this_computer
from cozmonaute.llm import SequencePlanner
from cozmonaute.settings import ConnectionSettings

PORT = 41000
PHONE = '192.168.1.50'


class Robot:
    def __init__(self):
        self.actions = []

    def status(self):
        return {'phase': 'disconnected'}

    def command(self, action, data):
        self.actions.append((action, data))


class Wire:
    def __init__(self, data):
        self.input, self.output = io.BytesIO(data), bytearray()

    def makefile(self, mode, buffering=None):
        return self.input

    def sendall(self, data):
        self.output.extend(data)


class AccessKeyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.key = AccessKey(self.directory / 'config/access-key')
        self.robot = Robot()

    def handler(self, access):
        return make_handler(self.robot, {'127.0.0.1', 'localhost', '192.168.1.41', 'elfe.local'},
                            planner=SequencePlanner(self.directory / 'llm.json'),
                            settings=ConnectionSettings(self.directory / 'connection.json'), access=access)

    def request(self, path, method='GET', client=PHONE, cookie=None, access='key'):
        body = b'{}' if method == 'POST' else b''
        host = f'192.168.1.41:{PORT}'
        lines = [f'{method} {path} HTTP/1.0', f'Host: {host}', 'Content-Type: application/json',
                 f'Content-Length: {len(body)}']
        if cookie:
            lines.append(f'Cookie: {cookie}')
        wire = Wire(('\r\n'.join(lines) + '\r\n\r\n').encode() + body)
        self.handler(self.key if access == 'key' else None)(
            wire, (client, 50000), SimpleNamespace(server_address=('0.0.0.0', PORT)))
        head, data = bytes(wire.output).split(b'\r\n\r\n', 1)
        headers = dict(line.split(': ', 1) for line in head.decode().split('\r\n')[1:])
        return int(head.split()[1]), headers, data

    def cookie(self):
        return self.key.cookie(PORT).split(';')[0]

    def test_the_key_is_private_and_stays_the_same(self):
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(self.key.path.stat().st_mode), 0o600)
        self.assertEqual(AccessKey(self.key.path).value, self.key.value)
        self.key.path.write_text('too short')
        self.assertNotEqual(AccessKey(self.key.path).value, 'too short')

    def test_another_device_without_the_key_gets_nothing(self):
        for path in ('/api/status', '/api/camera', '/api/memory', '/api/settings', '/api/access'):
            with self.subTest(path=path):
                code, _, data = self.request(path)
                self.assertEqual(code, 401)
                self.assertNotIn(self.key.value.encode(), data)
        for path in ('/api/command/drive', '/api/memory/erase', '/api/settings', '/api/llm'):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, 'POST')[0], 401)
        self.assertEqual(self.robot.actions, [])
        for path in ('/', '/settings', '/app.js'):
            code, headers, data = self.request(path)
            self.assertEqual(code, 401)
            self.assertIn(b'<form', data)
            self.assertNotIn(self.key.value.encode(), data)

    def test_the_link_sets_a_cookie_and_leaves_the_address_bar(self):
        code, headers, _ = self.request('/?access=' + self.key.value)
        self.assertEqual(code, 303)
        self.assertEqual(headers['Location'], '/')
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        cookie = headers['Set-Cookie'].split(';')[0]
        self.assertEqual(self.request('/api/status', cookie='other=1; ' + cookie)[0], 200)
        self.assertEqual(self.request('/api/command/stop', 'POST', cookie=cookie)[0], 200)
        self.assertEqual(self.robot.actions, [('stop', {})])

    def test_a_pasted_link_works_like_the_key(self):
        from urllib.parse import quote
        pasted = quote(self.key.link('192.168.1.41', PORT), safe='')
        self.assertEqual(self.request('/?access=' + pasted)[0], 303)

    def test_a_wrong_key_or_cookie_is_refused(self):
        code, headers, data = self.request('/?access=wrong')
        self.assertEqual(code, 401)
        self.assertNotIn('Set-Cookie', headers)
        self.assertIn(b'role="alert">This key is not correct.', data)
        for cookie in (f'cozmonaute_access_{PORT}=wrong', f'cozmonaute_access_1={self.key.value}',
                       f'cozmonaute_access_{PORT}=\xe9'):
            self.assertEqual(self.request('/api/status', cookie=cookie)[0], 401)

    def test_this_computer_needs_no_key_and_alone_sees_the_links(self):
        self.assertEqual(self.request('/api/status', client='127.0.0.1')[0], 200)
        code, _, data = self.request('/api/access', client='127.0.0.1')
        links = json.loads(data)['links']
        self.assertEqual(links[0], f'http://192.168.1.41:{PORT}/?access={self.key.value}')
        self.assertEqual(len(links), 2)
        # A device that has the key does not receive the list again.
        self.assertEqual(json.loads(self.request('/api/access', cookie=self.cookie())[2]), {'links': []})

    def test_files_needed_to_install_the_app_stay_public(self):
        self.assertEqual(self.request('/manifest.webmanifest')[0], 200)

    def test_without_a_key_everyone_is_admitted(self):
        self.assertEqual(self.request('/api/status', access=None)[0], 200)
        self.assertEqual(json.loads(self.request('/api/access', access=None)[2]), {'links': []})

    def test_loopback_addresses(self):
        for address in ('127.0.0.1', '127.0.1.1', '::1', '::ffff:127.0.0.1'):
            self.assertTrue(is_this_computer(address), address)
        for address in ('192.168.1.50', '::ffff:192.168.1.50', 'fe80::1%eth0', '0.0.0.0', 'localhost', ''):
            self.assertFalse(is_this_computer(address), address)


if __name__ == '__main__':
    unittest.main()
