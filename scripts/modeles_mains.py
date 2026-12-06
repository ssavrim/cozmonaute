"""Explicit, one-time installation of the pinned hand models; no runtime use."""

import argparse
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cozmonaute.mains import MODEL_CATALOGUE, ModelSpec, model_directory, verify_model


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
        print(f'Déjà installé et vérifié : {spec.filename}')
        return target
    print(f'Téléchargement : {spec.filename} ({spec.size} octets, {spec.licence})')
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
                        raise ValueError(f'Taille incorrecte : {spec.filename}. Fichier refusé.')
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        verify_model(temporary, spec)
        os.replace(temporary, target)
        print(f'Installé, empreinte SHA-256 vérifiée : {spec.filename}')
        print(f'Licence : {spec.licence_url}')
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Installer les modèles de mains une fois, avec vérification SHA-256.')
    parser.add_argument('--directory', type=Path, default=None, help='Dossier mains (facultatif).')
    args = parser.parse_args(argv)
    directory = args.directory if args.directory is not None else model_directory()
    print(f'Dossier des modèles : {directory}')
    try:
        for spec in MODEL_CATALOGUE:
            download_model(spec, directory)
    except (OSError, ValueError) as error:
        print(f'Installation refusée : {error}', file=sys.stderr)
        return 1
    print('Modèles prêts. Aucun téléchargement ne sera fait pendant l’usage.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
