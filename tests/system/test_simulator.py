"""Simulator: Cozmonaute connects to the simulated robot over UDP, just like a real Cozmo.

Each test starts its own simulator on a separate loopback address
(127.0.0.2, 127.0.0.3...), since PyCozmo always targets port 5551.
"""
import json
import math
import time
import tempfile
import unittest
from pathlib import Path

from cozmonaute.reactions import orientation
from cozmonaute.simulator import (close_session, connect_session, free_loopback_host, inject_faces,
                                   loopback_available, make_session, start_simulator, wait_until)
from cozmonaute.simulator.simulator import CLIFF_DETECTED, IS_CHARGING, IS_ON_CHARGER, IS_PICKED_UP


def setUpModule():
    ok, reason = loopback_available()
    if not ok:
        raise unittest.SkipTest('UDP sur la boucle locale indisponible ici ({}).'.format(reason))
    try:
        free_loopback_host()
    except OSError as exc:
        raise unittest.SkipTest('Adresses 127.0.0.x supplémentaires indisponibles ({}).'.format(exc))


class SimulatorCase(unittest.TestCase):
    """A fresh simulator on its own loopback address, and a session connected to it."""
    SIM_OPTIONS = {}

    def start_sim(self, **options):
        sim = start_simulator(**{'markers': False, **self.SIM_OPTIONS, **options})
        self.addCleanup(sim.stop)
        return sim

    def connect(self, sim, wake=False):
        session = make_session()
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=wake, companion=wake)
        return session

    def telemetry(self, session):
        return session.status()['telemetry']


class HandshakeTests(SimulatorCase):
    def test_pycozmo_client_handshake(self):
        import pycozmo
        sim = self.start_sim(serial=0x12345678)
        client = pycozmo.Client(robot_addr=(sim.host, 5551))
        client.start()
        try:
            client.connect()
            client.wait_for_robot(timeout=5)
            self.assertEqual(client.robot_fw_sig['version'], 2381)
            self.assertEqual(client.serial_number, 0x12345678)
            # The calibration is read after the robot is ready.
            self.assertTrue(wait_until(lambda: client.camera_config is not None, 2))
            self.assertTrue(wait_until(lambda: client.robot_status & IS_ON_CHARGER, 2))
            names = [c.name for c in sim.commands()]
            for expected in ('Connect', 'Enable', 'NvStorageOp', 'SetOrigin', 'SyncTime'):
                self.assertIn(expected, names)
            # PyCozmo initializes its animation controller, and the robot then reports AnimationState.
            self.assertTrue(sim.wait_for(lambda s: s.anim_state, timeout=2))
            # Pings are answered and acknowledgements keep the client's window open.
            time.sleep(0.7)
            self.assertEqual(client.conn.state, client.conn.CONNECTED)
            for level in range(70):
                client.set_volume(level)
            self.assertTrue(sim.wait_for(lambda s: s.volume == 69, timeout=5))
            client.disconnect()
            self.assertTrue(sim.wait_for(lambda s: not s.connected, timeout=3))
        finally:
            client.stop()

    def test_session_connects_with_live_telemetry(self):
        sim = self.start_sim()
        session = self.connect(sim)
        status = session.status()
        self.assertEqual(status['phase'], 'connected')
        self.assertEqual(status['firmware'], 2381)
        telemetry = status['telemetry']
        self.assertAlmostEqual(telemetry['battery_voltage'], 4.6, places=2)
        self.assertTrue(telemetry['status'] & IS_ON_CHARGER)
        self.assertTrue(telemetry['charging'])
        self.assertIsNone(telemetry['battery_percent'])
        self.assertEqual(telemetry['origin_id'], 1)
        first = session.state_at
        self.assertTrue(wait_until(lambda: session.state_at > first + 0.2, 2))
        # Cozmonaute asks for the cliff protection and sets the volume at connection.
        self.assertTrue(sim.world.robot.stop_on_cliff)
        self.assertIsNotNone(sim.volume)
        self.assertTrue(wait_until(lambda: len(session.status()['objects']) == 3, 3))

    def test_wake_animation_is_streamed_and_played(self):
        # Only a robot already born plays a wake at connection: a newborn waits for its birth.
        from cozmonaute.memory import Memoire
        sim = self.start_sim()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        memory = Memoire(Path(root.name))
        memory.open(sim.serial)
        try:
            memory.set_life(naissance_a='2026-11-01T10:00:00+00:00', stade='bebe')
            memory.add_milestone('naissance', 'Premier éveil')
        finally:
            memory.close()
        session = make_session(memoire=Memoire(Path(root.name)))
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=True)
        self.assertTrue(wait_until(lambda: session.lifecycle == 'awake', 15))
        self.assertTrue(sim.wait_for(lambda s: s.audio_frames_played > 30, timeout=3),
                        (sim.snapshot(), sim.disconnections, dict(sim.counts),
                         [e['message'] for e in session.status()['events']]))
        animation = sim.snapshot()['animation']
        self.assertGreater(animation['face_images'], 0)
        self.assertIsNotNone(sim.face())
        self.assertTrue(sim.commands('StartAnimation'))

    def test_two_simulators_at_once(self):
        first, second = self.start_sim(serial=0x1111), self.start_sim(serial=0x2222)
        a, b = self.connect(first), self.connect(second)
        self.assertEqual(a.client.serial_number, 0x1111)
        self.assertEqual(b.client.serial_number, 0x2222)
        second.place_robot(-150.0, 20.0, math.pi)
        self.assertTrue(wait_until(lambda: not self.telemetry(b)['status'] & IS_ON_CHARGER, 2))
        self.assertTrue(self.telemetry(a)['status'] & IS_ON_CHARGER)


class MotionTests(SimulatorCase):
    def test_drive_moves_the_robot_and_the_lease_stops_it(self):
        sim = self.start_sim()
        sim.place_robot(-150.0, 0.0, math.pi)
        session = self.connect(sim)
        start = time.monotonic()
        session.command('drive', {'left': 50, 'right': 50})
        self.assertTrue(sim.wait_for(lambda s: s.world.robot.x < -160, timeout=1))
        stop = sim.wait_for_command('StopAllMotors', timeout=2, since=start)
        self.assertIsNotNone(stop, 'the 0.6 s lease did not stop the wheels')
        # Sent by the session's watchdog (0.1 s ticks) once the 0.6 s lease expires.
        self.assertGreaterEqual(stop.at - start, 0.5)
        self.assertLess(stop.at - start, 1.3)
        self.assertTrue(wait_until(lambda: self.telemetry(session)['left_mmps'] == 0, 1))
        x = sim.world.robot.x
        time.sleep(0.3)
        self.assertAlmostEqual(sim.world.robot.x, x, delta=0.01)
        self.assertTrue(20.0 <= -150.0 - x <= 70.0, x)       # 50 mm/s for about 0.6 s
        telemetry = self.telemetry(session)
        self.assertAlmostEqual(telemetry['x_mm'], -sim.world.robot.x - 150.0, delta=2.0)

    def test_head_and_lift(self):
        sim = self.start_sim()
        session = self.connect(sim)
        session.command('head', {'degrees': 30})
        session.command('lift', {'mm': 80})
        self.assertTrue(wait_until(lambda: abs(self.telemetry(session)['head_deg'] - 30) < 1, 2))
        self.assertTrue(wait_until(lambda: abs(self.telemetry(session)['lift_mm'] - 80) < 1, 2))
        self.assertTrue(sim.commands('SetHeadAngle') and sim.commands('SetLiftHeight'))

    def test_picked_up_and_orientation_reach_the_session(self):
        sim = self.start_sim()
        sim.place_robot(-150.0, 0.0, math.pi)
        session = self.connect(sim)
        sim.pick_up()
        self.assertTrue(wait_until(lambda: self.telemetry(session)['status'] & IS_PICKED_UP, 2))
        sim.set_orientation('on_left')
        sim.put_down(orientation='on_left')
        self.assertTrue(wait_until(lambda: orientation(session._accel(session.client), self.telemetry(session)['head_deg'],
                                                       self.telemetry(session)['pitch_rad']) == 'on_left', 2))
        # Put back somewhere else: PyCozmo resets its origin, the session sees a new frame.
        sim.pick_up()
        self.assertTrue(wait_until(lambda: self.telemetry(session)['status'] & IS_PICKED_UP, 2))
        sim.put_down(-100.0, 80.0, 0.0)
        self.assertTrue(wait_until(lambda: self.telemetry(session)['origin_id'] == 2, 2))

    def test_battery_voltage_off_the_charger(self):
        sim = self.start_sim()
        sim.place_robot(-150.0, 0.0, math.pi)
        sim.set_battery(voltage=3.70)
        session = self.connect(sim)
        telemetry = self.telemetry(session)
        self.assertAlmostEqual(telemetry['battery_voltage'], 3.70, delta=0.01)
        self.assertEqual(telemetry['battery_percent'], 28)
        self.assertFalse(telemetry['charging'])


class ChargerCliffTests(SimulatorCase):
    def test_charging_flag_lasts_the_charge_duration(self):
        sim = self.start_sim()
        sim.set_battery(charge=0.5)
        sim.set_charge_duration(1.5)
        session = self.connect(sim)
        self.assertTrue(wait_until(lambda: self.telemetry(session)['charging'], 2))
        self.assertTrue(wait_until(lambda: not self.telemetry(session)['charging'], 4))
        self.assertTrue(self.telemetry(session)['status'] & IS_ON_CHARGER)

    def test_leave_charger(self):
        sim = self.start_sim()
        session = self.connect(sim)
        start = time.monotonic()
        session.command('drive_off_charger', {})
        self.assertTrue(wait_until(lambda: not session.status()['charger_exit']['active'], 8))
        result = session.status()['charger_exit']
        self.assertEqual(result['state'], 'completed', result)
        self.assertFalse(sim.world.on_charger())
        self.assertGreater(sim.world.robot.x, 60.0)
        # Cliff protection suspended for the exit, then always restored.
        def flags(s):
            return [c.fields['enable'] for c in s.commands('EnableStopOnCliff', since=start)]
        self.assertTrue(sim.wait_for(lambda s: flags(s)[-2:] == [False, True], timeout=2), flags(sim))
        self.assertTrue(sim.world.robot.stop_on_cliff)
        self.assertTrue(wait_until(lambda: not self.telemetry(session)['status'] & (IS_ON_CHARGER | IS_CHARGING), 1))

    def test_cliff_at_the_table_edge_stops_the_robot(self):
        from pycozmo import protocol_encoder as pe
        sim = self.start_sim(cubes=())
        sim.place_robot(230.0, 0.0, 0.0)
        session = self.connect(sim)
        reports = []
        session.client.add_handler(pe.CliffEvent, lambda cli, pkt: reports.append(pkt))
        edge = sim.world.table.x_max - 20.0          # the cliff sensor is 20 mm ahead of the pose origin
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not sim.world.cliff_detected():
            session.command('drive', {'left': 40, 'right': 40})
            time.sleep(0.25)
        self.assertTrue(sim.world.cliff_detected())
        self.assertTrue(wait_until(lambda: self.telemetry(session)['status'] & CLIFF_DETECTED, 1))
        self.assertIsNotNone(sim.world.robot.cliff_stopped_at)
        self.assertTrue(wait_until(lambda: reports and reports[0].did_stop_for_cliff, 1))
        self.assertFalse(sim.world.robot.fell_off)
        self.assertLessEqual(sim.world.robot.x, edge + 1.0)
        # Driving on into the drop: refused by the session or stopped again by the robot.
        try:
            session.command('drive', {'left': 40, 'right': 40})
        except Exception:
            pass
        time.sleep(0.3)
        self.assertLessEqual(sim.world.robot.x, edge + 1.0)
        self.assertFalse(sim.world.robot.fell_off)


class CubeTests(SimulatorCase):
    def connect_cube(self, sim, session, number=1):
        factory_id = sim.world.cubes[number].factory_id
        self.assertTrue(wait_until(lambda: factory_id in session.objects, 3))
        session.command('cube_connect', {'factory_id': factory_id})
        self.assertTrue(wait_until(lambda: any(c['factory_id'] == factory_id
                                               for c in session.cube_connections.values()), 3))
        return sim.cube_object_id(number)

    def test_cube_connection_events_and_lights(self):
        sim = self.start_sim()
        session = self.connect(sim)
        object_id = self.connect_cube(sim, session, 2)
        self.assertEqual(object_id, 1)
        self.assertEqual(session.cube_connections[1]['type'], 'Block_LIGHTCUBE2')
        # Tap.
        sim.tap_cube(2)
        self.assertTrue(wait_until(lambda: session.cube_signal_at > 0 and 1 in session.cube_tap_timestamps, 2))
        # Move: radio facts in the world model.
        sim.move_cube(2, x=200.0, y=80.0)
        self.assertTrue(wait_until(lambda: 1 in session.cube_moved_at, 2))
        self.assertTrue(wait_until(lambda: session.status()['world']['cube2']['au_repos'] is True, 2))
        sim.flip_cube(2, 'XPositive')
        self.assertTrue(wait_until(lambda: session.status()['world']['cube2']['face_haut'] == 'XPositive', 2))
        # Lights are recorded.
        session.command('cube_lights', {'object_id': 1, 'color': 'red'})
        self.assertTrue(sim.wait_for(lambda s: s.world.cubes[2].lights, timeout=2))
        self.assertTrue(sim.commands('CubeId') and sim.commands('CubeLights'))

    def test_one_slot_replaces_the_connected_cube_and_accel_streams(self):
        from pycozmo import protocol_encoder as pe
        sim = self.start_sim()
        session = self.connect(sim)
        self.connect_cube(sim, session, 1)
        received = []
        session.client.add_handler(pe.ObjectAccel, lambda cli, pkt: received.append(pkt))
        session.client.conn.send(pe.StreamObjectAccel(object_id=1, enable=True))
        self.assertTrue(wait_until(lambda: len(received) >= 5, 2))
        self.assertAlmostEqual(received[-1].accel_z, 9810.0)
        self.connect_cube(sim, session, 3)
        self.assertEqual(list(session.cube_connections), [1])
        self.assertEqual(session.cube_connections[1]['type'], 'Block_LIGHTCUBE3')


class CameraTests(SimulatorCase):
    def test_camera_frames_reach_the_session(self):
        sim = self.start_sim(cubes=(1,))
        sim.place_cube(1, 150.0, 0.0, math.pi)
        session = self.connect(sim)
        session.command('head', {'degrees': -10})
        session.command('camera', {'enabled': True})
        self.assertTrue(wait_until(lambda: session.image is not None and session.raw_image is not None, 3))
        self.assertEqual(session.raw_image.size, (320, 240))
        self.assertTrue(wait_until(lambda: sim.images_sent >= 5, 3))
        session.command('camera', {'enabled': False})
        self.assertTrue(sim.wait_for(lambda s: s.camera_mode.name == 'Off', timeout=2))

    def test_cube_marker_detected_in_a_streamed_frame(self):
        from cozmonaute.simulator import MarkerTemplates
        templates = MarkerTemplates.load()
        if templates is None or not templates.source.endswith('.json'):
            self.skipTest('Aucun catalogue de marqueurs JSON local (COZMONAUTE_SIM_MARKERS).')
        from cozmonaute import perception
        from cozmonaute.markers import MarkerCatalog
        sim = self.start_sim(cubes=(1,), markers=templates.source)
        sim.place_cube(1, 160.0, 0.0, math.pi)
        session = self.connect(sim)
        session.command('head', {'degrees': -10})
        time.sleep(0.3)
        session.command('camera', {'enabled': True})
        self.assertTrue(wait_until(lambda: session.raw_image is not None and sim.images_sent > 3, 3))
        catalog = MarkerCatalog(json.loads(Path(templates.source).read_text(encoding='utf-8')))
        names = [o['match']['name'] for o in perception.detect_markers(catalog, session.raw_image)['observations']]
        self.assertIn('MARKER_LIGHTCUBEI_FRONT', names)

    def test_injected_faces_reach_the_session(self):
        sim = self.start_sim()
        session = self.connect(sim)
        inject_faces(session, [(120, 60, 80, 80)])
        self.assertEqual(session.status()['vision']['faces'], 1)


class DisconnectionTests(SimulatorCase):
    def test_default_simulator_does_not_reuse_the_physical_robot_memory(self):
        from cozmonaute.memory import Memoire
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = temporary.name
        memory = Memoire(Path(directory))
        memory.open(0x00C0FFEE)
        memory.set_life(nom='Souvenirs du robot physique')
        memory.flush()
        memory.close()
        session = make_session(memoire=Memoire(Path(directory)))
        self.addCleanup(close_session, session)
        connect_session(session, self.start_sim(), wake=False, companion=False)
        self.assertTrue(wait_until(lambda: not session.memory_opening))
        self.assertNotEqual(session.memory_view()['vie']['nom'], 'Souvenirs du robot physique')

    def test_session_disconnects(self):
        sim = self.start_sim()
        session = self.connect(sim)
        session._disconnect_now()
        self.assertEqual(session.phase, 'disconnected')
        self.assertTrue(sim.wait_for(lambda s: not s.connected, timeout=3))
        self.assertEqual(sim.disconnections[-1][1], 'disconnect')
        # And connects again to the same robot.
        connect_session(session, sim)
        self.assertEqual(sim.sessions, 2)

    def test_robot_lost_is_seen_as_lost(self):
        sim = self.start_sim()
        session = self.connect(sim)
        sim.stop()
        self.assertTrue(wait_until(lambda: session.status()['phase'] == 'lost', 6))


if __name__ == '__main__':
    unittest.main()
