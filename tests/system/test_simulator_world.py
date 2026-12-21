"""Simulator: physical world, camera rendering and image encoding, without networking."""
import io
import json
import math
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from cozmonaute.simulator import render
from cozmonaute.simulator import world as world_module
from cozmonaute.simulator.simulator import (CLIFF_DETECTED, IS_CHARGING, IS_ON_CHARGER, IS_PICKED_UP,
                                              SimulatedCozmo, packet_fields)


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

    def test_drive_arc_turns_in_place_drives_straight_or_on_an_arc(self):
        from pycozmo import protocol_encoder as pe
        sim = SimulatedCozmo(markers=False)
        sim.place_robot(-150, 0, math.pi)
        robot = sim.world.robot
        sim._cmd_DriveArc(pe.DriveArc(speed=1.0, radius_mm=0))
        self.assertEqual((robot.turn_speed, robot.left_cmd, robot.right_cmd), (1.0, 0.0, 0.0))
        sim._cmd_DriveArc(pe.DriveArc(speed=30.0, radius_mm=0x7fff))
        self.assertEqual((robot.turn_speed, robot.left_cmd, robot.right_cmd), (0.0, 30.0, 30.0))
        sim._cmd_DriveArc(pe.DriveArc(speed=30.0, radius_mm=100))
        self.assertAlmostEqual(robot.right_cmd - robot.left_cmd, 30.0 * world_module.WHEEL_BASE_MM / 100, delta=1e-3)
        self.assertAlmostEqual((robot.left_cmd + robot.right_cmd) / 2, 30.0, delta=1e-3)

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
