"""Synthetic camera view of the simulated world, and the robot's image encoding.

The view is deliberately plain: a wall above the horizon, the table top, the
darker floor beyond its edges, the cubes as light boxes with their marker on
every face, and the charger marker. The marker symbols come from a local marker
library (they are not shipped with Cozmonaute); without one the cubes are drawn
blank and ``MarkerTemplates.load()`` returns None, which tests can check to skip.

Camera model: the intrinsics Cozmonaute assumes (perception.DEFAULT_CALIBRATION),
no distortion, the optical centre above the robot pose origin and pitched by the
head angle (as perception.sightings() assumes).
"""
import base64
import io
import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import world as world_module

WIDTH, HEIGHT = 320, 240
FX, FY, CX, CY = 287.977, 287.346, 170.159, 125.120
NEAR_MM = 15.0

WALL, TABLE, FLOOR = 205, 165, 70
CUBE_FACE = (232, 222, 214)       # shade of the top, the sides in light and in shadow
CHARGER_BODY = 60

GRID = 32
FRAME = 0.1                         # dark frame of a marker, fraction of its side
GRID_SPAN = (0.20908, 0.79092)      # sample grid of the library: 32 cells from 0.209 to 0.791

ENV_MARKERS = 'COZMONAUTE_SIM_MARKERS'


class MarkerTemplates:
    """32 × 32 brightness grids of marker symbols (upright), by name (e.g. MARKER_LIGHTCUBEI_FRONT)."""

    def __init__(self, grids, source):
        self.grids = grids
        self.source = source
        self._textures = {}

    @classmethod
    def load(cls, path=None):
        """The first marker library found, or None.

        Looked for: ``path``; the file named by $COZMONAUTE_SIM_MARKERS; the library of
        PyCozmo's prepared resources (markers.npz). Accepts Cozmonaute's marker catalog
        (JSON, cozmo-rea.marker-catalog.v1) and PyCozmo's MarkerLibrary (.npz).
        """
        candidates = [path, os.environ.get(ENV_MARKERS)]
        try:
            from cozmonaute.pycozmo_ext import markers, resources
            candidates.append(resources.resource_root() / markers.LIBRARY_FILENAME)
        except Exception:
            pass
        for candidate in candidates:
            if not candidate:
                continue
            candidate = Path(candidate)
            if not candidate.is_file():
                continue
            try:
                if candidate.suffix == '.npz':
                    return cls._from_library(candidate)
                return cls._from_catalog(candidate)
            except (OSError, ValueError, KeyError):
                continue
        return None

    @classmethod
    def _from_catalog(cls, path):
        document = json.loads(Path(path).read_text(encoding='utf-8'))
        if document.get('format') != 'cozmo-rea.marker-catalog.v1':
            raise ValueError('not a marker catalog')
        points = np.asarray(document['points_xy'], dtype=float)
        cols, rows = np.unique(points[:, 0]), np.unique(points[:, 1])
        if len(points) != GRID * GRID or cols.size != GRID or rows.size != GRID:
            raise ValueError('unexpected sample lattice')
        upright = {}
        for variant in document['variants']:
            if float(variant.get('native_orientation_degrees', 0) or 0) == 0.0:
                upright.setdefault(variant['name'], variant['variant'])
        grids = {}
        for sample in document['samples']:
            for name, key in upright.items():
                if sample['variant'] == key and name not in grids:
                    values = np.frombuffer(base64.b64decode(sample['values_base64']), dtype=np.uint8)
                    grid = np.zeros((GRID, GRID), dtype=np.uint8)
                    grid[np.searchsorted(rows, points[:, 1]), np.searchsorted(cols, points[:, 0])] = values
                    grids[name] = grid
        if not grids:
            raise ValueError('no marker')
        return cls(grids, str(path))

    @classmethod
    def _from_library(cls, path):
        from cozmonaute.pycozmo_ext import markers
        library = markers.MarkerLibrary.load(str(path))
        if library.probes.shape[1] != GRID * GRID:
            raise ValueError('unexpected probe count')
        grids = {}
        for row, label in enumerate(library.labels):
            if float(library.orientations[label]) != 0.0:
                continue
            name = 'MARKER_' + markers.MarkerType(int(library.types[label])).name
            # The probes of a symbol are ordered with x changing slowest.
            grids.setdefault(name, np.asarray(library.probes[row], dtype=np.uint8).reshape(GRID, GRID).T)
        if not grids:
            raise ValueError('no marker')
        return cls(grids, str(path))

    def names(self):
        return sorted(self.grids)

    def texture(self, name, size=160):
        """Square image of the whole marker (frame included), or None when unknown."""
        if name not in self.grids:
            return None
        key = (name, size)
        if key not in self._textures:
            image = np.full((size, size), 255, dtype=np.uint8)
            border = max(1, int(round(FRAME * size)))
            image[:border, :] = image[-border:, :] = 0
            image[:, :border] = image[:, -border:] = 0
            lo, hi = (int(round(v * size)) for v in GRID_SPAN)
            symbol = Image.fromarray(self.grids[name]).resize((hi - lo, hi - lo), Image.NEAREST)
            image[lo:hi, lo:hi] = np.asarray(symbol)
            self._textures[key] = Image.fromarray(image)
        return self._textures[key]


def _rotation(heading):
    c, s = math.cos(heading), math.sin(heading)
    return c, s


class Camera:
    """Pinhole camera on the robot head."""

    def __init__(self, x, y, heading, head, height=world_module.CAMERA_HEIGHT_MM):
        self.x, self.y, self.z = x, y, height
        self.heading, self.head = heading, head

    def to_camera(self, points):
        """World points (N, 3) to camera coordinates (X right, Y down, Z forward)."""
        p = np.asarray(points, dtype=float).reshape(-1, 3)
        dx, dy, dz = p[:, 0] - self.x, p[:, 1] - self.y, p[:, 2] - self.z
        c, s = _rotation(self.heading)
        rx, ry = c * dx + s * dy, -s * dx + c * dy
        ch, sh = math.cos(self.head), math.sin(self.head)
        return np.stack([-ry, rx * sh - dz * ch, rx * ch + dz * sh], axis=1)

    def project(self, points):
        """Pixels (N, 2) and depths (N,) of world points."""
        cam = self.to_camera(points)
        z = cam[:, 2]
        with np.errstate(divide='ignore', invalid='ignore'):
            u = FX * cam[:, 0] / z + CX
            v = FY * cam[:, 1] / z + CY
        return np.stack([u, v], axis=1), z

    def background(self, table):
        """Wall, table and floor, by casting a ray through every pixel."""
        u, v = np.meshgrid(np.arange(WIDTH) + 0.5, np.arange(HEIGHT) + 0.5)
        X, Y, Z = (u - CX) / FX, (v - CY) / FY, np.ones_like(u)
        ch, sh = math.cos(self.head), math.sin(self.head)
        fx, fz, fy = Z * ch + Y * sh, Z * sh - Y * ch, -X        # robot frame: forward, up, left
        c, s = _rotation(self.heading)
        wx, wy = c * fx - s * fy, s * fx + c * fy
        image = np.full((HEIGHT, WIDTH), WALL, dtype=np.float32)
        down = fz < -1e-6
        t = np.where(down, -self.z / np.where(down, fz, -1.0), 0.0)
        gx, gy = self.x + t * wx, self.y + t * wy
        on_table = down & (gx >= table.x_min) & (gx <= table.x_max) & (gy >= table.y_min) & (gy <= table.y_max)
        image[down] = FLOOR
        # A slight falloff with distance keeps the table from being perfectly flat.
        distance = np.hypot(gx - self.x, gy - self.y)
        image[on_table] = TABLE - np.clip(distance[on_table] / 40.0, 0, 20)
        return image


def _quad_inside(pixels, depths):
    return bool(np.all(depths > NEAR_MM) and np.all(np.isfinite(pixels)))


def _perspective_coefficients(source, target):
    """PIL PERSPECTIVE coefficients mapping each target pixel to its source pixel."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(target, source):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs += [u, v]
    return np.linalg.solve(np.asarray(rows, dtype=float), np.asarray(rhs, dtype=float)).tolist()


def _paste_texture(canvas, texture, quad):
    """Warp ``texture`` (PIL L) onto the image quad (TL, TR, BR, BL pixels)."""
    w, h = texture.size
    try:
        coefficients = _perspective_coefficients([(0, 0), (w, 0), (w, h), (0, h)], quad)
    except np.linalg.LinAlgError:
        return
    warped = texture.transform((WIDTH, HEIGHT), Image.PERSPECTIVE, coefficients, Image.BILINEAR)
    mask = Image.new('L', (WIDTH, HEIGHT), 0)
    ImageDraw.Draw(mask).polygon([tuple(p) for p in quad], fill=255)
    canvas.paste(warped, (0, 0), mask)


# Faces of a cube resting top up: outward normal and the direction that is "up" on its marker.
_FACES = {
    'FRONT': ((1, 0, 0), (0, 0, 1)), 'BACK': ((-1, 0, 0), (0, 0, 1)),
    'LEFT': ((0, 1, 0), (0, 0, 1)), 'RIGHT': ((0, -1, 0), (0, 0, 1)),
    'TOP': ((0, 0, 1), (1, 0, 0)), 'BOTTOM': ((0, 0, -1), (1, 0, 0)),
}


def _square(center, normal, up, half):
    n, u = np.asarray(normal, dtype=float), np.asarray(up, dtype=float)
    right = np.cross(-n, u)
    c = np.asarray(center, dtype=float)
    return np.array([c - right * half + u * half, c + right * half + u * half,
                     c + right * half - u * half, c - right * half - u * half])


def _yawed(vector, yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    x, y, z = vector
    return (c * x - s * y, s * x + c * y, z)


def render(world, templates=None):
    """Grayscale PIL image of what the camera sees."""
    r = world.robot
    camera = Camera(r.x, r.y, r.heading, r.head)
    canvas = Image.fromarray(np.clip(camera.background(world.table), 0, 255).astype(np.uint8), 'L')
    draw = ImageDraw.Draw(canvas)
    planes = []      # (depth, kind, fill, corners_world, texture name or None)
    half = world_module.CUBE_SIZE_MM / 2
    eye = np.array([camera.x, camera.y, camera.z])
    for cube in world.cubes.values():
        if not cube.on_table:
            continue
        center = np.array([cube.x, cube.y, half])
        for face, (normal, up) in _FACES.items():
            n, u = _yawed(normal, cube.yaw), _yawed(up, cube.yaw)
            face_center = center + np.asarray(n) * half
            if np.dot(eye - face_center, n) <= 0:
                continue
            shade = CUBE_FACE[0] if face == 'TOP' else CUBE_FACE[1] if np.dot(n, (0.6, 0.8, 0)) > 0 else CUBE_FACE[2]
            planes.append((float(np.linalg.norm(eye - face_center)), shade, _square(face_center, n, u, half),
                           _square(face_center + np.asarray(n) * 0.1, n, u, world_module.CUBE_MARKER_MM / 2),
                           'MARKER_LIGHTCUBE{}_{}'.format(cube.family, face)))
    charger = world.charger
    if charger.present:
        c, s = math.cos(charger.heading), math.sin(charger.heading)
        mx = charger.x - world_module.CHARGER_MARKER_BEHIND_MM * c
        my = charger.y - world_module.CHARGER_MARKER_BEHIND_MM * s
        n = (c, s, 0.0)
        center = np.array([mx, my, world_module.CHARGER_MARKER_HEIGHT_MM])
        if np.dot(eye - center, n) > 0:
            mw, mh = world_module.CHARGER_MARKER_MM
            right = np.cross(-np.asarray(n), (0, 0, 1))
            up = np.array([0.0, 0.0, 1.0])
            marker = np.array([center - right * mw / 2 + up * mh / 2, center + right * mw / 2 + up * mh / 2,
                               center + right * mw / 2 - up * mh / 2, center - right * mw / 2 - up * mh / 2])
            body = np.array([center - right * 35 + up * 28, center + right * 35 + up * 28,
                             center + right * 35 - up * 30, center - right * 35 - up * 30])
            planes.append((float(np.linalg.norm(eye - center)), CHARGER_BODY, body, marker, 'MARKER_CHARGER'))
    for _, fill, outline, marker, name in sorted(planes, key=lambda p: -p[0]):
        pixels, depths = camera.project(outline)
        if not _quad_inside(pixels, depths):
            continue
        draw.polygon([tuple(p) for p in pixels], fill=fill)
        texture = templates.texture(name) if templates is not None else None
        if texture is None:
            continue
        pixels, depths = camera.project(marker)
        if _quad_inside(pixels, depths):
            _paste_texture(canvas, texture, pixels)
            draw = ImageDraw.Draw(canvas)
    return canvas


# --- Robot image encoding --------------------------------------------------

def _scan_data(jpeg):
    """Entropy-coded data of a baseline JPEG, byte stuffing removed."""
    i = 2
    while i + 4 <= len(jpeg):
        if jpeg[i] != 0xFF:
            raise ValueError('bad JPEG marker')
        marker = jpeg[i + 1]
        length = int.from_bytes(jpeg[i + 2:i + 4], 'big')
        if marker == 0xDA:
            start = i + 2 + length
            end = jpeg.rindex(b'\xff\xd9')
            return jpeg[start:end].replace(b'\xff\x00', b'\xff')
        i += 2 + length
    raise ValueError('no scan in JPEG')


def encode_minigray(image):
    """The robot's JPEGMinimizedGray: quality-50 baseline JPEG without its headers.

    PyCozmo's camera.minigray_to_jpeg() puts back the fixed header (standard
    quality-50 table and Huffman tables, which libjpeg also writes), the byte
    stuffing and the end marker. The first byte says gray (0).
    """
    buffer = io.BytesIO()
    image.convert('L').save(buffer, format='JPEG', quality=50, optimize=False, progressive=False)
    data = _scan_data(buffer.getvalue())
    # minigray_to_jpeg() trims trailing 0xFF bytes as padding: pad with a byte it keeps.
    return b'\x00' + data + (b'\x00' if data.endswith(b'\xff') else b'')


def encode_jpeg(image, color):
    """A complete JPEG (JPEGColor/JPEGGray): PyCozmo opens it as is."""
    buffer = io.BytesIO()
    image.convert('RGB' if color else 'L').save(buffer, format='JPEG', quality=80)
    return buffer.getvalue()
