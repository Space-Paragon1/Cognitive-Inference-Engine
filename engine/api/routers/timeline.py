"""
/timeline — query the caller's cognitive activity timeline and analytics.
Every query is scoped to the signed-in user.
"""

from __future__ import annotations

import time
from datetime import tzinfo
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ...api.schemas import (
    BaselineOut,
    DailyStatsOut,
    HourlyStatsOut,
    SessionSummaryOut,
    TimelineEntryOut,
)
from ...auth.service import get_current_user
from ...config import config
from ...db.users import UserRecord
from ...telemetry.baseline import WINDOW_DAYS, compute_baseline

router = APIRouter(prefix="/timeline", tags=["timeline"])


def _get_timeline(request: Request):
    return request.app.state.timeline


def _session_gap(request: Request, user: UserRecord, override: Optional[float]) -> float:
    if override is not None:
        return override
    return request.app.state.settings_store.get(user.id)["session_gap_minutes"]


@router.get("", response_model=List[TimelineEntryOut])
def query_timeline(
    since: Optional[float] = Query(default=None, description="Unix timestamp lower bound"),
    until: Optional[float] = Query(default=None, description="Unix timestamp upper bound"),
    source: Optional[str] = Query(
        default=None, description="Filter by source (browser|ide|desktop|engine|lms)"
    ),
    limit: int = Query(default=200, le=1000),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """The student's activity log, newest first: the engine's readings and their sources' events."""
    entries = timeline.query(since=since, until=until, source=source, limit=limit, user_id=user.id)
    return [
        TimelineEntryOut(
            id=e.id,
            timestamp=e.timestamp,
            source=e.source,
            event_type=e.event_type,
            load_score=e.load_score,
            context=e.context,
            metadata_json=e.metadata_json,
        )
        for e in entries
    ]


@router.get("/baseline", response_model=BaselineOut)
def baseline(
    days: int = Query(default=WINDOW_DAYS, ge=7, le=30, description="Days of history to use"),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """
    The student's usual load: the quartiles and 90th percentile of their observed
    minutes over the last ``days`` days, with thresholds suggested from them.
    Not ready (no figures) until there are 2 hours of readings over 3 days.
    """
    now = time.time()
    b = compute_baseline(
        timeline.minute_loads(now - days * 86400, now, user_id=user.id), now, days
    )
    return BaselineOut(
        ready=b.ready,
        window_days=b.window_days,
        minutes=b.minutes,
        days=b.days,
        needed_minutes=b.needed_minutes,
        needed_days=b.needed_days,
        low=b.low,
        usual=b.usual,
        high=b.high,
        p90=b.p90,
        suggested_thresholds=(
            {"high_load_threshold": b.suggested_high, "fatigue_threshold": b.suggested_fatigue}
            if b.ready
            else None
        ),
    )


@router.get("/load-history")
def load_history(
    window_s: int = Query(default=300, description="Rolling window in seconds"),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """The load scores from the last `window_s` seconds, oldest first."""
    scores = timeline.recent_load_scores(window_s=window_s, user_id=user.id)
    return {"scores": scores, "window_seconds": window_s, "count": len(scores)}


@router.get("/sessions", response_model=List[SessionSummaryOut])
def get_sessions(
    request: Request,
    since: Optional[float] = Query(default=None, description="Unix timestamp lower bound"),
    until: Optional[float] = Query(default=None, description="Unix timestamp upper bound"),
    gap_minutes: Optional[float] = Query(
        default=None,
        description="Inactivity gap that ends a session (minutes); defaults to user setting",
    ),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """
    Detect and return work sessions within the given time range.
    A session ends when there is a gap of > gap_minutes between inference ticks.
    """
    sessions = timeline.get_sessions(
        since=since,
        until=until,
        gap_minutes=_session_gap(request, user, gap_minutes),
        user_id=user.id,
    )
    return [
        SessionSummaryOut(
            session_index=s.session_index,
            start_ts=s.start_ts,
            end_ts=s.end_ts,
            duration_minutes=s.duration_minutes,
            tick_count=s.tick_count,
            avg_load_score=s.avg_load_score,
            peak_load_score=s.peak_load_score,
            context_distribution=s.context_distribution,
            dominant_context=s.dominant_context,
        )
        for s in sessions
    ]


def _zone(name: str) -> tzinfo:
    """An IANA time zone ("Europe/London"), or 422."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail=f"Unknown time zone: {name!r}")


@router.get("/stats/hourly", response_model=List[HourlyStatsOut])
def get_hourly_stats(
    since: Optional[float] = Query(default=None, description="Unix timestamp lower bound"),
    until: Optional[float] = Query(default=None, description="Unix timestamp upper bound"),
    tz: str = Query(default="UTC", max_length=64, description="IANA time zone for dates and hours"),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """
    Minutes observed and minutes in deep focus for each hour of the student's
    day ("Your best hours"), with the average load. Hours are local to ``tz``,
    so a week of rows maps straight onto weekday and hour. Only hours with
    observed time are listed. Defaults to the last 7 days.
    """
    zone = _zone(tz)
    until = time.time() if until is None else until
    since = until - 7 * 86400 if since is None else since
    stats = timeline.get_hourly_stats(
        since=since,
        until=until,
        tz=zone,
        user_id=user.id,
        tick_s=config.inference_interval_ms / 1000,
    )
    return [
        HourlyStatsOut(
            date=h.date,
            hour=h.hour,
            minutes=h.minutes,
            focus_minutes=h.focus_minutes,
            avg_load_score=h.avg_load_score,
        )
        for h in stats
    ]


@router.get("/stats/daily", response_model=List[DailyStatsOut])
def get_daily_stats(
    request: Request,
    since: Optional[float] = Query(default=None, description="Unix timestamp lower bound"),
    until: Optional[float] = Query(default=None, description="Unix timestamp upper bound"),
    gap_minutes: Optional[float] = Query(
        default=None,
        description="Session gap threshold (minutes); defaults to user setting",
    ),
    tz: str = Query(default="UTC", max_length=64, description="IANA time zone for the days"),
    user: UserRecord = Depends(get_current_user),
    timeline=Depends(_get_timeline),
):
    """
    Return per-day productivity statistics: session count, avg/peak load,
    focus minutes, and context distribution. Days are calendar days in ``tz``
    (a session counts on the day it started). Defaults to the last 7 days.
    """
    stats = timeline.get_daily_stats(
        since=since,
        until=until,
        gap_minutes=_session_gap(request, user, gap_minutes),
        user_id=user.id,
        tz=_zone(tz),
    )
    return [
        DailyStatsOut(
            date=d.date,
            tick_count=d.tick_count,
            session_count=d.session_count,
            avg_load_score=d.avg_load_score,
            peak_load_score=d.peak_load_score,
            total_session_minutes=d.total_session_minutes,
            focus_minutes=d.focus_minutes,
            context_distribution=d.context_distribution,
        )
        for d in stats
    ]
