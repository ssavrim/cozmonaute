"""Pure body IMU shake detector, tuned on 3–4 December 2026 (one person/robot).

Units: acceleration mm/s², gyro rad/s, monotonic host time seconds. Thresholds
are provisional. Gravity follows quiet samples only; no pickup flag is needed.
"""
from collections import deque
import math

WINDOW_SECONDS_PROVISIONAL = .5
RMS_MMPS2_PROVISIONAL = 3500.0
GYRO_RADPS_PROVISIONAL = 1.5
CONSECUTIVE_SAMPLES_PROVISIONAL = 3
REFRACTORY_SECONDS_PROVISIONAL = 1.5
QUIET_REARM_SECONDS_PROVISIONAL = .5
MAX_GAP_SECONDS_PROVISIONAL = .25
QUIET_GYRO_RADPS_PROVISIONAL = .72
QUIET_ACCEL_MMPS2_PROVISIONAL = 1900.0
GRAVITY_ALPHA_PROVISIONAL = .05
GRAVITY_MMPS2_PROVISIONAL = 9810.0
GRAVITY_RESEED_SECONDS_PROVISIONAL = .2
# Keep short pauses inside one handling episode without changing the onset rule.
EPISODE_QUIET_SECONDS_PROVISIONAL = 1.5
CONTINUATION_MAX_AGE_SECONDS_PROVISIONAL = 2.5
SHAKING_NOW_SECONDS_PROVISIONAL = .25
CONTINUATION_RMS_MMPS2_PROVISIONAL = 6000.0
CONTINUATION_GYRO_RADPS_PROVISIONAL = 2.0
FALL_SETTLE_SECONDS_PROVISIONAL = .35
REACTION_ONSET_GYRO_AGE_PROVISIONAL = .12
# The IMU sits in the head: a head track rotates it about the lateral (y)
# axis only. During our own reaction tracks an onset therefore needs body
# evidence: held by a person, or rotation outside the head-pitch axis.
# Field failure 2026-12-18: a groggy head track (3<->34 deg in 375 ms) read
# as a new shake and regenerated grogginess in a loop.
PITCH_AXIS = 1
MAX_SAMPLES = 128


class ShakeDetector:
    """One onset per episode, recent strong motion and a one-sample end signal."""

    def __init__(self):
        self.reset()

    @property
    def score(self):
        return max(self.rms / RMS_MMPS2_PROVISIONAL, self.gyro_peak / GYRO_RADPS_PROVISIONAL)

    @property
    def grade(self):
        return 'hard' if self.score >= 3 else 'medium' if self.score >= 1.8 else 'soft' if self.score >= 1 else None

    def reset(self):
        self.last_shake = -math.inf
        self.latched = False
        self.still_shaking = False
        self.shaking_now = False
        self.ended = False
        self.episode_quiet_since = None
        self.last_evidence = -math.inf
        self.last_strong_sample = -math.inf
        self.falling_until = -math.inf
        self.gravity = None
        self.gravity_norm = None
        self._clear_window()

    def _end_episode(self):
        # The episode is over: the next shake counts again, even if the body never
        # became perfectly calm (held in the hand, or moving through our own reaction).
        self.still_shaking, self.ended = False, True
        self.latched = False

    def _clear_window(self):
        # An excluded interval is not evidence that a shaking burst ended.
        self.episode_quiet_since = None
        self.samples = deque(maxlen=MAX_SAMPLES)
        self.last_time = None
        self.last_spin_at = -math.inf
        self.last_body_spin_at = -math.inf
        self.consecutive = 0
        self.quiet_since = None
        self.rms = self.gyro_peak = 0.0
        self.gravity_candidates = deque(maxlen=MAX_SAMPLES)

    def _track_gravity(self, now, accel, spin, magnitude):
        # A first sample can be a spike. Relearn from sustained quiet data,
        # independently of the old gravity, including after an orientation change.
        if (spin >= QUIET_GYRO_RADPS_PROVISIONAL
                or abs(magnitude - GRAVITY_MMPS2_PROVISIONAL) >= QUIET_ACCEL_MMPS2_PROVISIONAL):
            self.gravity_candidates.clear()
            return
        self.gravity_candidates.append((now, tuple(accel)))
        while now - self.gravity_candidates[0][0] > GRAVITY_RESEED_SECONDS_PROVISIONAL + .05:
            self.gravity_candidates.popleft()
        if now - self.gravity_candidates[0][0] < GRAVITY_RESEED_SECONDS_PROVISIONAL:
            return
        mean = tuple(sum(v[k] for _, v in self.gravity_candidates) / len(self.gravity_candidates)
                     for k in range(3))
        if any(sum((v[k] - mean[k]) ** 2 for k in range(3)) > QUIET_ACCEL_MMPS2_PROVISIONAL ** 2
               for _, v in self.gravity_candidates):
            return
        if sum((g - v) ** 2 for g, v in zip(self.gravity, mean)) > QUIET_ACCEL_MMPS2_PROVISIONAL ** 2:
            self.gravity = mean
            self.gravity_norm = math.sqrt(sum(v * v for v in mean))
            # Stored energies were relative to the old reference.
            self.samples.clear()
            self.consecutive = 0
            self.quiet_since = None

    def update(self, now, accel, gyro, *, own_motion=False, reaction_motion=False, falling=False, held=False):
        """Return True on detection, including while held. Never retain input arrays.

        ``reaction_motion``: our own head/lift tracks are playing. Head-pitch
        rotation alone then never starts an episode (see PITCH_AXIS)."""
        self.ended = False
        self.shaking_now = False
        try:
            valid = (math.isfinite(now) and len(accel) == len(gyro) == 3
                     and all(math.isfinite(v) for v in (*accel, *gyro)))
        except (TypeError, ValueError):
            valid = False
        # A falling/landing impulse cannot begin a shake. Safety still consumes
        # the raw flag in protection.py before this expression-only detector.
        if valid and falling:
            self.falling_until = now + FALL_SETTLE_SECONDS_PROVISIONAL
        if not valid or now < self.falling_until or own_motion and not reaction_motion:
            if (isinstance(now, (float, int)) and math.isfinite(now) and self.still_shaking
                    and now - self.last_evidence > CONTINUATION_MAX_AGE_SECONDS_PROVISIONAL):
                self._end_episode()
            self._clear_window()
            return False
        if self.last_time is not None:
            if now <= self.last_time:
                return False
            if now - self.last_time > MAX_GAP_SECONDS_PROVISIONAL:
                self._clear_window()
                self.gravity = self.gravity_norm = None
        self.last_time = now
        spin = math.sqrt(sum(v * v for v in gyro))
        if spin > GYRO_RADPS_PROVISIONAL:
            self.last_spin_at = now
            off_pitch = math.sqrt(sum(v * v for axis, v in enumerate(gyro) if axis != PITCH_AXIS))
            if held or off_pitch > GYRO_RADPS_PROVISIONAL:
                self.last_body_spin_at = now
        magnitude = math.sqrt(sum(v * v for v in accel))
        if self.gravity is None:
            # Do not let a connection-time knock become the gravity reference.
            if (spin >= QUIET_GYRO_RADPS_PROVISIONAL
                    or abs(magnitude - GRAVITY_MMPS2_PROVISIONAL) >= QUIET_ACCEL_MMPS2_PROVISIONAL):
                return False
            self.gravity = tuple(accel)
            self.gravity_norm = magnitude
        self._track_gravity(now, accel, spin, magnitude)
        energy = sum((v - g) ** 2 for v, g in zip(accel, self.gravity))
        norm_delta = abs(magnitude - self.gravity_norm)
        if spin < QUIET_GYRO_RADPS_PROVISIONAL and norm_delta < QUIET_ACCEL_MMPS2_PROVISIONAL:
            alpha = GRAVITY_ALPHA_PROVISIONAL
            self.gravity = tuple((1 - alpha) * g + alpha * v for v, g in zip(accel, self.gravity))
            self.gravity_norm = (1 - alpha) * self.gravity_norm + alpha * magnitude
        self.samples.append((now, energy, spin))
        while self.samples and now - self.samples[0][0] > WINDOW_SECONDS_PROVISIONAL:
            self.samples.popleft()
        self.rms = math.sqrt(sum(s[1] for s in self.samples) / len(self.samples))
        self.gyro_peak = max(s[2] for s in self.samples)
        high = self.score >= 1
        # Reaction tracks never blind this window. Only body energy above the
        # continuation thresholds counts as evidence, above synthetic own motion.
        quiet = (self.rms < QUIET_ACCEL_MMPS2_PROVISIONAL
                 and self.gyro_peak < QUIET_GYRO_RADPS_PROVISIONAL)
        strong = (self.rms > CONTINUATION_RMS_MMPS2_PROVISIONAL
                  and self.gyro_peak > CONTINUATION_GYRO_RADPS_PROVISIONAL)
        # Recent individual samples, as well as the window, must carry strong
        # evidence. A draining RMS window is not a person still shaking.
        if strong:
            self.last_evidence = now
        if (strong and energy > CONTINUATION_RMS_MMPS2_PROVISIONAL ** 2
                and spin > CONTINUATION_GYRO_RADPS_PROVISIONAL):
            self.last_strong_sample = now
        self.shaking_now = now - self.last_strong_sample <= SHAKING_NOW_SECONDS_PROVISIONAL
        if quiet:
            if self.episode_quiet_since is None:
                self.episode_quiet_since = now
        else:
            self.episode_quiet_since = None
        if self.still_shaking and (
                self.episode_quiet_since is not None
                and now - self.episode_quiet_since >= EPISODE_QUIET_SECONDS_PROVISIONAL
                or now - self.last_evidence > CONTINUATION_MAX_AGE_SECONDS_PROVISIONAL):
            self._end_episode()
        if not high:
            self.consecutive = 0
            if not quiet:
                self.quiet_since = None
            elif self.quiet_since is None:
                self.quiet_since = now
            elif now - self.quiet_since >= QUIET_REARM_SECONDS_PROVISIONAL:
                self.latched = False
            return False
        self.quiet_since = None
        # A draining RMS/gyro window after a put-down is not a new gesture.
        moving_sample = spin >= QUIET_GYRO_RADPS_PROVISIONAL or norm_delta >= QUIET_ACCEL_MMPS2_PROVISIONAL
        self.consecutive = self.consecutive + 1 if moving_sample else 0
        if (moving_sample
                and (not reaction_motion or now - self.last_body_spin_at <= REACTION_ONSET_GYRO_AGE_PROVISIONAL)
                and self.consecutive >= CONSECUTIVE_SAMPLES_PROVISIONAL and not self.latched
                and now - self.last_shake >= REFRACTORY_SECONDS_PROVISIONAL):
            self.latched = True
            if not self.still_shaking:
                self.last_shake, self.still_shaking = now, True
                self.last_evidence = now
                return True
        return False
