"""Simulator: physical world, camera rendering and image encoding, without networking."""
import io
import json
import math
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from cozmonaute.reactions import ImpactDetector, orientation
from cozmonaute.simulator import render
from cozmonaute.simulator import world as world_module
from cozmonaute.simulator.simulator import (CLIFF_DETECTED, IS_CHARGING, IS_ON_CHARGER, IS_PICKED_UP,
                                              SimulatedCozmo, packet_fields)


def world_off_charger(x=-150.0, y=0.0, heading=math.pi):
    world = world_module.World()
    world.place_robot(x, y, heading)
    return world


class DriveTests(unittest.TestCase):
    def test_straight_drive_integrates_the_pose(self):
        world = world_off_charger(0.0, 100.0, 0.0)
        world.drive(50, 50)
        world.step(1.0)
        self.assertAlmostEqual(world.robot.x, 50.0, delta=0.5)
        self.assertAlmostEqual(world.robot.y, 100.0, delta=0.01)

    def test_differential_drive_turns(self):
        world = world_off_charger(0.0, 0.0, 0.0)
        world.drive(-20, 20)
        world.step(1.0)
        self.assertAlmostEqual(world.robot.heading, 40 / world_module.WHEEL_BASE_MM, delta=0.01)
        self.assertAlmostEqual(math.hypot(world.robot.x, world.robot.y), 0.0, delta=0.5)

    def test_wheels_keep_turning_until_stopped(self):
        # No firmware timeout: the 0.6 s lease belongs to the client.
        world = world_off_charger(-50.0, 0.0, math.pi)
        world.drive(30, 30)
        world.step(2.0)
        moved = -50.0 - world.robot.x
        self.assertAlmostEqual(moved, 60.0, delta=0.5)
        world.stop_all()
        world.step(1.0)
        self.assertAlmostEqual(-50.0 - world.robot.x, moved, delta=0.01)

    def test_acceleration_ramps_the_wheels(self):
        world = world_off_charger()
        world.drive(100, 100, 200, 200)
        world.step(0.25)
        self.assertAlmostEqual(world.robot.left, 50.0, delta=1.0)

    def test_turn_in_place_to_an_angle(self):
        world = world_off_charger(0.0, 0.0, 0.0)
        world.turn_to(math.pi / 2, 2.0)
        world.step(1.5)
        self.assertAlmostEqual(world.robot.heading, math.pi / 2, delta=0.02)
        self.assertEqual(world.robot.left, 0.0)


class HeadLiftTests(unittest.TestCase):
    def test_head_moves_at_bounded_speed_and_clamps(self):
        world = world_module.World()
        world.set_head(math.radians(40), max_speed=1.0)
        world.step(0.2)
        self.assertAlmostEqual(world.robot.head, 0.2, delta=0.01)
        self.assertFalse(world.head_in_position())
        world.step(1.0)
        self.assertAlmostEqual(math.degrees(world.robot.head), 40.0, delta=0.5)
        self.assertTrue(world.head_in_position())
        world.set_head(math.radians(90))
        world.step(1.0)
        self.assertAlmostEqual(math.degrees(world.robot.head), 44.5, delta=0.1)

    def test_lift_reaches_its_target_and_move_lift_stops_at_the_limit(self):
        world = world_module.World()
        world.set_lift(80.0)
        world.step(1.0)
        self.assertAlmostEqual(world.robot.lift_mm, 80.0, delta=0.5)
        world.move_lift(2.0)
        world.step(2.0)
        self.assertAlmostEqual(world.robot.lift_mm, world_module.LIFT_MAX_MM, delta=0.5)
        world.move_lift(0.0)
        self.assertTrue(world.lift_in_position())


class ChargerBatteryTests(unittest.TestCase):
    def test_on_charger_reads_charger_voltage_and_charges_for_the_duration(self):
        world = world_module.World(charge_duration=10.0)
        world.robot.charge = 0.5
        world._update_contacts()
        world.step(0.01)
        self.assertTrue(world.on_charger())
        self.assertTrue(world.charging())
        self.assertAlmostEqual(world.battery_voltage(), world_module.CHARGER_VOLTAGE)
        world.step(10.0)
        self.assertFalse(world.charging())
        self.assertTrue(world.on_charger())
        self.assertAlmostEqual(world.robot.charge, 1.0, delta=0.01)

    def test_driving_off_loses_contact_and_the_platform_edge_reads_as_a_drop(self):
        world = world_module.World()
        world.drive(30, 30)
        seen = set()
        for _ in range(100):
            world.step(0.05)
            seen.add((world.on_charger(), world.cliff_detected()))
        self.assertFalse(world.on_charger())
        self.assertIn((False, True), seen)          # off the contacts, still on the platform
        self.assertFalse(world.cliff_detected())     # down on the table

    def test_off_charger_voltage_follows_cozmonaute_curve_and_sags_with_wheels(self):
        from cozmonaute.reactions import battery_percent
        world = world_off_charger()
        world.robot.charge = 0.52
        rest = world.battery_voltage()
        self.assertAlmostEqual(battery_percent(rest), 52, delta=1)
        world.drive(200, 200)
        world.step(0.01)
        self.assertLess(world.battery_voltage(), rest - 0.03)

    def test_battery_drains_more_under_wheel_load(self):
        idle, busy = world_off_charger(), world_off_charger(-250.0, 0.0, 0.0)
        idle.step(60.0)
        busy.drive(-200, 200)
        busy.step(60.0)
        self.assertLess(idle.robot.charge, 0.8)
        self.assertLess(busy.robot.charge, idle.robot.charge)


class CliffTests(unittest.TestCase):
    def test_stop_on_cliff_stops_at_the_table_edge(self):
        world = world_off_charger(200.0, 0.0, 0.0)
        world.robot.stop_on_cliff = True
        world.drive(50, 50)
        world.step(3.0)
        self.assertTrue(world.cliff_detected())
        self.assertEqual(world.robot.left, 0.0)
        self.assertAlmostEqual(world.robot.x, world.table.x_max - world_module.CLIFF_SENSOR_MM, delta=1.0)
        self.assertFalse(world.robot.fell_off)
        self.assertEqual(len(world.cliff_events), 1)
        # Backing away is allowed.
        world.drive(-30, -30)
        world.step(0.5)
        self.assertLess(world.robot.x, world.table.x_max - world_module.CLIFF_SENSOR_MM - 10)

    def test_without_stop_on_cliff_the_robot_drives_off(self):
        world = world_off_charger(200.0, 0.0, 0.0)
        world.drive(50, 50)
        world.step(4.0)
        self.assertTrue(world.robot.fell_off)
        self.assertEqual(world.robot.left, 0.0)

    def test_picked_up_reads_a_drop(self):
        world = world_off_charger()
        world.robot.picked_up = True
        self.assertTrue(world.cliff_detected())


class ImuTests(unittest.TestCase):
    def test_orientations_match_cozmonaute(self):
        for head_deg in (-20.0, 0.0, 30.0):
            for name in world_module.ORIENTATIONS:
                world = world_module.World()
                world.robot.orientation = name
                world.robot.head = math.radians(head_deg)
                accel, _ = world.imu()
                with self.subTest(name=name, head=head_deg):
                    self.assertEqual(orientation(accel, head_deg, world.pitch(), previous='upright'), name)

    def test_tap_jolts_the_imu(self):
        world = world_module.World()
        rest = world.imu()
        world.robot.tap_until = world.time + 0.1
        accel, gyro = world.imu()
        self.assertGreater(abs(accel[2] - rest[0][2]) + abs(accel[0] - rest[0][0]), 300)
        self.assertGreater(abs(gyro[2]), 0.04)

    def test_impact_detector_ignores_simulated_poses_tap_and_free_fall(self):
        world = world_off_charger()
        detector = ImpactDetector()
        for name in world_module.ORIENTATIONS:
            world.robot.orientation = name
            with self.subTest(name=name):
                self.assertFalse(detector.update(world.time, *world.imu()))
        world.robot.orientation = 'upright'
        world.robot.tap_until = world.time + .1
        self.assertFalse(detector.update(world.time, *world.imu()))
        world.robot.falling = True
        self.assertFalse(detector.update(world.time, *world.imu(), falling=True))


class StatusTests(unittest.TestCase):
    def test_status_flags_follow_the_world(self):
        sim = SimulatedCozmo(markers=False)
        self.assertEqual(sim.status_flags() & (IS_ON_CHARGER | IS_CHARGING), IS_ON_CHARGER | IS_CHARGING)
        sim.place_robot(-150, 0, math.pi)
        self.assertFalse(sim.status_flags() & (IS_ON_CHARGER | IS_CHARGING | CLIFF_DETECTED))
        sim.pick_up()
        self.assertEqual(sim.status_flags() & (IS_PICKED_UP | CLIFF_DETECTED), IS_PICKED_UP | CLIFF_DETECTED)

    def test_odometry_follows_set_origin(self):
        from pycozmo import protocol_encoder as pe
        sim = SimulatedCozmo(markers=False)
        sim.place_robot(100.0, 50.0, math.pi / 2)
        sim._cmd_SetOrigin(pe.SetOrigin(pose_frame_id=3, pose_origin_id=4))
        sim.advance(0.0)
        sim.world.drive(20, 20)
        sim.advance(1.0)
        x, y, heading = sim.odometry_pose()
        self.assertAlmostEqual(x, 20.0, delta=0.5)
        self.assertAlmostEqual(y, 0.0, delta=0.5)
        self.assertAlmostEqual(heading, 0.0, delta=0.01)
        self.assertEqual(sim.robot_state().pose_origin_id, 4)

    def test_packet_fields_are_readable(self):
        from pycozmo import protocol_encoder as pe
        fields = packet_fields(pe.DriveWheels(lwheel_speed_mmps=10, rwheel_speed_mmps=-10))
        self.assertEqual(fields['lwheel_speed_mmps'], 10.0)
        self.assertEqual(packet_fields(pe.EnableCamera(image_send_mode=1))['image_send_mode'], 'Stream')


class ImageTests(unittest.TestCase):
    def test_minimized_gray_decodes_with_pycozmo(self):
        from pycozmo import camera
        world = world_module.World()
        world.add_cube(1, x=150.0, y=0.0)
        image = render.render(world, None)
        self.assertEqual(image.size, (320, 240))
        mini = render.encode_minigray(image)
        self.assertEqual(mini[0], 0)
        jpeg = camera.minigray_to_jpeg(np.frombuffer(mini, dtype=np.uint8), 320, 240)
        back = Image.open(io.BytesIO(jpeg.tobytes())).convert('L')
        self.assertLess(np.abs(np.asarray(back, float) - np.asarray(image, float)).mean(), 3.0)

    def test_view_shows_the_table_edge_and_a_cube(self):
        world = world_module.World()
        empty = np.asarray(render.render(world, None), float)
        world.add_cube(1, x=120.0, y=0.0)
        with_cube = np.asarray(render.render(world, None), float)
        self.assertGreater(np.abs(with_cube - empty).max(), 40)
        self.assertIn(render.FLOOR, set(empty.astype(int).ravel()))       # beyond the table

    def test_markers_can_be_switched_off(self):
        sim = SimulatedCozmo(markers=False)
        self.assertFalse(sim.markers_available)
        sim.world.add_cube(1, x=120.0, y=0.0)
        self.assertEqual(render.render(sim.world, sim.templates).size, (320, 240))


class MarkerRenderTests(unittest.TestCase):
    """Needs a local marker library (not shipped): $COZMONAUTE_SIM_MARKERS or PyCozmo's prepared resources."""

    @classmethod
    def setUpClass(cls):
        cls.templates = render.MarkerTemplates.load()
        if cls.templates is None:
            raise unittest.SkipTest('Aucune bibliothèque de marqueurs locale (COZMONAUTE_SIM_MARKERS).')
        if not cls.templates.source.endswith('.json'):
            raise unittest.SkipTest('Le détecteur de Cozmonaute lit le catalogue JSON, pas markers.npz.')
        try:
            import cv2  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('OpenCV indisponible pour le détecteur de marqueurs.')

    def test_cozmonaute_detects_and_locates_the_cube_marker(self):
        from cozmonaute import perception
        from cozmonaute.markers import MarkerCatalog
        catalog = MarkerCatalog(json.loads(Path(self.templates.source).read_text(encoding='utf-8')))
        world = world_module.World()
        world.place_robot(0.0, 0.0, 0.0)
        world.robot.head = math.radians(-10)
        world.add_cube(2, x=180.0, y=15.0, yaw=math.pi + 0.2)
        image = render.render(world, self.templates)
        detection = perception.detect_markers(catalog, image)
        names = [o['match']['name'] for o in detection['observations']]
        self.assertIn('MARKER_LIGHTCUBEJ_FRONT', names)
        sighting = perception.sightings(detection, (0.0, 0.0, 0.0), -10, 0.0)[0]
        face_x = 180.0 - 22.0 * math.cos(0.2)
        self.assertAlmostEqual(sighting.x_mm, face_x, delta=15)
        self.assertAlmostEqual(sighting.y_mm, 15.0 - 22.0 * math.sin(0.2), delta=10)


class CommandLineTests(unittest.TestCase):
    def test_options_and_status_line(self):
        from cozmonaute.simulator.__main__ import CONSOLE_SERIAL, describe, parse_args
        args = parse_args(['--host', '127.0.0.9', '--serial', '0x00c0ffee', '--cubes', '1', '--off-charger'])
        self.assertEqual((args.host, args.serial, args.cubes, args.off_charger), ('127.0.0.9', 0x00C0FFEE, 1, True))
        self.assertEqual(parse_args([]).serial, CONSOLE_SERIAL)
        line = describe(SimulatedCozmo(markers=False))
        self.assertIn('on the charger', line)
        self.assertIn('4.60 V', line)


if __name__ == '__main__':
    unittest.main()
