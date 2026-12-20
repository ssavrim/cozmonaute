"""Synthetic raw edge signals and protected departures without sockets."""
import unittest

from cozmonaute.edge_sensor import ChargerEdgeSensor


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


