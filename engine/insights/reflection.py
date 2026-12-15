"""
The weekly reflection: up to four short observations about a student's week,
worked out from their own readings by rules. Nothing leaves the engine.

Each observation has an id (the rule that wrote it), its text, and the part of
the text to show in bold. The ids go back with "Not helpful", so the rules that
aren't useful can be found and changed.

The writer is a separate step (``write``): today it is the rules' own wording.
An AI writer can take the same facts later and word them itself; it would only
replace ``write``, and the facts stay the student's numbers.

The rules, in the order they're shown:

- best_window:  the two local hours with the most deep focus
- vs_last_week: focus time against the same part of last week
- strongest_day: the day with the most focus (when there's no comparison)
- tires_after:  how far into a session fatigue tends to start
- pause_helps:  how much lower load is after a pause than where it stopped
- stuck_when:   the part of the day the student gets stuck in most
- check_ins:    how often CLR matched how they said they felt
"""

from __future__ import annotations

import statistics
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Dict, List, Optional, Sequence, Tuple

from ..telemetry.timeline import Tick, _sessions

MAX_OBSERVATIONS = 4
# Less focus than this in the week, and there is nothing to say about it yet.
MIN_FOCUS_MIN = 30.0
# A tick stands for the time to the next one, up to this long (as in the timeline).
_MAX_STEP_S = 90.0
_DEFAULT_STEP_S = 2.0

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# Parts of the day for "stuck_when": (name, first hour, last hour + 1).
PARTS = [
    ("in the morning", 5, 12),
    ("in the afternoon", 12, 17),
    ("in the evening", 17, 22),
    ("late at night", 22, 29),  # 22:00–04:59
]


@dataclass(frozen=True)
class Observation:
    id: str
    text: str
    # The words in ``text`` to show in bold; empty for none.
    strong: str = ""


@dataclass
class Reflection:
    week_start: str
    # Enough of the week tracked to say anything.
    ready: bool
    observations: List[Observation] = field(default_factory=list)
    focus_minutes: float = 0.0
    # Who worded it: "rules" today.
    writer: str = "rules"


@dataclass(frozen=True)
class CheckInPoint:
    felt: int  # 1 very light … 5 overloaded
    load: Optional[float]  # what CLR showed then


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _steps(ticks: Sequence[Tick]) -> List[float]:
    """The time each tick stands for: until the next one, at most _MAX_STEP_S."""
    out: List[float] = []
    step = _DEFAULT_STEP_S
    for i, t in enumerate(ticks):
        if i + 1 < len(ticks):
            gap = ticks[i + 1].timestamp - t.timestamp
            if gap <= _MAX_STEP_S:
                step = gap
        out.append(step)
    return out


def focus_minutes(ticks: Sequence[Tick]) -> float:
    return sum(s for t, s in zip(ticks, _steps(ticks)) if t.context == "deep_focus") / 60


def _between(ticks: Sequence[Tick], times: List[float], a: float, b: float) -> Sequence[Tick]:
    """The ticks from ``a`` to ``b`` (sorted ``times`` are the ticks' timestamps)."""
    return ticks[bisect_left(times, a) : bisect_right(times, b)]


def _hour_label(h: int) -> str:
    h %= 24
    if h == 0:
        return "midnight"
    if h == 12:
        return "noon"
    return f"{h % 12} {'am' if h < 12 else 'pm'}"


def _hours(minutes: float) -> str:
    """'40 minutes', '1 hour', '2.5 hours'."""
    if minutes < 60:
        m = int(round(minutes))
        return f"{m} minute{'' if m == 1 else 's'}"
    h = round(minutes / 60, 1)
    if h == int(h):
        h = int(h)
    return f"{h} hour{'' if h == 1 else 's'}"


def week_bounds(week_start: date, tz: tzinfo) -> Tuple[float, float]:
    """Unix seconds of local Monday 00:00 and the next Monday 00:00."""
    start = datetime(week_start.year, week_start.month, week_start.day, tzinfo=tz)
    end = start + timedelta(days=7)
    return start.timestamp(), end.timestamp()


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------


def best_window(ticks: Sequence[Tick], tz: tzinfo) -> Optional[Observation]:
    by_hour = [0.0] * 24
    for t, s in zip(ticks, _steps(ticks)):
        if t.context == "deep_focus":
            by_hour[datetime.fromtimestamp(t.timestamp, tz).hour] += s / 60
    pairs = [(by_hour[h] + by_hour[(h + 1) % 24], h) for h in range(24)]
    best, h = max(pairs)
    if best < 20:
        return None
    window = f"{_hour_label(h)} and {_hour_label(h + 2)}"
    return Observation("best_window", f"You focus best between {window}.", window)


def vs_last_week(this_min: float, last_min: Optional[float]) -> Optional[Observation]:
    """``last_min`` covers the same part of last week (None: nothing tracked then)."""
    if last_min is None or last_min < MIN_FOCUS_MIN:
        return None
    diff = this_min - last_min
    if abs(diff) < max(15.0, 0.15 * last_min):
        amount = "about as much focus time as"
        return Observation(
            "vs_last_week", f"You had {amount} last week, {_hours(this_min)}.", amount
        )
    amount = f"{_hours(abs(diff))} {'more' if diff > 0 else 'less'}"
    text = f"You focused {amount} than last week."
    if diff < 0:
        text += " A lighter week is fine; it's the pattern over a few weeks that counts."
    return Observation("vs_last_week", text, amount)


def strongest_day(ticks: Sequence[Tick], tz: tzinfo) -> Optional[Observation]:
    by_day: Dict[int, float] = {}
    for t, s in zip(ticks, _steps(ticks)):
        if t.context == "deep_focus":
            d = datetime.fromtimestamp(t.timestamp, tz).weekday()
            by_day[d] = by_day.get(d, 0.0) + s / 60
    if not by_day:
        return None
    day, minutes = max(by_day.items(), key=lambda kv: kv[1])
    if minutes < 20:
        return None
    name = DAY_NAMES[day]
    return Observation(
        "strongest_day", f"{name} was your strongest day, with {_hours(minutes)} of focus.", name
    )


def tires_after(ticks: Sequence[Tick], gap_minutes: float) -> Optional[Observation]:
    """The typical minute of a session where fatigue first shows, over 3+ sessions."""
    starts: List[float] = []
    times = [t.timestamp for t in ticks]
    for s in _sessions(list(ticks), gap_minutes):
        if s.duration_minutes < 30:
            continue
        for t in _between(ticks, times, s.start_ts, s.end_ts):
            if t.context == "fatigue":
                starts.append((t.timestamp - s.start_ts) / 60)
                break
    if len(starts) < 3:
        return None
    typical = statistics.median(starts)
    if typical < 15:
        return None
    at = _hours(typical)
    take = int(max(10, round((typical - 10) / 5) * 5))
    return Observation(
        "tires_after",
        f"You tended to tire about {at} into a session. "
        f"A short break around {take} minutes could keep you fresher.",
        f"about {at}",
    )


def pause_helps(ticks: Sequence[Tick], gap_minutes: float) -> Optional[Observation]:
    """Load in the first 5 minutes after a pause against the last 5 before it."""
    sessions = _sessions(list(ticks), gap_minutes)
    times = [t.timestamp for t in ticks]
    drops: List[float] = []
    for a, b in zip(sessions, sessions[1:]):
        pause = (b.start_ts - a.end_ts) / 60
        if pause > 120:
            continue  # a new sitting, not a break
        before = [t.load_score for t in _between(ticks, times, a.end_ts - 300, a.end_ts)]
        after = [t.load_score for t in _between(ticks, times, b.start_ts, b.start_ts + 300)]
        if before and after:
            drops.append(statistics.fmean(before) - statistics.fmean(after))
    if len(drops) < 3:
        return None
    drop = statistics.fmean(drops)
    points = int(round(drop * 100))
    if points < 5:
        return None
    return Observation(
        "pause_helps",
        f"After a pause your load started {points} points lower than where you stopped. "
        "Breaks are working for you.",
        f"{points} points lower",
    )


def stuck_when(ticks: Sequence[Tick], tz: tzinfo) -> Optional[Observation]:
    """The part of the day with by far the most time stuck, when there is enough of it."""
    stuck = [0.0] * len(PARTS)
    seen = [0.0] * len(PARTS)
    for t, s in zip(ticks, _steps(ticks)):
        h = datetime.fromtimestamp(t.timestamp, tz).hour
        h = h + 24 if h < 5 else h
        i = next(i for i, (_, a, b) in enumerate(PARTS) if a <= h < b)
        seen[i] += s
        if t.context == "stuck":
            stuck[i] += s
    total_stuck = sum(stuck)
    if total_stuck < 10 * 60 or total_stuck / max(sum(seen), 1) < 0.1:
        return None
    shares = [stuck[i] / seen[i] if seen[i] >= 20 * 60 else 0.0 for i in range(len(PARTS))]
    ranked = sorted(range(len(PARTS)), key=lambda i: shares[i], reverse=True)
    top, second = ranked[0], ranked[1]
    if shares[top] == 0 or shares[top] < 1.5 * shares[second]:
        return None
    part = PARTS[top][0]
    better = "earlier in the day" if top >= 2 else "at another time"
    return Observation(
        "stuck_when",
        f"You got stuck most {part}. Hard problems might go better {better}.",
        f"most {part}",
    )


def check_ins(points: Sequence[CheckInPoint]) -> Optional[Observation]:
    """How often CLR's load was within one step of the answer (as in retraining)."""
    scored = [p for p in points if p.load is not None]
    if len(scored) < 5:
        return None
    within = sum(1 for p in scored if abs(p.load * 4 - (p.felt - 1)) <= 1.0)
    matched = f"{within} of {len(scored)}"
    text = f"CLR matched how you felt in {matched} check-ins."
    if within / len(scored) < 0.6:
        text += " Your answers help it learn, so keep them coming."
    return Observation("check_ins", text, matched)


# ---------------------------------------------------------------------------
# The week
# ---------------------------------------------------------------------------


def observe(
    ticks: Sequence[Tick],
    last_week_focus: Optional[float],
    tz: tzinfo,
    gap_minutes: float = 10.0,
    check_in_points: Sequence[CheckInPoint] = (),
) -> List[Observation]:
    """Every rule's observation for the week, in the order they'd be shown."""
    this_focus = focus_minutes(ticks)
    found = [
        best_window(ticks, tz),
        vs_last_week(this_focus, last_week_focus) or strongest_day(ticks, tz),
        tires_after(ticks, gap_minutes),
        pause_helps(ticks, gap_minutes),
        stuck_when(ticks, tz),
        check_ins(check_in_points),
    ]
    return [o for o in found if o is not None]


def write(observations: List[Observation]) -> Tuple[List[Observation], str]:
    """Word the observations: the rules' own wording, at most MAX_OBSERVATIONS."""
    return observations[:MAX_OBSERVATIONS], "rules"


def weekly_reflection(
    week_start: date,
    ticks: Sequence[Tick],
    last_week_ticks: Sequence[Tick],
    tz: tzinfo,
    now: float,
    gap_minutes: float = 10.0,
    check_in_points: Sequence[CheckInPoint] = (),
) -> Reflection:
    """
    ``ticks`` are the week's (up to ``now``), ``last_week_ticks`` the week
    before's. This week is compared with the same part of last week, so a
    Wednesday isn't measured against a whole week.
    """
    start, _ = week_bounds(week_start, tz)
    elapsed = now - start
    last_start = start - 7 * 86400
    last = [t for t in last_week_ticks if t.timestamp - last_start <= elapsed]
    last_focus = focus_minutes(last) if last else None
    this_focus = focus_minutes(ticks)
    if this_focus < MIN_FOCUS_MIN:
        return Reflection(week_start.isoformat(), False, [], round(this_focus, 1))
    observations, writer = write(observe(ticks, last_focus, tz, gap_minutes, check_in_points))
    return Reflection(week_start.isoformat(), True, observations, round(this_focus, 1), writer)
