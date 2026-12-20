"""Test helpers shared by several test files (first written for test_shake_detector)."""


def samples_for(intervals, *, start=25, end=181, pauses=()):
    """Alternate acceleration with strong rotation; include calm and own-wheel controls."""
    samples = []
    for i in range(round((end - start) / .03) + 1):
        at = round(start + i * .03, 3)
        shaking = any(a <= at < b for a, b in intervals) and not any(a <= at < b for a, b in pauses)
        picked = any(a - .3 <= at < b + .3 for a, b in intervals)
        just_put_down = any(b + .3 <= at < b + .48 for _, b in intervals)
        flags = 0x300 | ((8 | 0x4000) if picked else (0x20 if just_put_down else 0))
        if at < intervals[0][0] and not picked:
            flags |= 0x4000  # Initial cliff flag before pickup must not look like a shake.
        samples.append(dict(t=at, a=[(-1)**i * 18000 if shaking else 0, 0, 9810],
                            g=[5 if shaking else 0, 0, 0], s=flags,
                            lw=10 if at >= 150 else 0, rw=10 if at >= 150 else 0))
    return samples

def head_track(start=0.0, seconds=3.0, low=3.0, high=34.0, swing=.375, axis=1, step=.03):
    """Head-mounted IMU during our own head track: gravity rotates in the x-z plane.

    Synthetic signature of the 2026-12-18 groggy loop (head 3<->34 deg every
    375 ms). ``axis`` carries the rotation rate: 1 is the head-pitch axis."""
    import math
    rows = []
    for i in range(round(seconds / step)):
        t = i * step
        phase = math.pi * t / swing
        angle = math.radians(low + (high - low) * (1 - math.cos(phase)) / 2)
        rate = math.radians(high - low) / 2 * math.sin(phase) * math.pi / swing
        gyro = [0.0, 0.0, 0.0]
        gyro[axis] = rate
        rows.append((round(start + t, 3), (-9810 * math.sin(angle), 0.0, 9810 * math.cos(angle)), tuple(gyro)))
    return rows
