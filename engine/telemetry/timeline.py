"""
Learning Activity Timeline — append-only store of cognitive events.
Acts as the "git history for your attention".

Backed by SQLAlchemy Core so it works with both SQLite (local desktop)
and PostgreSQL (hosted/production) without any query changes.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from typing import Dict, List, Optional, Tuple

from sqlalchemy import Integer, and_, cast, func, select
from sqlalchemy.engine import Engine

from ..db.connection import timeline_table


@dataclass
class TimelineEntry:
    id: Optional[int]
    timestamp: float
    source: str
    event_type: str
    load_score: float
    context: str
    metadata_json: str = "{}"
    user_id: Optional[int] = None


@dataclass
class Tick:
    """The parts of an inference tick the analytics use."""
    timestamp: float
    load_score: float
    context: str


@dataclass
class SessionSummary:
    """A detected work session (contiguous inference ticks without a long gap)."""
    session_index: int
    start_ts: float
    end_ts: float
    duration_minutes: float
    tick_count: int
    avg_load_score: float
    peak_load_score: float
    context_distribution: Dict[str, float]
    dominant_context: str


@dataclass
class DailyStats:
    """Aggregate statistics for a single calendar day, in the time zone asked for."""
    date: str
    tick_count: int
    session_count: int
    avg_load_score: float
    peak_load_score: float
    total_session_minutes: float
    focus_minutes: float
    context_distribution: Dict[str, float]


@dataclass
class HourlyStats:
    """Observed time in one local clock hour of one local date."""
    date: str               # YYYY-MM-DD in the requested time zone
    hour: int               # 0-23 in the requested time zone
    minutes: float          # observed (ticks were written)
    focus_minutes: float    # of which the context was deep focus
    avg_load_score: float   # time-weighted


# A tick stands for the time until the next one, up to this long; a longer
# wait is a gap in observation, not time observed.
_MAX_TICK_STEP_S = 90.0


class CognitiveTimeline:
    """Thread-safe SQLAlchemy-backed timeline store."""

    def __init__(self, engine: Engine):
        self._engine = engine

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def append(self, entry: TimelineEntry) -> int:
        with self._engine.begin() as conn:
            result = conn.execute(
                timeline_table.insert().values(
                    timestamp=entry.timestamp,
                    source=entry.source,
                    event_type=entry.event_type,
                    load_score=entry.load_score,
                    context=entry.context,
                    metadata_json=entry.metadata_json,
                    user_id=entry.user_id,
                )
            )
            return result.inserted_primary_key[0]

    def append_many(self, entries: List[TimelineEntry]) -> None:
        """Insert several rows in one transaction (a batch of source events)."""
        if not entries:
            return
        with self._engine.begin() as conn:
            conn.execute(
                timeline_table.insert(),
                [
                    {
                        "timestamp": e.timestamp,
                        "source": e.source,
                        "event_type": e.event_type,
                        "load_score": e.load_score,
                        "context": e.context,
                        "metadata_json": e.metadata_json,
                        "user_id": e.user_id,
                    }
                    for e in entries
                ],
            )

    # ------------------------------------------------------------------
    # Read — raw entries
    # ------------------------------------------------------------------

    def query(
        self,
        since: Optional[float] = None,
        until: Optional[float] = None,
        source: Optional[str] = None,
        limit: int = 500,
        user_id: Optional[int] = None,
    ) -> List[TimelineEntry]:
        stmt = select(timeline_table).order_by(timeline_table.c.timestamp.desc()).limit(limit)

        filters = []
        if since is not None:
            filters.append(timeline_table.c.timestamp >= since)
        if until is not None:
            filters.append(timeline_table.c.timestamp <= until)
        if source is not None:
            filters.append(timeline_table.c.source == source)
        if user_id is not None:
            filters.append(timeline_table.c.user_id == user_id)
        if filters:
            stmt = stmt.where(and_(*filters))

        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()

        return [
            TimelineEntry(
                id=row.id,
                timestamp=row.timestamp,
                source=row.source,
                event_type=row.event_type,
                load_score=row.load_score,
                context=row.context,
                metadata_json=row.metadata_json,
                user_id=row.user_id,
            )
            for row in rows
        ]

    def _ticks(
        self, since: Optional[float], until: Optional[float], user_id: Optional[int]
    ) -> List[Tick]:
        """Every inference tick in the range, oldest first. No row limit: a busy
        week runs past 100,000 ticks, and analytics need all of them."""
        t = timeline_table
        filters = [t.c.source == "engine", t.c.event_type == "inference_tick"]
        if since is not None:
            filters.append(t.c.timestamp >= since)
        if until is not None:
            filters.append(t.c.timestamp <= until)
        if user_id is not None:
            filters.append(t.c.user_id == user_id)
        stmt = (
            select(t.c.timestamp, t.c.load_score, t.c.context)
            .where(and_(*filters))
            .order_by(t.c.timestamp)
        )
        with self._engine.connect() as conn:
            return [Tick(r.timestamp, r.load_score, r.context) for r in conn.execute(stmt)]

    def ticks(
        self, since: float, until: float, user_id: Optional[int] = None
    ) -> List[Tick]:
        """Every inference tick from ``since`` to ``until``, oldest first."""
        return self._ticks(since, until, user_id)

    def minute_loads(
        self, since: float, until: float, user_id: Optional[int] = None
    ) -> List[Tuple[int, float]]:
        """The average load of each observed minute in the range, oldest first, as
        (minute number since the epoch, average). Recent ticks come every couple of
        seconds and old ones one a minute, so this counts every minute once."""
        t = timeline_table
        minute = cast(t.c.timestamp / 60, Integer)
        filters = [
            t.c.source == "engine",
            t.c.event_type == "inference_tick",
            t.c.timestamp >= since,
            t.c.timestamp <= until,
        ]
        if user_id is not None:
            filters.append(t.c.user_id == user_id)
        stmt = (
            select(minute.label("minute"), func.avg(t.c.load_score).label("load"))
            .where(and_(*filters))
            .group_by(minute)
            .order_by(minute)
        )
        with self._engine.connect() as conn:
            return [(int(r.minute), float(r.load)) for r in conn.execute(stmt)]

    def load_during(
        self, since: float, until: float, user_id: Optional[int] = None
    ) -> Optional[Tuple[float, str]]:
        """Average load and the most common state over a stretch of time (a focus
        session, say), from the engine's ticks. None when there were none."""
        ticks = self._ticks(since, until, user_id)
        if not ticks:
            return None
        counts: Dict[str, int] = {}
        for t in ticks:
            counts[t.context] = counts.get(t.context, 0) + 1
        avg = sum(t.load_score for t in ticks) / len(ticks)
        return round(avg, 4), max(counts, key=lambda k: counts[k])

    def recent_load_scores(
        self, window_s: int = 300, user_id: Optional[int] = None
    ) -> List[float]:
        since = time.time() - window_s
        entries = self.query(since=since, source="engine", limit=1000, user_id=user_id)
        return [e.load_score for e in reversed(entries) if e.event_type == "inference_tick"]

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------

    def downsample_before(self, cutoff_ts: float, bucket_s: int = 60) -> int:
        """
        Thin inference ticks older than ``cutoff_ts`` to one per ``bucket_s``
        seconds per user (keeping the first tick in each bucket). Sessions and
        daily stats still work on the thinned data because the session gap is
        always much longer than the bucket. Returns the number of rows deleted.
        """
        t = timeline_table
        old_ticks = and_(t.c.event_type == "inference_tick", t.c.timestamp < cutoff_ts)
        bucket = cast(t.c.timestamp / bucket_s, Integer)
        keep = select(func.min(t.c.id)).where(old_ticks).group_by(t.c.user_id, bucket)
        with self._engine.begin() as conn:
            result = conn.execute(t.delete().where(and_(old_ticks, t.c.id.not_in(keep))))
        return result.rowcount or 0

    def delete_inference_ticks_before(self, cutoff_ts: float) -> int:
        """Delete inference ticks (load history) older than ``cutoff_ts``.
        Returns the number of rows deleted."""
        t = timeline_table
        with self._engine.begin() as conn:
            result = conn.execute(
                t.delete().where(
                    and_(t.c.event_type == "inference_tick", t.c.timestamp < cutoff_ts)
                )
            )
        return result.rowcount or 0

    def delete_source_events_before(self, cutoff_ts: float) -> int:
        """Delete source events (every row not written by the engine itself)
        older than ``cutoff_ts``. Returns the number of rows deleted."""
        t = timeline_table
        with self._engine.begin() as conn:
            result = conn.execute(
                t.delete().where(and_(t.c.source != "engine", t.c.timestamp < cutoff_ts))
            )
        return result.rowcount or 0

    # ------------------------------------------------------------------
    # Read — hourly analytics
    # ------------------------------------------------------------------

    def get_hourly_stats(
        self,
        since: float,
        until: float,
        tz: tzinfo = timezone.utc,
        user_id: Optional[int] = None,
        tick_s: float = 2.0,
    ) -> List[HourlyStats]:
        """
        Observed and deep-focus minutes, and the average load, for each local
        hour between ``since`` and ``until`` that has any. Each tick counts for
        the time until the next one, so ticks thinned by retention (one a
        minute) still add up; a wait longer than ``_MAX_TICK_STEP_S`` is a gap,
        and the tick before it counts like the ticks around it (``tick_s`` when
        there are none).
        """
        rows = self._ticks(since, until, user_id)
        buckets: Dict[Tuple[str, int], List[float]] = {}
        step = tick_s
        for i, row in enumerate(rows):
            if i + 1 < len(rows):
                gap = rows[i + 1].timestamp - row.timestamp
                if gap <= _MAX_TICK_STEP_S:
                    step = gap
            local = datetime.fromtimestamp(row.timestamp, tz)
            b = buckets.setdefault((local.date().isoformat(), local.hour), [0.0, 0.0, 0.0])
            b[0] += step
            if row.context == "deep_focus":
                b[1] += step
            b[2] += row.load_score * step

        return [
            HourlyStats(
                date=date,
                hour=hour,
                minutes=round(s / 60, 2),
                focus_minutes=round(f / 60, 2),
                avg_load_score=round(load / s, 4),
            )
            for (date, hour), (s, f, load) in sorted(buckets.items())
            if s > 0
        ]

    # ------------------------------------------------------------------
    # Read — session analytics
    # ------------------------------------------------------------------

    def get_sessions(
        self,
        since: Optional[float] = None,
        until: Optional[float] = None,
        gap_minutes: float = 10.0,
        user_id: Optional[int] = None,
    ) -> List[SessionSummary]:
        return _sessions(self._ticks(since, until, user_id), gap_minutes)

    def get_daily_stats(
        self,
        since: Optional[float] = None,
        until: Optional[float] = None,
        gap_minutes: float = 10.0,
        user_id: Optional[int] = None,
        tz: tzinfo = timezone.utc,
    ) -> List[DailyStats]:
        """
        One row per calendar day in ``tz`` with ticks. Ticks count on the day
        they fall on; a session counts on the day it started (so one that runs
        past midnight stays whole).
        """
        if since is None:
            since = time.time() - 7 * 24 * 3600
        if until is None:
            until = time.time()

        ticks = self._ticks(since, until, user_id)
        if not ticks:
            return []

        def day_of(ts: float) -> str:
            return datetime.fromtimestamp(ts, tz).date().isoformat()

        by_date: Dict[str, List[Tick]] = {}
        for t in ticks:
            by_date.setdefault(day_of(t.timestamp), []).append(t)

        session_by_date: Dict[str, List[SessionSummary]] = {}
        for s in _sessions(ticks, gap_minutes):
            session_by_date.setdefault(day_of(s.start_ts), []).append(s)

        result = []
        for day in sorted(by_date.keys()):
            day_ticks = by_date[day]
            scores = [t.load_score for t in day_ticks]
            ctx_counts: Dict[str, int] = {}
            for t in day_ticks:
                ctx_counts[t.context] = ctx_counts.get(t.context, 0) + 1
            total = len(day_ticks)
            ctx_dist = {k: v / total for k, v in ctx_counts.items()}

            day_sessions = session_by_date.get(day, [])
            total_session_min = sum(s.duration_minutes for s in day_sessions)
            focus_fraction = ctx_dist.get("deep_focus", 0.0)

            result.append(DailyStats(
                date=day,
                tick_count=total,
                session_count=len(day_sessions),
                avg_load_score=sum(scores) / len(scores),
                peak_load_score=max(scores),
                total_session_minutes=round(total_session_min, 1),
                focus_minutes=round(total_session_min * focus_fraction, 1),
                context_distribution=ctx_dist,
            ))
        return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sessions(ticks: List[Tick], gap_minutes: float) -> List[SessionSummary]:
    """Split ticks (oldest first) into sessions wherever the gap exceeds ``gap_minutes``."""
    if not ticks:
        return []
    gap_s = gap_minutes * 60.0
    raw: List[List[Tick]] = []
    current: List[Tick] = [ticks[0]]
    for tick in ticks[1:]:
        if tick.timestamp - current[-1].timestamp > gap_s:
            raw.append(current)
            current = [tick]
        else:
            current.append(tick)
    raw.append(current)
    return [_build_session(idx, s) for idx, s in enumerate(raw)]


def _build_session(idx: int, ticks: List[Tick]) -> SessionSummary:
    scores = [t.load_score for t in ticks]
    ctx_counts: Dict[str, int] = {}
    for t in ticks:
        ctx_counts[t.context] = ctx_counts.get(t.context, 0) + 1
    total = len(ticks)
    ctx_dist = {k: round(v / total, 4) for k, v in ctx_counts.items()}
    dominant = max(ctx_counts, key=lambda k: ctx_counts[k])
    duration_min = (ticks[-1].timestamp - ticks[0].timestamp) / 60.0
    return SessionSummary(
        session_index=idx,
        start_ts=ticks[0].timestamp,
        end_ts=ticks[-1].timestamp,
        duration_minutes=round(duration_min, 2),
        tick_count=total,
        avg_load_score=round(sum(scores) / len(scores), 4),
        peak_load_score=round(max(scores), 4),
        context_distribution=ctx_dist,
        dominant_context=dominant,
    )
