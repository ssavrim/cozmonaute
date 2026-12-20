"""Pure, conservative self-righting decisions; transport stays in MotionGate."""
import math

SELF_RIGHT_CLIP = 'anim_reacttocliff_turtleroll_04'
# The original clip lasts 12.5 s and its wheels only roll in the last 6 s; the lease is cut as soon as he is upright.
SELF_RIGHT_MAX_S = 14.0
STILL_S = 3.0
MAX_ATTEMPTS = 2
HELP_RETRY_S = 6.0       # lying still this long after an interruption (no real attempt yet) earns a new try
# Calibrated 2026-12-18 on the real robot lying still on his back:
# gyro noise reached 0.087 rad/s, so the old 0.01 threshold never armed.
# Accel span + wheels-still + 3 s continuous stillness remain the guards.
STILL_GYRO = .12
STILL_ACCEL_SPAN = 150.0


def finite_vector(value):
    return (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(v) in (int, float) and math.isfinite(v) for v in value))


def on_back(accel, pitch):
    return (finite_vector(accel) and accel[2] < -7000
            and type(pitch) in (int, float) and math.isfinite(pitch) and abs(pitch) >= 2.6)


class SelfRighting:
    def __init__(self):
        self.phase = 'waiting'
        self.attempts = 0
        self.still_since = None
        self.minimum = self.maximum = None
        self.last_at = None
        self.upright_samples = 0
        self.announced_at = None
        self.active = False
        self.debug = {}
        self.updates = 0

    def interrupt(self):
        was_active = self.active
        self.active = False
        self.phase = 'help'
        self.still_since = None
        return was_active

    def update(self, now, *, accel, gyro, pitch, permitted, wheels_still=True):
        if self.last_at is not None and now <= self.last_at:
            return None
        gap = self.last_at is not None and now - self.last_at > .1
        self.last_at = now
        upright = finite_vector(accel) and accel[2] > 7000
        self.upright_samples = self.upright_samples + 1 if upright and not gap else int(upright)
        if self.upright_samples >= 3:
            cancel = self.active
            self.__init__()
            self.last_at = now
            return 'cancel' if cancel else None
        if self.active:
            # The clip itself rolls violently. Gyro proves stillness before it,
            # but cannot distinguish handling from its own motion during it.
            if not permitted or gap:
                self.interrupt()
                return 'cancel_help'
            return None
        was_help = self.phase == 'help'
        if was_help and self.attempts >= MAX_ATTEMPTS:
            return None
        safe_gyro = finite_vector(gyro) and max(map(abs, gyro)) <= STILL_GYRO
        still = permitted and safe_gyro and wheels_still and on_back(accel, pitch) and not gap
        self.updates += 1
        self.debug = {'permitted': bool(permitted), 'gyro_ok': safe_gyro, 'wheels_still': bool(wheels_still),
                      'on_back': on_back(accel, pitch), 'gyro': list(gyro) if finite_vector(gyro) else None, 'gap': gap, 'was_help': was_help, 'updates': self.updates}
        if still:
            if self.still_since is None:
                self.still_since = now
                self.minimum, self.maximum = list(accel), list(accel)
            self.minimum = [min(a, b) for a, b in zip(self.minimum, accel)]
            self.maximum = [max(a, b) for a, b in zip(self.maximum, accel)]
            still = max(b - a for a, b in zip(self.minimum, self.maximum)) <= STILL_ACCEL_SPAN
        if not still:
            self.still_since = None
            if not was_help:
                self.phase = 'waiting'
            return None
        if was_help:
            # Interrupted before any attempt (handling, a refused start): once he has lain still
            # long enough he announces and tries again; two real attempts remain the limit.
            if now - self.still_since < HELP_RETRY_S:
                return None
            self.phase = 'waiting'
        if self.phase == 'announcing':
            return 'attempt' if self.announced_at is not None and now - self.announced_at >= .4 else None
        if now - self.still_since >= STILL_S - 1e-9:
            self.phase, self.announced_at = 'announcing', now
            return 'announce'
        return None

    def started(self):
        self.active = True
        self.phase = 'attempt'
        self.attempts += 1

    def finished(self):
        self.active = False
        self.still_since = None
        self.phase = 'help' if self.attempts >= MAX_ATTEMPTS else 'waiting'
        return 'help' if self.phase == 'help' else None
