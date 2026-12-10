import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import patch

from cozmonaute import i18n
from cozmonaute.settings import ConnectionSettings
from cozmonaute.autoconnect import AutoConnector


class ConnectionSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'connection.json'
        self.settings = ConnectionSettings(self.path)

    def save(self, **values):
        return self.settings.save({'robot_ip': '172.31.1.2', 'wifi_ssid': 'Cozmo_TEST',
                                   'wifi_password': 'test-password', **values})

    def test_save_is_private_persistent_masks_password_and_does_not_change_network(self):
        with patch('cozmonaute.settings.subprocess.run') as run:
            result = self.save()
            run.assert_not_called()
        self.assertNotIn('test-password', json.dumps(result))
        self.assertTrue(result['has_wifi_password'])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        restored = ConnectionSettings(self.path)
        self.assertEqual(restored.robot_ip, '172.31.1.2')
        self.assertEqual(restored.config['wifi_password'], 'test-password')
        self.assertEqual(ConnectionSettings(self.path, robot_ip='172.31.1.9').robot_ip, '172.31.1.9')

    def test_blank_password_is_preserved_or_explicitly_cleared(self):
        self.save()
        self.settings.save({'robot_ip': '172.31.1.3'})
        self.assertTrue(self.settings.snapshot()['has_wifi_password'])
        self.settings.save({'wifi_password': ''})
        self.assertFalse(self.settings.snapshot()['has_wifi_password'])

    def test_changing_network_never_reuses_old_password(self):
        self.save()
        result = self.settings.save({'wifi_ssid': 'Cozmo_OTHER'})
        self.assertFalse(result['has_wifi_password'])

    def test_invalid_ip_network_and_credentials_are_rejected_without_writes(self):
        for config in ({'robot_ip': 'example.org'}, {'robot_ip': '127.0.0.1; bad'},
                       {'robot_ip': False}, {'wifi_ssid': 'a' * 33}, {'wifi_ssid': 'é' * 17},
                       {'wifi_ssid': 'bad\nnetwork'}, {'wifi_password': 'short'},
                       {'wifi_password': 'a' * 65}, {'wifi_password': 'bad\npassword'}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                self.settings.save(config)
        self.assertFalse(self.path.exists())

    def test_unavailable_network_manager_and_missing_credentials_are_actionable(self):
        with patch('cozmonaute.settings.shutil.which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'NetworkManager'): self.settings.connect_wifi()
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'):
            with self.assertRaisesRegex(ValueError, 'its password'): self.settings.connect_wifi()

    def test_wifi_activation_hides_secret_uses_private_temporary_file_and_cleans_up(self):
        self.save()
        calls = []
        secret_path = []
        callback = threading.Event()
        def nmcli(args, **kwargs):
            calls.append(args)
            self.assertNotIn('test-password', ' '.join(args))
            if 'show' in args: return SimpleNamespace(returncode=10)
            if 'passwd-file' in args:
                path = Path(args[args.index('passwd-file') + 1]); secret_path.append(path)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.read_text(), '802-11-wireless-security.psk:test-password\n')
            return SimpleNamespace(returncode=0)
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                patch('cozmonaute.settings.subprocess.run', side_effect=nmcli):
            self.settings.connect_wifi(on_finish=callback.set)
            self.settings.worker.join(3)
        self.assertTrue(callback.is_set())
        self.assertEqual(self.settings.snapshot()['wifi']['state'], 'connected')
        self.assertTrue(any('add' in args and '1500' in args for args in calls))
        self.assertFalse(secret_path[0].exists())

    def test_existing_profile_is_modified_by_uuid_not_duplicated(self):
        self.save()
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                patch('cozmonaute.settings.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
            self.settings.connect_wifi(); self.settings.worker.join(3)
        calls = [call.args[0] for call in run.call_args_list]
        self.assertTrue(any('modify' in args and 'uuid' in args for args in calls))
        self.assertFalse(any('add' in args for args in calls))

    def test_wifi_failure_never_returns_process_output_or_password(self):
        self.save()
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                patch('cozmonaute.settings.subprocess.run', return_value=SimpleNamespace(returncode=4)):
            self.settings.connect_wifi(); self.settings.worker.join(3)
        result = self.settings.snapshot()
        self.assertEqual(result['wifi']['state'], 'error')
        self.assertIn('permissions', result['wifi']['message'])
        self.assertNotIn('test-password', json.dumps(result))

    def test_save_and_duplicate_activation_are_blocked_while_connecting(self):
        self.save()
        started, release = threading.Event(), threading.Event()
        def nmcli(*args, **kwargs):
            started.set(); release.wait(3)
            return SimpleNamespace(returncode=0)
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                patch('cozmonaute.settings.subprocess.run', side_effect=nmcli):
            self.settings.connect_wifi()
            self.assertTrue(started.wait(2))
            with self.assertRaisesRegex(ValueError, 'already in progress'): self.settings.connect_wifi()
            with self.assertRaisesRegex(ValueError, 'Wait for'): self.settings.save({'robot_ip': '172.31.1.3'})
            release.set(); self.settings.worker.join(3)

    def test_corrupt_configuration_falls_back_and_can_be_repaired(self):
        self.path.write_text('invalid json')
        settings = ConnectionSettings(self.path)
        self.assertEqual(settings.robot_ip, '172.31.1.1')
        self.assertIn('unreadable', settings.snapshot()['error'])
        settings.save({'robot_ip': '172.31.1.2'})
        self.assertIsNone(settings.snapshot()['error'])

    def test_automatic_connection_uses_changed_address_on_next_attempt(self):
        calls = []
        session = SimpleNamespace(status=lambda: {'phase': 'disconnected'}, connect=calls.append)
        auto = AutoConnector(session, reachable=lambda _ip: True)
        auto.set_ip('172.31.1.2')
        auto.tick()
        self.assertEqual(calls, ['172.31.1.2'])


    def test_detected_robot_networks_are_filtered_deduplicated_and_active_first(self):
        listing = ('no:99:Home-private\nno:95:Cozmo_OTHER\nyes:70:Cozmo_CONNECTED\n'
                   'no:90:Cozmo_CONNECTED\nno:30:Cozmo_OTHER\nno:50:Cozmo_a:b\\c\n'
                   'no:bad:Cozmo_BROKEN\nmalformed\n')
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                patch('cozmonaute.settings.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=listing)) as run:
            result = self.settings.wifi_networks()
        self.assertEqual([n['ssid'] for n in result['networks']], ['Cozmo_CONNECTED', 'Cozmo_OTHER', 'Cozmo_a:b\\c'])
        self.assertTrue(result['networks'][0]['active'])
        self.assertEqual(result['networks'][0]['signal'], 90)
        self.assertNotIn('Home-private', json.dumps(result))
        args = run.call_args.args[0]
        self.assertEqual(args[-2:], ['--rescan', 'no'])
        self.assertEqual(run.call_args.kwargs['env']['LC_ALL'], 'C')
        self.assertFalse(self.path.exists())

    def test_network_detection_handles_missing_manager_failure_and_empty_results(self):
        with patch('cozmonaute.settings.shutil.which', return_value=None):
            self.assertFalse(self.settings.wifi_networks()['available'])
        for reply in (SimpleNamespace(returncode=8, stdout=''), SimpleNamespace(returncode=0, stdout='no:90:Home\n')):
            with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                    patch('cozmonaute.settings.subprocess.run', return_value=reply):
                result = self.settings.wifi_networks()
                self.assertEqual(result['networks'], [])
                self.assertEqual(bool(result['error']), reply.returncode != 0)

    def test_messages_are_translated_when_french_is_selected(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')
        with patch('cozmonaute.settings.shutil.which', return_value=None):
            self.assertIn('NetworkManager (nmcli) est absent', self.settings.wifi_networks()['error'])
        with patch('cozmonaute.settings.shutil.which', return_value='/usr/bin/nmcli'), \
                self.assertRaisesRegex(ValueError, 'mot de passe'):
            self.settings.connect_wifi()


if __name__ == '__main__': unittest.main()
