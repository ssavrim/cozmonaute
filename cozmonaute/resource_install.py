"""Local APK + OBB installation. Only PyCozmo extracts archive members."""
import csv
from email.parser import BytesHeaderParser
import errno
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile

from .i18n import _

MIB = 1 << 20
LIMITS = {'apk': 256 * MIB, 'obb': 768 * MIB}
MAX_UPLOAD = sum(LIMITS.values()) + 32768
MARKER = '.cozmonaute-web-install'
_change = threading.Lock()


def data_dir():
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share') / 'cozmonaute/resources'


def assets_root(root):
    prepared = root / 'cozmo_resources'
    return prepared if prepared.is_dir() else root / 'obb/assets/cozmo_resources'


def managed(root):
    marker = root / MARKER
    return (not root.is_symlink() and not marker.is_symlink() and marker.is_file()
            and marker.stat().st_size == 2 and marker.read_bytes() == b'1\n')


def status(media):
    from pycozmo import resources
    with media.catalog_lock:
        root = media.install_root
        installed = managed(root)
        manual = root.is_symlink() or (root.exists() and not installed
                                      and (not root.is_dir() or any(root.iterdir())))
        result = {'installed': installed, 'manual': manual}
        if installed:
            try:
                manifest = resources.load_manifest(root)
            except (ValueError, TypeError, KeyError, AttributeError, resources.ResourceError):
                manifest = None  # A damaged manifest must not prevent removal.
            if manifest:
                result.update(version=manifest.version_name or manifest.version_code,
                              date=manifest.prepared_at, counts=manifest.counts,
                              verified=manifest.apk_sha256 == resources.REFERENCE_APK_SHA256
                              and manifest.obb_sha256 == resources.REFERENCE_OBB_SHA256)
        return result


class UploadTooLarge(ValueError):
    def __init__(self):
        super().__init__(_('Resource upload too large.'))


class Busy(ValueError):
    pass


def receive(stream, size, boundary, folder):
    """Read exactly two browser file parts. Keep only a chunk and delimiter overlap."""
    if size > MAX_UPLOAD:
        raise UploadTooLarge()
    invalid = _('Choose one APK and one OBB ZIP archive.')
    if size <= 0 or not re.fullmatch(r"[a-zA-Z0-9'()+_,./:=?-]{1,70}", boundary or ''):
        raise ValueError(invalid)
    delimiter = b'--' + boundary.encode('ascii')
    buffer = b''

    deadline = time.monotonic() + 30 * 60
    # BufferedReader.read can wait for a whole chunk across many socket reads.
    read_chunk = getattr(stream, 'read1', stream.read)

    def read():
        nonlocal size, buffer
        try:
            block = read_chunk(min(size, 65536))
        except (TimeoutError, ConnectionError) as exc:
            raise ValueError(_('Resource upload interrupted.')) from exc
        if time.monotonic() >= deadline:
            raise ValueError(_('Resource upload exceeded 30 minutes.'))
        if not block:
            raise ValueError(invalid)
        size -= len(block)
        buffer += block

    def until(token, limit, write):
        nonlocal buffer
        while True:
            pos = buffer.find(token)
            count = pos if pos >= 0 else max(0, len(buffer) - len(token) + 1)
            limit -= count
            if limit < 0:
                raise UploadTooLarge()
            write(buffer[:count])
            buffer = buffer[count:]
            if pos >= 0:
                buffer = buffer[len(token):]
                return
            read()

    while len(buffer) < len(delimiter):
        read()
    if not buffer.startswith(delimiter):
        raise ValueError(invalid)
    buffer = buffer[len(delimiter):]
    files = {}
    for _part in range(2):
        header = bytearray()
        until(b'\r\n\r\n', 8192, header.extend)
        if not header.startswith(b'\r\n'):
            raise ValueError(invalid)
        fields = BytesHeaderParser().parsebytes(bytes(header[2:]))
        name = fields.get_param('name', header='content-disposition')
        filename = fields.get_filename() or ''
        if (not isinstance(name, str) or name not in LIMITS or name in files or fields.get_content_disposition() != 'form-data'
                or not filename.lower().endswith('.' + name)):
            raise ValueError(invalid)
        # Preserve only the version-bearing OBB basename, never a client path.
        safe = re.fullmatch(r'main\.\d{1,10}\.com\.anki\.cozmo\.obb', filename)
        path = folder / (filename if safe else 'upload.' + name)
        with path.open('w+b') as output:
            until(b'\r\n' + delimiter, LIMITS[name], output.write)
            output.seek(0)
            if output.read(4) != b'PK\x03\x04':
                raise ValueError(invalid)
        files[name] = path
    if size + len(buffer) > 4:
        raise ValueError(invalid)
    while size:
        read()
    if buffer not in (b'--', b'--\r\n'):
        raise ValueError(invalid)
    return files


def audio_index(root):
    """Match Wwise File records to actual extracted files, never open XML paths."""
    audio = assets_root(root) / 'sound/AudioAssets'
    xml = audio / 'SoundbanksInfo.xml'
    if xml.stat().st_size > 32 * MIB:
        raise UploadTooLarge()
    paths = {p.relative_to(audio).as_posix(): p for p in audio.rglob('*.wem') if p.is_file()}
    by_id = {}
    for path in paths.values():
        by_id[path.stem] = None if path.stem in by_id else path
    rows = {}
    try:
        depth = count = 0
        for event, node in ET.iterparse(xml, events=('start', 'end')):
            if event == 'start':
                depth += 1
                count += 1
                if depth > 128 or count > 500_000:
                    raise UploadTooLarge()
                continue
            depth -= 1
            if node.tag.split('}')[-1] != 'File':
                continue
            ident = node.get('Id', '')
            name = node.findtext('{*}ShortName') or node.get('Name')
            relative = (node.findtext('{*}Path') or '').replace('\\', '/')
            path = paths.get(relative) or by_id.get(ident)
            if ident.isdecimal() and len(ident) <= 10 and name and path and len(name) <= 1024:
                rows[ident] = (name, node.get('Language', ''), path.relative_to(root).as_posix())
            node.clear()
    except (ET.ParseError, LookupError):
        return
    if rows:
        with (root / 'audio-index.csv').open('w', newline='', encoding='utf-8') as output:
            writer = csv.writer(output)
            writer.writerow(['media_id', 'nom_source', 'langue', 'fichier_wem'])
            for ident, row in rows.items():
                writer.writerow((ident, *row))


def prepare(files, stage, unverified):
    from pycozmo import resources, markers
    from pycozmo.anim_encoder import get_clip_metadata
    from .media import MAX_ANIMATION_FILE
    try:
        # PyCozmo reads the engine and certificate into memory outside its extraction budget.
        with zipfile.ZipFile(files['apk']) as apk:
            for info in apk.infolist():
                if info.filename == markers.ENGINE_LIBRARY and info.file_size > 128 * MIB:
                    raise UploadTooLarge()
                if info.filename.startswith('META-INF/') and info.file_size > 8 * MIB:
                    raise UploadTooLarge()
        resources.prepare(files['apk'], obb=files['obb'], dest=stage, force=True,
                          allow_unverified=unverified, allow_other_version=unverified,
                          allow_other_signer=unverified)
        animations = assets_root(stage) / 'assets/animations'
        if any(p.stat().st_size > MAX_ANIMATION_FILE for p in animations.glob('*.bin')):
            raise UploadTooLarge()
        metadata = get_clip_metadata(str(animations))
        if not metadata:
            raise ValueError
        audio_index(stage)
        (stage / MARKER).write_bytes(b'1\n')
        return metadata
    except UploadTooLarge:
        raise
    except resources.ResourceError as exc:
        if isinstance(exc.__cause__, OSError) and exc.__cause__.errno in (errno.ENOSPC, errno.EACCES):
            raise exc.__cause__
        if 'differs from the reference 3.4.0 package' in str(exc):
            raise ValueError(_('APK or OBB checksum mismatch. Use your original Cozmo 3.4.0 files.')) from exc
        if any(key in str(exc) for key in ('reference', 'certificate', 'version')):
            raise ValueError(_('Verification failed. Check the APK, OBB and original OBB filename against Cozmo 3.4.0.')) from exc
        raise ValueError(_('Invalid, incomplete or unsafe Cozmo archives.')) from exc
    except OSError as exc:
        if exc.errno in (errno.ENAMETOOLONG, errno.EINVAL, errno.ENOTDIR, errno.EISDIR,
                         errno.EEXIST, errno.ENOENT, errno.ELOOP):
            raise ValueError(_('Invalid, incomplete or unsafe Cozmo archives.')) from exc
        raise
    except Exception as exc:
        # Malformed ZIP and FlatBuffers data can raise several low-level exceptions.
        raise ValueError(_('Invalid, incomplete or unsafe Cozmo archives.')) from exc


def fetch_codebooks():
    """Download once the Wwise Vorbis codebooks that PyCozmo needs to decode most original sounds.
    False when they are still missing (offline): those sounds then name the command that fetches them."""
    from pycozmo import util
    from pycozmo.tools.resources import download_codebooks
    path = util.get_wwise_codebooks_path()
    try:
        return path.exists() or download_codebooks(path)
    except OSError:
        return False


def change(robot, upload=None, unverified=False):
    """Serialize changes, leaving reads available throughout upload and preparation."""
    if not _change.acquire(blocking=False):
        raise Busy(_('Another resource operation is in progress.'))
    try:
        media = robot.media
        root = media.install_root
        state = status(media)
        if state['manual'] or (upload is None and not state['installed']):
            raise ValueError(_('Only resources installed in Settings can be replaced or removed.'))
        root.parent.mkdir(parents=True, exist_ok=True)
        if upload:
            from pycozmo.resources import MAX_EXTRACTED_BYTES
            existing = sum(p.stat().st_size for p in root.rglob('*')
                           if not p.is_symlink() and p.is_file()) if state['installed'] else 0
            if shutil.disk_usage(root.parent).free < upload[1] + MAX_EXTRACTED_BYTES + existing:
                raise ValueError(_('Not enough free disk space to install resources.'))
        with tempfile.TemporaryDirectory(dir=root.parent, ignore_cleanup_errors=True) as work:
            stage = Path(work) / 'prepared'
            metadata = {}
            if upload:
                files = receive(*upload, Path(work))
                metadata = prepare(files, stage, unverified)
                fetch_codebooks()
                for clip in metadata.values():
                    clip.fspec = str(root / Path(clip.fspec).relative_to(stage))
            with media.catalog_lock:
                activate(media, stage if upload else None, metadata)
                robot._trigger_library = None
                client = getattr(robot, 'client', None)
                if client is not None:
                    try:
                        client._clip_metadata = metadata
                        client._clips = {}
                        client._ppclips = {}
                    except Exception:
                        pass  # A disconnect may have raced the refresh.
                return status(media)
    finally:
        _change.release()


def activate(media, stage, metadata):
    """Swap under the catalog lock. Keep the backup if even rollback fails."""
    root = media.install_root
    state = status(media)
    if state['manual'] or (stage is None and not state['installed']):
        raise ValueError(_('Only resources installed in Settings can be replaced or removed.'))
    # Outside the upload workspace so cleanup can never erase an unrestored backup.
    recovery = Path(tempfile.mkdtemp(dir=root.parent, prefix='.cozmonaute-backup-'))
    backup = recovery / 'previous'
    moved = False
    try:
        if root.exists():
            root.rename(backup)
        if stage is not None:
            stage.rename(root)
            moved = True
        media.reload_resources(root, moved, metadata)
    except BaseException:
        if moved:
            root.rename(stage)
        if backup.exists():
            backup.rename(root)
        recovery.rmdir()
        raise
    shutil.rmtree(recovery, ignore_errors=True)
