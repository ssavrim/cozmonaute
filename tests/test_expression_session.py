"""Companion reaction variety, bounded procedural modulation and intention outcomes."""
import random
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute import expression, vie
from cozmonaute.reactions import TriggerLibrary, choose
from test_vie_session import SessionFixture


class ExpressionWiringTests(SessionFixture, unittest.TestCase):
    def test_reaction_clips_and_phrases_never_repeat_when_alternatives_exist(self):
        library = TriggerLibrary('.', ('clip_a', 'clip_b'), random.Random(1))
        library._groups = {'OnSawNewUnnamedFace': [{'Name': 'clip_a', 'Weight': 1}, {'Name': 'clip_b', 'Weight': 2}]}
        chooser = expression.VariantChooser(random.Random(1))
        choices = [choose('face_greet', library, chooser=chooser, moods={'sociabilite': .5}, stage='enfant',
                          traits={'affectueux': 1.1}) for _ in range(12)]
        for previous, current in zip(choices, choices[1:]):
            self.assertNotEqual(previous[0], current[0])
            self.assertNotEqual(previous[2], current[2])

    def test_baby_and_night_reactions_are_wordless_but_a_child_can_greet_by_name(self):
        self.born()
        played = []
        self.s._play_companion_clip = lambda *args: played.append(args)
        self.s.face_name = 'Alice'
        with patch('cozmonaute.robot.threading.Thread') as thread:
            thread.side_effect = lambda target, args, **kw: SimpleNamespace(start=lambda: target(*args))
            self.s._companion_react('face_known', self.s.client, time.monotonic())
            self.assertIsNone(played[-1][1])
            self.s.memoire.set_life(stade='enfant')
            self.s._life_tick(force=True)
            self.s._companion_react('face_known', self.s.client, time.monotonic())
            self.assertIn('Alice', played[-1][1])
            self.s.day_phase = vie.compute_day_phase('23:00')
            self.s._companion_react('face_known', self.s.client, time.monotonic())
            self.assertIsNone(played[-1][1])

    def test_own_sequences_use_modulation_and_smooth_faces_with_bounded_motion(self):
        from pycozmo.protocol_encoder import AnimHead, AnimLift, DisplayImage, OutputAudio
        self.born()
        self.s.variant_chooser.rng.seed(7)
        with patch('cozmonaute.robot.expression.modulate_parameters', wraps=expression.modulate_parameters) as modulate:
            clip = self.s._build_expression_clip('rea:joie')
            self.assertEqual(modulate.call_args.args[1], 'bebe')
        packets = [packet for frame in clip.keyframes.values() for packet in frame]
        self.assertGreater(len([p for p in packets if isinstance(p, DisplayImage)]), 8)
        self.assertTrue(any(isinstance(p, OutputAudio) for p in packets))
        for packet in packets:
            if isinstance(packet, AnimHead):
                self.assertTrue(-25 <= packet.angle_deg <= 44)
            if isinstance(packet, AnimLift):
                self.assertTrue(32 <= packet.height_mm <= 48)
        still = self.s._build_expression_clip('rea:joie', still=True)
        self.assertFalse(any(isinstance(p, (AnimHead, AnimLift)) for frame in still.keyframes.values() for p in frame))

    def test_lift_modulation_scales_from_rest_and_always_finishes_at_rest(self):
        from pycozmo.protocol_encoder import AnimLift
        from cozmonaute.sequences import EXPRESSIVE
        self.born()
        for amplitude in (.5, 1.5):
            parameters = expression.modulate_parameters(vary=False)
            parameters['amplitude_factor'] = amplitude
            with self.subTest(amplitude=amplitude), \
                    patch('cozmonaute.robot.expression.modulate_parameters', return_value=parameters), \
                    patch.dict(EXPRESSIVE, {'rea:test': lambda: ([(0, {}), (400, {})], [],
                                                               [(0, 100, 32), (150, 100, 60), (300, 100, 32)], [], [])}):
                clip = self.s._build_expression_clip('rea:test')
                lifts = [p.height_mm for at, packets in sorted(clip.keyframes.items()) for p in packets
                         if isinstance(p, AnimLift)]
                self.assertTrue(lifts)
                self.assertTrue(all(32 <= height <= 48 for height in lifts))
                self.assertEqual(lifts[1], min(48, 32 + 28 * amplitude))
                self.assertEqual(lifts[-1], 32)

    def test_cube_search_announces_then_reports_matching_outcome(self):
        self.born()
        now = time.monotonic()
        self.s.brain.start(now)
        with patch.object(self.s, '_turn_safe', return_value=True), patch.object(self.s, '_companion_react') as react:
            self.s._start_cube_search(self.s.client, now)
            self.assertIn('chercher_cube', self.s.intentions)
            self.assertIsNotNone(self.s.cube_search)
            self.s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
            self.s._cube_search_tick(now)
            self.assertIsNone(self.s.cube_search)
            self.assertNotIn('chercher_cube', self.s.intentions)
            self.assertEqual(react.call_args.args[0], 'cube_seen')
            self.assertGreater(self.s.humeurs.values()['confiance'], 0)

    def test_one_cube_discovery_and_search_completion_record_one_event(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        sighting = SimpleNamespace(kind='cube', name='MARKER_LIGHTCUBE1_FRONT', normals=(0,),
                                   x_mm=100, y_mm=0, distance_mm=100)
        s.CUBE_SIDE_FACES = ('_FRONT',)
        with patch.object(s, '_turn_safe', return_value=True), patch.object(s, '_companion_react'), \
                patch('cozmonaute.perception.detect_markers', return_value=[]), \
                patch('cozmonaute.perception.sightings', return_value=[sighting]):
            s._start_cube_search(s.client, now)
            s._watch_cubes(None, None, 0, ())
            s._cube_search_tick(time.monotonic())
        s.memoire.flush()
        self.assertIsNone(s.cube_search)
        self.assertEqual(s.memoire.count('cube_retrouve'), 1)

    def test_return_anticipates_without_motion_and_stop_cancels_it(self):
        self.born()
        now = time.monotonic()
        self.s.brain.start(now)
        with patch.object(self.s, '_begin_home') as begin:
            self.s._go_home(self.s.client, now, keep_companion=True)
            begin.assert_not_called()
            self.s._intention_tick(now + .2)
            begin.assert_not_called()
            self.s._intention_tick(now + .6)
            begin.assert_called_once()
            self.s._go_home(self.s.client, now + 1, keep_companion=True)
            self.s.command('stop', {})
            self.s._intention_tick(now + 2)
            self.assertEqual(begin.call_count, 1)

    def test_return_result_reacts_and_affects_the_matching_mood_once(self):
        self.born()
        self.s.brain.start(time.monotonic())
        self.s.intentions.add('aller_chargeur')
        with patch.object(self.s, '_companion_react') as react:
            self.s._finish_intention('aller_chargeur', 'failed', self.s.client)
            self.assertEqual(react.call_args.args[0], 'hesitate')
        self.assertAlmostEqual(self.s.humeurs.values()['confiance'], -.2, places=3)
        self.s._finish_intention('aller_chargeur', 'failed', self.s.client)
        self.assertAlmostEqual(self.s.humeurs.values()['confiance'], -.2, places=3)

    def test_legacy_wheel_setting_preserves_pending_return(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        with patch.object(s, '_begin_home') as begin:
            s._go_home(s.client, now, keep_companion=True)
            s.command('companion_settings', {'wheels': False})
            self.assertIsNotNone(s.pending_home)
            self.assertIn('aller_chargeur', s.intentions)
            s._intention_tick(now + .6)
            begin.assert_called_once()

    def test_delayed_return_rechecks_lifecycle_wheels_pickup_link_and_telemetry(self):
        self.born()
        s, now = self.s, time.monotonic()
        for context in ('wheels', 'sleep', 'pickup', 'fall', 'edge', 'link', 'stale', 'stop'):
            with self.subTest(context=context):
                s.brain.start(now)
                s.companion_wheels, s.lifecycle, s.state_at = True, 'awake', now
                s.client.conn.state, s.client.robot_status = s.client.conn.CONNECTED, 0
                s._go_home(s.client, now, keep_companion=True)
                if context == 'wheels':
                    s.companion_wheels = False
                elif context == 'sleep':
                    s.lifecycle = 'asleep'
                elif context in ('pickup', 'fall', 'edge'):
                    s.client.robot_status = {'pickup': 0x8, 'fall': 0x20, 'edge': 0x4000}[context]
                elif context == 'link':
                    s.client.conn.state = 0
                elif context == 'stale':
                    s.state_at = now - 10
                elif context == 'stop':
                    s.command('stop', {})
                with patch.object(s, '_begin_home') as begin, patch.object(s, '_companion_react') as react:
                    s._intention_tick(now + .6)
                    begin.assert_not_called()
                    react.assert_not_called()
                self.assertIsNone(s.pending_home)
                self.assertNotIn('aller_chargeur', s.intentions)

    def test_only_actual_docking_failures_penalize_the_mood(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        for intended in (False, True):
            for reason in ('Robot déconnecté', 'Liaison perdue', 'Robot soulevé ou bord détecté',
                           'Télémétrie trop ancienne', 'Erreur interne', 'Repère de position changé'):
                with self.subTest(reason=reason, intended=intended), \
                        patch.object(s, '_mood_event') as mood, patch.object(s, '_companion_react') as react:
                    s.docking = {'client': s.client, 'phase': 'reverse'}
                    if intended:
                        s.intentions.add('aller_chargeur')
                    s._finish_docking('failed', reason)
                    mood.assert_not_called()
                    react.assert_not_called()
                    self.assertNotIn('aller_chargeur', s.intentions)
        for intended in (False, True):
            with patch.object(s, '_mood_event') as mood, patch.object(s, '_companion_react'):
                s.docking = {'client': s.client, 'phase': 'reverse'}
                if intended:
                    s.intentions.add('aller_chargeur')
                s._finish_docking('failed', 'Délai dépassé')
                mood.assert_called_once_with('retour_chargeur_rate', data=None)

    def test_disconnect_clears_intentions_before_controller_teardown(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s._go_home(s.client, now, keep_companion=True)
        s.docking = {'client': s.client, 'phase': 'reverse'}
        with patch.object(s, '_companion_react') as react, patch.object(s, '_mood_event') as mood, \
                patch('cozmonaute.robot.threading.Thread') as worker:
            s._close_connection()
            react.assert_not_called()
            mood.assert_not_called()
            worker.assert_not_called()
        self.assertIsNone(s.pending_home)
        self.assertEqual(s.intentions, set())

    def test_catalog_reactions_are_silent_at_night(self):
        from pycozmo.anim import PreprocessedClip
        from pycozmo.protocol_encoder import OutputAudio
        self.born()
        self.s.day_phase = vie.compute_day_phase('23:00')
        face = object()
        original = PreprocessedClip({0: [OutputAudio(samples=bytes(744)), face]})
        with patch.object(self.s.media, 'build_animation', return_value=original):
            quiet = self.s._build_expression_clip('catalog_clip')
        self.assertEqual(quiet.keyframes[0], [face])
        self.assertEqual(len(original.keyframes[0]), 2)

    def test_priority_reactions_keep_the_first_playable_trigger_with_neutral_inputs(self):
        library = TriggerLibrary('.', ('preferred', 'fallback'), random.Random(1))
        library._groups = {
            'AcknowledgeFaceUnnamed': [{'Name': 'preferred'}],
            'AcknowledgeFaceNamed': [{'Name': 'fallback'}],
            'AskToBeRightedLeft': [{'Name': 'preferred'}],
            'WaitOnSideLoop': [{'Name': 'fallback'}],
        }
        for situation in ('face', 'stuck_left'):
            for _ in range(5):
                baseline = choose(situation, library)[0]
                actual = choose(situation, library, chooser=expression.VariantChooser(random.Random(4)))[0]
                self.assertEqual(actual, baseline)
                self.assertEqual(actual, 'preferred')
        library._groups['AcknowledgeFaceUnnamed'] = []
        self.assertEqual(choose('face', library, chooser=expression.VariantChooser())[0], 'fallback')

    def test_fixed_reactions_with_phrases_keep_the_original_clip_draws(self):
        baseline = TriggerLibrary('.', ('clip_a', 'clip_b'), random.Random(3))
        varied = TriggerLibrary('.', ('clip_a', 'clip_b'), random.Random(3))
        for library in (baseline, varied):
            library._groups = {'Shiver': [{'Name': 'clip_a', 'Weight': 1}, {'Name': 'clip_b', 'Weight': 2}]}
        chooser = expression.VariantChooser(random.Random(1))
        for _ in range(20):
            self.assertEqual(choose('hesitate', varied, chooser=chooser), choose('hesitate', baseline))
        self.assertEqual(chooser.history, {})
        self.assertEqual(varied.rng.getstate(), baseline.rng.getstate())

    def test_simple_reactions_preserve_existing_clips(self):
        from cozmonaute.sequences import animation
        self.born()
        for name in ('rea:bonjour', 'rea:curieux'):
            original = animation(name)
            with patch.object(self.s.media, 'build_animation', return_value=original) as build:
                self.assertIs(self.s._build_expression_clip(name), original)
                build.assert_called_once_with(name, motion=False, still=False)

    def test_simple_fallbacks_stay_silent_and_all_procedural_reactions_are_silent_at_night(self):
        from pycozmo.protocol_encoder import OutputAudio
        self.born()
        for name in ('rea:bonjour', 'rea:curieux'):
            clip = self.s._build_expression_clip(name)
            self.assertFalse(any(isinstance(p, OutputAudio) for frame in clip.keyframes.values() for p in frame))
        self.s.day_phase = vie.compute_day_phase('23:00')
        for name in ('rea:bonjour', 'rea:curieux', 'rea:joie'):
            clip = self.s._build_expression_clip(name)
            self.assertFalse(any(isinstance(p, OutputAudio) for frame in clip.keyframes.values() for p in frame))

    def test_successful_intentions_consume_the_brain_transition_and_clear_return_purpose(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.intentions.update(('aller_chargeur', 'chercher_cube'))
        s.home_purpose = 'rest'
        s.brain.memory.on_charger = False
        s.client.robot_status = 0x1000
        with patch.object(s, '_companion_react') as react:
            s._finish_intention('aller_chargeur', 'completed', s.client)
            s._brain_tick(now)
            self.assertEqual([call.args[0] for call in react.call_args_list], ['placed_on_charger'])
            self.assertIsNone(s.home_purpose)
            react.reset_mock()
            s.client.robot_status = 0
            s.cube_seen = {'at': now, 'distance': 100, 'xy': (100, 0)}
            s._finish_intention('chercher_cube', 'completed', s.client)
            s._brain_tick(now)
            self.assertEqual([call.args[0] for call in react.call_args_list], ['cube_seen'])
        s.home_purpose = 'rest'
        s._close_connection()
        self.assertIsNone(s.home_purpose)

    def test_successful_outcome_does_not_repeat_a_transition_the_brain_already_handled(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.brain.start(now)
        s.intentions.update(('aller_chargeur', 'chercher_cube'))
        s.home_purpose = 'rest'
        s.brain.memory.on_charger = True
        s.cube_search = {'started': now}
        s.brain.memory.last['cube_seen'] = now + 1
        with patch.object(s, '_companion_react') as react, patch.object(s, '_mood_event') as mood:
            s._finish_intention('aller_chargeur', 'completed', s.client)
            s._finish_intention('chercher_cube', 'completed', s.client)
            react.assert_not_called()
            self.assertEqual([call.args[0] for call in mood.call_args_list],
                             ['retour_chargeur_reussi', 'cube_retrouve'])
        self.assertIsNone(s.home_purpose)
        s.cube_search = None

    def test_a_return_that_cannot_start_clears_its_purpose(self):
        self.born()
        with patch.object(self.s, '_begin_home', side_effect=ValueError('Chargeur inconnu')):
            with self.assertRaises(ValueError):
                self.s._go_home(self.s.client, time.monotonic(), purpose='rest')
        self.assertIsNone(self.s.home_purpose)
