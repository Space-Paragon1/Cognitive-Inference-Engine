"""
A personal baseline: what load is usual for this student, from their own
recent history.

Every observed minute counts once. Recent ticks arrive every couple of seconds
and older ones are thinned to one a minute (``CognitiveTimeline.downsample_before``),
so the timeline gives one average per minute (``minute_loads``) and the
baseline is worked out over those minutes. It needs enough of them, spread over
enough days, before it says anything: a single long evening isn't "usual".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

WINDOW_DAYS = 14
NEEDED_MINUTES = 120
NEEDED_DAYS = 3

# Suggested thresholds stay inside the ranges Settings accepts, with room to move.
SUGGEST_HIGH_MIN = 0.5
SUGGEST_HIGH_MAX = 0.9
FATIGUE_GAP = 0.1
FATIGUE_MAX = 0.99


@dataclass(frozen=True)
class Baseline:
    window_days: int
    minutes: int
    days: int
    ready: bool
    # Quartiles and the 90th percentile of the student's minute averages; None until ready.
    low: Optional[float] = None
    usual: Optional[float] = None
    high: Optional[float] = None
    p90: Optional[float] = None
    suggested_high: Optional[float] = None
    suggested_fatigue: Optional[float] = None

    @property
    def needed_minutes(self) -> int:
        return NEEDED_MINUTES

    @property
    def needed_days(self) -> int:
        return NEEDED_DAYS


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (numpy's default)."""
    if not sorted_values:
        raise ValueError("no values")
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


def _to_step(x: float, step: float = 0.05) -> float:
    return round(round(x / step) * step, 2)


def suggest_thresholds(p90: float) -> Tuple[float, float]:
    """High load where only one minute in ten of the student's usual work goes,
    to the nearest 5%, within 50% to 90%. Fatigue 10 points above it."""
    high = min(SUGGEST_HIGH_MAX, max(SUGGEST_HIGH_MIN, _to_step(p90)))
    fatigue = round(min(FATIGUE_MAX, high + FATIGUE_GAP), 2)
    return high, fatigue


def compute_baseline(
    minute_loads: Sequence[Tuple[int, float]],
    now: float,
    window_days: int = WINDOW_DAYS,
) -> Baseline:
    """``minute_loads``: (minute number since the epoch, average load that minute)
    for the window ending at ``now``. Days are counted as 24-hour stretches back
    from ``now``, so no time zone is needed."""
    since = now - window_days * 86400
    loads = []
    days = set()
    for minute, load in minute_loads:
        ts = minute * 60
        if ts < since - 60 or ts > now:
            continue
        loads.append(min(1.0, max(0.0, float(load))))
        days.add(int((now - ts) // 86400))
    minutes = len(loads)
    ready = minutes >= NEEDED_MINUTES and len(days) >= NEEDED_DAYS
    if not ready:
        return Baseline(window_days=window_days, minutes=minutes, days=len(days), ready=False)
    loads.sort()
    p90 = percentile(loads, 0.9)
    high, fatigue = suggest_thresholds(p90)
    return Baseline(
        window_days=window_days,
        minutes=minutes,
        days=len(days),
        ready=True,
        low=round(percentile(loads, 0.25), 4),
        usual=round(percentile(loads, 0.5), 4),
        high=round(percentile(loads, 0.75), 4),
        p90=round(p90, 4),
        suggested_high=high,
        suggested_fatigue=fatigue,
    )
