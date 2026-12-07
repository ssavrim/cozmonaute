import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from cozmonaute.firmware import firmware_identity, describe_firmware, REFERENCE_SCHEMAS_2381
from cozmonaute.robot import RobotSession


class FirmwareTests(unittest.TestCase):
    def test_reference_matches_are_not_compatibility_or_authenticity_proof(self):
        metadata = {'version': 2381, 'build': 'DEVELOPMENT', 'time': 1546972025,
                    'messageEngineToRobotHash': REFERENCE_SCHEMAS_2381['engine_to_robot'].upper(),
                    'messageRobotToEngineHash': REFERENCE_SCHEMAS_2381['robot_to_engine']}
        report = describe_firmware(json.dumps(metadata), 2381)
        self.assertEqual(report['version_relation'], 'target')
        self.assertEqual(report['schema_relation'], 'reference_match')
        self.assertFalse(report['compatibility_verified'])
        metadata['messageEngineToRobotHash'] = '0' * 32
        self.assertEqual(describe_firmware(metadata, 2381)['schema_relation'], 'different')
        self.assertEqual(describe_firmware({'version': 2381}, 2381)['schema_relation'], 'unknown')

    def test_unknown_versions_and_factory_build_remain_distinct(self):
        for version, relation in ((2200, 'older'), (2381, 'target'), (3000, 'newer')):
            self.assertEqual(describe_firmware({'version': version}, 2381)['version_relation'], relation)
        report = describe_firmware({'version': 2381, 'build': 'FACTORY'}, 2381)
        self.assertTrue(report['factory'])
        self.assertIn('Recovery', report['message'])
        self.assertEqual(describe_firmware({'version': 2381, 'messageEngineToRobotHash': '0'*32}, 3000)['schema_relation'], 'unknown')

    def test_malformed_and_nonfinite_identity_never_produces_false_version(self):
        self.assertEqual(firmware_identity(None)['state'], 'unavailable')
        for value in ('{', b'\xff', 'x' * 8193, [], 10, '[' * 1100 + '0' + ']' * 1100):
            with self.subTest(value=str(value)[:20]): self.assertEqual(firmware_identity(value)['state'], 'invalid')
        for version in (True, '2381', 2381.0, float('nan'), float('inf'), -1, 2**1000):
            self.assertIsNone(firmware_identity({'version': version})['version'])
        bad = firmware_identity({'version': 2381, 'build': 'FACTORY\nspoof', 'time': True, 'messageEngineToRobotHash': []})
        self.assertTrue(bad['issues'])
        self.assertIsNone(bad['build'])

    def test_identity_uses_allowlist_even_for_nested_or_sensitive_fields(self):
        value = firmware_identity({'version': 2381, 'wifiSig': 'PRIVATE_WIFI', 'serial': 'PRIVATE_SERIAL',
                                   'rtipSig': 'PRIVATE_RTIP', 'nested': {'name': 'PRIVATE_FACE'}})
        self.assertNotIn('PRIVATE_', json.dumps(value))






class ShareableDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession(); self.session.closed.set(); self.session.watchdog.join(timeout=1)

    def tearDown(self): self.session.close()

    def test_report_excludes_ids_images_names_paths_history_and_free_text_errors(self):
        s = self.session
        s.client = SimpleNamespace(conn=SimpleNamespace(state=3, CONNECTED=3), robot_status=0,
                                   serial_number='PRIVATE_SERIAL', robot_fw_sig={'version': 2381, 'wifiSig': 'PRIVATE_WIFI'})
        s.phase = 'connected'; s.state_at = time.monotonic(); s.image = b'PRIVATE_IMAGE'
        s.face_name = 'PRIVATE_FACE'; s.error = 'PRIVATE_PATH'; s.events.append({'message': 'PRIVATE_HISTORY'})
        s.program.reason = 'PRIVATE_PROJECT'
        report = s.diagnostics()
        self.assertTrue(report['connection']['telemetry_fresh'])
        self.assertEqual(report['firmware']['version'], 2381)
        self.assertNotIn('PRIVATE_', json.dumps(report))

    def test_disconnected_and_stale_reports_do_not_claim_fresh_telemetry(self):
        self.assertFalse(self.session.diagnostics()['connection']['telemetry_fresh'])
        self.session.client = SimpleNamespace(conn=SimpleNamespace(state=3, CONNECTED=3), robot_status=0, robot_fw_sig=[])
        self.session.phase = 'connected'; self.session.state_at = time.monotonic() - 4
        report = self.session.diagnostics()
        self.assertEqual(report['connection']['phase'], 'lost')
        self.assertFalse(report['connection']['telemetry_fresh'])
        self.assertEqual(report['firmware']['state'], 'invalid')


class FirmwareLanguageTests(unittest.TestCase):
    def test_messages_and_named_field_errors_switch_to_french(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('fr')
        report = describe_firmware({'version': 2381}, 2381)
        self.assertEqual(report['message'], 'Version annoncée égale à la cible du protocole.')
        self.assertEqual(firmware_identity({'version': 'bad'})['issues'][0],
                         'Champ numérique invalide\u00a0: version')
