"""Independent, offline quadrilateral marker observations and camera-frame poses.

Supply a catalog, an image and, for metric poses, measured planar dimensions and
camera calibration. Catalogs are data supplied by the caller. No original
templates, camera intrinsics or physical dimensions are embedded here.
"""
import argparse
import base64
import binascii
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np


MAX_IMAGE_PIXELS = 1280 * 960
MAX_CATALOG_BYTES = 2_000_000


def finite_array(value, shape, label):
    try:
        array = np.asarray(value, dtype=np.float64)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('Invalid ' + label) from exc
    if array.shape != shape or not np.isfinite(array).all():
        raise ValueError('Invalid ' + label)
    return array


def gray_image(image):
    array = np.asarray(image)
    if array.dtype != np.uint8 or array.ndim not in (2, 3):
        raise ValueError('Expected an 8-bit grayscale or RGB image')
    height, width = array.shape[:2]
    if min(height, width) < 16 or height * width > MAX_IMAGE_PIXELS:
        raise ValueError('Image dimensions outside supported bounds')
    if array.ndim == 3:
        if array.shape[2] != 3:
            raise ValueError('Expected RGB image channels')
        array = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    return np.ascontiguousarray(array)


def checked_quad(value, width, height):
    """Accept four clockwise image corners, with any initial corner."""
    points = finite_array(value, (4, 2), 'quadrilateral')
    if (points < 0).any() or (points[:, 0] > width - 1).any() or (points[:, 1] > height - 1).any():
        raise ValueError('Quadrilateral outside image')
    edges = np.roll(points, -1, axis=0) - points
    following = np.roll(edges, -1, axis=0)
    cross = edges[:, 0] * following[:, 1] - edges[:, 1] * following[:, 0]
    area = float(cv2.contourArea(points.astype(np.float32)))
    if (cross <= 0).any() or area < 100 or np.linalg.norm(edges, axis=1).min() < 8:
        raise ValueError('Expected a sufficiently large convex clockwise quadrilateral')
    return points


def normalize_samples(values):
    """An independently chosen contrast normalization, with explicit rejection."""
    values = np.asarray(values, dtype=np.float32)
    low, high = np.percentile(values, [10, 90], axis=-1, keepdims=True)
    contrast = high - low
    normalized = np.clip((values - low) / np.maximum(contrast, 1), 0, 1)
    return normalized, contrast[..., 0]


class MarkerCatalog:
    def __init__(self, document):
        if not isinstance(document, dict) or document.get('format') != 'cozmo-rea.marker-catalog.v1':
            raise ValueError('Unsupported marker catalog')
        raw_points = document.get('points_xy')
        if not isinstance(raw_points, list) or not 16 <= len(raw_points) <= 1024:
            raise ValueError('Unsupported marker sample count')
        self.points = finite_array(raw_points, (len(raw_points), 2), 'sample points')
        if (self.points < 0).any() or (self.points > 1).any():
            raise ValueError('Sample points outside normalized square')
        variants = document.get('variants')
        samples = document.get('samples')
        if not isinstance(variants, list) or not 1 <= len(variants) <= 200:
            raise ValueError('Unsupported marker variant count')
        if not isinstance(samples, list) or not 1 <= len(samples) <= 800:
            raise ValueError('Unsupported marker template count')
        self.variants = {}
        for variant in variants:
            if not isinstance(variant, dict):
                raise ValueError('Invalid marker variant')
            key, code, name = variant.get('variant'), variant.get('code'), variant.get('name')
            if type(key) is not int or key < 0 or key in self.variants or type(code) is not int or not 0 <= code <= 65535:
                raise ValueError('Invalid or duplicate marker identity')
            if not isinstance(name, str) or not 1 <= len(name) <= 80 or not name.isascii():
                raise ValueError('Invalid marker name')
            self.variants[key] = {'variant': key, 'code': code, 'name': name}
            order = variant.get('canonical_corner_order')
            native_order = variant.get('native_corner_permutation')
            if native_order is not None:
                if (not isinstance(native_order, list) or len(native_order) != 4
                        or any(type(n) is not int for n in native_order) or sorted(native_order) != [0, 1, 2, 3]):
                    raise ValueError('Invalid native corner permutation')
                grid_to_clockwise = [0, 3, 1, 2]
                native_clockwise = [grid_to_clockwise[n] for n in native_order]
                converted = [native_clockwise[n] for n in (0, 2, 3, 1)]
                if order is not None and order != converted:
                    raise ValueError('Conflicting canonical corner orders')
                order = converted
            if order is not None:
                if (not isinstance(order, list) or len(order) != 4 or any(type(n) is not int for n in order)
                        or order not in [[(start + n) % 4 for n in range(4)] for start in range(4)]):
                    raise ValueError('Invalid canonical clockwise corner order')
                self.variants[key]['canonical_corner_order'] = tuple(order)
            angle = variant.get('native_orientation_degrees')
            if angle is not None:
                if type(angle) not in (int, float) or angle not in (0, 90, 180, 270):
                    raise ValueError('Invalid native orientation metadata')
                self.variants[key]['native_orientation_degrees'] = angle
        values, identities = [], []
        for sample in samples:
            if not isinstance(sample, dict) or type(sample.get('variant')) is not int or sample['variant'] not in self.variants:
                raise ValueError('Unknown sample variant')
            encoded = sample.get('values_base64')
            if not isinstance(encoded, str) or len(encoded) > 1400:
                raise ValueError('Invalid template encoding')
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError('Invalid template encoding') from exc
            if len(raw) != len(self.points):
                raise ValueError('Template size differs from sample lattice')
            values.append(np.frombuffer(raw, dtype=np.uint8))
            identities.append(sample['variant'])
        self.values = np.stack(values)
        self.normalized, self.contrast = normalize_samples(self.values)
        self.identities = np.asarray(identities)
        self.codes = np.asarray([self.variants[key]['code'] for key in identities])
        self.file_sha256 = None

    @classmethod
    def load(cls, path):
        with Path(path).open('rb') as stream:
            data = stream.read(MAX_CATALOG_BYTES + 1)
        if len(data) > MAX_CATALOG_BYTES:
            raise ValueError('Marker catalog too large')
        catalog = cls(json.loads(data))
        catalog.file_sha256 = hashlib.sha256(data).hexdigest()
        return catalog

    @classmethod
    def from_library(cls, library):
        """Build the catalog from PyCozmo's marker library (``cozmonaute.pycozmo_ext.markers.MarkerLibrary``).

        Same symbols as the JSON catalog: the library's corner orders follow its
        native corner permutation, and each probe is sampled at its centre.
        """
        from cozmonaute.pycozmo_ext.markers import MarkerType
        variants = []
        for label, kind in enumerate(library.types):
            kind = MarkerType(int(kind))
            variant = {'variant': label, 'code': int(kind), 'name': 'MARKER_' + kind.name}
            order = [int(n) for n in library.corner_orders[label]]
            if sorted(order) == [0, 1, 2, 3]:           # the invalid symbol has no meaningful order
                variant['native_corner_permutation'] = order
            angle = float(library.orientations[label])
            if angle in (0, 90, 180, 270):
                variant['native_orientation_degrees'] = angle
            variants.append(variant)
        samples = [{'variant': int(label), 'values_base64': base64.b64encode(row.tobytes()).decode('ascii')}
                   for label, row in zip(library.labels, library.probes)]
        points = np.stack([library.centers_x, library.centers_y], axis=1).astype(float).tolist()
        return cls({'format': 'cozmo-rea.marker-catalog.v1', 'points_xy': points,
                    'variants': variants, 'samples': samples})

    def classify(self, values, max_error=.16, min_margin=.035):
        """Return a photometric hypothesis, including same-type orientation ties."""
        if (type(max_error) not in (int, float) or not 0 < max_error <= 1 or not math.isfinite(max_error)
                or type(min_margin) not in (int, float) or not 0 <= min_margin <= 1 or not math.isfinite(min_margin)):
            raise ValueError('Invalid matching thresholds')
        observed = finite_array(values, (len(self.points),), 'sample values')
        if (observed < 0).any() or (observed > 255).any():
            raise ValueError('Sample values outside byte range')
        normalized, contrast = normalize_samples(observed)
        if contrast < 30:
            return {'accepted': False, 'reason': 'low_contrast'}
        errors = np.abs(self.normalized - normalized).mean(axis=1)
        errors[self.contrast < 30] = np.inf
        best = int(errors.argmin())
        error = float(errors[best])
        if not math.isfinite(error):
            return {'accepted': False, 'reason': 'no_contrasting_template'}
        other_types = errors[self.codes != self.codes[best]]
        margin = float(other_types.min() - error) if len(other_types) else 1.0
        # Suppress invalid/unknown classes while retaining them as rivals.
        identity = self.variants[int(self.identities[best])].copy()
        invalid = identity['name'] in ('MARKER_INVALID', 'MARKER_UNKNOWN')
        accepted = math.isfinite(error) and error <= max_error and margin >= min_margin and not invalid
        tied = sorted({int(key) for key in self.identities[(self.codes == self.codes[best]) & (errors <= error + min_margin)]})
        return {'accepted': accepted, 'reason': 'matched' if accepted else 'uncertain_match',
                **identity, 'mean_absolute_error': error if math.isfinite(error) else None,
                'type_margin': margin if math.isfinite(margin) else None,
                'possible_variants': tied, 'orientation_ambiguous': len(tied) != 1}

    def _sample(self, gray, corners):
        height, width = gray.shape
        quad = checked_quad(corners, width, height)
        square = np.asarray([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
        transform = cv2.getPerspectiveTransform(square, quad.astype(np.float32))
        mapped = cv2.perspectiveTransform(self.points.astype(np.float32)[None, :, :], transform)[0]
        samples = cv2.remap(gray, mapped[:, 0].reshape(1, -1), mapped[:, 1].reshape(1, -1),
                            cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
        return quad, samples

    def observe_quad(self, image, corners):
        quad, samples = self._sample(gray_image(image), corners)
        return {'corners_xy': quad.tolist(), 'match': self.classify(samples),
                'pose_frame': 'image_quadrilateral', 'hardware_validated': False}

    def refine_quad(self, image, observation, near_miss=.36, max_rounds=24, names=None):
        """Nudge the corners of a near-miss quad (half-pixel hill climbing) to lower the match error.

        Rounded or blurred corners make the polygon approximation land a pixel or two
        inside the marker; the sampled pattern then misses the template. Only the
        corner positions move; acceptance still needs the usual error and type margin.
        """
        match = observation['match']
        error = match.get('mean_absolute_error')
        if match.get('accepted') or error is None or error > near_miss:
            return observation
        if names is not None and match.get('name') not in names:
            return observation
        gray = gray_image(image)
        # Climb against the matched code's templates only (a full classification
        # compares hundreds of templates), then classify the final quad normally.
        rows = self.normalized[(self.codes == match['code']) & (self.contrast >= 30)]
        corners = np.asarray(observation['corners_xy'], dtype=np.float64)

        def code_error(points):
            try:
                normalized, contrast = normalize_samples(self._sample(gray, points)[1])
            except ValueError:
                return math.inf
            return float(np.abs(rows - normalized).mean(axis=1).min()) if contrast >= 30 else math.inf

        error = code_error(corners)
        steps = [(i, np.array(d, dtype=np.float64)) for i in range(4) for d in ((.5, 0), (-.5, 0), (0, .5), (0, -.5))]
        for _ in range(max_rounds):
            improved = False
            for corner, delta in steps:
                trial = corners.copy()
                trial[corner] += delta
                trial_error = code_error(trial)
                if trial_error < error - 1e-4:
                    corners, error, improved = trial, trial_error, True
            if not improved:
                break
        refined = self.observe_quad(gray, corners)
        refined_error = refined['match'].get('mean_absolute_error')
        if refined_error is None or refined_error >= match['mean_absolute_error']:
            return observation
        return refined

    def track_quad(self, image, corners, code, shift_px=4, rounds=3, max_error=.16):
        """Follow a known marker into a new image: best global shift of its previous corners,
        then a few rounds of per-corner adjustment, scored against that code's templates only.

        Much cheaper than a full detection (no contours, no classification of every candidate),
        for an image taken a fraction of a second after the previous one.
        """
        gray = gray_image(image)
        rows = self.normalized[(self.codes == code) & (self.contrast >= 30)]
        if not len(rows):
            return None

        def code_error(points):
            try:
                normalized, contrast = normalize_samples(self._sample(gray, points)[1])
            except ValueError:
                return math.inf
            return float(np.abs(rows - normalized).mean(axis=1).min()) if contrast >= 30 else math.inf

        base = np.asarray(corners, dtype=np.float64)
        best, error = base, code_error(base)
        for dx in range(-shift_px, shift_px + 1, 2):
            for dy in range(-shift_px, shift_px + 1, 2):
                if dx == dy == 0:
                    continue
                trial = base + (dx, dy)
                trial_error = code_error(trial)
                if trial_error < error:
                    best, error = trial, trial_error
        steps = [(i, np.array(d, dtype=np.float64)) for i in range(4) for d in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        for _ in range(rounds):
            improved = False
            for corner, delta in steps:
                trial = best.copy()
                trial[corner] += delta
                trial_error = code_error(trial)
                if trial_error < error - 1e-4:
                    best, error, improved = trial, trial_error, True
            if not improved:
                break
        observation = self.observe_quad(gray, best)
        if observation['match'].get('accepted'):
            return observation
        # Same marker, known identity: a blurred image may miss the strict threshold.
        if error <= max_error and observation['match'].get('code') == code:
            observation['match'] = dict(observation['match'], accepted=True, tracked_error=error)
            return observation
        return None

    def detect(self, image, max_candidates=64, thresholds=((21, 7),), min_area=144, epsilon=.025,
               both_polarities=False, refine=False, refine_names=None, refine_limit=4):
        """Find marker quads. ``thresholds`` lists (block size, constant) adaptive passes;
        ``both_polarities`` also follows light outlines on a darker background; ``refine``
        adjusts the corners of near misses (see ``refine_quad``), at most ``refine_limit``
        of them, best first, and only those whose closest template is in ``refine_names``."""
        gray = gray_image(image)
        if type(max_candidates) is not int or not 1 <= max_candidates <= 256:
            raise ValueError('Invalid candidate bound')
        masks = [cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]]
        masks += [cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, constant)
                  for block, constant in thresholds]
        if both_polarities:
            masks += [cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, constant)
                      for block, constant in thresholds]
        candidates = []
        for mask in masks:
            contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                area = cv2.contourArea(contour)
                if not min_area <= area <= gray.size * .9:
                    continue
                perimeter = cv2.arcLength(contour, True)
                polygon = cv2.approxPolyDP(contour, epsilon * perimeter, True)
                # Rounded corners (the charger marker) give 5–8 vertices: simplify further.
                for looser in (.05, .08):
                    if not 5 <= len(polygon) <= 8:
                        break
                    polygon = cv2.approxPolyDP(contour, looser * perimeter, True)
                if len(polygon) != 4 or not cv2.isContourConvex(polygon):
                    continue
                points = polygon[:, 0, :].astype(np.float64)
                center = points.mean(axis=0)
                order = np.argsort(np.arctan2(points[:, 1] - center[1], points[:, 0] - center[0]))
                points = points[order]
                points = np.roll(points, -int(np.argmin(points.sum(axis=1))), axis=0)
                try:
                    checked_quad(points, gray.shape[1], gray.shape[0])
                except ValueError:
                    continue
                if any(np.max(np.linalg.norm(points - old, axis=1)) < 3 for _, old in candidates):
                    continue
                candidates.append((area, points))
        candidates.sort(key=lambda item: item[0], reverse=True)
        observations = [self.observe_quad(gray, points) for _, points in candidates[:max_candidates]]
        if refine:
            near = sorted((row['match'].get('mean_absolute_error'), index) for index, row in enumerate(observations)
                          if not row['match'].get('accepted') and row['match'].get('mean_absolute_error') is not None
                          and (refine_names is None or row['match'].get('name') in refine_names))
            for _, index in near[:refine_limit]:
                observations[index] = self.refine_quad(gray, observations[index], names=refine_names)
        return {'observations': [row for row in observations if row['match']['accepted']],
                'candidates_examined': len(observations), 'candidate_limit_reached': len(candidates) > max_candidates,
                'hardware_validated': False}


def square_pose_candidates(corners, side_mm, calibration, image_size, max_reprojection_rms_px=2.0):
    """Return positive-depth, residual-filtered poses in the camera optical frame.

    Object coordinates are (-s/2,+s/2,0), (+s/2,+s/2,0),
    (+s/2,-s/2,0), (-s/2,-s/2,0), associated with the supplied corner order.
    Camera axes are X right, Y down, Z forward. Native orientation metadata
    does not define this square's coordinate frame.
    """
    result = rectangle_pose_candidates(corners, side_mm, side_mm, calibration, image_size,
                                       max_reprojection_rms_px=max_reprojection_rms_px)
    result['square_side_mm'] = side_mm
    return result


def rectangle_pose_candidates(corners, width_mm, height_mm, calibration, image_size, max_reprojection_rms_px=2.0):
    """Estimate a clockwise rectangle using its measured width and height."""
    for side in (width_mm, height_mm):
        if type(side) not in (int, float) or not 1 <= side <= 1000 or not math.isfinite(side):
            raise ValueError('Invalid measured marker dimensions')
    if (type(max_reprojection_rms_px) not in (int, float) or not .01 <= max_reprojection_rms_px <= 20
            or not math.isfinite(max_reprojection_rms_px)):
        raise ValueError('Invalid reprojection error limit')
    if not isinstance(calibration, dict) or set(calibration) != {'image_size', 'camera_matrix', 'distortion'}:
        raise ValueError('Expected explicit camera matrix, distortion and image size')
    size = calibration['image_size']
    if not isinstance(size, list) or len(size) != 2 or any(type(n) is not int or n < 16 for n in size) or tuple(size) != tuple(image_size):
        raise ValueError('Calibration resolution differs from image')
    quad = checked_quad(corners, *size)
    matrix = finite_array(calibration['camera_matrix'], (3, 3), 'camera matrix')
    if matrix[0, 0] <= 0 or matrix[1, 1] <= 0 or not np.array_equal(matrix[2], [0, 0, 1]) or matrix[0, 1] != 0 or matrix[1, 0] != 0:
        raise ValueError('Unsupported camera matrix')
    distortion = calibration['distortion']
    if not isinstance(distortion, list) or len(distortion) not in (0, 4, 5, 8, 12, 14):
        raise ValueError('Unsupported distortion model')
    distortion = finite_array(distortion, (len(distortion),), 'distortion')
    x, y = width_mm / 2, height_mm / 2
    object_points = np.asarray([[-x, y, 0], [x, y, 0], [x, -y, 0], [-x, -y, 0]], dtype=np.float64)
    poses = []
    # The square solver can return a large residual in degenerate views (OpenCV
    # 4.12 did for an exactly frontal square). Reproject every result, then try
    # SQPnP if none passes.
    primary = ('IPPE_SQUARE', cv2.SOLVEPNP_IPPE_SQUARE) if width_mm == height_mm else ('IPPE', cv2.SOLVEPNP_IPPE)
    for solver, flag in [primary, ('SQPNP', cv2.SOLVEPNP_SQPNP)]:
        count, rotations, translations, _ = cv2.solvePnPGeneric(object_points, quad, matrix, distortion, flags=flag)
        for rotation, translation in zip(rotations[:count], translations[:count]):
            if not np.isfinite(rotation).all() or not np.isfinite(translation).all():
                continue
            rotation_matrix = cv2.Rodrigues(rotation)[0]
            depth = (object_points @ rotation_matrix.T + translation.reshape(3))[:, 2]
            if (depth <= 0).any():
                continue
            projected = cv2.projectPoints(object_points, rotation, translation, matrix, distortion)[0][:, 0, :]
            error = float(np.sqrt(np.square(projected - quad).sum(axis=1).mean()))
            if not math.isfinite(error) or error > max_reprojection_rms_px:
                continue
            poses.append({'rotation_vector_rad': rotation.reshape(3).tolist(),
                          'translation_mm': translation.reshape(3).tolist(),
                          'reprojection_rms_px': error, 'solver': solver})
        if poses:
            break
    poses.sort(key=lambda row: row['reprojection_rms_px'])
    return {'frame': 'camera_optical', 'marker_size_mm': [width_mm, height_mm], 'candidates': poses,
            'max_reprojection_rms_px': max_reprojection_rms_px, 'pose_selected': False, 'hardware_validated': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--quad', type=float, nargs=8, help='Clockwise x,y corners, any initial corner')
    parser.add_argument('--calibration', type=Path)
    dimensions = parser.add_mutually_exclusive_group()
    dimensions.add_argument('--side-mm', type=float)
    dimensions.add_argument('--size-mm', type=float, nargs=2, metavar=('WIDTH', 'HEIGHT'))
    args = parser.parse_args()
    if bool(args.calibration) != (args.side_mm is not None or args.size_mm is not None):
        parser.error('Metric poses require calibration and measured dimensions together')
    catalog = MarkerCatalog.load(args.catalog)
    from PIL import Image
    with Image.open(args.image) as source:
        if source.width * source.height > MAX_IMAGE_PIXELS:
            raise ValueError('Image too large')
        image = source.convert('RGB')
    if args.quad:
        result = {'observations': [catalog.observe_quad(image, np.asarray(args.quad).reshape(4, 2))]}
    else:
        result = catalog.detect(image)
    result['format'] = 'cozmo-rea.marker-observations.v1'
    result['inputs'] = {'catalog_file_sha256': catalog.file_sha256,
                        'image_rgb_sha256': hashlib.sha256(np.asarray(image).tobytes()).hexdigest(),
                        'image_size': list(image.size)}
    result['software'] = {'opencv': cv2.__version__, 'numpy': np.__version__,
                          'implementation_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if args.calibration:
        with args.calibration.open('rb') as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            raise ValueError('Calibration file too large')
        calibration = json.loads(raw)
        result['inputs']['calibration_file_sha256'] = hashlib.sha256(raw).hexdigest()
        for observation in result['observations']:
            if args.size_mm:
                observation['pose'] = rectangle_pose_candidates(observation['corners_xy'], *args.size_mm,
                                                                calibration, image.size)
            else:
                observation['pose'] = square_pose_candidates(observation['corners_xy'], args.side_mm,
                                                             calibration, image.size)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
