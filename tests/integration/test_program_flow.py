import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute.robot import RobotError, RobotSession
from support.program_session import ProgramClient
from support.program_flow import branch, document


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
