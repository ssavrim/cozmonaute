"""One console per user: an exclusive advisory lock held for the life of the process.

The operating system releases the lock when the holder exits, however it dies, so a
leftover file never blocks a relaunch. The file is never deleted: removing it while a
console runs would let a second one lock a fresh file.
"""
import json
import os

from .paths import APP_NAME, data_home


class InstanceAlreadyRunning(Exception):
    """Another console holds the lock; `owner` is what it recorded (pid, host, port), or {}."""

    def __init__(self, owner):
        super().__init__(f'Another Cozmonaute console is already running: {owner}')
        self.owner = owner


class InstanceLock:
    """Taken on creation, held until close()."""

    def __init__(self, info):
        path = data_home() / APP_NAME / 'instance.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_CLOEXEC', 0), 0o600)
        try:
            if os.name == 'nt':
                import msvcrt
                os.lseek(self._fd, 1 << 20, os.SEEK_SET)    # lock a byte far away: the owner info stays readable
                msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            owner = self._read_info()
            os.close(self._fd)
            raise InstanceAlreadyRunning(owner) from None
        self.write_info(info)

    def _read_info(self):
        try:
            os.lseek(self._fd, 0, os.SEEK_SET)
            owner = json.loads(os.read(self._fd, 4096))
        except (OSError, ValueError):
            return {}
        return owner if isinstance(owner, dict) else {}

    def write_info(self, info):
        """Record who holds the lock, for the message shown to a refused launch."""
        os.lseek(self._fd, 0, os.SEEK_SET)
        os.ftruncate(self._fd, 0)
        os.write(self._fd, json.dumps(info).encode())

    def close(self):
        os.close(self._fd)    # releases the lock; the file stays
