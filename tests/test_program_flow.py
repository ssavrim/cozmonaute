import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute.programs import ProgramRun, compile_program
from cozmonaute.robot import RobotError, RobotSession
from support.program_session import ProgramClient


def document(steps, variables=None):
    return {'format': 'cozmo-rea.program', 'version': 2, 'name': 'Branches',
            'variables': variables if variables is not None else {'compteur': 0}, 'steps': steps}


def branch(left, test='ge', right=1, yes=None, no=None):
    return {'op': 'if', 'condition': {'left': left, 'test': test, 'right': right},
            'then': yes or [], 'else': no or []}


class FlowTests(unittest.TestCase):
    def run_steps(self, source, observations=None):
        run = ProgramRun(); run.start(compile_program(source), 1000)
        commands = []
        while run.active:
            self.assertLess(len(run.results), 128)
            step = run.begin_step(1000 + len(run.results) * .1)
            if step['op'] in ('if', 'set', 'change'):
                evidence = run.execute_control(observations or {})
            else:
                commands.append(step); evidence = 'command_queued'
            run.complete_step(evidence)
        return run, commands

    def test_variable_changes_affect_each_later_condition_inside_repetitions(self):
        source = document([{'op': 'repeat', 'count': 3, 'steps': [
            {'op': 'change', 'variable': 'compteur', 'value': 1},
            branch({'var': 'compteur'}, right=2, yes=[{'op': 'backpack', 'color': 'green'}],
                   no=[{'op': 'backpack', 'color': 'blue'}])]}])
        run, commands = self.run_steps(source)
        self.assertEqual([s['color'] for s in commands], ['blue', 'green', 'green'])
        self.assertEqual(run.variables, {'compteur': 3})
        self.assertEqual(len(run.results), 9)
        self.assertEqual(run.plan.max_steps, 9)
        self.assertEqual([r['evidence'] for r in run.results if r['op'] == 'if'], ['condition_false','condition_true','condition_true'])

    def test_empty_unselected_branch_finishes_early_and_is_not_reported_as_executed(self):
        source = document([branch(0, yes=[{'op': 'head', 'degrees': 20}])])
        run, commands = self.run_steps(source)
        self.assertEqual(run.state, 'finished')
        self.assertEqual(commands, [])
        self.assertEqual(run.snapshot()['step'], 1)
        self.assertEqual(run.snapshot()['total_steps'], 2)

    def test_all_six_numeric_tests_have_explicit_equality_behavior(self):
        for operation, expected in (('lt',False),('le',True),('eq',True),('ne',False),('ge',True),('gt',False)):
            run, _ = self.run_steps(document([branch(2, operation, 2)]))
            self.assertIs(run.results[0]['condition_result'], expected)

    def test_sensor_values_are_not_assumed_false_when_missing_or_invalid(self):
        for value in (None, float('nan'), float('inf'), True, 10**1000):
            run = ProgramRun(); run.start(compile_program(document([branch({'sensor':'head_deg'})])), 0)
            run.begin_step(0)
            with self.assertRaises(ValueError): run.execute_control({'head_deg':value})
            self.assertFalse(run.results)

    def test_values_and_variable_results_are_bounded_and_updates_are_transactional(self):
        source = document([{'op':'change','variable':'compteur','value':1}], {'compteur':1000000})
        run = ProgramRun(); run.start(compile_program(source), 0); run.begin_step(0)
        with self.assertRaises(ValueError): run.execute_control({})
        self.assertEqual(run.variables['compteur'], 1000000)
        for variables in ({'UPPER':0}, {'énergie':0}, {'x':True}, {'x':float('nan')}, {'x':10**1000}, {f'x{i}':0 for i in range(13)}):
            with self.assertRaises(ValueError): compile_program(document([{'op':'wait','ms':100}],variables))

    def test_unknown_variables_sensors_and_condition_shapes_are_rejected_even_in_dead_branch(self):
        missing = document([{'op':'wait','ms':100}]); del missing['variables']
        with self.assertRaises(ValueError): compile_program(missing)
        for step in ({'op':'set','variable':'absent','value':0},
                     branch({'sensor':'serial'}), branch({'var':'absent'}), branch(0,'python'),
                     {'op':'drive','left':{'var':'absent'},'right':0,'ms':100}):
            with self.assertRaises(ValueError): compile_program(document([branch(0,yes=[step])]))

    def test_branches_share_worst_case_time_budget_but_all_nodes_are_bounded(self):
        waits = [{'op':'wait','ms':10000}] * 3
        plan = compile_program(document([branch(1,yes=waits,no=waits)]))
        self.assertEqual(plan.max_steps, 4)
        with self.assertRaises(ValueError): compile_program(document([branch(1,yes=waits*2)]))
        with self.assertRaises(ValueError): compile_program(document([branch(1,yes=[{'op':'wait','ms':100}]*64,no=[{'op':'wait','ms':100}]*64)]))
        with self.assertRaises(ValueError): compile_program(document([{'op':'wait','ms':{'var':'compteur'}}]*6))

    def test_source_and_snapshots_do_not_mutate_compiled_or_later_runs(self):
        source = document([{'op':'set','variable':'compteur','value':2},branch({'var':'compteur'})])
        run, _ = self.run_steps(source)
        source['variables']['compteur'] = 99
        run.snapshot()['variables']['compteur'] = 88
        self.assertEqual(run.variables['compteur'], 2)
        run.start(run.plan, 2000)
        self.assertEqual(run.variables['compteur'], 0)
        self.assertEqual(run.results, [])


class FlowSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = RobotSession(); self.session.closed.set(); self.session.watchdog.join(timeout=1)
        self.client = ProgramClient(); self.session.client = self.client
        self.session.phase = 'connected'; self.session.state_at = 1000

    def tearDown(self): self.session.close()

    def start(self, steps, variables=None):
        with patch('cozmonaute.robot.time.monotonic', return_value=1000):
            self.session.command('program_start', {'program':document(steps,variables)})

    def tick(self, now):
        self.session.state_at = now; self.session._program_tick(now)

    def test_selected_branch_resolves_variables_then_waits_for_position_feedback(self):
        self.start([{'op':'set','variable':'compteur','value':2},
                    {'op':'repeat','count':3,'steps':[{'op':'change','variable':'compteur','value':1}]},
                    branch({'var':'compteur'},right=5,yes=[{'op':'head','degrees':{'var':'compteur'}}],
                           no=[{'op':'drive','left':50,'right':50,'ms':100}])])
        for i in range(1,6): self.tick(1000+i*.1)
        self.assertIn(('head',math.radians(5)),self.client.calls)
        self.assertFalse(any(isinstance(c,tuple) and c[0]=='drive' for c in self.client.calls))
        self.assertTrue(self.session.program.active)
        self.client.head_angle.radians = math.radians(5); self.tick(1000.7)
        self.assertEqual(self.session.program.state,'finished')
        self.assertEqual(self.session.program.results[-1]['evidence'],'position_observed')

    def test_bad_resolved_motor_arguments_fail_before_sending_any_motor_command(self):
        with self.assertRaises(RobotError):
            self.start([{'op':'drive','left':{'var':'compteur'},'right':20,'ms':100}], {'compteur':51})
        self.assertEqual(self.session.program.state,'failed')
        self.assertFalse(any(isinstance(c,tuple) and c[0]=='drive' for c in self.client.calls))

    def test_camera_condition_requires_fresh_analysis_and_can_observe_no_face(self):
        step = branch({'sensor':'face_visible'},right=1,yes=[{'op':'backpack','color':'green'}],
                      no=[{'op':'backpack','color':'blue'}])
        with self.assertRaises(RobotError): self.start([step])
        self.session.vision = SimpleNamespace(closed=SimpleNamespace(set=lambda:None))
        self.session.camera_enabled = True; self.session.face_time = 999.9; self.session.faces = []
        self.start([step])
        self.assertFalse(self.session.program.results[0]['condition_result'])
        self.assertEqual(self.session.program.pending[0]['color'],'blue')
        self.tick(1000.1)
        self.assertEqual(self.session.program.state,'finished')

    def test_telemetry_or_safety_loss_after_decision_cancels_before_selected_action(self):
        self.start([branch({'sensor':'battery_voltage'},right=3.8,yes=[{'op':'drive','left':20,'right':20,'ms':100}])])
        self.assertTrue(self.session.program.results[0]['condition_result'])
        self.client.robot_status = 0x8
        self.tick(1000.1)
        self.assertEqual(self.session.program.state,'cancelled')
        self.assertFalse(any(isinstance(c,tuple) and c[0]=='drive' for c in self.client.calls))
