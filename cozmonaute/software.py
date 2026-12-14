"""Bounded software identity for a shareable report; no installation paths."""
from functools import lru_cache
from copy import deepcopy
import hashlib
from importlib import metadata
from pathlib import Path
import platform


PROTOCOL_FILES = ('protocol_base.py', 'protocol_declaration.py', 'protocol_encoder.py',
                  'frame.py', 'window.py', 'conn.py')
MAX_SOURCE_BYTES = 2 * 1024 * 1024
PACKAGES = ('pycozmo', 'opencv-contrib-python-headless', 'numpy', 'Pillow', 'dpkt', 'flatbuffers', 'standard-chunk')


def fingerprint_sources(root):
    """Hash a fixed subset on disk, not loaded bytecode or the entire fork."""
    report = {'format': 'cozmo-rea.pycozmo-protocol.v1', 'state': 'unavailable',
              'sha256': None, 'files': [], 'issues': []}
    if root is None:
        return report
    aggregate = hashlib.sha256((report['format'] + '\n').encode('ascii'))
    for name in PROTOCOL_FILES:
        try:
            with (Path(root) / name).open('rb') as stream:
                data = stream.read(MAX_SOURCE_BYTES + 1)
            if len(data) > MAX_SOURCE_BYTES:
                raise ValueError('oversize')
        except (OSError, ValueError):
            report['issues'].append(name)
            continue
        digest = hashlib.sha256(data).hexdigest()
        report['files'].append({'name': name, 'size': len(data), 'sha256': digest})
        aggregate.update(f'{name}\0{len(data)}\0{digest}\n'.encode('ascii'))
    report['state'] = 'complete' if not report['issues'] else 'incomplete'
    if report['state'] == 'complete':
        report['sha256'] = aggregate.hexdigest()
    return report


@lru_cache(maxsize=1)
def _software_snapshot():
    """First report snapshots metadata and sources of the imported package.

    Source hashes do not prove which bytecode ran, authenticity, compatibility,
    a Git revision or license clearance. Restart after reinstalling software.
    """
    import pycozmo
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
    filename = getattr(pycozmo, '__file__', None)
    return {'python': platform.python_version(), 'pycozmo_package': packages['pycozmo'],
            'packages': packages,
            'pycozmo_protocol_sources': fingerprint_sources(Path(filename).parent if filename else None)}


def runtime_software():
    return deepcopy(_software_snapshot())


def main():
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pycozmo-path', type=Path, help='Compare source directory instead of imported package')
    args = parser.parse_args()
    report = fingerprint_sources(args.pycozmo_path) if args.pycozmo_path else runtime_software()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
