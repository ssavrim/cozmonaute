"""Compatibility for PyCozmo's face renderer with current Pillow versions."""


class _SafeDraw:
    def __init__(self, draw):
        self._draw = draw

    def __getattr__(self, name):
        return getattr(self._draw, name)

    def _shape(self, name, xy, *args, **kwargs):
        # Original animation data can yield an empty, inverted shape, which
        # Pillow cannot draw. Leave it empty instead of aborting the clip.
        (x0, y0), (x1, y1) = xy
        if x1 < x0 or y1 < y0:
            return None
        return getattr(self._draw, name)(xy, *args, **kwargs)

    def rectangle(self, xy, *args, **kwargs):
        return self._shape('rectangle', xy, *args, **kwargs)

    def chord(self, xy, *args, **kwargs):
        return self._shape('chord', xy, *args, **kwargs)

    def pieslice(self, xy, *args, **kwargs):
        return self._shape('pieslice', xy, *args, **kwargs)


class _SafeImageDraw:
    def __init__(self, image_draw):
        self._image_draw = image_draw

    def Draw(self, *args, **kwargs):
        return _SafeDraw(self._image_draw.Draw(*args, **kwargs))

    def __getattr__(self, name):
        return getattr(self._image_draw, name)


def install():
    # Replace only PyCozmo's module reference, not Pillow's global API.
    from pycozmo import procedural_face
    if not isinstance(procedural_face.ImageDraw, _SafeImageDraw):
        procedural_face.ImageDraw = _SafeImageDraw(procedural_face.ImageDraw)
