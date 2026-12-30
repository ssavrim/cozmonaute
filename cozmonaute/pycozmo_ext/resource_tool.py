"""

Cozmo resource manager.

Prepares the resources of the Cozmo Android application for PyCozmo, from a copy
of the application supplied by the user: an XAPK, or an APK with its OBB file,
or the OBB file alone. The reference version is 3.4.0 (version code 1204).

"""

import argparse
import hashlib
import os
import pathlib
import shutil
import sys
import urllib.request
from collections.abc import Callable
from typing import Any

from . import resources
from . import wem


def progress_printer() -> Callable[[str, float], None]:
    last: dict[str, Any] = {"stage": None, "step": -1}

    def show(stage: str, fraction: float) -> None:
        step = int(fraction * 10)
        if stage != last["stage"] or step != last["step"]:
            last["stage"], last["step"] = stage, step
            print(f"  {stage}: {step * 10:3d}%", flush=True)

    return show


# WWise Vorbis codebooks from ww2ogg, pinned to a commit and checked by hash.
CODEBOOKS_URL = "https://raw.githubusercontent.com/hcs64/ww2ogg/f06705cb6f5af57e85759ceec10f8cf48457b17f/" \
                "packed_codebooks_aoTuV_603.bin"
CODEBOOKS_SHA256 = "00a93eab267d281401b1efd54e888a2e183299b9e6c446c48d09f701a89d9d27"


def download_codebooks(fspec: pathlib.Path) -> bool:
    """ Download the WWise Vorbis codebooks and check their hash. """
    os.makedirs(fspec.parent, exist_ok=True)
    tmp_fspec = fspec.with_suffix(".tmp")
    try:
        with urllib.request.urlopen(CODEBOOKS_URL) as response, open(tmp_fspec, "wb") as f:
            shutil.copyfileobj(response, f)
    except Exception:
        return False
    with open(tmp_fspec, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    if digest != CODEBOOKS_SHA256:
        os.remove(tmp_fspec)
        return False
    os.replace(tmp_fspec, fspec)
    return True


def dest_dir(args: argparse.Namespace) -> pathlib.Path:
    return pathlib.Path(args.dest) if args.dest else resources.resource_root()


def do_status(args: argparse.Namespace) -> int:
    """ Check whether resources are available. """
    root = dest_dir(args)
    codebooks = wem.codebooks_path()
    if codebooks.exists():
        print(f"WWise Vorbis codebooks found in {codebooks}")
    else:
        print(f"WWise Vorbis codebooks NOT found in {codebooks}. Run 'cozmonaute-resources download' to fetch them.")
    if not (root / "resources.txt").exists():
        print(f"Resources NOT found in {root}")
        return 1
    print(f"Resources found in {root}")
    try:
        manifest = resources.load_manifest(root)
    except resources.ResourceError as e:
        print(f"  {e}")
        return 1
    if manifest is None:
        print("  No manifest: prepared by an older tool. Run 'prepare' again to record versions and checksums.")
        return 0
    print(f"  Version {manifest.version_name} ({manifest.version_code}), prepared {manifest.prepared_at}")
    for warning in manifest.warnings:
        print(f"  Warning: {warning}")
    return 0


def do_prepare(args: argparse.Namespace) -> int:
    """ Extract resources from the user's application package. """
    root = dest_dir(args)
    print(f"Preparing resources in {root}...")
    try:
        manifest = resources.prepare(
            args.source, obb=args.obb, dest=root, force=args.force, include_firmware=args.include_firmware,
            allow_other_version=args.allow_other_version, allow_other_signer=args.allow_other_signer,
            allow_unverified=args.allow_unverified, progress=progress_printer())
    except resources.ResourceError as e:
        print(f"ERROR: {e}")
        return 2
    for warning in manifest.warnings:
        print(f"Warning: {warning}")
    print(f"Resources of version {manifest.version_name} ({manifest.version_code}) prepared in {root}")
    return 0


def do_verify(args: argparse.Namespace) -> int:
    """ Check prepared resources against their manifest. """
    root = dest_dir(args)
    problems = resources.verify(root)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(f"Resources in {root} match their manifest.")
    return 0


def do_download(args: argparse.Namespace) -> int:
    """
    Download the WWise Vorbis codebooks. The resources themselves come from the user's copy of the application.
    """
    del args
    codebooks = wem.codebooks_path()
    if codebooks.exists():
        print(f"WWise Vorbis codebooks already available in {codebooks}")
    else:
        print("Downloading WWise Vorbis codebooks...")
        if not download_codebooks(codebooks):
            print("ERROR: Codebook download failed.")
            return 6
        print(f"WWise Vorbis codebooks downloaded successfully in {codebooks}")
    print("Cozmonaute does not fetch the Cozmo application.\n"
          "Obtain the Cozmo Android application 3.4.0 (XAPK, or APK and main.1204.com.anki.cozmo.obb), then run:\n"
          "  cozmonaute-resources prepare <file> [--obb <obb file>]\n"
          "docs/specs/pycozmo/resources.md explains how to get the files, for example from an Android emulator.")
    return 0


def do_remove(args: argparse.Namespace) -> int:
    """ Remove resources. """
    root = dest_dir(args)
    if not (root / "resources.txt").exists():
        print(f"Resources NOT available in {root}")
        return 1
    shutil.rmtree(root)
    print(f"Resources successfully removed from {root}")
    return 0


def parse_args() -> argparse.Namespace:
    """ Parse command-line arguments. """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", help="resource directory (default: $PYCOZMO_DIR/assets)")
    subparsers = parser.add_subparsers(dest="cmd")
    subparsers.add_parser("status", help="show resource status")
    prepare = subparsers.add_parser("prepare", help="extract resources from the Cozmo application")
    prepare.add_argument("source", help="XAPK, APK or OBB file of the Cozmo application")
    prepare.add_argument("--obb", help="OBB file, when SOURCE is an APK")
    prepare.add_argument("--force", action="store_true", help="replace existing resources")
    prepare.add_argument("--include-firmware", action="store_true",
                         help="also extract robot firmware images (not needed by PyCozmo)")
    prepare.add_argument("--allow-other-version", action="store_true",
                         help="accept a version other than 3.4.0 (1204)")
    prepare.add_argument("--allow-other-signer", action="store_true",
                         help="accept an APK without Anki's certificate (signatures are never verified)")
    prepare.add_argument("--allow-unverified", action="store_true",
                         help="accept an APK or OBB whose checksum differs from the reference 3.4.0 package")
    subparsers.add_parser("verify", help="check resources against their manifest")
    subparsers.add_parser("download", help="download the WWise Vorbis codebooks (resources: use 'prepare')")
    subparsers.add_parser("remove", help="remove resources")
    args = parser.parse_args()
    if not args.cmd:
        print(parser.format_usage())
        sys.exit(1)
    return args


def main() -> None:
    args = parse_args()
    commands = {
        "status": do_status,
        "prepare": do_prepare,
        "verify": do_verify,
        "download": do_download,
        "remove": do_remove,
    }
    sys.exit(commands[args.cmd](args))


if __name__ == '__main__':
    main()
