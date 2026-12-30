import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cozmonaute import __main__ as console
from cozmonaute.instance_lock import InstanceAlreadyRunning, InstanceLock

ROOT = Path(__file__).resolve().parents[1]


class InstanceLockTests(unittest.TestCase):
    def setUp(self):
        # Never the real data directory: a real console may hold the real lock.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {**os.environ, 'XDG_DATA_HOME': tmp.name}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = Path(tmp.name) / 'cozmonaute' / 'instance.lock'

    def test_second_lock_is_refused_with_the_owner_info(self):
        lock = InstanceLock({'pid': 123, 'host': '127.0.0.1', 'port': 8767})
        self.addCleanup(lock.close)
        with self.assertRaises(InstanceAlreadyRunning) as caught:
            InstanceLock({'pid': 456})
        self.assertEqual(caught.exception.owner, {'pid': 123, 'host': '127.0.0.1', 'port': 8767})

    def test_unreadable_owner_info_is_empty(self):
        lock = InstanceLock({})
        self.addCleanup(lock.close)
        self.path.write_bytes(b'{not json')
        with self.assertRaises(InstanceAlreadyRunning) as caught:
            InstanceLock({})
        self.assertEqual(caught.exception.owner, {})

    def test_lock_is_free_again_after_close_and_the_file_stays(self):
        InstanceLock({'pid': 1}).close()
        self.assertTrue(self.path.exists())
        InstanceLock({'pid': 2}).close()

    @unittest.skipIf(os.name == 'nt', 'uses SIGKILL')
    def test_killed_holder_frees_the_lock(self):
        code = ('import time\n'
                'from cozmonaute.instance_lock import InstanceLock\n'
                'lock = InstanceLock({"pid": 1})\n'
                'print("held", flush=True)\n'
                'time.sleep(60)\n')
        child = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), 'held')
            with self.assertRaises(InstanceAlreadyRunning):
                InstanceLock({})
        finally:
            child.kill()
            child.wait()
            child.stdout.close()
        InstanceLock({}).close()


class MainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {'XDG_DATA_HOME': tmp.name, 'XDG_CACHE_HOME': tmp.name,
                                             'XDG_CONFIG_HOME': tmp.name, 'HOME': tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.robot = mock.Mock()
        self.session_class = mock.Mock(return_value=self.robot)
        self.connector = mock.Mock()
        self.pycozmo = mock.Mock()    # keeps the tests independent of the robot library
        self.patches = [
            mock.patch.object(console, 'RobotSession', self.session_class),
            mock.patch('cozmonaute.autoconnect.AutoConnector', return_value=self.connector),
            mock.patch('cozmonaute.memory.Memoire'),
            mock.patch('cozmonaute.progress.LocalProgress'),
            mock.patch.object(console, 'make_handler'),
            mock.patch.object(console, 'ConnectionSettings'),
            mock.patch.object(console.i18n, 'LanguagePreference'),
            mock.patch.object(console.i18n, 'set_language'),
        ]

    def run_main(self, *argv):
        with contextlib.ExitStack() as stack:
            for patch in self.patches:
                stack.enter_context(patch)
            stack.enter_context(mock.patch.dict(sys.modules, {'pycozmo': self.pycozmo}))
            stack.enter_context(mock.patch.object(sys, 'argv', ['cozmonaute', *argv]))
            err = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            try:
                console.main()
            except BaseException as exc:
                return exc, err.getvalue()
        return None, err.getvalue()

    def test_second_console_is_refused_before_pycozmo_and_the_session(self):
        lock = InstanceLock({'pid': 4242, 'host': '0.0.0.0', 'port': 8767})
        self.addCleanup(lock.close)
        self.pycozmo = None    # importing pycozmo would fail
        exc, err = self.run_main('--port', '8766')
        self.assertIsInstance(exc, SystemExit)
        self.assertEqual(exc.code, 2)
        self.assertEqual(err.strip(), 'Another Cozmonaute console is already running at 127.0.0.1:8767 (pid 4242). '
                                      'Stop it first.')
        self.session_class.assert_not_called()

    def test_bind_failure_never_starts_autoconnect_and_frees_the_lock(self):
        self.patches.append(mock.patch.object(console, 'ThreadingHTTPServer',
                                              side_effect=OSError(errno.EADDRINUSE, 'in use')))
        exc, _err = self.run_main('--auto-connect')
        self.assertEqual(exc.errno, errno.EADDRINUSE)
        self.connector.start.assert_not_called()
        self.connector.stop.assert_called_once()
        self.robot.close.assert_called_once()
        InstanceLock({}).close()

    def test_bound_port_is_recorded(self):
        server = mock.Mock(server_address=('127.0.0.1', 54321))
        seen = {}

        def serve():
            with self.assertRaises(InstanceAlreadyRunning) as caught:
                InstanceLock({})
            seen.update(caught.exception.owner)
            raise KeyboardInterrupt

        server.serve_forever.side_effect = serve
        self.patches += [mock.patch.object(console, 'ThreadingHTTPServer', return_value=server),
                         mock.patch.object(console, 'interrupt_on_signals')]
        with contextlib.redirect_stdout(io.StringIO()):
            exc, _err = self.run_main('--port', '0')
        self.assertIsNone(exc)
        self.assertEqual(seen, {'pid': os.getpid(), 'host': '127.0.0.1', 'port': 54321})
        self.robot.close.assert_called_once()
        InstanceLock({}).close()


    def test_former_resource_location_migrates_under_the_lock_unless_a_directory_is_selected(self):
        self.patches.append(mock.patch.object(console, 'ThreadingHTTPServer', side_effect=OSError(errno.EADDRINUSE, 'in use')))
        for argv, env, calls in [((), {'COZMO_RESOURCES': ''}, 1), (('--resources', '/elsewhere'), {}, 0),
                                 ((), {'COZMO_RESOURCES': '/elsewhere'}, 0)]:
            with self.subTest(argv=argv, env=env), mock.patch.dict(os.environ, env), \
                    mock.patch.object(console.resource_install, 'migrate') as migrate:
                self.run_main(*argv)
                self.assertEqual(migrate.call_count, calls)
            os.environ.pop('COZMO_RESOURCES', None)


if __name__ == '__main__':
    unittest.main()
