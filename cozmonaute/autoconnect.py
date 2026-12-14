"""Reconnect the console to the robot whenever it comes back on its network.

When enabled, a background thread checks the session every few seconds. If the
console is disconnected, failed to connect, or lost the robot (powered off,
out of range), and the robot answers on its network, it connects again. A
disconnection requested by the user pauses this until the next manual
connection, so "Disconnect" keeps its meaning.
"""
from cozmonaute.i18n import _
import shutil
import subprocess
import threading
import time


def robot_reachable(ip, timeout_s=1):
    """True when the robot answers a ping; True as well when ping is unavailable."""
    ping = shutil.which('ping')
    if ping is None:
        return True
    try:
        return subprocess.run([ping, '-c', '1', '-W', str(timeout_s), ip], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout_s + 2).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class AutoConnector:
    MIN_DELAY = 5.0
    MAX_DELAY = 30.0
    # A short telemetry gap often recovers by itself; reconnect only if it lasts.
    LOST_GRACE = 10.0

    def __init__(self, session, ip='172.31.1.1', reachable=robot_reachable, clock=time.monotonic):
        self.session, self.ip = session, ip
        self.reachable, self.clock = reachable, clock
        self.paused = False
        self.attempts = 0
        self.last_attempt = None
        self.next_at = 0.0
        self.last_result = None
        self.lost_since = None
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.RLock()

    def start(self):
        self._thread = threading.Thread(target=self._run, name='AutoConnector', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def user_connected(self):
        with self._lock:
            self.paused = False
            self.attempts = 0

    def user_disconnected(self):
        with self._lock:
            self.paused = True

    def connect(self, ip=None):
        """Serialize a manual request with the automatic connection worker."""
        with self._lock:
            self.session.connect(ip or self.ip)
            self.user_connected()

    def disconnect(self):
        with self._lock:
            self.user_disconnected()
            self.session.disconnect()

    def set_ip(self, ip):
        with self._lock:
            self.ip = ip
            self.next_at = 0.0
            self.attempts = 0
            self.lost_since = None

    def snapshot(self):
        now = self.clock()
        return {'enabled': True, 'paused': self.paused, 'attempts': self.attempts,
                'next_attempt_s': None if self.paused else round(max(0.0, self.next_at - now), 1),
                'last_result': self.last_result}

    def _run(self):
        while not self._stop.wait(1.0):
            try:
                self.tick()
            except Exception as exc:          # never let the watcher die
                self.last_result = _('Error: {error}', error=(str(exc) or type(exc).__name__))

    def tick(self):
        with self._lock:
            self._tick()

    def _tick(self):
        if self.paused:
            return
        phase = self.session.status()['phase']
        now = self.clock()
        if phase != 'lost':
            self.lost_since = None
        elif self.lost_since is None:
            self.lost_since = now
        if phase == 'lost' and now - self.lost_since < self.LOST_GRACE:
            self.last_result = _('Connection interrupted: waiting to resume')
            return
        if phase in ('connected', 'connecting', 'disconnecting'):
            if phase == 'connected':
                self.attempts = 0
            return
        if now < self.next_at:
            return
        ip = self.ip
        if not self.reachable(ip):
            self.last_result = _('Robot unreachable')
            self.next_at = now + self.MIN_DELAY
            return
        if self.paused or ip != self.ip:
            return
        if phase == 'lost':
            # Robot rebooted or link dropped: close the stale session first.
            self.session.disconnect()
            if self.session.phase != 'disconnected':
                self.next_at = now + 1.0
                return
        self.attempts += 1
        self.last_attempt = now
        delay = min(self.MAX_DELAY, self.MIN_DELAY * 2 ** min(self.attempts - 1, 3))
        self.next_at = now + delay
        try:
            self.session.connect(ip)
            self.last_result = _('Connection started')
        except Exception as exc:
            self.last_result = str(exc) or type(exc).__name__
