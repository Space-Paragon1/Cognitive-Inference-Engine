"""
Pydantic schemas for the FastAPI local API.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

# ── Telemetry ──────────────────────────────────────────────────────────────

class TelemetryEventIn(BaseModel):
    source: str = Field(..., description="browser | ide | desktop | lms | phone")
    type: str   = Field(..., description="Raw event type string from the plugin")
    timestamp: Optional[float] = None
    data: Dict[str, Any] = Field(default_factory=dict)


# ── Cognitive State ────────────────────────────────────────────────────────

class LoadBreakdown(BaseModel):
    intrinsic: float
    extraneous: float
    germane: float


class CognitiveStateOut(BaseModel):
    load_score: float = Field(..., ge=0.0, le=1.0)
    context: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    breakdown: LoadBreakdown
    timestamp: float
    estimator: str = Field("v1", description="ml | v1")
    active: bool = Field(
        False, description="True if any telemetry arrived inside the inference window"
    )
    sources: Dict[str, float] = Field(
        default_factory=dict,
        description="Unix time each telemetry source (browser, ide, ...) was last heard from",
    )


# ── Actions ────────────────────────────────────────────────────────────────

class ActionDirectiveOut(BaseModel):
    action_type: str
    params: Dict[str, Any] = Field(default_factory=dict)
    priority: int
    reason: str
    paused_until: Optional[float] = Field(
        None, description="Set when the student paused it: when the pause ends (epoch s)"
    )


class ActiveActionsOut(BaseModel):
    directives: List[ActionDirectiveOut]
    paused: List[ActionDirectiveOut] = Field(
        default_factory=list, description="Directives that apply now but the student paused"
    )
    load_score: float
    context: str


class DirectivePauseIn(BaseModel):
    minutes: int = Field(60, ge=5, le=480, description="How long to pause it")


class DirectivePauseOut(BaseModel):
    action_type: str
    paused_until: Optional[float] = Field(None, description="None once it is resumed")


# ── Focus Mode ─────────────────────────────────────────────────────────────

class FocusModeRequest(BaseModel):
    duration_minutes: int = 25
    block_tabs: bool = True
    reason: str = ""


class FocusModePatch(BaseModel):
    """A change to the running focus session. Only the fields sent change."""
    add_minutes: Optional[int] = Field(None, ge=1, le=180, description="Time to add")
    block_tabs: Optional[bool] = None


class FocusPassIn(BaseModel):
    site: str = Field(..., max_length=300, description="The blocked site, e.g. reddit.com")


class SiteBlockIn(BaseModel):
    """Block sites for days or months, focus session or not."""

    sites: List[str] = Field(..., min_length=1, max_length=50, description="e.g. instagram.com")
    until: float = Field(..., description="When the block ends (epoch s): 1 hour to 366 days away")


class SiteBlockOut(BaseModel):
    active: bool
    sites: List[str] = Field(default_factory=list)
    started_at: Optional[float] = Field(None, description="When the block started (epoch s)")
    until: Optional[float] = Field(None, description="When it ends (epoch s)")


class FocusModeStateOut(BaseModel):
    active: bool
    session_id: Optional[str] = Field(
        None, description="The session's id; the same while it is extended or changed"
    )
    started_at: Optional[float] = Field(None, description="When the session started (epoch s)")
    elapsed_minutes: float
    duration_minutes: int = Field(description="The session's length, with any time added")
    added_minutes: int = 0
    block_tabs: bool
    reason: str
    blocked_sites: List[str] = Field(
        default_factory=list,
        description="The student's distracting sites, covered while block_tabs is on",
    )
    passes_used: int = 0
    passes_left: int = 3
    passes: Dict[str, float] = Field(
        default_factory=dict,
        description="Passes still running: site -> when the pass ends (epoch s)",
    )
    site_block: Optional[SiteBlockOut] = Field(
        None, description="Sites blocked for days or months, while that lasts (no passes)"
    )


class TimerSessionOut(BaseModel):
    id: str
    kind: str = Field(description="focus (focus mode) or pomodoro")
    started_at: float
    ended_at: Optional[float] = Field(None, description="None while it is running")
    minutes: float = Field(description="How long it ran (so far, while running)")
    planned_minutes: Optional[int] = Field(None, description="Focus mode: its planned length")
    pomodoros: int = Field(0, description="Pomodoro: focus phases finished")
    passes_used: int = 0
    avg_load: Optional[float] = Field(None, description="Average load while it ran")
    dominant_context: Optional[str] = Field(None, description="The most common state")


class TimerSessionsOut(BaseModel):
    sessions: List[TimerSessionOut]


# ── Tasks ──────────────────────────────────────────────────────────────────

def _web_link(url: Optional[str]) -> Optional[str]:
    """The apps show a task's link as a link: http(s) only, never javascript: and the like."""
    if url is None:
        return None
    url = url.strip()
    if not url:
        return None
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("The link must start with https:// or http://")
    return url


class TaskIn(BaseModel):
    id: str
    title: str
    difficulty: str = Field(..., description="easy | medium | hard | review")
    estimated_minutes: int = 25
    tags: List[str] = Field(default_factory=list)
    due_at: Optional[float] = Field(None, description="When it is due (epoch seconds)")
    url: Optional[str] = Field(
        None, max_length=2000, description="Where to open it (http or https)"
    )

    _check_url = field_validator("url")(_web_link)


class TaskOut(BaseModel):
    id: str
    title: str
    difficulty: str
    estimated_minutes: int
    tags: List[str]
    completed_at: Optional[float] = Field(
        None, description="When it was marked done (epoch seconds); null while in the queue"
    )
    due_at: Optional[float] = Field(None, description="When it is due (epoch seconds)")
    url: Optional[str] = Field(None, description="Where to open it, e.g. the assignment in the LMS")


class DeadlineIn(BaseModel):
    """One assignment, quiz or discussion from the student's LMS."""
    id: str = Field(
        ...,
        pattern=r"^lms-[a-z0-9][a-z0-9-]{0,120}$",
        description="Stable id from the connector, starting with lms-: importing again updates it",
    )
    title: str = Field(..., min_length=1, max_length=500)
    due_at: float = Field(..., description="When it is due (epoch seconds)")
    url: Optional[str] = Field(
        None, max_length=2000, description="The assignment page (http or https)"
    )
    kind: Literal["assignment", "quiz", "exam", "discussion"] = "assignment"
    course: Optional[str] = Field(
        None, max_length=200, description="The course name, kept as a tag"
    )

    _check_url = field_validator("url")(_web_link)


class DeadlinesIn(BaseModel):
    items: List[DeadlineIn] = Field(..., max_length=200)


class DeadlinesImportOut(BaseModel):
    added: int = Field(..., description="New tasks put in the queue")
    updated: int = Field(
        ..., description="Tasks already here whose title, due date or link were refreshed"
    )


class TaskPatch(BaseModel):
    """Only the fields sent are changed."""
    title: Optional[str] = Field(None, min_length=1, max_length=500)
    difficulty: Optional[str] = Field(None, description="easy | medium | hard | review")
    estimated_minutes: Optional[int] = Field(None, ge=1, le=480)
    tags: Optional[List[str]] = None


class TaskQueueOut(BaseModel):
    tasks: List[TaskOut]
    recommended_duration_minutes: int


class CompletedTasksOut(BaseModel):
    tasks: List[TaskOut] = Field(..., description="Most recently done first")


# ── Timeline ───────────────────────────────────────────────────────────────

class TimelineEntryOut(BaseModel):
    id: Optional[int]
    timestamp: float
    source: str
    event_type: str
    load_score: float
    context: str
    metadata_json: str


class TimelineQueryParams(BaseModel):
    since: Optional[float] = None
    until: Optional[float] = None
    source: Optional[str] = None
    limit: int = Field(default=200, le=1000)


# ── Session Analytics ──────────────────────────────────────────────────────

class SessionSummaryOut(BaseModel):
    session_index: int
    start_ts: float
    end_ts: float
    duration_minutes: float
    tick_count: int
    avg_load_score: float
    peak_load_score: float
    context_distribution: Dict[str, float]
    dominant_context: str


class DailyStatsOut(BaseModel):
    date: str
    tick_count: int
    session_count: int
    avg_load_score: float
    peak_load_score: float
    total_session_minutes: float
    focus_minutes: float
    context_distribution: Dict[str, float]


class HourlyStatsOut(BaseModel):
    date: str = Field(description="Local date, YYYY-MM-DD, in the requested time zone")
    hour: int = Field(description="Local hour, 0-23")
    minutes: float = Field(description="Minutes observed in this hour")
    focus_minutes: float = Field(description="Of those, minutes in deep focus")
    avg_load_score: float


class BaselineOut(BaseModel):
    ready: bool = Field(description="Enough history for a baseline (2 h over 3 days)")
    window_days: int
    minutes: int = Field(description="Observed minutes in the window")
    days: int = Field(description="24-hour stretches in the window with readings")
    needed_minutes: int
    needed_days: int
    low: Optional[float] = Field(default=None, description="25th percentile of minute loads")
    usual: Optional[float] = Field(default=None, description="Median minute load")
    high: Optional[float] = Field(default=None, description="75th percentile of minute loads")
    p90: Optional[float] = Field(default=None, description="90th percentile of minute loads")
    suggested_thresholds: Optional[Dict[str, float]] = Field(
        default=None,
        description="high_load_threshold and fatigue_threshold fitted to the student",
    )


# ── Pomodoro ───────────────────────────────────────────────────────────────

class PomodoroStateOut(BaseModel):
    phase: str
    elapsed_seconds: float
    remaining_seconds: float
    sessions_completed: int
    duration_seconds: int
    paused: bool = False
    standalone: bool = Field(
        False, description="A break taken with no Pomodoro running; the timer goes idle after it"
    )


class BreakRequest(BaseModel):
    minutes: Optional[int] = Field(
        None, ge=1, le=60, description="Its length; the student's short or long break if left out"
    )
    long: Optional[bool] = Field(
        None, description="A long break. Left out: long when minutes reaches the long-break length"
    )

# ── Devices ────────────────────────────────────────────────────────────────

class PairingCodeOut(BaseModel):
    code: str = Field(..., description="Show this to the user; e.g. K7QM-9TXR")
    expires_at: float


class DeviceClaimIn(BaseModel):
    code: str = Field(..., min_length=4, max_length=32)
    name: str = Field(..., min_length=1, max_length=128, description="e.g. 'Chrome on MacBook'")
    kind: str = Field(..., description="browser | ide | desktop | lms | other")


class DeviceOut(BaseModel):
    id: int
    name: str
    kind: str
    created_at: float
    last_seen_at: Optional[float]


class DeviceClaimOut(BaseModel):
    device_token: str = Field(..., description="Store this; it is only shown once")
    device: DeviceOut
    user_email: str


class WhoAmIOut(BaseModel):
    user_email: str
    device: Optional[DeviceOut] = None


# ── Do Not Disturb ─────────────────────────────────────────────────────────

class DnDRequest(BaseModel):
    enabled: bool


class DnDOut(BaseModel):
    enabled: bool
    ok: bool = Field(..., description="True when the computer's own setting changed too")


class DnDStateOut(BaseModel):
    enabled: bool
