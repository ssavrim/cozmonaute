"""One decision engine: the legacy companion planners are gone and the charger stays calm."""
import ast
import importlib.util
import math
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pycozmo.anim import PreprocessedClip

from cozmonaute.brain import CompanionBrain
from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place


class DriveWheels:
    pass


class AnimHead:
    pass


class DisplayImage:
    pass


class OutputAudio:
    pass


class AnimBody:
    pass


def packet_names(clip):
    return {type(p).__name__ for packets in clip.keyframes.values() for p in packets}


class SessionCase(unittest.TestCase):
    """Connected fake session; manual ticks only, no watchdog interference."""

    def setUp(self):
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        s.closed.set()
        s.watchdog.join(timeout=1)
        self.c = c = FakeRobot()
        place(c)
        c.head_angle = SimpleNamespace(radians=0)
        c.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32))
        c.enable_animations = Mock()
        c.enable_procedural_face = Mock()
        c.enable_camera = Mock()
        c.set_lift_height = Mock()
        self.played = []
        c.play_anim_ppclip = self.played.append
        c.anim_controller = SimpleNamespace(
            queue=SimpleNamespace(is_empty=lambda: True),
            playing_animation=False, streaming_animation=False, playing_audio=False,
            play_audio=Mock())
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        self.now = s.state_at = time.monotonic()
        s.cliff_guard_requested_at = self.now - .1
        s.cliff_guard_receipt = threading.Event()
        s.cliff_guard_receipt.set()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = math.inf


class LegacyRemovedTests(unittest.TestCase):
    def test_legacy_planner_modules_are_gone(self):
        for name in ('freeplay', 'goal_bandit', 'curiosity', 'goal_reasons'):
            with self.subTest(name=name):
                self.assertIsNone(importlib.util.find_spec('cozmonaute.' + name))

    def test_brain_is_a_state_adapter_without_decisions(self):
        brain = CompanionBrain()
        for name in ('step', 'bandit', 'freeplay', 'alive', 'memory', 'goal_choice'):
            self.assertFalse(hasattr(brain, name), name)
        self.assertFalse(brain.enabled)
        brain.start(0)
        self.assertEqual((brain.enabled, brain.state), (True, 'observing'))
        brain.stop('x')
        self.assertEqual((brain.enabled, brain.state, brain.reason), (False, 'off', 'x'))

    def test_no_selector_or_planner_flag_is_read(self):
        root = Path(__file__).resolve().parents[2] / 'cozmonaute'
        for path in root.rglob('*.py'):
            source = path.read_text(encoding='utf-8')
            for flag in ('COZMONAUTE_MOTEUR', 'COZMONAUTE_ALIVE_FREEPLAY', 'COZMONAUTE_GOAL_BANDIT',
                         'COZMONAUTE_CURIOSITY'):
                self.assertNotIn(flag, source, f'{flag} in {path.name}')

    def test_every_tick_reaches_the_engine(self):
        s = RobotSession()
        try:
            self.assertIsNotNone(s.moteur)
            with patch.object(s, '_moteur_tick') as engine:
                s._brain_tick(1.0)
                engine.assert_called_once_with(1.0)
        finally:
            s.close()


class ChargerCalmClipTests(unittest.TestCase):
    def setUp(self):
        self.s = RobotSession()
        self.addCleanup(self.s.close)
        self.clip = PreprocessedClip({0: [DisplayImage()], 300: [DriveWheels(), AnimHead()], 4200: []})

    def play(self, flags):
        return self.s._charger_calm_clip(SimpleNamespace(robot_status=flags), self.clip)

    def test_wheel_packets_are_dropped_on_the_charger_and_timing_is_kept(self):
        for flags in (0x1000, 0x2000, 0x3000 | 0x100):
            with self.subTest(flags=flags):
                calm = self.play(flags)
                names = {type(p).__name__ for ps in calm.keyframes.values() for p in ps}
                self.assertEqual(names, {'DisplayImage', 'AnimHead'})
                self.assertEqual(sorted(calm.keyframes), [0, 300, 4200])   # not truncated

    def test_the_clip_is_untouched_off_the_charger(self):
        self.assertIs(self.play(0x300), self.clip)

    def test_the_source_clip_is_not_mutated(self):
        self.play(0x1000)
        self.assertTrue(any(type(p).__name__ == 'DriveWheels' for p in self.clip.keyframes[300]))


class ChargerCalmPlaybackPathTests(SessionCase):
    def test_every_session_playback_path_strips_via_charger_calm_clip(self):
        # Audit: no session clip playback may bypass _charger_calm_clip.
        # The formal charger exit is not a clip and is not listed here.
        root = Path(__file__).resolve().parents[2] / 'cozmonaute' / 'session'
        sites = []
        for path in sorted(root.glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr == 'play_animation':
                    self.fail(f'{path.name}:{node.lineno} play_animation bypasses charger calm')
                if node.func.attr == 'play_clip':
                    segment = ast.get_source_segment(path.read_text(encoding='utf-8'), node)
                    sites.append((path.name, node.lineno))
                    self.assertIn('_charger_calm_clip', segment, f'{path.name}:{node.lineno}')
        self.assertGreaterEqual(len(sites), 9)

    def test_interface_animation_motion_true_is_calm_on_the_charger(self):
        clip = PreprocessedClip({0: [DisplayImage(), OutputAudio()],
                                 300: [AnimBody(), AnimHead()], 2000: [AnimBody()]})
        for flags, wheels in ((0x1000, False), (0x2000, False), (0, True)):
            with self.subTest(flags=flags):
                self.played.clear()
                self.c.robot_status = flags
                self.s.state_at = time.monotonic()
                with patch.object(self.s.media, 'animation_names', return_value=['wheel-clip']), \
                        patch.object(self.s.media, 'build_animation', return_value=clip):
                    self.s.command('animation', {'name': 'wheel-clip', 'motion': True})
                self.assertEqual(len(self.played), 1)
                self.assertEqual('AnimBody' in packet_names(self.played[0]), wheels)
                self.assertEqual(sorted(self.played[0].keyframes), [0, 300, 2000])  # not truncated
                if self.s.motion.active is not None:
                    self.s.motion.finish(self.s.motion.active)

    def test_program_face_step_is_calm_on_the_charger(self):
        self.c.robot_status = 0x3000
        clip = PreprocessedClip({0: [DisplayImage()], 300: [AnimBody(), AnimHead()]})
        program = Mock(active=True, preparation=None, cubes={}, current=None,
                       current_detail={}, started_at=self.now)
        program.plan.uses.return_value = False
        program.begin_step.return_value = {'op': 'face', 'name': 'wheel-clip'}
        original, self.s.program = self.s.program, program
        try:
            with patch.object(self.s, '_program_problem', return_value=None), \
                    patch.object(self.s.media, 'build_animation', return_value=clip), \
                    patch.object(self.s.media, 'measured_pose', return_value={}):
                self.s._program_tick(self.now)
        finally:
            self.s.program = original
        self.assertEqual(len(self.played), 1)
        self.assertNotIn('AnimBody', packet_names(self.played[0]))
        self.assertIn('AnimHead', packet_names(self.played[0]))


class InvitationOfferTests(SessionCase):
    vocal = PreprocessedClip({0: [DisplayImage(), OutputAudio()], 900: []})
    silent = PreprocessedClip({0: [DisplayImage()], 900: []})

    def publish_offer(self, situation='face_play', words=None, clip=None, generation=None, client=None):
        return self.s._publish_invitation_offer(
            situation, words, self.vocal if clip is None else clip,
            self.s.brain_generation if generation is None else generation,
            self.c if client is None else client)

    def test_requesting_or_queueing_an_invitation_never_publishes_an_offer(self):
        with patch.object(self.s, '_companion_react') as react:
            self.s._social_reaction('face_known_replay', self.c, self.now, {'jeu': 'Feu vert'})
        react.assert_called_once()
        self.assertIsNone(self.s.game_offer)

    def test_only_a_played_vocal_invitation_publishes_an_offer(self):
        self.assertFalse(self.publish_offer(clip=self.silent))
        self.assertIsNone(self.s.game_offer)
        self.assertFalse(self.publish_offer(situation='face'))
        self.assertTrue(self.publish_offer())
        self.assertEqual(self.s.game_offer['game'], 'feu_vert')
        self.s.game_offer = None
        label = self.s.GAME_LABELS['memoire_cubes']
        self.assertTrue(self.publish_offer('face_known_replay', {'jeu': label}))
        self.assertEqual(self.s.game_offer['game'], 'memoire_cubes')

    def test_generation_client_and_stop_are_rechecked_at_admission(self):
        self.assertFalse(self.publish_offer(generation=self.s.brain_generation + 1))
        self.assertFalse(self.publish_offer(client=FakeRobot()))
        self.s.motion.stop(self.c)
        self.assertTrue(self.s.motion.stop_latched)
        self.assertFalse(self.publish_offer())
        self.assertIsNone(self.s.game_offer)

    def play_engine_invitation(self, clip, generation=None):
        event = self.s.moteur.receive('face_play', situation='face_play')
        self.s._moteur_build = event
        self.s.last_face_seen_at = time.monotonic()
        self.s.state_at = time.monotonic()
        self.s.vocalizations_enabled = False
        utterance = SimpleNamespace(text='', kind='silence', emotion='joie',
                                    syllables=None, word_keys=())
        admitted = []
        with patch.object(self.s, '_build_expression_clip', return_value=clip), \
                patch.object(self.s, '_reaction_utterance', return_value=utterance):
            return self.s._try_play_companion_clip(
                'rea:bonjour', None,
                self.s.brain_generation if generation is None else generation,
                self.c, False, 'face_play', original_event=event,
                on_admitted=lambda: admitted.append(event))

    def test_engine_invitation_publishes_an_offer_at_admission(self):
        self.assertTrue(self.play_engine_invitation(self.vocal))
        self.assertEqual(self.s.game_offer['game'], 'feu_vert')

    def test_engine_silent_or_superseded_invitation_never_publishes_an_offer(self):
        self.assertTrue(self.play_engine_invitation(self.silent))
        self.assertIsNone(self.s.game_offer)
        self.s._moteur_build = None
        self.s.moteur.cancel('test')
        self.assertFalse(self.play_engine_invitation(self.vocal, self.s.brain_generation + 1))
        self.assertIsNone(self.s.game_offer)


class TapNeverStartsPortedTests(SessionCase):
    """PR #105 assertions kept on the single engine: a tap never starts a game."""

    def setUp(self):
        super().setUp()
        self.s.cube_connections = {7: {'type': 'Block_LIGHTCUBE2', 'factory_id': 123}}

    def test_no_tap_acceptance_path_or_invitation_state_remains(self):
        self.assertFalse(hasattr(self.s, '_accept_game_invitation'))
        self.assertFalse(hasattr(self.s, 'game_invitation'))

    def test_duplicate_tap_does_not_repeat_gesture_or_prepare_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        packet = ObjectTapped(object_id=7, timestamp=123)
        self.s.game_offer = {'game': 'feu_vert', 'until': time.monotonic() + 30}
        with self.s.lock, patch.object(self.s, '_feed_cube_gestures') as feed, \
                patch.object(self.s, '_prepare_game') as prepare:
            self.s._on_cube_signal(self.c.conn, packet)
            self.s._on_cube_signal(self.c.conn, packet)
        feed.assert_called_once()
        prepare.assert_not_called()
        self.assertIsNone(self.s.game_preparation)
        self.assertFalse(self.s.game.active)

    def test_tap_in_the_feed_window_is_recorded_but_never_starts_a_game(self):
        from pycozmo.protocol_encoder import ObjectTapped
        self.s.game_offer = {'game': 'feu_vert', 'until': time.monotonic() + 30}
        self.s._moteur_feed = Mock()
        with self.s.lock, patch.object(self.s, '_prepare_game') as prepare:
            self.s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
            self.s._moteur_feed = None
            self.s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=2))
        self.assertEqual(self.s.cube_tap_timestamps[7], 2)
        prepare.assert_not_called()
        self.assertFalse(self.s.game.active)

    def test_memory_suggestion_is_speech_context_and_a_tap_does_not_prepare_it(self):
        from pycozmo.protocol_encoder import ObjectTapped
        label = self.s.GAME_LABELS['memoire_cubes']
        self.assertEqual(self.s._invitation_game({'jeu': label}), 'memoire_cubes')
        self.assertEqual(self.s._invitation_game(None), 'feu_vert')
        with self.s.lock, patch.object(self.s, '_companion_react'), \
                patch.object(self.s, '_prepare_game') as prepare:
            self.s._social_reaction('face_known_replay', self.c, self.now, {'jeu': label})
            self.s._on_cube_signal(self.c.conn, ObjectTapped(object_id=7, timestamp=1))
        prepare.assert_not_called()

    def test_engine_diagnostics_report_the_effective_single_engine(self):
        status = self.s.status()
        engine = status['companion']['engine']
        self.assertEqual(engine['effective'], 'original')
        self.assertTrue(engine['episodes'])
        self.assertIsNone(engine['motion_owner'])
        self.assertFalse(engine['resources']['animation_library_loaded'])
        self.assertFalse(engine['resources']['marker_catalog_loaded'])
        self.assertIs(engine['flags']['wheels'], self.s.companion_wheels)
        self.assertIs(engine['flags']['explore'], self.s.companion_explore)
        self.assertEqual(set(engine['flags']), {'sparks', 'wheels', 'explore'})
        for stale in ('bandit_active', 'curiosity_active', 'alive_requested'):
            self.assertNotIn(stale, engine)
        self.assertNotIn('runtime', status['freeplay'])


class CubeMovementEngineTests(SessionCase):
    def test_cube_move_is_one_engine_event_never_a_direct_reaction(self):
        self.s.world_taken = {'count': 2}
        self.s.cube_pending_moves[7] = self.now
        with patch.object(self.s, '_companion_react') as react, \
                patch.object(self.s, '_episode_start_search') as search:
            self.s._moteur_cube_moves(self.now)
        react.assert_not_called()
        search.assert_not_called()   # search waits for the reaction clip
        event, = self.s.moteur.pending
        self.assertEqual((event.kind, event.situation, event.key), ('cube_moved', 'cube_again', ('cube_moved', 7)))
        self.assertEqual(self.s.cube_pending_moves, {})

    def test_cube_move_owned_by_a_game_is_dropped_not_replayed(self):
        self.s.game.start(7, self.now)
        self.s.cube_pending_moves[8] = self.now
        self.s._moteur_cube_moves(self.now)
        self.assertEqual(self.s.moteur.pending, [])
        self.assertEqual(self.s.cube_pending_moves, {})

    def test_shake_outranks_cube_move_and_cube_waits_out_shake_priority(self):
        shake = self.s.moteur.receive('shake')
        self.s.cube_pending_moves[7] = self.now
        self.s._moteur_cube_moves(self.now)
        cube = next(e for e in self.s.moteur.pending if e.kind == 'cube_moved')
        self.assertGreater(shake.rank, cube.rank)
        self.s._shake_hold_until = self.now + 5
        self.assertTrue(self.s._shake_priority(self.now))
        ready = lambda event: event.rank >= 65 or not self.s._shake_priority(self.now)
        self.assertIs(self.s.moteur.reserve(wheels=True, ready=ready), shake)

    def test_cube_search_is_scheduled_at_admission_and_runs_after_the_clip(self):
        event = self.s.moteur.receive('cube_moved', source=7)
        self.s._moteur_build = event
        self.s.companion_busy_until = self.now + 2
        def play(*args, **kwargs):
            kwargs['on_admitted']()
            return True
        with patch.object(self.s, '_try_play_companion_clip', side_effect=play), \
                patch.object(self.s, '_turn_safe', return_value=True):
            self.s._moteur_play(event, self.c, self.s.brain_generation, False)
        self.assertEqual(self.s._moteur_cube_search_due, (self.now + 2, self.s.brain_generation, None))
        self.s.moteur.finish('test')
        self.s.companion_busy_until = 0
        self.s.camera_enabled = True
        self.s.cube_seen = None
        with patch.object(self.s, '_episode_start_search') as search:
            self.s._shake_hold_until = self.now + 10
            self.s._moteur_cube_search_tick(self.c, self.now + 2)
            search.assert_not_called()          # shake priority first
            self.s._shake_hold_until = 0
            self.s._moteur_cube_search_tick(self.c, self.now + 2)
            search.assert_called_once_with(self.c, self.now + 2, 'cube_moved', target=None)
        self.assertIsNone(self.s._moteur_cube_search_due)


class RelocalisationOwnershipTests(SessionCase):
    def setUp(self):
        super().setUp()
        self.s.world.frame_lost(self.now)
        self.s.companion_wheels = True
        self.s._turn_safe = Mock(return_value=True)
        self.start = Mock(side_effect=lambda c, now, keep_companion=False:
                          setattr(self.s, 'charger_search',
                                  {'relocalise': False, 'sightings': [], 'client': c}))
        self.s._start_charger_search = self.start

    def dispatch(self):
        return self.s._moteur_world_dispatch(self.c, self.now)

    def test_relocalisation_never_halts_an_explicit_owner(self):
        owners = {
            'navigation': ('navigation', 'state', 'driving'),
            'program': ('program', 'state', 'running'),
            'engine_build': (None, '_moteur_build', object()),
            'enrollment': (None, 'enrolling', True),
            'manual_resume': (None, 'companion_resume_after', self.now + 2),
            'media_playing': (None, 'companion_busy_until', self.now + 2),
        }
        for name, (owner, attr, value) in owners.items():
            with self.subTest(owner=name):
                target = getattr(self.s, owner) if owner else self.s
                previous = getattr(target, attr)
                setattr(target, attr, value)
                try:
                    self.assertFalse(self.dispatch())
                finally:
                    setattr(target, attr, previous)
                self.start.assert_not_called()
                self.assertIsNone(self.s.charger_search)
                self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'perdu')
        with self.subTest(owner='motion_lease'):
            lease = self.s.motion.wheels('interface', self.c, 20, 20)
            self.assertTrue(lease)
            try:
                self.assertFalse(self.dispatch())
            finally:
                self.s.motion.finish(lease)
            self.start.assert_not_called()

    def test_relocalisation_starts_once_the_robot_is_free(self):
        self.assertTrue(self.dispatch())
        self.start.assert_called_once_with(self.c, self.now, keep_companion=True)
        self.assertTrue(self.s.charger_search['relocalise'])
        self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'en cours')

    def test_relocalisation_waits_for_the_calm_its_search_requires(self):
        # The search stops at once without calm: starting it anyway looped at the tick rate.
        needs = self.s.besoins.values()
        contexts = {
            'agitated': (self.s.brain, 'agitated', True),
            'night': (self.s, 'day_phase', SimpleNamespace(phase='nuit', sleepy=True)),
            'tired': (self.s.besoins, 'values', Mock(return_value=dict(needs, repos=.1))),
        }
        for name, (target, attr, value) in contexts.items():
            with self.subTest(context=name):
                previous = getattr(target, attr, None)
                setattr(target, attr, value)
                try:
                    for step in range(3):
                        self.assertFalse(self.s._moteur_world_dispatch(self.c, self.now + step * .1))
                finally:
                    setattr(target, attr, previous)
                self.start.assert_not_called()
                self.assertEqual(self.s.world.relocalisation(self.now)['etat'], 'perdu')
        self.assertTrue(self.dispatch())
        self.start.assert_called_once()

    def test_relocalisation_retries_are_spaced(self):
        self.assertTrue(self.dispatch())
        # The search stopped (for any reason): the frame is still lost.
        self.s.charger_search = None
        self.s.world.relocalisation_failed()
        retry = self.s.MOTEUR_RELOCALISE_RETRY_S
        self.assertFalse(self.s._moteur_world_dispatch(self.c, self.now + .1))
        self.assertFalse(self.s._moteur_world_dispatch(self.c, self.now + retry - .1))
        self.assertEqual(self.start.call_count, 1)
        self.assertTrue(self.s._moteur_world_dispatch(self.c, self.now + retry))
        self.assertEqual(self.start.call_count, 2)


if __name__ == '__main__':
    unittest.main()
