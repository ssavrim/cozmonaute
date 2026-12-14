"""Per-user storage locations and the one-time move from the legacy app name.

The application used to store its data under ``cozmo-console``. Defaults now use
``cozmonaute``; each legacy sub-path is moved lazily, on first use of that item,
by :func:`migrate_legacy_path`. Environment overrides are never migrated.
"""
import ctypes
import errno
import logging
import os
from pathlib import Path

APP_NAME = 'cozmonaute'
LEGACY_APP_NAME = 'cozmo-console'

log = logging.getLogger(__name__)
_warned = set()


def _xdg(variable, fallback):
    """XDG base directory; per the spec, empty or relative values are ignored."""
    value = os.path.expanduser(os.environ.get(variable) or '')
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home().joinpath(*fallback)


def data_home() -> Path:
    return _xdg('XDG_DATA_HOME', ('.local', 'share'))


def cache_home() -> Path:
    return _xdg('XDG_CACHE_HOME', ('.cache',))


def _exists(path):
    return os.path.lexists(path)  # a symlink counts, even a dangling one


_RENAME_NOREPLACE = 1
_AT_FDCWD = -100


def _renameat2_noreplace(src, dst):
    """Rename without replacing; return False when the kernel/libc cannot do it."""
    try:
        function = ctypes.CDLL(None, use_errno=True).renameat2
    except (OSError, AttributeError):
        return False
    result = function(_AT_FDCWD, os.fsencode(src), _AT_FDCWD, os.fsencode(dst), _RENAME_NOREPLACE)
    if result == 0:
        return True
    code = ctypes.get_errno()
    if code in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP):
        return False
    raise OSError(code, os.strerror(code), str(src))


def _move_no_replace(src, dst):
    """Move ``src`` to ``dst`` and raise (FileExistsError) rather than overwrite ``dst``."""
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)  # fails if dst exists
        os.unlink(src)
        return
    if os.path.isfile(src):
        try:
            os.link(src, dst)  # fails if dst exists
        except FileExistsError:
            raise
        except OSError:
            pass  # hard links unsupported here: fall through to rename
        else:
            os.unlink(src)
            return
    elif _renameat2_noreplace(src, dst):
        return
    # Fallback: a small race window remains where atomic no-replace is unavailable.
    if _exists(dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(dst))
    os.rename(src, dst)


def _warn_once(key, message, *args):
    if key not in _warned:
        _warned.add(key)
        log.warning(message, *args)


def migrate_legacy_path(legacy, new, *other_legacy) -> Path:
    """Move a legacy path to ``new`` when only legacy paths exist; return the path to use.

    ``legacy`` is the location the previous version actually read for this item;
    ``other_legacy`` lists further places an older install may have used. Rules:

    * ``new`` exists: it is used; every existing legacy path is left untouched
      and a warning (once) asks the user to merge by hand.
    * otherwise the first existing of ``legacy``, ``other_legacy`` is moved to
      ``new``; the remaining ones are left untouched with a warning.
    * nothing is ever overwritten or merged, and a symbolic link is moved as a
      link, never followed.
    * if the move fails and ``new`` still does not exist, the legacy path is
      returned so that no data is lost; if ``new`` appeared meanwhile (another
      process migrated), ``new`` is returned.
    """
    new = Path(new)
    candidates = []
    for candidate in (legacy, *other_legacy):
        candidate = Path(candidate)
        if candidate != new and candidate not in candidates and _exists(candidate):
            candidates.append(candidate)
    if _exists(new):
        for candidate in candidates:
            _warn_once((candidate, new), 'Both %s and %s exist; keeping %s and leaving %s untouched. '
                       'Merge them manually if needed.', new, candidate, new, candidate)
        return new
    if not candidates:
        return new
    source, leftovers = candidates[0], candidates[1:]
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        _move_no_replace(source, new)
    except OSError as error:
        if _exists(new) or not _exists(source):
            return new  # lost a race to another migrator, or the data was moved meanwhile
        _warn_once((source, new, 'move'), 'Could not move %s to %s (%s); continuing with the legacy location.',
                   source, new, error)
        return source
    log.info('Moved %s to %s.', source, new)
    for candidate in leftovers:
        _warn_once((candidate, new), 'Moved %s to %s but %s also exists and was left untouched. '
                   'Merge them manually if needed.', source, new, candidate)
    return new


def _historical_data_home():
    return Path.home() / '.local' / 'share'


def _historical_cache_home():
    return Path.home() / '.cache'


def _app_path(root, historical, parts, historical_first):
    new = root.joinpath(APP_NAME, *parts)
    xdg_legacy = root.joinpath(LEGACY_APP_NAME, *parts)
    home_legacy = historical.joinpath(LEGACY_APP_NAME, *parts)
    order = (home_legacy, xdg_legacy) if historical_first else (xdg_legacy, home_legacy)
    return migrate_legacy_path(order[0], new, order[1])


def app_data_path(*parts, historical_first=False) -> Path:
    """Default location under the data folder, migrating the legacy equivalent.

    The old code read some items under ``XDG_DATA_HOME`` (memory, creations) and
    others from a hardcoded ``~/.local/share`` (faces, progress, models). Both
    legacy places are considered; ``historical_first=True`` prefers the hardcoded
    one, which is what the old code read for the latter items.
    """
    return _app_path(data_home(), _historical_data_home(), parts, historical_first)


def app_cache_path(*parts, historical_first=False) -> Path:
    """Same as :func:`app_data_path` for the cache folder (carried-home was hardcoded)."""
    return _app_path(cache_home(), _historical_cache_home(), parts, historical_first)
