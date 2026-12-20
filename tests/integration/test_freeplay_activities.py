"""Pyramid, gather, hiking and Sparks: pure planners, policy availability and session refusals."""

import json
import math
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cozmonaute.engine import activities
from cozmonaute.engine.policy import FAMILIES
from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place


class SessionActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict('os.environ', {'XDG_DATA_HOME': self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        self.c = c = FakeRobot()
        c.enable_animations = Mock()
        c.play_anim_ppclip = Mock()
        c.enable_procedural_face = Mock()
        c.enable_camera = Mock()
        s.lock.acquire()
        self.addCleanup(s.lock.release)
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        s.vocalizations_enabled = False
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = s.moteur.next_trick = math.inf
        s.companion_wheels = s.companion_explore = True
        place(c)
        self.pose = Mock(x_mm=0, y_mm=0, heading_rad=0, origin_id=1)

    def tick(self):
        with patch.object(self.s, '_connect_available_cube'), \
                patch.object(self.s, '_navigation_pose', return_value=self.pose):
            self.s.state_at = self.now
            self.s._brain_tick(self.now)

    def see(self, *xs):
        from cozmonaute.cube_stacks import CubePosition

        s = self.s
        frame = (s.pose_reference, self.pose.origin_id)
        for index, x in enumerate(xs):
            name = f'LIGHTCUBE{index + 1}'
            s.world.seen(name, (x, 0), 1, x, self.now)
            s.world.camera_positions[name] = CubePosition(name, (x, 0, 0), 2, 0, self.now, frame)

    def messages(self, run):
        with patch.object(self.s, '_event') as event:
            run()
        return [str(call.args[0]) for call in event.call_args_list]

    def test_pyramid_is_refused_with_an_explicit_reason_and_nothing_moves(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280, 380)
        event = p.receive('freeplay', family='pyramid', situation='pyramid', wheels=True)
        with patch.object(s, '_start_explore') as explore, patch.object(s, '_start_cube_play') as play, \
                patch.object(s, '_start_fw_dock') as dock:
            messages = self.messages(self.tick)
        self.assertEqual(event.state, 'refused')
        self.assertTrue(any(activities.HIGH_PLACEMENT_REFUSAL in m for m in messages), messages)
        explore.assert_not_called()
        play.assert_not_called()
        dock.assert_not_called()
        self.assertIsNone(s.cube_play)
        self.assertIsNone(p.active)
        cooldown = p.freeplay.cooldowns['pyramid']
        self.assertGreater(cooldown.until - time.monotonic(), 250)

    def test_pyramid_and_gather_wait_without_enough_fresh_localized_cubes(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280)
        pyramid = p.receive('freeplay', family='pyramid', situation='pyramid', wheels=True)
        self.tick()
        self.assertEqual(pyramid.state, 'pending')
        p.pending.remove(pyramid)
        self.now += 5                      # sightings older than the freshness window
        gather = p.receive('freeplay', family='gather', situation='gather', wheels=True)
        self.tick()
        self.assertEqual(gather.state, 'pending')
        self.assertIsNone(s.cube_play)

    def test_gather_is_planned_then_refused_explicitly(self):
        s, p = self.s, self.s.moteur
        self.see(180, 280)
        event = p.receive('freeplay', family='gather', situation='gather', wheels=True)
        with patch.object(s, '_start_cube_play') as play, patch.object(s, '_start_fw_dock') as dock:
            messages = self.messages(self.tick)
        self.assertEqual(event.state, 'refused')
        self.assertTrue(any(activities.GATHER_REFUSAL in m for m in messages), messages)
        play.assert_not_called()
        dock.assert_not_called()

    def test_hiking_starts_a_bounded_exploration_with_look_backs_and_stop_cancels_it(self):
        s, p = self.s, self.s.moteur
        event = p.receive('freeplay', family='hiking', situation='hiking', wheels=True)
        with patch.object(s, '_start_explore') as explore:
            self.tick()
        explore.assert_called_once()
        self.assertEqual(explore.call_args.kwargs, {'duration': FAMILIES['hiking'][3],
                                                    'look_back_s': s.MOTEUR_HIKING_LOOK_BACK_S})
        self.assertIs(s._moteur_exploration, event)
        self.assertEqual(event.state, 'reserved')
        s.command('stop', {})
        self.tick()
        self.assertIsNone(s._moteur_exploration)
        self.assertIsNone(p.active)
        self.assertEqual(event.state, 'refused')

    def test_hiking_waits_while_exploration_is_blocked(self):
        s, p = self.s, self.s.moteur
        s.companion_explore = False
        event = p.receive('freeplay', family='hiking', situation='hiking', wheels=True)
        with patch.object(s, '_start_explore') as explore:
            self.tick()
        explore.assert_not_called()
        self.assertEqual(event.state, 'pending')

    def test_stack_command_refusal_names_the_identity_guarantee(self):
        s = self.s
        self.see(180, 280)
        with patch.object(s, '_navigation_pose', return_value=self.pose), patch.object(s, '_start_fw_dock') as dock:
            messages = []
            with patch.object(s, '_event', side_effect=lambda m, **k: messages.append(m)):
                reason = s._start_cube_play(self.c, self.now, game='stack')
        self.assertIn('not guaranteed', reason)
        self.assertTrue(any(activities.HIGH_PLACEMENT_REFUSAL in m for m in messages))
        dock.assert_not_called()
        self.assertIsNone(s.cube_play)

    def test_sparks_persist_atomically_and_survive_a_corrupt_file(self):
        s = self.s
        path = s._sparks_path()
        self.assertEqual(path, Path(self.tmp.name) / 'cozmonaute' / 'sparks.json')
        s.moteur.sparks.balance = 7
        s._save_sparks(s.moteur.sparks, '+1 test')
        self.assertEqual(json.loads(path.read_text()), {'version': 1, 'balance': 7})
        self.assertFalse(path.with_name('sparks.json.tmp').exists())
        self.assertEqual(s._load_sparks(True).balance, 7)
        path.write_text('{not json')
        self.assertEqual(s._load_sparks(True).balance, 0)
        path.write_bytes(b'\xff\xfe')
        self.assertEqual(s._load_sparks(True).balance, 0)
        self.assertFalse(s._load_sparks(False).enabled)

    def test_sparks_environment_switch_disables_them(self):
        with patch.dict(os.environ, {'COZMONAUTE_SPARKS': '0'}):
            other = RobotSession()
            self.addCleanup(other.close)
        self.assertFalse(other.moteur.sparks.enabled)
        self.assertFalse(other.moteur.sparks.earn('face'))


if __name__ == '__main__':
    unittest.main()
