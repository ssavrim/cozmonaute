"""Synthetic metric geometry; these tests do not validate hardware thresholds."""

from cozmonaute import i18n
from dataclasses import replace
import math
import unittest

import cv2
import numpy as np

from cozmonaute.perception import CUBE_MARKER_MM, DEFAULT_CALIBRATION
from cozmonaute.cube_stacks import (
    CUBE_SIZE_MM, FUSION_WINDOW_S, MAX_UNCERTAINTY_MM, RECENT_S,
    CubePosition, MarkerSighting, estimate_position, fuse_sightings,
    on_top_of, positions_from_detection,
)

ORIGIN = (0, 0, 45)
MAPPING = {'MARKER_LIGHTCUBE1_FRONT': 'LIGHTCUBE1', 'MARKER_LIGHTCUBE2_FRONT': 'LIGHTCUBE2'}


def geometry(center, cube='LIGHTCUBE1', *, yaw=25, tilt=0, head=0, at=10, frame_id=0):
    """Build a face from cube truth, without using the estimator's transform."""
    yaw, tilt, head = map(math.radians, (yaw, tilt, head))
    right = np.array([math.sin(yaw), -math.cos(yaw), 0])
    up = np.array([0., 0., 1.])
    outward = np.cross(right, up)
    axes = np.column_stack((right, up, outward))
    axes = cv2.Rodrigues(np.array([tilt, 0., 0.]))[0] @ axes
    face_center = np.array(center) + axes[:, 2] * CUBE_SIZE_MM / 2
    relative = face_center - ORIGIN
    # Optical right = -left, down = sin(head)*forward - cos(head)*up.
    def optical(vector):
        x, y, z = vector
        return np.array([-y, math.sin(head) * x - math.cos(head) * z,
                         math.cos(head) * x + math.sin(head) * z])
    rotation = np.column_stack([optical(axes[:, i]) for i in range(3)])
    return MarkerSighting(cube, tuple(optical(relative)), tuple(cv2.Rodrigues(rotation)[0].ravel()),
                          math.degrees(head), at, frame_id)


def projected_row(sighting, noise=0, rng=None):
    half = CUBE_MARKER_MM / 2
    points = np.array([[-half, half, 0], [half, half, 0], [half, -half, 0], [-half, -half, 0]], float)
    pixels = cv2.projectPoints(points, np.array(sighting.rotation_vector_rad),
                               np.array(sighting.translation_mm),
                               np.array(DEFAULT_CALIBRATION['camera_matrix']), None)[0][:, 0, :]
    if noise:
        pixels += rng.normal(0, noise, pixels.shape)
    return {'corners_xy': pixels.tolist(),
            'match': {'accepted': True, 'name': f'MARKER_{sighting.cube}_FRONT'}}


def detect(truth, *, noise=0, rng=None, **kwargs):
    sighting = geometry(truth, **kwargs)
    rows = positions_from_detection({'observations': [projected_row(sighting, noise, rng)]},
                                    sighting.head_deg, sighting.at, MAPPING,
                                    camera_origin_mm=ORIGIN, frame_id=sighting.frame_id)
    if len(rows) != 1:
        raise AssertionError(f'Expected one visible face at {truth}: {rows}')
    return rows[0]


def position(cube='LIGHTCUBE1', center=(220, 0, 22), **kwargs):
    return CubePosition(cube, center, kwargs.pop('uncertainty_mm', 3),
                        kwargs.pop('level_error_rad', 0), kwargs.pop('at', 10), **kwargs)


class PositionTests(unittest.TestCase):
    def test_exact_full_pose_centers_all_axes_and_head_angles(self):
        for head in (-20, 0, 25):
            for yaw in (-55, 0, 45):
                for center in ((180, -18, 22), (320, 40, 66)):
                    with self.subTest(head=head, yaw=yaw, center=center):
                        result = estimate_position(geometry(center, head=head, yaw=yaw), ORIGIN)
                        np.testing.assert_allclose(result.center_mm, center, atol=1e-9)
                        self.assertAlmostEqual(result.level_error_rad, 0, delta=1e-7)
                        self.assertGreater(result.uncertainty_mm, 0)

    def test_camera_origin_is_explicit_and_defaults_to_pivot(self):
        sighting = geometry((220, 10, 66))
        np.testing.assert_allclose(estimate_position(sighting).center_mm, (220, 10, 21), atol=1e-8)

    def test_marker_winding_does_not_reverse_inward_offset(self):
        sighting = geometry((220, 0, 22))
        rotation = cv2.Rodrigues(np.array(sighting.rotation_vector_rad))[0]
        rotation[:, 1:] *= -1
        reversed_pose = replace(sighting, rotation_vector_rad=tuple(cv2.Rodrigues(rotation)[0].ravel()))
        np.testing.assert_allclose(estimate_position(reversed_pose, ORIGIN).center_mm, (220, 0, 22), atol=1e-8)

    def test_uncertainty_grows_with_distance_and_grazing_angle(self):
        near = estimate_position(geometry((160, 0, 45), yaw=0), ORIGIN)
        far = estimate_position(geometry((400, 0, 45), yaw=0), ORIGIN)
        grazing = estimate_position(geometry((400, 0, 45), yaw=75), ORIGIN)
        self.assertLess(near.uncertainty_mm, far.uncertainty_mm)
        self.assertLess(far.uncertainty_mm, grazing.uncertainty_mm)

    def test_projection_solver_roundtrip_with_head_and_orientation(self):
        for head in (-8, 0, 12):
            for yaw in (-40, 25, 50):
                result = detect((240, 8, 44), head=head, yaw=yaw)
                np.testing.assert_allclose(result.center_mm, (240, 8, 44), atol=1e-4)
                self.assertLess(result.level_error_rad, 1e-5)

    def test_multiple_cube_faces_and_identity_filter(self):
        rows = [projected_row(geometry((220, 0, 22))),
                projected_row(geometry((220, 0, 66), cube='LIGHTCUBE2'))]
        rows += [{'match': {'accepted': False, 'name': 'MARKER_LIGHTCUBE1_FRONT'}},
                 {'match': {'accepted': True, 'name': 'OTHER_OBJECT'}},
                 {'match': {'accepted': True, 'name': 'MARKER_LIGHTCUBE1_FRONT'}, 'corners_xy': []}]
        result = positions_from_detection({'observations': rows}, 0, 10, MAPPING, camera_origin_mm=ORIGIN)
        self.assertEqual([r.cube for r in result], ['LIGHTCUBE1', 'LIGHTCUBE2'])
        self.assertTrue(on_top_of(result[1], result[0], 10).on_top)
        self.assertEqual(positions_from_detection({'observations': rows}, 0, 10, {}), [])

    def test_invalid_input_is_rejected(self):
        sighting = geometry((220, 0, 22))
        for changes in ({'translation_mm': (0, 0, -1)}, {'translation_mm': (0, math.nan, 20)},
                        {'rotation_vector_rad': (0, 0)}, {'head_deg': math.inf}, {'at': math.nan}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                estimate_position(replace(sighting, **changes))
        with self.assertRaises(ValueError):
            position(uncertainty_mm=0)
        with self.assertRaises(ValueError):
            position(center=(0, math.nan, 0))

    def test_tilt_is_preserved_and_motion_flags_propagate(self):
        result = estimate_position(replace(geometry((220, 0, 22), tilt=25), accelerometer_moving=True), ORIGIN)
        self.assertAlmostEqual(math.degrees(result.level_error_rad), 25, delta=1e-6)
        self.assertTrue(result.moving)
        rows = positions_from_detection({'observations': [projected_row(geometry((220, 0, 22)))]},
                                        0, 10, MAPPING, moving_cubes={'LIGHTCUBE1'})
        self.assertTrue(rows[0].moving)


class FusionTests(unittest.TestCase):
    def test_projected_noisy_sightings_reduce_error_without_false_precision(self):
        rng = np.random.default_rng(18)
        truth = (260, 5, 22)
        found = [detect(truth, noise=.15, rng=rng, at=10 + i * .05) for i in range(12)]
        fused = fuse_sightings(found, 10.6)
        self.assertEqual(fused.samples, 12)
        self.assertEqual(fused.at, found[-1].at)
        self.assertFalse(fused.moving)
        self.assertLess(np.linalg.norm(np.subtract(fused.center_mm, truth)), 3)
        self.assertLess(fused.uncertainty_mm, max(p.uncertainty_mm for p in found))
        self.assertGreaterEqual(fused.uncertainty_mm, 2)

    def test_window_excludes_old_and_future_and_empty_is_none(self):
        self.assertIsNone(fuse_sightings([], 10))
        self.assertIsNone(fuse_sightings([position(at=9), position(at=11)], 10))
        fused = fuse_sightings([position(at=9), position(at=10)], 10)
        self.assertEqual(fused.samples, 1)
        self.assertIsNotNone(fuse_sightings([position(at=10 - FUSION_WINDOW_S)], 10))

    def test_mixed_frames_and_identities_are_errors(self):
        for other in (position(cube='LIGHTCUBE2'), position(frame_id=1)):
            with self.assertRaises(ValueError):
                fuse_sightings([position(), other], 10)
        for value in (0, -1, math.nan):
            with self.assertRaises(ValueError):
                fuse_sightings([], 10, value)

    def test_precision_weighting_and_scatter(self):
        fused = fuse_sightings([position(center=(200, 0, 22), uncertainty_mm=2),
                                position(center=(220, 0, 22), uncertainty_mm=10)], 10)
        self.assertLess(fused.center_mm[0], 202)
        self.assertGreater(fused.uncertainty_mm, 3)
        spread = fuse_sightings([position(center=(160, 0, 22)), position(center=(280, 0, 22))], 10)
        self.assertGreater(spread.uncertainty_mm, MAX_UNCERTAINTY_MM)

    def test_visual_motion_and_radio_motion_survive_fusion(self):
        fused = fuse_sightings([position(at=9.5), position(center=(250, 0, 22), at=10)], 10)
        self.assertTrue(fused.moving)
        fused = fuse_sightings([position(at=9.5, moving=True), position(at=10)], 10)
        self.assertTrue(fused.moving)
        self.assertFalse(fuse_sightings([position(), position()], 10).moving)

    def test_fast_image_cadence_still_detects_motion_across_window(self):
        positions = [position(center=(220 + i * 3, 0, 22), at=9.5 + i * .05) for i in range(11)]
        self.assertTrue(fuse_sightings(positions, 10).moving)

    def test_different_marker_faces_fuse_to_same_center(self):
        center = (220, 0, 22)
        estimates = [estimate_position(geometry(center, yaw=yaw, at=10 + i * .05), ORIGIN)
                     for i, yaw in enumerate((-60, 30))]
        fused = fuse_sightings(estimates, 10.1)
        np.testing.assert_allclose(fused.center_mm, center, atol=1e-8)
        self.assertFalse(fused.moving)


class SupportTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language('en')

    def setUp(self):
        self.bottom = position()
        self.top = position('LIGHTCUBE2', (220, 0, 66))

    def assertRejected(self, top=None, bottom=None, **kwargs):
        result = on_top_of(top if top is not None else self.top,
                           bottom if bottom is not None else self.bottom, 10, **kwargs)
        self.assertFalse(result.on_top, result.explanation)
        self.assertEqual(result.confidence, 0)
        self.assertTrue(result.explanation)
        return result

    def test_positive_french_explanation_and_confidence(self):
        i18n.set_language('fr')
        result = on_top_of(self.top, self.bottom, 10)
        self.assertTrue(result.on_top)
        self.assertEqual(result.explanation, 'cube 2 sur cube 1')
        self.assertGreater(result.confidence, .5)
        self.assertLessEqual(result.confidence, 1)
        worse = on_top_of(replace(self.top, center_mm=(225, 0, 68), uncertainty_mm=5), self.bottom, 10)
        self.assertTrue(worse.on_top)
        self.assertLess(worse.confidence, result.confidence)

    def test_twenty_projected_noisy_stacks_varied_distance_orientation(self):
        rng = np.random.default_rng(23)
        successes = 0
        for index in range(20):
            distance = 175 + index * 8
            y = rng.uniform(-12, 12)
            yaw = rng.choice([-1, 1]) * rng.uniform(20, 45)
            head = rng.uniform(-5, 5)
            bottom = detect((distance, y, 22), yaw=yaw, head=head, noise=.1, rng=rng)
            top = detect((distance, y, 66), cube='LIGHTCUBE2', yaw=yaw, head=head, noise=.1, rng=rng)
            successes += on_top_of(top, bottom, 10).on_top
        self.assertGreaterEqual(successes, 18)

    def test_protocol_eighty_projected_counterexamples(self):
        rng = np.random.default_rng(42)
        positives = 0
        for index in range(20):
            x = 185 + index * 5
            bottom = detect((x, 0, 22), noise=.1, rng=rng)
            # Same image column, but the upper cube is farther in depth.
            depth = detect((x + 65, 0, 66), cube='LIGHTCUBE2', noise=.1, rng=rng)
            held = detect((x, 0, 90), cube='LIGHTCUBE2', noise=.1, rng=rng)
            beside = detect((x, 50, 22), cube='LIGHTCUBE2', noise=.1, rng=rng)
            other_object = detect((x, 0, 66), cube='LIGHTCUBE2', noise=.1, rng=rng)
            for top, support in ((depth, bottom), (held, bottom), (beside, bottom), (other_object, None)):
                positives += on_top_of(top, support, 10).on_top
        self.assertEqual(positives, 0)

    def test_held_cube_radio_flags_even_at_contact_height(self):
        self.assertRejected(moving=True)
        self.assertRejected(accelerometer_moving=True)
        self.assertRejected(top=replace(self.top, moving=True))
        self.assertRejected(bottom=replace(self.bottom, moving=True))

    def test_gap_side_by_side_order_unknown_support_and_self(self):
        for center in ((220, 0, 90), (220, 0, 22), (220, 50, 66), (270, 0, 66)):
            self.assertRejected(top=replace(self.top, center_mm=center))
        self.assertFalse(on_top_of(self.bottom, self.top, 10).on_top)
        self.assertRejected(bottom=replace(self.bottom, cube='TABLE'))
        self.assertRejected(bottom=self.top)
        self.assertFalse(on_top_of(self.top, None, 10).on_top)
        self.assertFalse(on_top_of(None, self.bottom, 10).on_top)
        self.assertRejected(known_cubes=('LIGHTCUBE2',))

    def test_stale_future_different_frame_tilt_and_uncertainty(self):
        for cube in (replace(self.top, at=10 - RECENT_S), replace(self.top, at=11),
                     replace(self.top, frame_id=2), replace(self.top, level_error_rad=math.radians(20)),
                     replace(self.top, uncertainty_mm=MAX_UNCERTAINTY_MM + .1)):
            self.assertRejected(top=cube)
        self.assertRejected(bottom=replace(self.bottom, at=0))
        with self.assertRaises(ValueError):
            on_top_of(self.top, self.bottom, math.nan)

    def test_uncertainty_scales_tolerance_but_cannot_bridge_large_gaps(self):
        offset = replace(self.top, center_mm=(231, 0, 66), uncertainty_mm=1)
        precise_bottom = replace(self.bottom, uncertainty_mm=1)
        self.assertFalse(on_top_of(offset, precise_bottom, 10).on_top)
        self.assertTrue(on_top_of(replace(offset, uncertainty_mm=5), precise_bottom, 10).on_top)
        self.assertRejected(top=replace(self.top, center_mm=(240, 0, 66), uncertainty_mm=12))
        self.assertRejected(top=replace(self.top, center_mm=(220, 0, 80), uncertainty_mm=12))


if __name__ == '__main__':
    unittest.main()
