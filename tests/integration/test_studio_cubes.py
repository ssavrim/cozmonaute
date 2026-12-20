import unittest
from unittest.mock import patch

from integration import test_program_session as program_session


class StudioCubeTests(unittest.TestCase):
    setUp = program_session.ProgramSessionTests.setUp
    tearDown = program_session.ProgramSessionTests.tearDown
    start = program_session.ProgramSessionTests.start
    tick = program_session.ProgramSessionTests.tick

    def connect(self, slot, number, factory):
        self.session.cube_connections[slot] = {'factory_id': factory, 'type': f'Block_LIGHTCUBE{number}', 'color': 'blue'}
        self.session.cube_slots.observe(slot, factory, True, number)

    def test_numbered_cubes_blink_then_route_lights_and_taps_to_the_right_identity(self):
        from pycozmo.protocol_encoder import ObjectTapped
        self.session.cube_connections.clear()
        self.connect(0, 3, 13); self.connect(2, 1, 11)
        steps = [{'op': 'cube', 'cube': 3, 'color': 'green'}, {'op': 'wait_tap', 'cube': 1, 'ms': 1000}]
        with patch.object(self.session, '_cube_blink') as blink:
            self.start(steps)
            self.assertEqual({call.args[0] for call in blink.call_args_list}, {0, 2})
        self.assertEqual(self.session.program.index, -1)
        self.tick(1001)
        self.assertEqual(self.session.program.results, [])
        self.tick(1002); self.tick(1002.1); self.tick(1002.2)
        self.assertEqual(self.session.program.cube, (2, 11))
        with patch('cozmonaute.robot.time.monotonic', return_value=1002.3):
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=0, timestamp=1))
            self.assertTrue(self.session.program.active)
            self.session._on_cube_signal(self.client.conn, ObjectTapped(object_id=2, timestamp=1))
        self.assertEqual(self.session.program.state, 'finished')

    def test_unnumbered_step_uses_any_connected_cube(self):
        self.start([{'op': 'wait_tap', 'ms': 1000}])
        self.assertEqual(self.session.program.cubes, {None: (7, 123)})
        self.tick(1002); self.tick(1002.1)
        self.assertEqual(self.session.program.cube, (7, 123))
        self.assertEqual(self.session.program.current['op'], 'wait_tap')

    def test_missing_cube_connects_in_a_slot_and_times_out_with_actionable_message(self):
        self.session.cube_connections.clear()
        self.session.objects[12] = {'type_value': 2, 'seen_at': 999}
        with patch.object(self.session, '_request_cube_connection') as connect:
            self.start([{'op': 'cube', 'cube': 2, 'color': 'green'}])
        connect.assert_called_once_with(self.client, 12, 2, now=1000)
        self.tick(1020)
        self.assertEqual(self.session.program.state, 'failed')
        self.assertIn('Cube 2', self.session.program.reason)
        self.assertIn('Shake it', self.session.program.reason)
        self.assertEqual(self.session.program.results, [])

    def test_stop_during_preparation_never_dispatches_program_or_resumes_it(self):
        self.connect(0, 2, 12)
        self.start([{'op': 'cube', 'cube': 2, 'color': 'green'}, {'op': 'drive', 'left': 20, 'right': 20, 'ms': 100}])
        self.session.command('stop', {})
        before = list(self.client.calls)
        self.tick(1005)
        self.assertEqual(self.session.program.state, 'cancelled')
        self.assertEqual(self.client.calls, before)
        self.assertTrue(self.session.motion.stop_latched)

    def test_lost_cube_during_blink_cancels_before_first_step(self):
        self.connect(0, 2, 12)
        self.start([{'op': 'cube', 'cube': 2, 'color': 'green'}])
        self.session.cube_connections[0]['factory_id'] = 999
        self.tick(1001)
        self.assertFalse(self.session.program.active)
        self.assertEqual(self.session.program.results, [])

    def test_connection_after_deadline_never_resurrects_preparation(self):
        self.session.cube_connections.clear()
        self.start([{'op': 'cube', 'cube': 2, 'color': 'green'}])
        self.connect(0, 2, 12)
        self.tick(1020)
        self.assertEqual(self.session.program.state, 'failed')
        self.assertEqual(self.session.program.results, [])

    def test_repeated_connection_reports_preserve_identification_blink(self):
        from pycozmo.protocol_encoder import ObjectConnectionState
        self.session.cube_connections.clear()
        self.connect(0, 2, 12)
        self.start([{'op': 'cube', 'cube': 2, 'color': 'green'}])
        self.session.cube_reported_slots[0] = 12
        with patch.object(self.session, '_cube_light') as light:
            self.session._on_cube_connection(self.client.conn, ObjectConnectionState(
                object_id=0, factory_id=12, object_type=2, connected=True))
        light.assert_not_called()
        self.assertIn(0, self.session.cube_blinks)
