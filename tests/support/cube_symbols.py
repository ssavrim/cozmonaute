"""Test helpers shared by several test files (first written for test_cube_symbols)."""
from cozmonaute.cube_symbols import GRID


def library(pattern):
    """A PyCozmo marker library with the front face of the cubes I, J, K (upright and turned by 90 degrees)."""
    import numpy as np
    from cozmonaute.pycozmo_ext.markers import MarkerLibrary, MarkerType
    centers = np.array([((c + .5) / GRID, (r + .5) / GRID) for c in range(GRID) for r in range(GRID)], dtype=np.float32)
    rows, labels, types, orientations = [], [], [], []
    for index, family in enumerate('IJK'):
        symbol = np.array([[0 if pattern(r, c) else 255 for c in range(GRID)] for r in range(GRID)], dtype=np.uint8)
        for turn in (1, 0):                         # the turned face comes first: it must be skipped
            rows.append(np.rot90(symbol, -turn).T.reshape(-1))
            labels.append(index * 2 + (1 - turn))
            types.append(int(MarkerType['LIGHTCUBE{}_FRONT'.format(family)]))
            orientations.append(90.0 * turn)
    return MarkerLibrary(
        probes=np.array(rows, dtype=np.uint8), labels=np.array(labels, dtype=np.int16),
        types=np.array([types[labels.index(i)] for i in range(len(rows))], dtype=np.int32),
        orientations=np.array([orientations[labels.index(i)] for i in range(len(rows))], dtype=np.float32),
        corner_orders=np.zeros((len(rows), 4), dtype=np.int32), centers_x=centers[:, 0], centers_y=centers[:, 1],
        offsets_x=np.zeros(1, dtype=np.float32), offsets_y=np.zeros(1, dtype=np.float32))
