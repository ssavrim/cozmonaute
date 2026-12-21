"""Simulator: physical world, camera rendering and image encoding, without networking."""
import math
import unittest


from cozmonaute.reactions import ImpactDetector, orientation
from cozmonaute.simulator import world as world_module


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


if __name__ == '__main__':
    unittest.main()
