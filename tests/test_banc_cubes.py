"""The measurement bench of the cube signals: recording, bounds, files and the session around it."""
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from pycozmo import protocol_encoder as pe

from cozmonaute import banc_cubes
from cozmonaute.banc_cubes import BenchError, CubeBench, fields, read_session
from cozmonaute.robot import RobotError, RobotSession
from test_robot import FakeRobot, place

CUBE = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 0xabc}}


class Clock:
    def __init__(self): self.now = 100.0
    def __call__(self): return self.now


def packets(object_id=1):
    return [pe.ObjectMoved(timestamp=10, object_id=object_id, active_accel_x=1.5, active_accel_y=-.5,
                           active_accel_z=.25, axis_of_accel=5),
            pe.ObjectAccel(timestamp=40, object_id=object_id, accel_x=3.0, accel_y=4.0, accel_z=0.0),
            pe.ObjectAccel(timestamp=70, object_id=object_id, accel_x=0.0, accel_y=0.0, accel_z=1.0),
            pe.ObjectUpAxisChanged(timestamp=80, object_id=object_id, axis=2),
            pe.ObjectTapped(timestamp=90, object_id=object_id, num_taps=2, tap_time=4, tap_neg=-12, tap_pos=30),
            pe.ObjectTapFiltered(timestamp=91, object_id=object_id, time=4, intensity=55),
            pe.ObjectStoppedMoving(timestamp=120, object_id=object_id)]


class BenchTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.clock = Clock()
        self.bench = CubeBench(Path(self.folder.name) / 'bancs', clock=self.clock, wall=lambda: 1_790_000_000.0)

    def test_fields_of_every_cube_message_are_kept_by_name(self):
        moved, accel, _, axis, tapped, filtered, stopped = packets()
        self.assertEqual(fields(moved), {'timestamp': 10, 'object_id': 1, 'active_accel_x': 1.5,
                                         'active_accel_y': -.5, 'active_accel_z': .25, 'axis_of_accel': 'ZPositive'})
        self.assertEqual(fields(axis)['axis'], 'YNegative')
        self.assertEqual(fields(tapped), {'timestamp': 90, 'object_id': 1, 'num_taps': 2, 'tap_time': 4,
                                          'tap_neg': -12, 'tap_pos': 30})
        self.assertEqual(fields(filtered)['intensity'], 55)
        self.assertEqual(fields(stopped), {'timestamp': 120, 'object_id': 1})
        self.assertEqual(fields(accel)['accel_x'], 3.0)
        connection = pe.ObjectConnectionState(object_id=1, factory_id=7, object_type=1, connected=True)
        self.assertEqual(fields(connection)['object_type'], 'Block_LIGHTCUBE1')

    def test_nothing_is_kept_outside_a_trial(self):
        for packet in packets():
            self.bench.record(packet)
        self.assertIsNone(self.bench.trial)
        self.assertEqual(self.bench.snapshot()['seance']['total_essais'], 0)

    def test_a_trial_keeps_host_times_counts_and_a_summary(self):
        self.assertEqual(self.bench.start('secoue', ' Personne  A ', 'lampe', True, CUBE), 1)
        for i, packet in enumerate(packets()):
            self.bench.record(packet, now=100.5 + i * .1)
        self.clock.now = 102.0
        live = self.bench.snapshot()['essai']
        self.assertEqual((live['comptes']['ObjectAccel'], live['debits']['ObjectAccel']), (2, 1.0))
        self.assertEqual(live['personne'], 'Personne A')
        self.assertEqual(self.bench.end('termine'), set())
        summary = self.bench.snapshot()['seance']['essais'][0]
        self.assertEqual((summary['geste'], summary['duree_s'], summary['fin']), ('secoue', 2.0, 'termine'))
        self.assertEqual((summary['accel_max'], summary['accel_min'], summary['tapes']), (5.0, 1.0, 2))
        self.assertEqual((summary['changements_face'], summary['faces']), (1, ['YNegative']))
        self.assertAlmostEqual(summary['mouvement_max'], (1.5 ** 2 + .5 ** 2 + .25 ** 2) ** .5, places=4)
        self.assertAlmostEqual(summary['premier_accel_s'], .6)
        self.assertEqual(summary['comptes']['ObjectStoppedMoving'], 1)
        path = self.bench.save()
        document = read_session(path)
        trial = document['essais'][0]
        self.assertEqual(document['seance']['format'], 'cozmonaute.banc-cubes')
        self.assertEqual(trial['debut_hote_s'], 100.0)
        self.assertEqual([s['t'] for s in trial['signaux']], [.5, .6, .7, .8, .9, 1.0, 1.1])
        self.assertEqual(trial['signaux'][0]['type'], 'ObjectMoved')
        self.assertEqual(trial['cubes'], {'1': CUBE[1]})

    def test_an_empty_accelerometer_stream_is_reported(self):
        self.bench.start('immobile', accel=True, cubes=CUBE)
        self.bench.end('termine')
        self.assertIn('Aucune mesure brute', self.bench.snapshot()['message'])
        self.bench.start('immobile', accel=False, cubes=CUBE)
        self.bench.end('termine')
        self.assertIsNone(self.bench.snapshot()['message'])

    def test_refusals(self):
        with self.assertRaises(BenchError):
            self.bench.start('danse')
        with self.assertRaises(BenchError):
            self.bench.start('tape', accel='oui')
        with self.assertRaises(BenchError):
            self.bench.start('tape', person=3)
        with self.assertRaises(BenchError):
            self.bench.reject_last()
        self.bench.start('tape')
        with self.assertRaises(BenchError):
            self.bench.start('tape')
        with self.assertRaises(BenchError):
            self.bench.new_session()
        self.assertIsNone(CubeBench(self.folder.name).end('termine'))

    def test_samples_and_trials_are_bounded(self):
        with patch.object(banc_cubes, 'MAX_SAMPLES', 5), patch.object(banc_cubes, 'MAX_TRIALS', 2):
            self.bench.start('manipulation')
            for _ in range(4):
                for packet in packets():
                    self.bench.record(packet, now=101)
            self.bench.end('termine')
            summary = self.bench.snapshot()['seance']['essais'][0]
            self.assertEqual((summary['echantillons'], summary['ignores']), (5, 23))
            self.assertEqual(summary['comptes']['ObjectAccel'], 8)          # counted beyond the cap
            self.bench.start('tape')
            self.bench.end('arret')
            self.assertTrue(self.bench.snapshot()['seance']['pleine'])
            with self.assertRaises(BenchError):
                self.bench.start('tape')
            self.bench.new_session()
            self.assertEqual(self.bench.start('tape'), 1)

    def test_overdue_trial(self):
        self.bench.start('manipulation')
        self.assertFalse(self.bench.overdue(100 + banc_cubes.MAX_TRIAL_S - 1))
        self.assertTrue(self.bench.overdue(100 + banc_cubes.MAX_TRIAL_S))

    def test_files_are_private_appended_and_exported_with_rejections(self):
        for gesture in ('tape', 'lache'):
            self.bench.start(gesture, cubes=CUBE)
            self.bench.record(packets()[1], now=self.clock.now + .1)
            self.clock.now += 1
            self.bench.end('termine')
            self.bench.save()
        self.assertEqual(self.bench.reject_last(), 2)
        path = self.bench.save()
        folder = path.parent
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        lines = [json.loads(line)['type'] for line in path.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(lines, ['seance', 'essai', 'essai', 'rejet'])
        document, name = self.bench.export()
        self.assertEqual(name, path.stem + '.json')
        self.assertEqual([t.get('rejete', False) for t in document['essais']], [False, True])
        self.assertTrue(self.bench.snapshot()['seance']['essais'][0]['rejete'])
        self.assertEqual(self.bench.snapshot()['seance']['par_geste'], {'tape': 1})
        from cozmonaute.banc_analyse import analyse
        report = analyse(document)                       # the export is what the analysis reads
        self.assertEqual((report['essais'], report['exclus']), (1, 1))
        self.assertEqual(report['par_geste']['tape']['debits_par_s']['ObjectAccel'], 1.0)

    def test_data_folder_follows_xdg(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': self.folder.name}):
            self.assertEqual(banc_cubes.default_root(), Path(self.folder.name) / 'cozmo-console' / 'bancs')
            self.assertEqual(CubeBench().folder, Path(self.folder.name) / 'cozmo-console' / 'bancs')

    def test_unwritable_folder_keeps_the_trials_and_says_so(self):
        blocker = Path(self.folder.name) / 'fichier'
        blocker.write_text('x')
        bench = CubeBench(blocker / 'bancs')
        bench.start('tape')
        bench.end('termine')
        self.assertIsNone(bench.save())
        self.assertIn('non enregistrés', bench.snapshot()['message'])
        with self.assertRaises(BenchError):
            bench.export()
        with self.assertRaises(BenchError):
            bench.new_session()                          # the trials would be lost
        self.assertEqual(bench.snapshot()['seance']['total_essais'], 1)


class SessionBenchTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.session = RobotSession()
        self.addCleanup(self.session.close)
        self.session.bench = CubeBench(self.folder.name)
        self.session._bench_code_value = 'abc1234'
        self.client = FakeRobot()
        self.session.client, self.session.phase = self.client, 'connected'
        self.session.state_at = time.monotonic()
        place(self.client)
        self.session.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 0xabc}}

    def streams(self):
        return [(p.object_id, p.enable) for p in self.client.conn.sent if isinstance(p, pe.StreamObjectAccel)]

    def feed(self, source=None):
        for packet in packets():
            self.session._on_bench_signal(source or self.client.conn, packet)

    def test_start_streams_the_accelerometer_records_and_stop_ends_it(self):
        s = self.session
        self.assertEqual(s.bench_start({'geste': 'retourne', 'personne': 'A'}), {'numero': 1})
        self.assertEqual(self.streams(), [(1, True)])
        self.feed()
        self.feed(source=object())                       # another connection's packets are ignored
        view = s.bench_stop()
        self.assertEqual(self.streams(), [(1, True), (1, False)])
        trial = view['seance']['essais'][0]
        self.assertEqual((trial['comptes']['ObjectAccel'], trial['comptes']['ObjectMoved']), (2, 1))
        document, _ = s.bench_export()
        self.assertEqual(document['seance']['code'], 'abc1234')
        self.assertEqual(document['essais'][0]['cubes']['1']['type'], 'Block_LIGHTCUBE1')

    def test_without_the_stream_no_command_is_sent(self):
        self.session.bench_start({'geste': 'tape', 'accel': False})
        self.session.bench_stop()
        self.assertEqual(self.streams(), [])

    def test_a_cube_connected_during_a_trial_also_streams(self):
        s = self.session
        s.bench_start({'geste': 'manipulation'})
        s.cube_connections[2] = {'type': 'Block_LIGHTCUBE2', 'factory_id': 0xdef}
        s._on_bench_signal(self.client.conn, pe.ObjectConnectionState(object_id=2, factory_id=0xdef,
                                                                       object_type=2, connected=True))
        s.bench_stop()
        self.assertEqual(sorted(self.streams()), [(1, False), (1, True), (2, False), (2, True)])

    def test_refused_without_robot_or_cube(self):
        s = self.session
        s.cube_connections = {}
        with self.assertRaisesRegex(RobotError, 'Connecte un cube'):
            s.bench_start({'geste': 'tape'})
        s.phase = 'disconnected'
        with self.assertRaisesRegex(RobotError, 'non connecté'):
            s.bench_start({'geste': 'tape'})
        s.phase = 'connected'
        s.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 1}}
        with self.assertRaisesRegex(RobotError, 'Geste inconnu'):
            s.bench_start({'geste': 'x'})

    def test_stop_button_and_disconnection_end_the_trial(self):
        s = self.session
        s.bench_start({'geste': 'secoue'})
        s.command('stop', {})
        self.assertFalse(s.bench.recording)
        self.assertEqual(s.bench_view()['seance']['essais'][0]['fin'], 'arret')
        s.bench_start({'geste': 'secoue'})
        s._close_connection()
        view = s.bench_view()
        self.assertEqual(view['seance']['essais'][0]['fin'], 'deconnexion')
        self.assertFalse(view['enregistrement'])
        for _ in range(50):                              # the stop button writes in the background
            if not s.bench.pending:
                break
            time.sleep(.02)
        document, _ = s.bench.export()
        self.assertEqual([t['fin'] for t in document['essais']], ['arret', 'deconnexion'])

    def test_a_trial_too_long_is_ended_by_the_watchdog(self):
        s = self.session
        s.bench_start({'geste': 'manipulation'})
        s.bench.trial.start -= banc_cubes.MAX_TRIAL_S
        for _ in range(50):
            if not s.bench.recording:
                break
            time.sleep(.05)
        self.assertEqual(s.bench_view()['seance']['essais'][0]['fin'], 'duree_max')
        self.assertIn((1, False), self.streams())

    def test_companion_behaviour_does_not_change_while_recording(self):
        s = self.session
        s.bench_start({'geste': 'tape'})
        before = (dict(s.cube_moved_at), dict(s.cube_tap_timestamps))
        self.feed()
        self.assertEqual((dict(s.cube_moved_at), dict(s.cube_tap_timestamps)), before)
        s.bench_stop()


class WorldRadioFactsTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession()
        self.addCleanup(self.session.close)
        self.client = FakeRobot()
        self.session.client, self.session.phase = self.client, 'connected'
        self.session.cube_connections = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 1}}

    def radio(self):
        return self.session.world.radio('LIGHTCUBE1')

    def test_rest_and_face_up_are_kept_without_any_reaction(self):
        s = self.session
        self.assertEqual(self.radio(), {'au_repos': None, 'face_haut': None, 'retourne': False})
        s._on_cube_signal(self.client.conn, pe.ObjectMoved(object_id=1))
        self.assertFalse(self.radio()['au_repos'])
        events = len(s.event_journal.records())
        s._on_cube_radio_fact(self.client.conn, pe.ObjectStoppedMoving(object_id=1))
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=5))
        self.assertEqual(self.radio(), {'au_repos': True, 'face_haut': 'ZPositive', 'retourne': False})
        self.assertEqual(len(s.event_journal.records()), events)
        self.assertEqual(s.status()['world']['cube1']['face_haut'], 'ZPositive')

    def test_turned_over_only_after_being_seen_and_from_a_known_face(self):
        s, world = self.session, self.session.world
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=5))
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=4))
        self.assertFalse(self.radio()['retourne'])                  # never seen
        world.seen('LIGHTCUBE1', (200, 0), 1, 200, time.monotonic())
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=7))   # unknown axis
        self.assertFalse(self.radio()['retourne'])
        s._on_cube_radio_fact(self.client.conn, pe.ObjectUpAxisChanged(object_id=1, axis=1))
        self.assertEqual(self.radio(), {'au_repos': None, 'face_haut': 'XPositive', 'retourne': True})
        world.seen('LIGHTCUBE1', (200, 0), 1, 200, time.monotonic())
        self.assertFalse(self.radio()['retourne'])

    def test_unknown_cube_or_other_connection_is_ignored(self):
        s = self.session
        s._on_cube_radio_fact(self.client.conn, pe.ObjectStoppedMoving(object_id=5))
        s._on_cube_radio_fact(object(), pe.ObjectStoppedMoving(object_id=1))
        self.assertIsNone(self.radio()['au_repos'])


if __name__ == '__main__':
    unittest.main()
