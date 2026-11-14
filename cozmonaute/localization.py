"""Independent marker-to-object geometry and explicit camera/world transforms.

Transforms map coordinates from the named source into the named destination.
Geometry presets describe the dimensions and frames of the charger and cubes.
Physical calibration, camera synchronization and radio association are pending.
"""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import re

import cv2
import numpy as np

from .markers import MAX_IMAGE_PIXELS, MarkerCatalog, finite_array, rectangle_pose_candidates
from .navigation import number, uint32


ENGINE_SHA256 = '02263c07f6bb60f4d7f351a3667dca84fd3e6c0fc6f838e18b5de7cf4e2989e1'


def checked_transform(value):
    matrix = finite_array(value, (4, 4), 'rigid transform').copy()
    rotation = matrix[:3, :3]
    if (not np.array_equal(matrix[3], [0, 0, 0, 1]) or (np.abs(rotation) > 1.000001).any()
            or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6, rtol=0)
            or not math.isclose(float(np.linalg.det(rotation)), 1., abs_tol=1e-6)
            or (np.abs(matrix[:3, 3]) > 1_000_000).any()):
        raise ValueError('Expected a proper rigid transform in millimetres')
    return matrix


def pose_transform(rotation_vector_rad, translation_mm):
    rotation = finite_array(rotation_vector_rad, (3,), 'rotation vector')
    translation = finite_array(translation_mm, (3,), 'translation')
    if (np.abs(rotation) > math.tau).any() or (np.abs(translation) > 1_000_000).any():
        raise ValueError('Pose outside supported range')
    result = np.eye(4)
    result[:3, :3] = cv2.Rodrigues(rotation)[0]
    result[:3, 3] = translation
    return result


def inverse_transform(value):
    matrix = checked_transform(value)
    result = np.eye(4)
    result[:3, :3] = matrix[:3, :3].T
    result[:3, 3] = -result[:3, :3] @ matrix[:3, 3]
    return checked_transform(result)


def articulated_camera_transform(body_from_pivot, pivot_from_camera_zero, head_angle_rad):
    """Use explicit mount geometry and the reviewed negative-Y head rotation."""
    angle = number(head_angle_rad, 'head_angle_rad', -math.pi, math.pi)
    return checked_transform(checked_transform(body_from_pivot)
                             @ pose_transform([0, -angle, 0], [0, 0, 0])
                             @ checked_transform(pivot_from_camera_zero))


def native_marker_models():
    """Return the reviewed geometric facts, without original visual templates."""
    marker_basis = pose_transform([math.pi / 2, 0, 0], [0, 0, 0])
    diagonal = (2 * math.pi / 3) / math.sqrt(3)
    faces = {
        'FRONT': ([0, 0, -math.pi / 2], [-22, 0, 0]),
        'BACK': ([0, 0, math.pi / 2], [22, 0, 0]),
        'LEFT': ([0, 0, math.pi], [0, 22, 0]),
        'RIGHT': ([0, 0, 0], [0, -22, 0]),
        'TOP': ([-diagonal, diagonal, -diagonal], [0, 0, 22]),
        'BOTTOM': ([diagonal, -diagonal, -diagonal], [0, 0, -22]),
    }
    result = {}
    for family, face in itertools.product(('I', 'J', 'K'), faces):
        rotation, translation = faces[face]
        result['MARKER_LIGHTCUBE' + family + '_' + face] = {
            'object_type': 'LIGHTCUBE' + family, 'marker_size_mm': [25, 25],
            'object_from_marker': (pose_transform(rotation, translation) @ marker_basis).tolist(),
            'object_bounds_mm': [-22, -22, -22, 22, 22, 22],
        }
    result['MARKER_CHARGER'] = {'object_type': 'CHARGER', 'marker_size_mm': [27, 20],
        'object_from_marker': (pose_transform([0, 0, -math.pi / 2], [86, 0, 22]) @ marker_basis).tolist(),
        'object_bounds_mm': [0, -40, 0, 96, 40, 31]}
    return {'format': 'cozmo-rea.object-models.v1', 'markers': result,
            'source': {'kind': 'reviewed-geometric-facts', 'engine_sha256': ENGINE_SHA256,
                       'hardware_validated': False}}


def validate_models(document):
    if not isinstance(document, dict) or document.get('format') != 'cozmo-rea.object-models.v1':
        raise ValueError('Unsupported object models')
    models = document.get('markers')
    if not isinstance(models, dict) or not 1 <= len(models) <= 64:
        raise ValueError('Expected between 1 and 64 marker models')
    for name, model in models.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 80 or not name.isascii() or not isinstance(model, dict):
            raise ValueError('Invalid marker model name')
        if set(model) - {'object_type', 'marker_size_mm', 'object_from_marker', 'object_bounds_mm'}:
            raise ValueError('Unknown marker model field')
        kind = model.get('object_type')
        if not isinstance(kind, str) or not 1 <= len(kind) <= 80 or not kind.isascii():
            raise ValueError('Invalid object type')
        size = model.get('marker_size_mm')
        if not isinstance(size, list) or len(size) != 2:
            raise ValueError('Expected marker width and height')
        for side in size:
            number(side, 'marker side', 1, 1000)
        checked_transform(model.get('object_from_marker'))
        if 'object_bounds_mm' in model:
            bounds = finite_array(model['object_bounds_mm'], (6,), 'object bounds')
            if (np.abs(bounds) > 10_000).any() or (bounds[:3] > bounds[3:]).any():
                raise ValueError('Invalid object bounds')
    return models


def object_pose_hypotheses(observation, catalog, model_document, calibration, image_size, world_from_camera=None):
    """Preserve each compatible orientation and PnP candidate for one image quad."""
    models = validate_models(model_document)
    world = checked_transform(world_from_camera) if world_from_camera is not None else None
    if not isinstance(observation, dict) or not isinstance(observation.get('match'), dict):
        raise ValueError('Expected marker observation')
    match = observation['match']
    result = {'candidates': [], 'pose_selected': False, 'hardware_validated': False,
              'radio_associated': False, 'capture_synchronization': 'unverified'}
    if match.get('accepted') is not True:
        return dict(result, reason='marker_not_accepted')
    if not isinstance(match.get('name'), str) or type(match.get('code')) is not int:
        raise ValueError('Invalid observation marker identity')
    model = models.get(match.get('name'))
    if model is None:
        return dict(result, reason='object_geometry_unavailable')
    variants = match.get('possible_variants')
    if (not isinstance(variants, list) or not 1 <= len(variants) <= 200
            or any(type(n) is not int or n not in catalog.variants for n in variants)
            or len(set(variants)) != len(variants)):
        raise ValueError('Invalid observation variant references')
    result['object_type'] = model['object_type']
    result['marker_name'] = match['name']
    object_from_marker = checked_transform(model['object_from_marker'])
    marker_from_object = inverse_transform(object_from_marker)
    orientation_missing = False
    for key in variants:
        variant = catalog.variants[key]
        if variant['code'] != match.get('code') or variant['name'] != match['name']:
            raise ValueError('Variant identity differs from observation')
        order = variant.get('canonical_corner_order')
        if order is None:
            orientation_missing = True
            continue
        corners = finite_array(observation.get('corners_xy'), (4, 2), 'observed corners')
        poses = rectangle_pose_candidates(corners[list(order)], *model['marker_size_mm'], calibration, image_size)
        for pose in poses['candidates']:
            camera_from_marker = pose_transform(pose['rotation_vector_rad'], pose['translation_mm'])
            camera_from_object = checked_transform(camera_from_marker @ marker_from_object)
            candidate = {'variant': key, 'reprojection_rms_px': pose['reprojection_rms_px'],
                         'solver': pose['solver'], 'camera_from_object': camera_from_object.tolist()}
            if world is not None:
                world_from_object = checked_transform(world @ camera_from_object)
                candidate['world_from_object'] = world_from_object.tolist()
                if 'object_bounds_mm' in model:
                    bounds = model['object_bounds_mm']
                    corners3d = np.asarray(list(itertools.product(*zip(bounds[:3], bounds[3:]))))
                    transformed = corners3d @ world_from_object[:3, :3].T + world_from_object[:3, 3]
                    low, high = transformed.min(axis=0), transformed.max(axis=0)
                    candidate['world_bounds_mm'] = np.concatenate((low, high)).tolist()
            result['candidates'].append(candidate)
    result['candidates'].sort(key=lambda row: row['reprojection_rms_px'])
    result['orientation_metadata_missing'] = orientation_missing
    if result['candidates']:
        result['reason'] = 'hypotheses'
    elif orientation_missing:
        result['reason'] = 'orientation_unavailable'
    else:
        result['reason'] = 'no_geometric_solution'
    return result


def read_json(path, limit):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Input JSON exceeds supported size')
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observations', type=Path, required=True)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--calibration', type=Path, required=True)
    models = parser.add_mutually_exclusive_group(required=True)
    models.add_argument('--native-models', action='store_true')
    models.add_argument('--models', type=Path)
    parser.add_argument('--world-context', type=Path)
    args = parser.parse_args()
    catalog = MarkerCatalog.load(args.catalog)
    document, observation_sha = read_json(args.observations, 2_000_000)
    calibration, calibration_sha = read_json(args.calibration, 8192)
    model_document = native_marker_models()
    model_sha = None
    if args.models:
        model_document, model_sha = read_json(args.models, 65536)
    validate_models(model_document)
    if not isinstance(document, dict) or document.get('format') != 'cozmo-rea.marker-observations.v1':
        raise ValueError('Unsupported observation report')
    inputs = document.get('inputs')
    if not isinstance(inputs, dict) or inputs.get('catalog_file_sha256') != catalog.file_sha256:
        raise ValueError('Observation and catalog identities differ')
    size = inputs.get('image_size')
    if (not isinstance(size, list) or len(size) != 2 or any(type(n) is not int or n < 16 for n in size)
            or size[0] * size[1] > MAX_IMAGE_PIXELS
            or not re.fullmatch(r'[0-9a-f]{64}', str(inputs.get('image_rgb_sha256')))):
        raise ValueError('Invalid observation image identity or dimensions')
    rows = document.get('observations')
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError('Unsupported observation count')
    context, context_sha, world = None, None, None
    if args.world_context:
        context, context_sha = read_json(args.world_context, 8192)
        if not isinstance(context, dict) or context.get('format') != 'cozmo-rea.camera-world-context.v1':
            raise ValueError('Unsupported world context')
        if context.get('image_rgb_sha256') != inputs.get('image_rgb_sha256') or not re.fullmatch(r'[0-9a-f]{64}', str(context.get('image_rgb_sha256'))):
            raise ValueError('World context identifies another image')
        uint32(context.get('origin_id'), 'origin_id')
        if not isinstance(context.get('session_reference'), str) or not re.fullmatch(r'[0-9a-f]{32}', context['session_reference']):
            raise ValueError('Invalid world session reference')
        capture = context.get('capture_id')
        if not isinstance(capture, str) or not 1 <= len(capture) <= 80:
            raise ValueError('Expected a capture identifier')
        world = checked_transform(context.get('world_from_camera'))
    result = {'format': 'cozmo-rea.object-hypotheses.v1', 'observations': [],
              'inputs': {'observation_report_sha256': observation_sha, 'catalog_file_sha256': catalog.file_sha256,
                         'calibration_file_sha256': calibration_sha, 'models_file_sha256': model_sha,
                         'world_context_file_sha256': context_sha},
              'software': {'opencv': cv2.__version__, 'numpy': np.__version__,
                           'implementation_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                           'markers_implementation_sha256': hashlib.sha256(Path(__file__).with_name('markers.py').read_bytes()).hexdigest()},
              'geometry_source': model_document.get('source', {'kind': 'caller-supplied-models'}),
              'hardware_validated': False, 'capture_synchronization': 'unverified'}
    if context:
        result['world_context'] = {key: context[key] for key in ('origin_id', 'session_reference', 'capture_id', 'image_rgb_sha256')}
    for observation in rows:
        result['observations'].append(object_pose_hypotheses(observation, catalog, model_document,
                                                            calibration, inputs.get('image_size'), world))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
