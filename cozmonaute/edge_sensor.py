"""Provisional raw cliff rule, scoped to the charger platform only."""
import math

CHARGER_VOID_RAW = 100
CHARGER_VOID_S = .15
CHARGER_GRACE_S = 2.0
CHARGER_GRACE_MM = 100.0


class ChargerEdgeSensor:
    def __init__(self):
        self.low_since = None
        self.last_at = None
        self.void = False
        self.available = False
        self.contacts = False
        self.departed_at = None
        self.departed_pose = None

    def update(self, now, raw, contacts, pose=None):
        # Consecutive low readings spanning 150 ms stop conservatively even
        # across telemetry jitter. A gap must never mask a persistent void.
        if self.last_at is None or now <= self.last_at:
            self.low_since = None
        self.last_at = now
        self.available = type(raw) in (float, int) and math.isfinite(raw) and 0 <= raw <= 65535
        if self.available and raw < CHARGER_VOID_RAW:
            if self.low_since is None:
                self.low_since = now
            self.void = now - self.low_since >= CHARGER_VOID_S - 1e-9
        else:
            self.low_since, self.void = None, False
        if self.contacts and not contacts:
            self.departed_at, self.departed_pose = now, pose
        self.contacts = contacts

    def near(self, now, pose=None):
        if self.contacts:
            return True
        if self.departed_at is None or not 0 <= now - self.departed_at <= CHARGER_GRACE_S:
            return False
        if pose is not None and self.departed_pose is not None:
            x, y, origin = self.departed_pose
            if pose[2] != origin or math.hypot(pose[0] - x, pose[1] - y) > CHARGER_GRACE_MM:
                return False
        return True
