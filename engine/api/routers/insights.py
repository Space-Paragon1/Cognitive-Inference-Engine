"""
/insights — the weekly reflection on Insights: a few observations about the
student's week from their own readings, and what they said about it.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from ...auth.ratelimit import enforce
from ...auth.service import get_current_user
from ...db.reflection_feedback import ReflectionFeedbackStore
from ...db.users import UserRecord
from ...insights.reflection import CheckInPoint, week_bounds, weekly_reflection

router = APIRouter(prefix="/insights", tags=["insights"])


class ObservationOut(BaseModel):
    id: str = Field(..., description="The rule that wrote it, e.g. best_window")
    text: str
    strong: str = Field("", description="The words in text to show in bold")


class ReflectionOut(BaseModel):
    week_start: str = Field(..., description="The week's Monday, YYYY-MM-DD")
    ready: bool = Field(..., description="Enough of the week was tracked to say anything")
    observations: List[ObservationOut]
    focus_minutes: float
    writer: str = Field(..., description='Who worded it: "rules"')
    helpful: Optional[bool] = Field(
        None, description="What the student said about it; null if nothing"
    )


class ReflectionFeedbackIn(BaseModel):
    week_start: date
    helpful: Optional[bool] = Field(..., description="null clears an earlier answer (Undo)")
    observations: List[str] = Field(default_factory=list, max_length=10)


def _store(request: Request) -> ReflectionFeedbackStore:
    return request.app.state.reflection_feedback_store


def _zone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail=f"Unknown time zone: {name!r}")


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


@router.get("/reflection", response_model=ReflectionOut)
def reflection(
    request: Request,
    week_start: Optional[date] = Query(
        default=None, description="Any day of the week (its Monday is used); default this week"
    ),
    tz: str = Query(default="UTC", max_length=64, description="IANA time zone for days and hours"),
    user: UserRecord = Depends(get_current_user),
    store: ReflectionFeedbackStore = Depends(_store),
):
    """
    A few observations about the week from the student's own readings: when
    they focus best, how it compares with the same part of last week, how far
    into a session they tire, whether pauses bring load down, when they get
    stuck, and how often CLR matched their check-ins. Written by rules on the
    engine; nothing is sent anywhere. Not ready under 30 minutes of focus.
    """
    zone = _zone(tz)
    now = time.time()
    monday = _monday(week_start or datetime.fromtimestamp(now, zone).date())
    start, end = week_bounds(monday, zone)
    if start > now:
        raise HTTPException(status_code=422, detail="That week hasn't started yet.")
    timeline = request.app.state.timeline
    until = min(end, now)
    ticks = timeline.ticks(start, until, user.id)
    last = timeline.ticks(start - 7 * 86400, start, user.id)
    settings = request.app.state.settings_store.get(user.id)
    points = [
        CheckInPoint(c.felt, c.load_score)
        for c in request.app.state.check_in_store.recent(user.id, since=start, limit=500)
        if c.created_at < until
    ]
    r = weekly_reflection(
        monday,
        ticks,
        last,
        zone,
        until,
        gap_minutes=settings["session_gap_minutes"],
        check_in_points=points,
    )
    said = store.get(user.id, r.week_start)
    return ReflectionOut(
        week_start=r.week_start,
        ready=r.ready,
        observations=[
            ObservationOut(id=o.id, text=o.text, strong=o.strong) for o in r.observations
        ],
        focus_minutes=r.focus_minutes,
        writer=r.writer,
        helpful=said.helpful if said else None,
    )


@router.put("/reflection/feedback", status_code=status.HTTP_204_NO_CONTENT)
def reflection_feedback(
    body: ReflectionFeedbackIn,
    request: Request,
    user: UserRecord = Depends(get_current_user),
    store: ReflectionFeedbackStore = Depends(_store),
):
    """
    "Not helpful" (or helpful) on a week's reflection, with the ids of the
    observations it showed. One answer per week: a new one replaces it, and
    ``helpful: null`` clears it (Undo).
    """
    enforce(request, "reflection_user", str(user.id))
    store.set(
        user.id,
        _monday(body.week_start).isoformat(),
        body.helpful,
        [o[:32] for o in body.observations],
        "rules",
        time.time(),
    )
