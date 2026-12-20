import json
import unittest

from cozmonaute.firmware import firmware_identity, describe_firmware, REFERENCE_SCHEMAS_2381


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






class FirmwareLanguageTests(unittest.TestCase):
    def test_messages_and_named_field_errors_switch_to_french(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('fr')
        report = describe_firmware({'version': 2381}, 2381)
        self.assertEqual(report['message'], 'Version annoncée égale à la cible du protocole.')
        self.assertEqual(firmware_identity({'version': 'bad'})['issues'][0],
                         'Champ numérique invalide\u00a0: version')
