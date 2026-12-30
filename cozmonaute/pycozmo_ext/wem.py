"""

Decoding of WWise media, with the codebooks that Cozmonaute keeps next to the resources of PyCozmo.

"""

import functools
import pathlib
import struct

import numpy as np

from pycozmo import util
from pycozmo.audiokinetic import exception
from pycozmo.audiokinetic import vorbis
from pycozmo.audiokinetic import wem


def codebooks_path() -> pathlib.Path:
    """
    Path of the WWise Vorbis codebook library: ``$PYCOZMO_DIR/wwise``.

    PyCozmo looks for it in the resource directory instead, which preparing or removing the resources replaces.
    """
    return util.get_pycozmo_dir() / "wwise" / "packed_codebooks_aoTuV_603.bin"


@functools.lru_cache(maxsize=2)
def _load_codebooks(path: pathlib.Path) -> vorbis.CodebookLibrary:
    return vorbis.CodebookLibrary.load(path)


def codebooks() -> vorbis.CodebookLibrary | None:
    """ Codebook library of codebooks_path(), or PyCozmo's, or None if neither was downloaded. """
    path = codebooks_path()
    return _load_codebooks(path) if path.exists() else vorbis.get_codebooks()


def decode_wem(data: bytes) -> tuple[np.ndarray, int]:
    """
    Decode a WWise WEM file (IMA ADPCM or Vorbis) to mono float32 samples, in the 16-bit range, and its sample rate.

    WWise Vorbis needs the codebooks that ``cozmonaute-resources download`` fetches; ``AudioKineticIOError`` is raised
    when they are missing. Data that cannot be decoded raises ``ValueError``.
    """
    try:
        w = wem.load(data)
        samples = w.decode(codebooks() if w.format_tag == wem.FORMAT_VORBIS else None)
    except (exception.AudioKineticFormatError, struct.error) as e:
        raise ValueError("WEM decoding failed: {}".format(e)) from e
    mixed: np.ndarray = samples.astype(np.float32).mean(axis=1, dtype=np.float32)
    return mixed, w.sample_rate
