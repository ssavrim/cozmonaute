from copy import deepcopy
import unittest

from cozmonaute.programs import ProgramRun, compile_program


def document(steps):
    return {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Test', 'steps': steps}


class ProgramValidationTests(unittest.TestCase):
    def test_repeat_expansion_is_bounded_and_preserves_sequence_order(self):
        source = document([{'op': 'repeat', 'count': 2, 'steps': [
            {'op': 'cube', 'color': 'blue'}, {'op': 'wait_tap', 'ms': 1000}]}])
        plan = compile_program(source)
        self.assertEqual([s['op'] for s in plan.steps], ['cube', 'wait_tap', 'cube', 'wait_tap'])
        self.assertTrue(plan.cube_required)
        source['steps'][0]['steps'][0]['color'] = 'red'
        self.assertEqual(plan.steps[0]['color'], 'blue')

    def test_unknown_fields_operations_assets_and_versions_are_rejected(self):
        for step in ({'op': 'eval', 'text': 'bad'}, {'op': 'wait', 'ms': 200, 'extra': True},
                     {'op': 'face', 'name': 'anim_original'}, {'op': 'sound', 'name': '12345'},
                     {'op': 'cube', 'color': 'yellow'}):
            with self.subTest(step=step), self.assertRaises(ValueError): compile_program(document([step]))
        for version in (True, 1.0, 3, '1'):
            value = document([{'op': 'wait', 'ms': 100}]); value['version'] = version
            with self.assertRaises(ValueError): compile_program(value)

    def test_nonfinite_huge_wrong_types_and_out_of_bounds_are_rejected(self):
        for value in (True, '100', float('nan'), float('inf'), 10**1000, 99, 10001, 100.0):
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValueError):
                compile_program(document([{'op': 'wait', 'ms': value}]))
        for step in ({'op': 'drive', 'left': 51, 'right': 0, 'ms': 300},
                     {'op': 'drive', 'left': 10, 'right': 0, 'ms': 501},
                     {'op': 'head', 'degrees': 45}, {'op': 'lift', 'mm': 31}):
            with self.assertRaises(ValueError): compile_program(document([step]))

    def test_repeat_depth_expanded_size_and_total_budget_are_rejected(self):
        step = {'op': 'wait', 'ms': 100}
        deep = deepcopy(step)
        for _ in range(4): deep = {'op': 'repeat', 'count': 1, 'steps': [deep]}
        samples = [[deep], [{'op': 'repeat', 'count': 20, 'steps': [step] * 7}],
                   [{'op': 'wait', 'ms': 10000}] * 6, [], [{'op': 'repeat', 'count': 0, 'steps': [step]}]]
        for steps in samples:
            with self.assertRaises(ValueError): compile_program(document(steps))

    def test_summary_identifies_required_sensors_and_actuators(self):
        plan = compile_program(document([{'op': 'head', 'degrees': 0}, {'op': 'wait_face', 'ms': 1000}]))
        self.assertTrue(plan.motion)
        self.assertTrue(plan.face_required)
        self.assertFalse(plan.cube_required)

    def test_run_cannot_restart_while_active_or_mutate_snapshot(self):
        run = ProgramRun(); plan = compile_program(document([{'op': 'wait', 'ms': 100}]))
        run.start(plan, 1)
        with self.assertRaises(ValueError): run.start(plan, 2)
        run.begin_step(1); run.complete_step('elapsed')
        self.assertEqual(run.state, 'finished')
        snapshot = run.snapshot(); snapshot['results'][0]['evidence'] = 'changed'
        self.assertEqual(run.results[0]['evidence'], 'elapsed')
        run.start(plan, 3); run.stop('Stop'); run.start(plan, 4)
        self.assertEqual(run.results, [])
