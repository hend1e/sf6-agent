"""Estimate health-bar changes from stable horizontal color bands in the upper HUD."""

import numpy as np


def measure_bars(frame):
    # Keep per-row fractions, then pick the most consistently filled row over the clip.
    top = frame[3:15, :, :].astype(np.int16)
    bright = top.max(axis=2)
    saturated = (bright > 135) & ((bright - top.min(axis=2)) > 65)
    return np.stack([saturated[:, 10:85].mean(axis=1), saturated[:, 107:182].mean(axis=1)])


def health_drops(samples, hz):
    """Return sustained drops only when both sides have a plausible health bar."""
    if len(samples) < 5:
        return []
    bars = np.array(samples)
    coverage = np.quantile(bars, 0.75, axis=0)
    shared = np.minimum(coverage[0], coverage[1])
    best = int(shared.argmax())
    if shared[best] < 0.42:
        return []
    rows = np.where((shared >= shared[best] * 0.87) & (abs(np.arange(len(shared)) - best) <= 3))[0]
    if len(rows) < 2:
        return []
    values = np.median(bars[:, :, rows], axis=2)
    changes = []
    for i in range(2, len(values) - 2):
        before = values[i - 2 : i].min(axis=0)
        after = values[i : i + 3].max(axis=0)
        diff = before - after
        side = int(diff.argmax())
        if not 0.035 <= diff[side] <= 0.40 or abs(diff[1 - side]) > 0.035:
            continue
        if changes and i - changes[-1][0] < hz:
            continue
        changes.append((i, "P1" if side == 0 else "P2", float(diff[side])))
    return changes
