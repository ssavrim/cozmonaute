"""Explicit, one-time installation of the pinned hand models; no runtime use."""

import argparse
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cozmonaute.hand_landmarks import MODEL_CATALOGUE, ModelSpec, model_directory, verify_model


def download_model(spec: ModelSpec, directory: Path) -> Path:
    """Verify an existing file or atomically publish a fully verified download.

    A corrupt existing file is refused, never silently overwritten. Temporary
    files stay on the target filesystem and are removed even after interruption.
    file:// URLs are supported for offline verification tests.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / spec.filename
    if target.exists():
        verify_model(target, spec)
        print(f'Already installed and verified: {spec.filename}')
        return target
    print(f'Downloading: {spec.filename} ({spec.size} bytes, {spec.licence})')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.' + spec.filename + '.',
                                         suffix='.part', delete=False) as output:
            temporary = Path(output.name)
            size = 0
            with urllib.request.urlopen(spec.url, timeout=60) as response:
                while chunk := response.read(128 * 1024):
                    size += len(chunk)
                    if size > spec.size:
                        raise ValueError(f'Incorrect size: {spec.filename}. File refused.')
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        verify_model(temporary, spec)
        os.replace(temporary, target)
        print(f'Installed, SHA-256 checksum verified: {spec.filename}')
        print(f'License: {spec.licence_url}')
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Install the hand models once, with SHA-256 verification.')
    parser.add_argument('--directory', type=Path, default=None, help='Hand model folder (optional).')
    args = parser.parse_args(argv)
    directory = args.directory if args.directory is not None else model_directory()
    print(f'Model folder: {directory}')
    try:
        for spec in MODEL_CATALOGUE:
            download_model(spec, directory)
    except (OSError, ValueError) as error:
        print(f'Installation refused: {error}', file=sys.stderr)
        return 1
    print('Models ready. No downloads will occur during use.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
