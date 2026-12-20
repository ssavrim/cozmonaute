"""Helpers shared by the unit, integration and system parts of test_markers."""
import base64
import cv2
import numpy as np


def synthetic_catalog():
    """Project-created square outlines and asymmetric interior shapes."""
    points = np.asarray([[x, y] for y in np.linspace(.04, .96, 16)
                         for x in np.linspace(.04, .96, 16)])
    patterns = []
    first = np.full((100, 100), 255, dtype=np.uint8)
    cv2.rectangle(first, (0, 0), (99, 99), 0, 12)
    cv2.rectangle(first, (25, 22), (42, 67), 0, -1)
    cv2.rectangle(first, (42, 51), (74, 67), 0, -1)
    second = np.full((100, 100), 255, dtype=np.uint8)
    cv2.rectangle(second, (0, 0), (99, 99), 0, 12)
    cv2.circle(second, (50, 43), 18, 0, -1)
    cv2.rectangle(second, (60, 63), (77, 76), 0, -1)
    document = {'format': 'cozmo-rea.marker-catalog.v1', 'points_xy': points.tolist(),
                'variants': [], 'samples': [], 'source': {'created_for_project': True}}
    for code, image in enumerate([first, second]):
        for turn in range(4):
            pattern = np.ascontiguousarray(np.rot90(image, turn))
            patterns.append(pattern)
            mapped = points.astype(np.float32) * 99
            values = cv2.remap(pattern, mapped[:, 0].reshape(1, -1), mapped[:, 1].reshape(1, -1), cv2.INTER_LINEAR)[0]
            variant = len(patterns) - 1
            document['variants'].append({'variant': variant, 'code': code, 'name': 'PROJECT_SHAPE_' + str(code)})
            document['samples'].append({'variant': variant, 'values_base64': base64.b64encode(values).decode()})
    return document, patterns
