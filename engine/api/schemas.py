"""
Pydantic schemas for the FastAPI local API.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

# ── Telemetry ──────────────────────────────────────────────────────────────

class TelemetryEventIn(BaseModel):
    source: str = Field(..., description="browser | ide | desktop")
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

class TaskIn(BaseModel):
    id: str
    title: str
    difficulty: str = Field(..., description="easy | medium | hard | review")
    estimated_minutes: int = 25
    tags: List[str] = Field(default_factory=list)


class TaskOut(BaseModel):
    id: str
    title: str
    difficulty: str
    estimated_minutes: int
    tags: List[str]
    completed_at: Optional[float] = Field(
        None, description="When it was marked done (epoch seconds); null while in the queue"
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
