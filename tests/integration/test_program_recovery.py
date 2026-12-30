"""Studio refusals and recovery use the real session, without a physical robot."""
import unittest
from unittest.mock import Mock

from cozmonaute.pycozmo_ext.anim_controller import AnimationController
from pycozmo.protocol_encoder import DisplayImage

from cozmonaute import i18n
from cozmonaute.robot import RobotError
from integration import test_companion_always as companion_tests
from support.programs import document


class ProgramRecoveryTests(unittest.TestCase):
    setUp = companion_tests.CompanionAlwaysTests.setUp
    prepare_live_companion = companion_tests.CompanionAlwaysTests.prepare_live_companion

    def ready(self, *, real_controller=False):
        self.prepare_live_companion()
        if real_controller:
            controller = AnimationController(self.c)
            self.c.anim_controller = controller
            self.c.conn.post_event = Mock()
            self.c.cancel_anim = controller.cancel_anim
            self.c.clear_screen = controller.clear_screen
            self.c.enable_animations = controller.enable_animations
            self.c.enable_procedural_face = controller.enable_procedural_face
            controller.enable_animations(True)
            controller.enable_procedural_face(True)
            controller._get_face_image = lambda: DisplayImage(image=b'eyes')
        self.s._companion_resume_tick(self.now)
        self.assertTrue(self.s.brain.enabled)

    def start(self, steps):
        self.s.command('program_start', {'program': document(steps)})

    def tick(self, dt=.2):
        self.now += dt
        self.s.state_at = self.now
        self.s._program_tick(self.now)
        self.s._companion_resume_tick(self.now)

    def test_driving_refusal_on_charger_is_actionable_durable_and_dispatches_nothing(self):
        self.ready()
        self.c.robot_status = 0x3000
        before = list(self.c.commands)
        with self.assertRaisesRegex(RobotError, 'Put Cozmo on the floor'):
            self.start([{'op': 'head', 'degrees': 10},
                        {'op': 'drive', 'left': 20, 'right': 20, 'ms': 100}])
        self.assertEqual(self.c.commands, before)
        self.assertTrue(self.s.brain.enabled)
        self.assertTrue(self.s.autonomy)
        self.assertFalse(self.s.motion.stop_latched)
        for n in range(20):
            self.s._event(f'Later event {n}')
        status = self.s.status()
        self.assertEqual(status['program']['state'], 'refused')
        self.assertEqual(status['program']['results'], [])
        self.assertIn('Put Cozmo on the floor', status['program']['reason'])
        self.assertTrue(any('Put Cozmo on the floor' in event['message'] for event in status['events']))

    def test_non_driving_sequence_finishes_on_charger_and_resumes_companion(self):
        self.ready()
        self.c.robot_status = 0x3000
        self.start([{'op': 'backpack', 'color': 'blue'}, {'op': 'wait', 'ms': 100}])
        self.assertFalse(self.s.brain.enabled)
        self.tick()
        self.tick()
        self.assertEqual(self.s.program.state, 'finished')
        self.assertTrue(self.s.brain.enabled)
        self.assertTrue(self.s.autonomy)
        self.assertTrue(self.s.camera_enabled)
        self.c.enable_procedural_face.assert_called_with(True)

    def test_interruption_releases_media_and_eyes_without_an_animation_ended_event(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 1000}])
        controller = self.c.anim_controller
        controller.playing_animation = controller.playing_audio = True
        controller.display_image(DisplayImage(image=b'last sequence image'))
        controller.enable_procedural_face(False)
        self.c.robot_status = 0x8
        self.tick()
        self.assertEqual(self.s.program.state, 'cancelled')
        self.assertIn('picked up', self.s.program.reason)
        self.assertEqual(self.s.program.cleanup_errors, [])
        self.assertTrue(self.s.brain.enabled)
        self.assertTrue(self.s.autonomy)
        self.assertFalse(controller.playing_animation)
        self.assertFalse(controller.playing_audio)
        self.assertFalse(controller.image_displayed)
        controller._run_frame()
        controller._run_frame()
        self.assertTrue(any(isinstance(packet, DisplayImage) and packet.image == b'eyes'
                            for packet in self.c.conn.sent))

    def test_finished_sequence_also_releases_a_lost_animation_end(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 100}])
        self.c.anim_controller.playing_animation = True
        self.tick()
        self.assertEqual(self.s.program.state, 'finished')
        self.assertTrue(self.s.brain.enabled)

    def late_animation_start(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 1000}])
        self.s.command('program_stop', {})
        controller = self.c.anim_controller
        controller._on_animation_started(self.c, None)
        controller._run_frame()  # Drain the screen-clear frame from cleanup.
        self.assertTrue(controller.playing_animation)
        return controller

    def test_late_animation_start_recovers_only_after_sustained_robot_idle(self):
        controller = self.late_animation_start()
        self.c.robot_status = 0x40
        self.tick(3)
        self.assertFalse(self.s.brain.enabled)
        self.assertTrue(controller.playing_animation)
        self.c.robot_status = 0
        self.tick()
        self.tick(1)
        self.assertFalse(self.s.brain.enabled)
        self.tick(1.1)
        self.assertTrue(self.s.brain.enabled)
        self.assertFalse(controller.playing_animation)

    def test_late_animation_start_after_companion_resume_also_restores_eyes(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 100}])
        self.tick()
        self.assertTrue(self.s.brain.enabled)
        controller = self.c.anim_controller
        controller._on_animation_started(self.c, None)
        controller._run_frame()
        self.tick()
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        self.assertTrue(self.s.brain.enabled)
        self.assertFalse(controller.playing_animation)
        controller._run_frame()
        controller._run_frame()
        self.assertTrue(any(isinstance(packet, DisplayImage) and packet.image == b'eyes'
                            for packet in self.c.conn.sent))

    def test_stale_telemetry_and_stop_cannot_release_late_animation_flags(self):
        controller = self.late_animation_start()
        self.tick()
        self.now += 3
        self.s._companion_resume_tick(self.now)
        self.assertFalse(self.s.brain.enabled)
        self.assertTrue(controller.playing_animation)
        self.s.state_at = self.now
        self.s.command('stop', {})
        self.tick(3)
        self.assertFalse(self.s.brain.enabled)
        self.assertTrue(self.s.motion.stop_latched)
        # Stop's cancel_anim() releases the flag (the robot reports no end for a cancelled clip with sound),
        # but only an explicit resume brings the companion back.
        self.assertFalse(controller.playing_animation)
        self.s.command('resume', {})
        self.tick()
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        self.assertTrue(self.s.brain.enabled)

    def test_new_program_keeps_ownership_despite_an_old_late_animation_flag(self):
        controller = self.late_animation_start()
        self.start([{'op': 'wait', 'ms': 10000}])
        self.tick(3)
        self.assertTrue(self.s.program.active)
        self.assertFalse(self.s.brain.enabled)
        # The program's start cancels the old clip, which releases its flag.
        self.assertFalse(controller.playing_animation)

    def test_a_new_explicit_image_is_never_cleared_by_idle_recovery(self):
        controller = self.late_animation_start()
        controller.display_image(DisplayImage(image=b'user image'))
        controller._run_frame()
        self.tick()
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        self.assertTrue(controller.image_displayed)
        self.assertTrue(controller.playing_animation)
        self.assertFalse(self.s.brain.enabled)

    def test_new_companion_audio_is_not_cancelled_by_an_old_program(self):
        from pycozmo.protocol_encoder import OutputAudio
        controller = self.late_animation_start()
        self.tick()
        audio = OutputAudio(samples=bytes(744))
        controller.play_audio([audio])
        cancel = self.c.cancel_anim = Mock(wraps=self.c.cancel_anim)
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        self.assertIn(audio, controller.queue.audio_queue)
        self.assertTrue(controller.playing_animation)
        cancel.assert_not_called()

    def test_failed_idle_recovery_is_visible_and_does_not_retry_in_a_loop(self):
        controller = self.late_animation_start()
        self.tick()
        cancel = self.c.cancel_anim = Mock(side_effect=OSError('Cancel unavailable'))
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        self.assertIn('Cancel unavailable', self.s.program.cleanup_errors[-1])
        self.assertFalse(self.s.brain.enabled)
        self.assertTrue(controller.playing_animation)
        self.tick(self.s.PROGRAM_MEDIA_QUIET_S + .1)
        cancel.assert_called_once()

    def test_stop_stays_latched_and_explicit_off_choices_still_block_recovery(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 1000}])
        self.s.command('stop', {})
        self.tick()
        self.assertTrue(self.s.motion.stop_latched)
        self.assertFalse(self.s.brain.enabled)
        self.assertIn('stop', {item['code'] for item in self.s.status()['companion']['resume_blockers']})
        self.s.command('camera', {'enabled': False})
        self.s.command('resume', {})
        self.tick()
        self.assertFalse(self.s.brain.enabled)
        self.assertIn('controls_off', {item['code'] for item in self.s.status()['companion']['resume_blockers']})

    def test_cancel_transport_failure_is_reported_and_does_not_fake_media_completion(self):
        self.ready(real_controller=True)
        self.start([{'op': 'wait', 'ms': 1000}])
        self.c.anim_controller.playing_animation = True
        self.c.cancel_anim = Mock(side_effect=OSError('Cancel not sent'))
        self.s.command('program_stop', {})
        self.tick()
        self.assertTrue(self.s.program.cleanup_errors)
        self.assertTrue(self.c.anim_controller.playing_animation)
        self.assertFalse(self.s.brain.enabled)
        self.assertIn('media', {item['code'] for item in self.s.status()['companion']['resume_blockers']})

    def test_refusal_and_resume_diagnostics_are_available_in_french(self):
        self.addCleanup(i18n.set_language, 'en')
        i18n.set_language('fr')
        self.ready()
        self.c.robot_status = 0x3000
        with self.assertRaisesRegex(RobotError, 'sol'):
            self.start([{'op': 'drive', 'left': 20, 'right': 20, 'ms': 100}])
        self.s.command('stop', {})
        blockers = self.s.status()['companion']['resume_blockers']
        self.assertIn('Lecture', next(item['reason'] for item in blockers if item['code'] == 'stop'))


if __name__ == '__main__':
    unittest.main()
