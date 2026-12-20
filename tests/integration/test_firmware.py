import json
import time
from types import SimpleNamespace
import unittest

from cozmonaute.robot import RobotSession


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


