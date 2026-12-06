"""Synthetic raw edge signals and protected departures without sockets."""
import unittest
from unittest.mock import patch

from cozmonaute.edge_sensor import ChargerEdgeSensor
from cozmonaute.robot import RobotError
from test_docking import DockingFixture


class RawRuleTests(unittest.TestCase):

    def test_threshold_continuity_missing_data_and_bounded_departure(self):
        sensor = ChargerEdgeSensor()
        sensor.update(0, 920, True, (0, 0, 1))
        for at, raw in ((.03, 0), (.1, 100), (.15, 0), (.2, None), (.25, 0), (.3, 0)):
            sensor.update(at, raw, False, (0, 0, 1))
            self.assertFalse(sensor.void)
        sensor.update(.5, 0, False)
        self.assertTrue(sensor.void)  # consecutive lows spanning a gap fail safe
        self.assertTrue(sensor.near(1, (10, 0, 1)))
        self.assertFalse(sensor.near(1, (101, 0, 1)))
        self.assertFalse(sensor.near(1, (0, 0, 2)))
        self.assertFalse(sensor.near(2.1, (0, 0, 1)))

    def test_persistent_void_with_jitter_over_100_ms_still_stops(self):
        sensor = ChargerEdgeSensor()
        for at in (0, .11):
            sensor.update(at, 0, False)
            self.assertFalse(sensor.void)
        sensor.update(.22, 0, False)
        self.assertTrue(sensor.void)


class RawEdgeSessionTests(DockingFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.session.close)
        self.session.motion.close()
        self.session.motion.clock = lambda: self.now
        self.session.brain.start(self.now)

    def receive(self, raw, flags=0x4000, x=20, dt=.03):
        self.now += dt
        self.client.place(x, 0, 0, flags)
        self.client.cliff_raw = raw
        self.session._on_state(self.client)
        self.session._edge_tick(self.now)

    def protection_flags(self):
        return [p.enable for p in self.client.conn.sent if type(p).__name__ == 'EnableStopOnCliff']

    def test_steady_zero_stops_exit_and_return_and_restores_protection(self):
        for returning in (False, True):
            self.client.place(0, 0, 0, 0x1000)
            self.client.cliff_raw = 920
            self.session.state_at = self.now
            self.session.cliff_guard_requested_at = self.now - .1
            self.session.cliff_guard_receipt.set()
            self.session._update_charger_edge(self.client, self.now)
            if returning:
                self.session.charger_home = (0, 0, 0, 1)
                self.client.place(100, 0, 0)
                self.session._start_docking(self.client, self.now)
                self.client.place(20, 0, 0)
                self.session._docking_tick(self.now)
            else:
                self.session.command('drive_off_charger', {})
            self.client.commands.clear()
            for _ in range(7):
                self.receive(0)
            result = self.session.docking_result if returning else self.session.charger_exit_result
            self.assertEqual(result['state'], 'failed')
            self.assertIn('Vide réel', result['reason'])
            self.assertEqual(self.protection_flags()[-1], True)
            self.assertIn(('stop',), self.client.commands)
            self.assertFalse(any(c[0] == 'drive' and any(c[1:]) for c in self.client.commands))

    def test_jittered_steady_zero_stops_unprotected_exit(self):
        self.session.command('drive_off_charger', {})
        self.assertFalse(self.protection_flags()[-1])
        for _ in range(3):
            self.receive(0, dt=.11)
        self.assertIsNone(self.session.charger_exit)
        self.assertIn('Vide réel', self.session.charger_exit_result['reason'])
        self.assertTrue(self.protection_flags()[-1])
        self.assertIn(('stop',), self.client.commands)

    def test_return_never_disables_firmware_protection_even_after_contact_loss(self):
        # A contact flicker puts the whole following reverse in the grace zone.
        self.receive(920, flags=0x1000, x=0)
        self.receive(920, flags=0, x=100)
        self.session.charger_home = (0, 0, 0, 1)
        self.session._start_docking(self.client, self.now)
        for x in (100, 50, 39, 20, 1):
            self.receive(153, x=x)
            self.session._docking_tick(self.now)
            self.assertIsNotNone(self.session.docking)
        self.session._finish_docking('failed', 'Essai terminé')
        self.assertNotIn(False, self.protection_flags())

    def test_stationary_contact_flicker_does_not_retreat_and_away_flag_is_immediate(self):
        self.receive(920, flags=0x1000, x=0)
        self.receive(153, x=0)
        self.receive(920, flags=0x1000, x=0)
        self.assertIsNone(self.session.cliff_retreat)
        self.assertFalse(self.session.table.edges)
        self.receive(920, flags=0, x=0)
        self.now += 3
        self.receive(920, flags=0x4000, x=200)
        self.assertIsNotNone(self.session.cliff_retreat)
        self.assertTrue(self.session.table.edges)

    def test_sustained_void_during_departure_grace_halts_activities_and_reports_once(self):
        self.receive(920, flags=0x1000, x=0)
        self.receive(920, flags=0, x=20)
        self.session.searching = self.session.search_wheels_active = True
        self.session.face_follow_until = self.now + 10
        self.session.edge_note_at = self.now  # A recent note must not hide this confirmed void.
        self.client.commands.clear()
        with patch.object(self.session, '_event') as event:
            for _ in range(5):
                self.receive(0, x=20)
            self.assertTrue(self.session.searching)  # No reaction before confirmation.
            self.session.cliff_retreat = object()  # A previous retreat must not stay frozen.
            for _ in range(5):
                self.receive(0, x=20)
            notes = [call.args[0] for call in event.call_args_list if 'Vide réel' in call.args[0]]
        self.assertEqual(notes, ['Vide réel détecté (capteur brut) : je ne bouge plus'])
        self.assertIsNone(self.session.charger_exit)
        self.assertIsNone(self.session.docking)
        self.assertIsNone(self.session.cliff_retreat)
        self.assertFalse(self.session.searching)
        self.assertEqual(self.session.face_follow_until, 0)
        self.assertEqual(self.session.drive_deadline, 0)
        self.assertIn(('stop',), self.client.commands)
        self.assertFalse(any(c[0] == 'drive' and any(c[1:]) for c in self.client.commands))
        self.assertFalse(self.session.table.edges)

    def test_missing_raw_cannot_start_or_continue_unprotected_exit(self):
        self.client.cliff_raw = None
        with self.assertRaisesRegex(RobotError, 'brut indisponible'):
            self.session.command('drive_off_charger', {})
        self.client.cliff_raw = 920
        self.session.command('drive_off_charger', {})
        self.receive(None)
        self.assertIsNone(self.session.charger_exit)
        self.assertTrue(self.protection_flags()[-1])
