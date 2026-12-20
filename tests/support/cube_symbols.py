"""Test helpers shared by several test files (first written for test_cube_symbols)."""
import base64
from cozmonaute.cube_symbols import GRID


def catalog(pattern):
    """Synthetic catalog: one front-face variant per family, dark where pattern(row, col)."""
    points = [((c + .5) / GRID, (r + .5) / GRID) for r in range(GRID) for c in range(GRID)]
    variants, samples = [], []
    for index, family in enumerate('IJK'):
        variants.append({'variant': str(index * 2), 'name': f'MARKER_LIGHTCUBE{family}_FRONT',
                         'native_orientation_degrees': '90.0'})
        variants.append({'variant': str(index * 2 + 1), 'name': f'MARKER_LIGHTCUBE{family}_FRONT',
                         'native_orientation_degrees': '0.0'})
        for variant in (index * 2, index * 2 + 1):
            values = bytes(0 if pattern(int(y * GRID), int(x * GRID)) and variant % 2 else 255 for x, y in points)
            samples.append({'variant': str(variant), 'values_base64': base64.b64encode(values).decode()})
    return {'points_xy': points, 'variants': variants, 'samples': samples}
