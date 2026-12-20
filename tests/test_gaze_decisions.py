"""Synthetic, deterministic checks for pure gaze decisions; no robot or I/O."""

from dataclasses import replace
import math
import unittest

import numpy as np

from cozmonaute import gaze_decisions as r


def face(identity='lea', point=(.5, .5), visits=0, name='Léa'):
    """Create a face with a caller-provided stable tracking id."""
    return r.Target(identity, 'face', point, name, visits)


class MotionTests(unittest.TestCase):
    def setUp(self):
        """Start each camera test with an independent 320x240 grayscale frame."""
        self.blank = np.zeros((240, 320), dtype=np.uint8)

    def test_first_and_stationary_frames(self):
        self.assertIsNone(r.detect_motion(None, self.blank))
        self.assertIsNone(r.detect_motion(self.blank, self.blank))

    def test_square_geometry_and_input_immutability(self):
        image = self.blank.copy()
        image[80:100, 120:140] = 255
        before = image.copy()
        blob = r.detect_motion(self.blank, image)
        self.assertEqual(blob.bbox, (120, 80, 20, 20))
        self.assertEqual(blob.area, 400)
        self.assertEqual(blob.centroid, (129.5, 89.5))
        self.assertEqual(blob.point, (129.5 / 319, 89.5 / 239))
        np.testing.assert_array_equal(image, before)
        self.assertFalse(self.blank.any())

    def test_moving_square_follows_leading_change(self):
        previous = self.blank.copy()
        previous[80:100, 120:140] = 200
        current = self.blank.copy()
        current[80:100, 125:145] = 200
        blob = r.detect_motion(previous, current)
        # Leading and trailing strips tie; the documented leftmost tie wins.
        self.assertEqual(blob.bbox, (120, 80, 5, 20))
        self.assertEqual(blob.area, 100)
        self.assertEqual(blob.centroid, (122., 89.5))

    def test_largest_region_not_combined_bounding_box(self):
        image = self.blank.copy()
        image[10:20, 10:20] = 100
        image[100:130, 200:230] = 100
        blob = r.detect_motion(self.blank, image)
        self.assertEqual(blob.bbox, (200, 100, 30, 30))
        self.assertEqual(blob.area, 900)

    def test_components_merge_across_runs(self):
        image = self.blank.copy()
        image[10:20, 10:14] = 200
        image[10:20, 20:24] = 200
        image[19, 10:24] = 200
        blob = r.detect_motion(self.blank, image)
        ys, xs = np.nonzero(image)
        self.assertEqual(blob.area, len(xs))
        self.assertEqual(blob.bbox, (10, 10, 14, 10))
        self.assertEqual(blob.centroid, (xs.mean(), ys.mean()))

    def test_diagonal_components_do_not_join(self):
        image = self.blank.copy()
        image[10:15, 10:15] = 100
        image[15:20, 15:20] = 100
        self.assertEqual(r.detect_motion(self.blank, image).area, 25)

    def test_noise_and_isolated_hot_pixels(self):
        rng = np.random.default_rng(123)
        previous = np.full((240, 320), 128, dtype=np.uint8)
        image = (previous.astype(np.int16) + rng.integers(-10, 11, previous.shape)).astype(np.uint8)
        image[::10, ::10] = 255
        self.assertIsNone(r.detect_motion(previous, image))
        image[73:93, 103:123] = 200
        self.assertEqual(r.detect_motion(previous, image).bbox, (103, 73, 20, 20))

    def test_global_lighting_change_and_next_frame_recovery(self):
        lit = np.full_like(self.blank, 100)
        self.assertIsNone(r.detect_motion(self.blank, lit))
        moved = lit.copy()
        moved[30:50, 60:80] = 200
        self.assertEqual(r.detect_motion(lit, moved).bbox, (60, 30, 20, 20))

    def test_near_threshold_noise_does_not_win_over_moving_square(self):
        for amplitude in (20, 25, 30):
            with self.subTest(amplitude=amplitude):
                rng = np.random.default_rng(123)
                previous = (128 + rng.integers(-amplitude, amplitude + 1,
                                              (240, 320))).astype(np.uint8)
                current = (128 + rng.integers(-amplitude, amplitude + 1,
                                             (240, 320))).astype(np.uint8)
                # Consecutive frames have independent sensor noise, including
                # differences above threshold. The square moves to the right.
                previous[80:100, 100:120] = 220
                current[80:100, 130:150] = 220
                blob = r.detect_motion(previous, current)
                self.assertIsNotNone(blob)
                self.assertGreaterEqual(blob.area, 400)
                self.assertLess(blob.area, 600)
                self.assertAlmostEqual(blob.centroid[1], 89.5, delta=2.)
                self.assertTrue(any(abs(blob.centroid[0] - x) < 2.
                                    for x in (109.5, 139.5)))
                x, y, width, height = blob.bbox
                self.assertLess(width, 40)
                self.assertLess(height, 40)
                self.assertLessEqual(y, 80)
                self.assertGreaterEqual(y + height, 100)

    def test_moderate_brightness_drift_is_removed(self):
        previous = np.full_like(self.blank, 100)
        image = np.full_like(self.blank, 120)
        self.assertIsNone(r.detect_motion(previous, image))
        image[30:50, 60:80] = 150
        self.assertEqual(r.detect_motion(previous, image).bbox, (60, 30, 20, 20))

    def test_subtraction_does_not_wrap_unsigned_pixels(self):
        previous = self.blank.copy()
        previous[40:50, 40:50] = 255
        blob = r.detect_motion(previous, self.blank)
        self.assertEqual(blob.area, 100)

    def test_invalid_frames(self):
        for frame in (np.zeros((0, 2)), np.zeros((2, 2, 3)), np.array([[math.nan]]),
                      np.array([[-1]]), np.array([[256]])):
            with self.assertRaises(ValueError):
                r.detect_motion(None, frame)
        with self.assertRaises(ValueError):
            r.detect_motion(self.blank, self.blank[:10])


class SelectionTests(unittest.TestCase):
    def setUp(self):
        """Create independent candidates for priority and timing tests."""
        self.lea = face(visits=20)
        self.other = face('tom', (.8, .3), 0, 'Tom')
        self.motion = r.Target('motion', 'motion', (.9, .2))
        self.cube = r.Target('cube-1', 'cube', (.2, .9))

    def test_initial_priorities_and_curiosity(self):
        choices = [self.cube, self.motion, self.other, self.lea]
        target, _ = r.select_target(choices, 0)
        self.assertEqual(target, self.lea)
        self.assertEqual(r.select_target(choices, 0, mood='curious')[0], self.motion)
        self.assertEqual(r.select_target(choices[:2], 0)[0], self.cube)
        self.assertEqual(choices, [self.cube, self.motion, self.other, self.lea])

    def test_newly_recognized_person_precedes_unknown_face(self):
        unknown = face('anonymous', visits=1000, name=None)
        known = face('known', visits=0)
        self.assertEqual(r.select_target([unknown, known], 0)[0], known)
        self.assertEqual(r.face_dwell(unknown), r.FACE_DWELL_S)

    def test_challenger_needs_confirmation_and_minimum_dwell(self):
        _, state = r.select_target([self.lea], 0)
        target, state = r.select_target([self.lea, self.motion], .1, state, 'curious')
        self.assertEqual(target, self.lea)
        target, state = r.select_target([self.lea, self.motion], .4, state, 'curious')
        self.assertEqual(target, self.lea)
        target, state = r.select_target([self.lea, self.motion], .7, state, 'curious')
        self.assertEqual(target, self.motion)
        self.assertEqual(state.since, .7)

    def test_brief_challenger_does_not_flicker(self):
        _, state = r.select_target([self.lea], 0)
        for now in (1., 2., 3.):
            target, state = r.select_target([self.lea, self.motion], now, state, 'curious')
            self.assertEqual(target, self.lea)
            target, state = r.select_target([self.lea], now + .1, state, 'curious')
            self.assertEqual(target, self.lea)
            self.assertIsNone(state.challenger)

    def test_positions_update_without_resetting_dwell(self):
        _, state = r.select_target([self.lea], 0)
        moved = face(point=(.6, .4), visits=20)
        target, state = r.select_target([moved], .1, state)
        self.assertEqual(target.point, (.6, .4))
        self.assertEqual(state.since, 0)

    def test_missing_target_holds_state_but_never_returns_stale_target(self):
        _, state = r.select_target([self.lea], 0)
        target, missing = r.select_target([self.cube], .1, state)
        self.assertIsNone(target)
        self.assertEqual(missing.target, self.lea)
        self.assertEqual(missing.seen_at, 0)
        target, _ = r.select_target([self.cube], .4, missing)
        self.assertEqual(target, self.cube)
        target, _ = r.select_target([self.lea], .2, missing)
        self.assertEqual(target, self.lea)

    def test_empty_and_outside_field(self):
        self.assertIsNone(r.select_target([], 0)[0])
        self.assertIsNone(r.select_target([face(point=(1.1, .5))], 0)[0])

    def test_multi_person_rotation_lingers_and_does_not_undo_switch(self):
        choices = [self.other, self.lea, face('zoe', (.1, .5), 2, 'Zoé')]
        original = list(choices)
        target, state = r.select_target(choices, 0)
        self.assertEqual(target, self.lea)
        dwell = r.face_dwell(target)
        self.assertGreater(dwell, r.face_dwell(self.other))
        target, state = r.select_target(list(reversed(choices)), dwell - .01, state)
        self.assertEqual(target, self.lea)
        target, state = r.select_target(choices, dwell + .01, state)
        self.assertEqual(target.id, 'zoe')
        target, state = r.select_target(choices, dwell + .1, state)
        self.assertEqual(target.id, 'zoe')
        now = state.since + r.face_dwell(target) + .01
        target, state = r.select_target(choices, now, state)
        self.assertEqual(target, self.other)
        target, _ = r.select_target(choices, now + r.face_dwell(target) + .01, state)
        self.assertEqual(target, self.lea)
        self.assertEqual(choices, original)

    def test_unknown_faces_rotate_by_tracking_id_without_persistent_identity(self):
        choices = [face('track-b', name=None), face('track-a', name=None)]
        target, state = r.select_target(choices, 0)
        self.assertEqual(target.id, 'track-a')
        target, _ = r.select_target(choices, r.FACE_DWELL_S + .01, state)
        self.assertEqual(target.id, 'track-b')
        self.assertLessEqual(r.face_dwell(face(visits=1e20)), r.FACE_DWELL_S + r.FACE_EXTRA_DWELL_S)

    def test_wary_glances_away_then_returns(self):
        target = face(point=(.9, .2))
        self.assertEqual(r.attention_point(target, 1., 1., 'wary'), target.point)
        self.assertEqual(r.attention_point(target, 2., 1., 'wary'), (.2, .65))
        self.assertEqual(r.attention_point(target, 1 + r.WARY_PERIOD_S, 1., 'wary'), target.point)
        self.assertEqual(r.attention_point(target, 2., 1.), target.point)

    def test_validation(self):
        with self.assertRaises(ValueError):
            r.select_target([self.lea, self.lea], 0)
        with self.assertRaises(ValueError):
            r.select_target([], 0, mood='invalid')
        with self.assertRaises(ValueError):
            r.select_target([], -1, r.SelectionState(now=0))
        for kind, point, familiarity in [('invalid', (.5, .5), 0), ('face', (math.nan, .5), 0),
                                         ('face', (.5, .5), -1)]:
            with self.assertRaises(ValueError):
                r.Target('id', kind, point, familiarity=familiarity)


class SmoothingAndMappingTests(unittest.TestCase):
    def test_exponential_response_and_equal_timestamps(self):
        state = r.smooth_gaze((1., 0.), 10.)
        self.assertEqual(state.point, (.5, .5))
        self.assertEqual(r.smooth_gaze((1., 0.), 10., state), state)
        state = r.smooth_gaze((1., 0.), 10. + r.SMOOTH_TAU_S, state)
        self.assertAlmostEqual(state.point[0], 1 - .5 * math.exp(-1))
        self.assertAlmostEqual(state.point[1], .5 * math.exp(-1))

    def test_frame_rate_independence_and_no_overshoot(self):
        initial = r.smooth_gaze((1., 1.), 0)
        whole = r.smooth_gaze((1., 1.), .2, initial)
        state = initial
        for now in np.linspace(.01, .2, 20):
            state = r.smooth_gaze((1., 1.), float(now), state)
            self.assertTrue(all(.5 <= v <= 1 for v in state.point))
        np.testing.assert_allclose(whole.point, state.point)
        self.assertEqual(r.smooth_gaze((99., -99.), 100, initial).point, (1., 0.))

    def test_mapping_default_shape_units_clamping_and_expression_preservation(self):
        center = r.face_parameters((.5, .5))
        self.assertEqual(len(center), 43)
        for i in (0, 1, 5, 6, 24, 25):
            self.assertEqual(center[i], 0)
        center[7], center[18], center[37] = .8, .25, .3
        before = center.copy()
        mapped = r.face_parameters((100., -100.), center)
        self.assertEqual(mapped[0:2], [r.FACE_X_UNITS, -r.FACE_Y_UNITS])
        self.assertEqual(mapped[5:7], [r.EYE_X_UNITS, -r.EYE_Y_UNITS])
        self.assertEqual(mapped[24:26], mapped[5:7])
        for i in set(range(43)) - {0, 1, 5, 6, 24, 25}:
            self.assertEqual(mapped[i], center[i])
        self.assertEqual(center, before)
        self.assertAlmostEqual((mapped[0] + mapped[5]) * r.PROCEDURAL_X_FACTOR, 17.6)
        self.assertAlmostEqual(abs(mapped[1] + mapped[6]) * r.PROCEDURAL_Y_FACTOR, 12.)

    def test_mapping_preserves_animated_eye_convergence(self):
        base = r.face_parameters((.5, .5))
        base[5], base[24] = 12., -12.
        base[6], base[25] = 2., -3.
        self.assertEqual(r.face_parameters((.5, .5), base), base)
        mapped = r.face_parameters((1., 0.), base)
        self.assertEqual(mapped[5], 12. + r.EYE_X_UNITS)
        self.assertEqual(mapped[24], -12. + r.EYE_X_UNITS)
        self.assertEqual(mapped[6], 2. - r.EYE_Y_UNITS)
        self.assertEqual(mapped[25], -3. - r.EYE_Y_UNITS)
        self.assertEqual(mapped[5] - mapped[24], 24.)
        self.assertEqual(base[5], 12.)
        # Default eyes leave 25 canvas pixels free on each side.
        self.assertLessEqual((r.FACE_X_UNITS + r.EYE_X_UNITS) * r.PROCEDURAL_X_FACTOR, 25.)
        self.assertLessEqual(r.FACE_Y_UNITS + r.EYE_Y_UNITS, 50.)

    def test_invalid_smoothing_and_mapping_inputs(self):
        for now, tau in [(math.nan, .1), (0, 0), (0, -1), (0, math.inf)]:
            with self.assertRaises(ValueError):
                r.smooth_gaze((.5, .5), now, tau=tau)
        with self.assertRaises(ValueError):
            r.smooth_gaze((.5, .5), 0, r.SmoothState(now=1))
        with self.assertRaises(ValueError):
            r.face_parameters((math.nan, .5))
        with self.assertRaises(ValueError):
            r.face_parameters((.5, .5), [0.] * 42)


class CameraFlickerTests(unittest.TestCase):
    def test_flicker_in_the_leftmost_columns_is_not_motion(self):
        still = np.zeros((240, 320), np.uint8)
        flicker = still.copy()
        flicker[40:200, :r.MOTION_NOISY_LEFT_COLUMNS] = 200
        self.assertIsNone(r.detect_motion(still, flicker))
        moved = flicker.copy()
        moved[100:120, 20:40] = 200
        self.assertEqual(r.detect_motion(still, moved).bbox, (20, 100, 20, 20))


class HandoffTests(unittest.TestCase):
    def test_margin_and_delay_boundaries(self):
        target = face(point=(r.EDGE_MARGIN, 1 - r.EDGE_MARGIN))
        _, state = r.handoff(target, 0)
        movement, state = r.handoff(target, r.HEAD_DELAY_S - .001, state)
        self.assertEqual(movement, r.Handoff())
        movement, state = r.handoff(target, r.HEAD_DELAY_S, state)
        self.assertLess(movement.head_deg, 0)
        self.assertEqual(movement.body_deg, 0)
        movement, _ = r.handoff(target, r.BODY_DELAY_S, state)
        self.assertGreater(movement.body_deg, 0)

    def test_center_never_requests_movement(self):
        state = r.HandoffState()
        for now in (0., 1., 100.):
            movement, state = r.handoff(face(), now, state)
            self.assertEqual(movement, r.Handoff())

    def test_head_before_body_and_cooldown(self):
        target = face(point=(1., 0.))
        movement, state = r.handoff(target, 0)
        self.assertEqual(movement, r.Handoff())
        movement, state = r.handoff(target, r.HEAD_DELAY_S + .01, state)
        self.assertEqual(movement.head_deg, r.MAX_HEAD_DEG)
        self.assertEqual(movement.body_deg, 0)
        movement, state = r.handoff(target, r.BODY_DELAY_S + .01, state)
        self.assertEqual(movement.body_deg, -r.MAX_BODY_DEG)
        self.assertEqual(movement.head_deg, 0)
        movement, state = r.handoff(target, r.BODY_DELAY_S + .02, state)
        self.assertEqual(movement, r.Handoff())
        movement, _ = r.handoff(target, 2., state)
        self.assertEqual(movement.head_deg, r.MAX_HEAD_DEG)
        self.assertEqual(movement.body_deg, -r.MAX_BODY_DEG)

    def test_opposite_signs_and_bounds(self):
        target = face(point=(.01, .99))
        _, state = r.handoff(target, 0)
        movement, _ = r.handoff(target, 1., state)
        self.assertLess(movement.head_deg, 0)
        self.assertGreater(movement.body_deg, 0)
        self.assertLessEqual(abs(movement.head_deg), r.MAX_HEAD_DEG)
        self.assertLessEqual(abs(movement.body_deg), r.MAX_BODY_DEG)

    def test_center_direction_and_identity_changes_reset_edge_timer(self):
        target = face(point=(.99, .5))
        for changed in (face(point=(.5, .5)), face(point=(.01, .5)),
                        face('other', point=(.99, .5))):
            with self.subTest(changed=changed):
                _, state = r.handoff(target, 0)
                movement, state = r.handoff(changed, .7, state)
                self.assertEqual(movement.body_deg, 0)
                movement, _ = r.handoff(changed, .9, state)
                self.assertEqual(movement.body_deg, 0)

    def test_axis_timers_are_independent(self):
        _, state = r.handoff(face(point=(.99, .5)), 0)
        _, state = r.handoff(face(point=(.99, .01)), .25, state)
        movement, state = r.handoff(face(point=(.99, .01)), .4, state)
        self.assertLess(movement.body_deg, 0)
        self.assertEqual(movement.head_deg, 0)
        movement, _ = r.handoff(face(point=(.99, .01)), .5, state)
        self.assertGreater(movement.head_deg, 0)

    def test_loss_pivots_once_searches_briefly_and_reacquisition_resets_timer(self):
        target = face(point=(.99, .01))
        _, state = r.handoff(target, 0)
        movement, state = r.handoff(None, .1, state)
        self.assertEqual(movement, r.Handoff(r.MAX_HEAD_DEG, -r.MAX_BODY_DEG, (1., 0.)))
        movement, state = r.handoff(None, .4, state)
        self.assertIsNotNone(movement.search_point)
        self.assertEqual((movement.head_deg, movement.body_deg), (0., 0.))
        movement, state = r.handoff(None, 2., state)
        self.assertEqual(movement, r.Handoff())
        movement, state = r.handoff(target, 3., state)
        self.assertEqual(movement, r.Handoff())
        movement, _ = r.handoff(target, 3.1, state)
        self.assertEqual(movement, r.Handoff())

    def test_side_exit_from_center_pivots_but_central_loss_does_not(self):
        for x, sign in ((1.2, -1), (-.2, 1)):
            with self.subTest(x=x):
                _, state = r.handoff(face(), 0)
                movement, state = r.handoff(face(point=(x, .5)), .1, state)
                self.assertEqual(movement.body_deg, sign * r.MAX_BODY_DEG)
                self.assertIsNotNone(movement.search_point)
                movement, _ = r.handoff(None, 2., state)
                self.assertEqual(movement, r.Handoff())
        _, state = r.handoff(face(), 0)
        self.assertEqual(r.handoff(None, .1, state)[0].body_deg, 0.)
        self.assertEqual(r.handoff(face(point=(.5, -1)), .1, state)[0].body_deg, 0.)
        self.assertEqual(r.handoff(face('other', (1.2, .5)), .1, state)[0].body_deg, 0.)

    def test_loss_at_top_or_bottom_tilts_the_head_only(self):
        for y, sign in ((.05, 1), (.95, -1)):
            with self.subTest(y=y):
                _, state = r.handoff(face(point=(.5, y)), 0)
                movement, _ = r.handoff(None, .1, state)
                self.assertEqual((movement.head_deg, movement.body_deg), (sign * r.MAX_HEAD_DEG, 0.))

    def test_side_loss_respects_body_cooldown(self):
        target = face(point=(1., .5))
        _, state = r.handoff(target, 0)
        movement, state = r.handoff(target, r.BODY_DELAY_S, state)
        self.assertEqual(movement.body_deg, -r.MAX_BODY_DEG)
        movement, state = r.handoff(None, r.BODY_DELAY_S + .01, state)
        self.assertEqual(movement.body_deg, 0.)
        movement, _ = r.handoff(None, 3., state)
        self.assertEqual(movement, r.Handoff())

    def test_explicit_out_of_field_and_no_target_at_start(self):
        movement, _ = r.handoff(face(point=(1.2, .2)), 0)
        self.assertEqual(movement, r.Handoff(search_point=(1., .1)))
        self.assertEqual(r.handoff(None, 0)[0], r.Handoff())
        with self.assertRaises(ValueError):
            r.handoff(None, -1, r.HandoffState(now=0))


class PipelineTests(unittest.TestCase):
    def test_motion_blob_can_be_used_as_target(self):
        previous = np.zeros((240, 320), dtype=np.uint8)
        current = previous.copy()
        current[80:100, 200:220] = 100
        blob = r.detect_motion(previous, current)
        target = r.Target('motion', 'motion', blob.point)
        _, state = r.step([target], 0, mood='curious')
        decision, state = r.step([target], .1, state, 'curious')
        self.assertGreater(decision.point[0], .5)
        self.assertLess(decision.point[1], .5)
        self.assertEqual(decision.target, target)
        self.assertEqual(len(r.face_parameters(decision.point)), 43)

    def test_stop_wins_and_restart_earns_dwell_again(self):
        target = face(point=(1., 0.))
        _, state = r.step([target], 0)
        decision, state = r.step([target], 1., state)
        self.assertNotEqual(decision.movement, r.Handoff())
        decision, state = r.step([target], 1.1, state, stopped=True)
        self.assertEqual(decision, r.GazeDecision(None, (.5, .5), r.Handoff()))
        decision, state = r.step([target], 1.2, state)
        self.assertEqual(decision.movement, r.Handoff())

    def test_wary_avoidance_is_eye_only(self):
        target = face(point=(1., .5))
        _, state = r.step([target], 0, mood='wary')
        decision, state = r.step([target], 1., state, 'wary')
        self.assertEqual(decision.movement, r.Handoff())
        self.assertLess(decision.point[0], .5)
        decision, _ = r.step([target], r.WARY_PERIOD_S, state, 'wary')
        self.assertEqual(decision.movement.body_deg, -r.MAX_BODY_DEG)
        self.assertGreater(decision.point[0], .5)

    def test_wary_edge_handoff_survives_several_avoidance_cycles(self):
        target = face(point=(1., 0.))
        state = r.GazeState()
        body_times, head_times = [], []
        for now in np.arange(0., 9.6, .1):
            decision, next_state = r.step([target], float(now), state, 'wary')
            avoiding = r.attention_point(target, float(now), 0., 'wary') != target.point
            if avoiding:
                self.assertEqual(decision.movement, r.Handoff())
                self.assertEqual(next_state.handoff,
                                 replace(state.handoff, now=float(now)))
            if decision.movement.body_deg:
                body_times.append(now)
            if decision.movement.head_deg:
                head_times.append(now)
            state = next_state
        self.assertGreaterEqual(len(body_times), 3)
        self.assertGreaterEqual(len(head_times), 3)
        for times in (head_times, body_times):
            self.assertTrue(all(b - a >= r.HANDOFF_COOLDOWN_S
                                for a, b in zip(times, times[1:])))

    def test_wary_avoidance_preserves_head_cooldown_on_return(self):
        target = face(point=(1., 0.))
        _, state = r.step([target], 0, mood='wary')
        decision, state = r.step([target], .4, state, 'wary')
        self.assertEqual(decision.movement.head_deg, r.MAX_HEAD_DEG)
        _, state = r.step([target], .7, state, 'wary')
        # A mood change ends avoidance before the previous request cools down.
        decision, _ = r.step([target], .8, state, 'neutral')
        self.assertEqual(decision.movement.head_deg, 0.)

    def test_explicit_side_exit_is_passed_through_selection(self):
        _, state = r.step([face()], 0)
        decision, _ = r.step([face(point=(1.1, .5))], .1, state)
        self.assertIsNone(decision.target)
        self.assertEqual(decision.movement.body_deg, -r.MAX_BODY_DEG)
        self.assertIsNotNone(decision.movement.search_point)

    def test_loss_search_expires_then_centres(self):
        target = face(point=(.9, .5))
        _, state = r.step([target], 0)
        decision, state = r.step([], .1, state)
        self.assertIsNone(decision.target)
        self.assertEqual(decision.movement.search_point, (1., .6))
        decision, state = r.step([], 2., state)
        self.assertEqual(decision.movement, r.Handoff())
        self.assertAlmostEqual(decision.point[0], .5, places=6)

    def test_replaying_same_state_is_deterministic_and_does_not_mutate_it(self):
        _, state = r.step([face()], 0)
        before = repr(state)
        candidates = [face(point=(.8, .1))]
        self.assertEqual(r.step(candidates, 1., state), r.step(candidates, 1., state))
        self.assertEqual(repr(state), before)


if __name__ == '__main__':
    unittest.main()
