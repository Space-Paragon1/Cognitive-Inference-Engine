"""
/actions — query active directives, control focus mode, manage task queue, Pomodoro.

Everything here acts on the caller's own engine. Focus-mode endpoints also
accept device tokens, because the browser extension polls focus state to
block tabs, its popup can start/stop a session, and its blocked-tab page
takes passes. A long site block is read with a device token too, but only the
signed-in student can start, change or end one: the blocked page can't.
"""

from __future__ import annotations

import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ...actions.focus_mode import FocusError, FocusState
from ...api.schemas import (
    ActionDirectiveOut,
    ActiveActionsOut,
    BreakRequest,
    CompletedTasksOut,
    DeadlinesImportOut,
    DeadlinesIn,
    DirectivePauseIn,
    DirectivePauseOut,
    DnDOut,
    DnDRequest,
    DnDStateOut,
    FocusModePatch,
    FocusModeRequest,
    FocusModeStateOut,
    FocusPassIn,
    PomodoroStateOut,
    SiteBlockIn,
    SiteBlockOut,
    TaskIn,
    TaskOut,
    TaskPatch,
    TaskQueueOut,
    TimerSessionOut,
    TimerSessionsOut,
)
from ...auth.service import Principal, get_current_user, get_principal
from ...config import config
from ...db.site_blocks import SiteBlock
from ...db.users import UserRecord
from ...router.pauses import KNOWN_ACTIONS, paused_directive
from ...router.scheduler import Difficulty, Task
from ...runtime import UserEngine
from ...settings import normalize_site
from ..deps import principal_engine, user_engine

router = APIRouter(prefix="/actions", tags=["actions"])


def _focus_out(state: FocusState, request: Request, engine: UserEngine) -> FocusModeStateOut:
    sites = request.app.state.settings_store.get(engine.user_id)["blocked_sites"]
    return FocusModeStateOut(
        active=state.active,
        session_id=state.session_id,
        started_at=state.started_at,
        elapsed_minutes=state.elapsed_minutes(),
        duration_minutes=state.duration_minutes,
        added_minutes=state.added_minutes,
        block_tabs=state.block_tabs,
        reason=state.reason,
        blocked_sites=sites,
        passes_used=state.passes_used,
        passes_left=state.passes_left,
        passes=state.active_passes() if state.active else {},
        site_block=_block_out(request.app.state.site_block_store.get(engine.user_id)),
    )


def _block_out(block: Optional[SiteBlock]) -> Optional[SiteBlockOut]:
    if block is None:
        return None
    return SiteBlockOut(
        active=True, sites=block.sites, started_at=block.started_at, until=block.until
    )


def _conflict(err: FocusError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(err))


def _pomodoro_out(state) -> PomodoroStateOut:
    return PomodoroStateOut(
        phase=state.phase.value,
        elapsed_seconds=state.elapsed_seconds(),
        remaining_seconds=state.remaining_seconds(),
        sessions_completed=state.sessions_completed,
        duration_seconds=state.duration_seconds,
        paused=state.paused,
        standalone=state.standalone,
    )


# ── Directives ──────────────────────────────────────────────────────────────

def _directive_out(d, paused_until=None) -> ActionDirectiveOut:
    return ActionDirectiveOut(
        action_type=d.action_type,
        params=d.params,
        priority=d.priority,
        reason=d.reason,
        paused_until=paused_until,
    )


@router.get("/directives", response_model=ActiveActionsOut)
def get_directives(engine: UserEngine = Depends(principal_engine)):
    """Return the routing engine's current action directives (paired devices
    may read them, for the VS Code status bar). Every directive
    the student paused is listed under ``paused`` instead, with when the pause
    ends, whether or not it would be issued now (its effect stays off, so the
    app shows the same task order as the engine)."""
    agg = engine.aggregator
    state = agg.current_state()
    estimate = agg.latest_estimate
    directives = (
        engine.policy.evaluate(estimate, agg.latest_context) if estimate and state["active"] else []
    )
    paused = engine.pauses.active()
    issued = {d.action_type: d for d in directives}
    return ActiveActionsOut(
        directives=[_directive_out(d) for d in directives if d.action_type not in paused],
        paused=[
            _directive_out(paused_directive(t, issued), until)
            for t, until in sorted(paused.items(), key=lambda p: p[1])
            if t in KNOWN_ACTIONS                    # not one since dropped from the rules
        ],
        load_score=state["load_score"],
        context=state["context"],
    )


def _known(action_type: str) -> str:
    if action_type not in KNOWN_ACTIONS:
        raise HTTPException(status_code=404, detail=f"No such directive: {action_type!r}")
    return action_type


@router.post("/directives/{action_type}/pause", response_model=DirectivePauseOut)
def pause_directive(
    action_type: str,
    body: Optional[DirectivePauseIn] = None,
    engine: UserEngine = Depends(user_engine),
):
    """Pause one directive (default an hour): it isn't issued, and its effect
    stops, until the pause ends. Pausing delay_hard_tasks ("Undo" on Hard tasks
    deferred) keeps hard tasks in their usual place. Pausing again restarts it."""
    until = engine.pauses.pause(_known(action_type), (body or DirectivePauseIn()).minutes)
    engine.task_queue.refresh_order()
    return DirectivePauseOut(action_type=action_type, paused_until=until)


@router.delete("/directives/{action_type}/pause", response_model=DirectivePauseOut)
def resume_directive(action_type: str, engine: UserEngine = Depends(user_engine)):
    """End a pause now ("Resume")."""
    engine.pauses.resume(_known(action_type))
    engine.task_queue.refresh_order()
    return DirectivePauseOut(action_type=action_type, paused_until=None)


# ── Focus Mode ──────────────────────────────────────────────────────────────

@router.post("/focus/start", response_model=FocusModeStateOut)
def start_focus(
    req: FocusModeRequest, request: Request, engine: UserEngine = Depends(principal_engine)
):
    """Activate focus mode."""
    state = engine.focus.activate(
        duration_minutes=req.duration_minutes,
        reason=req.reason,
        block_tabs=req.block_tabs,
    )
    return _focus_out(state, request, engine)


@router.post("/focus/stop", response_model=FocusModeStateOut)
def stop_focus(request: Request, engine: UserEngine = Depends(principal_engine)):
    """Deactivate focus mode."""
    return _focus_out(engine.focus.deactivate(), request, engine)


@router.get("/focus", response_model=FocusModeStateOut)
def get_focus(request: Request, engine: UserEngine = Depends(principal_engine)):
    """Focus mode's state, with the student's blocked sites for the browser extension."""
    return _focus_out(engine.focus.tick(), request, engine)


@router.patch("/focus", response_model=FocusModeStateOut)
def change_focus(
    patch: FocusModePatch, request: Request, engine: UserEngine = Depends(principal_engine)
):
    """Add time to the running session, or turn its tab blocking on or off. It
    keeps its id, start time and passes. 409 when no session is running."""
    try:
        if patch.add_minutes is not None:
            engine.focus.extend(patch.add_minutes)
        if patch.block_tabs is not None:
            engine.focus.set_block_tabs(patch.block_tabs)
        if patch.add_minutes is None and patch.block_tabs is None:
            engine.focus.require_active()
    except FocusError as err:
        raise _conflict(err)
    return _focus_out(engine.focus.state, request, engine)


def _site(raw: str) -> str:
    site = normalize_site(raw)
    if site is None:
        raise HTTPException(status_code=422, detail=f"Not a website: {raw!r}")
    return site


@router.post("/focus/passes", response_model=FocusModeStateOut)
def take_pass(
    body: FocusPassIn, request: Request, engine: UserEngine = Depends(principal_engine)
):
    """Let a blocked site through for 5 minutes. A session has 3 passes; asking
    again while a site's pass runs is free. 409 when none are left."""
    try:
        state = engine.focus.take_pass(_site(body.site))
    except FocusError as err:
        raise _conflict(err)
    return _focus_out(state, request, engine)


@router.delete("/focus/passes/{site}", response_model=FocusModeStateOut)
def end_pass(site: str, request: Request, engine: UserEngine = Depends(principal_engine)):
    """End a pass early ("Back to work now"). It still counts as used."""
    return _focus_out(engine.focus.end_pass(_site(site)), request, engine)


# ── Long site blocks ────────────────────────────────────────────────────────

MIN_BLOCK_S = 60 * 60
MAX_BLOCK_S = 366 * 24 * 60 * 60
_NO_BLOCK = SiteBlockOut(active=False)


@router.get("/site-block", response_model=SiteBlockOut)
def get_site_block(request: Request, engine: UserEngine = Depends(principal_engine)):
    """The sites blocked for days or months, and until when."""
    return _block_out(request.app.state.site_block_store.get(engine.user_id)) or _NO_BLOCK


@router.put("/site-block", response_model=SiteBlockOut)
def set_site_block(body: SiteBlockIn, request: Request, engine: UserEngine = Depends(user_engine)):
    """Block sites until a time 1 hour to 366 days away, or change the running
    block (it keeps its start). Signed-in student only."""
    now = time.time()
    if not now + MIN_BLOCK_S - 60 <= body.until <= now + MAX_BLOCK_S:
        raise HTTPException(status_code=422, detail="A block lasts 1 hour to 366 days.")
    sites = list(dict.fromkeys(_site(s) for s in body.sites))
    block = request.app.state.site_block_store.set(engine.user_id, sites, body.until, now)
    return _block_out(block)


@router.delete("/site-block", response_model=SiteBlockOut)
def end_site_block(request: Request, engine: UserEngine = Depends(user_engine)):
    """End the block early. Signed-in student only."""
    request.app.state.site_block_store.end(engine.user_id)
    return _NO_BLOCK


# ── Timer sessions ──────────────────────────────────────────────────────────

@router.get("/sessions", response_model=TimerSessionsOut)
def list_sessions(
    request: Request,
    since: float | None = Query(None, description="Only sessions started at or after this time"),
    limit: int = Query(50, ge=1, le=200),
    engine: UserEngine = Depends(user_engine),
):
    """Focus-mode sessions and Pomodoro runs, newest first, with their average
    load and main state while they ran. The apps pass the start of the
    student's day as ``since`` for Today's sessions."""
    engine.focus.tick()
    timeline = request.app.state.timeline
    now = time.time()
    out = []
    for s in request.app.state.session_store.list(engine.user_id, since, limit):
        end = s.ended_at if s.ended_at is not None else now
        load = timeline.load_during(s.started_at, end, user_id=engine.user_id)
        out.append(
            TimerSessionOut(
                id=s.id,
                kind=s.kind,
                started_at=s.started_at,
                ended_at=s.ended_at,
                minutes=round(max(0.0, end - s.started_at) / 60.0, 2),
                planned_minutes=s.planned_minutes,
                pomodoros=s.pomodoros,
                passes_used=s.passes_used,
                avg_load=load[0] if load else None,
                dominant_context=load[1] if load else None,
            )
        )
    return TimerSessionsOut(sessions=out)


# ── Task Queue ──────────────────────────────────────────────────────────────

@router.get("/tasks", response_model=TaskQueueOut)
def get_tasks(engine: UserEngine = Depends(user_engine)):
    """The open tasks, in the order the current load suggests, and how long to work next."""
    q = engine.task_queue
    return TaskQueueOut(
        tasks=[TaskOut(**t.__dict__) for t in q.all_tasks()],
        recommended_duration_minutes=q.recommended_duration(),
    )


@router.post("/tasks", response_model=TaskOut, status_code=201)
def add_task(task: TaskIn, engine: UserEngine = Depends(user_engine)):
    """Add a task to the queue (201). Its difficulty is easy, medium, hard or review."""
    try:
        difficulty = Difficulty(task.difficulty)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Unknown difficulty: {task.difficulty!r}")
    t = Task(
        id=task.id,
        title=task.title,
        difficulty=difficulty,
        estimated_minutes=task.estimated_minutes,
        tags=task.tags,
        due_at=task.due_at,
        url=task.url,
    )
    engine.task_queue.add_task(t)
    return TaskOut(**t.__dict__)


# What a deadline from the LMS becomes in the queue: its difficulty and estimate.
_DEADLINE_KINDS = {
    "quiz": (Difficulty.HARD, 30),
    "exam": (Difficulty.HARD, 60),
    "assignment": (Difficulty.MEDIUM, 50),
    "discussion": (Difficulty.EASY, 25),
}


@router.post("/tasks/import", response_model=DeadlinesImportOut)
def import_deadlines(
    body: DeadlinesIn,
    principal: Principal = Depends(get_principal),
    engine: UserEngine = Depends(principal_engine),
):
    """Put assignments, quizzes and discussions from the student's LMS in the
    queue, with their due date and a link. The LMS connector sends them; the
    signed-in student may too.

    Importing the same deadline again (same ``id``) updates its title, due date
    and link only: a task the student marked done stays done, and their own
    difficulty, estimate and tags stay. Tasks due within a day go to the top of
    the queue."""
    if principal.device is not None and principal.device.kind != "lms":
        raise HTTPException(status_code=403, detail="Only the LMS connector can import deadlines")
    tasks = []
    for item in body.items:
        difficulty, minutes = _DEADLINE_KINDS[item.kind]
        course = (item.course or "").strip()[:40]
        tasks.append(
            Task(
                id=item.id,
                title=item.title.strip(),
                difficulty=difficulty,
                estimated_minutes=minutes,
                tags=["lms", course] if course else ["lms"],
                due_at=item.due_at,
                url=item.url,
            )
        )
    added, updated = engine.task_queue.import_deadlines(tasks)
    return DeadlinesImportOut(added=added, updated=updated)


@router.get("/tasks/completed", response_model=CompletedTasksOut)
def completed_tasks(
    since: float | None = Query(None, description="Only tasks done at or after this time"),
    limit: int = Query(100, ge=1, le=500),
    engine: UserEngine = Depends(user_engine),
):
    """Done tasks, most recently done first. The apps pass the start of the
    student's day as ``since`` to show "Done today" in their own time zone."""
    return CompletedTasksOut(
        tasks=[TaskOut(**t.__dict__) for t in engine.task_queue.completed_tasks(since, limit)]
    )


def _found(task) -> TaskOut:
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskOut(**task.__dict__)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def edit_task(task_id: str, patch: TaskPatch, engine: UserEngine = Depends(user_engine)):
    """Change a task's title, difficulty, estimate or tags. Only the fields sent change."""
    fields = patch.model_dump(exclude_unset=True, exclude_none=True)
    if "title" in fields:
        fields["title"] = fields["title"].strip()
        if not fields["title"]:
            raise HTTPException(status_code=422, detail="Title can't be empty")
    if "difficulty" in fields:
        try:
            Difficulty(fields["difficulty"])
        except ValueError:
            raise HTTPException(
                status_code=422, detail=f"Unknown difficulty: {fields['difficulty']!r}"
            )
    return _found(engine.task_queue.update_task(task_id, fields))


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
def complete_task(task_id: str, engine: UserEngine = Depends(user_engine)):
    """Mark a task done. It leaves the queue and is kept with when it was done."""
    return _found(engine.task_queue.complete_task(task_id))


@router.post("/tasks/{task_id}/reopen", response_model=TaskOut)
def reopen_task(task_id: str, engine: UserEngine = Depends(user_engine)):
    """Put a done task back in the queue (undo)."""
    return _found(engine.task_queue.reopen_task(task_id))


@router.delete("/tasks/{task_id}")
def remove_task(task_id: str, engine: UserEngine = Depends(user_engine)):
    """Delete a task for good, open or done."""
    if not engine.task_queue.remove_task(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "removed"}


# ── Pomodoro ────────────────────────────────────────────────────────────────

@router.get("/pomodoro", response_model=PomodoroStateOut)
def get_pomodoro(engine: UserEngine = Depends(principal_engine)):
    """The Pomodoro timer. Paired devices may read it (the VS Code status bar
    shows its clock); only the signed-in student can change it."""
    load = engine.aggregator.current_state()["load_score"]
    return _pomodoro_out(engine.pomodoro.tick(load))


@router.post("/pomodoro/stop", response_model=PomodoroStateOut)
def stop_pomodoro(engine: UserEngine = Depends(user_engine)):
    """Stop the Pomodoro and go back to idle."""
    return _pomodoro_out(engine.pomodoro.reset())


@router.post("/pomodoro/start", response_model=PomodoroStateOut)
def start_pomodoro(engine: UserEngine = Depends(user_engine)):
    """Start a focus phase, its length chosen from the current load."""
    load = engine.aggregator.current_state()["load_score"]
    return _pomodoro_out(engine.pomodoro.start_work(load))


@router.post("/pomodoro/break", response_model=PomodoroStateOut)
def take_break(body: BreakRequest, engine: UserEngine = Depends(user_engine)):
    """Take a break now, with a chosen length. During a focus phase it replaces
    that phase (which doesn't count as finished) and the next focus follows; on
    a break it changes the break's length; with the timer idle it is a
    standalone break, after which the timer goes back to idle."""
    load = engine.aggregator.current_state()["load_score"]
    engine.pomodoro.take_break(body.minutes, body.long)
    return _pomodoro_out(engine.pomodoro.tick(load))


def _running(engine: UserEngine) -> None:
    if not engine.pomodoro.is_busy:
        raise HTTPException(status_code=409, detail="No Pomodoro is running")


@router.post("/pomodoro/pause", response_model=PomodoroStateOut)
def pause_pomodoro(engine: UserEngine = Depends(user_engine)):
    """Freeze the current phase; time paused doesn't count toward it."""
    _running(engine)
    return _pomodoro_out(engine.pomodoro.pause())


@router.post("/pomodoro/resume", response_model=PomodoroStateOut)
def resume_pomodoro(engine: UserEngine = Depends(user_engine)):
    """Resume a paused Pomodoro where it left off."""
    _running(engine)
    return _pomodoro_out(engine.pomodoro.resume())


@router.post("/pomodoro/skip", response_model=PomodoroStateOut)
def skip_pomodoro(engine: UserEngine = Depends(user_engine)):
    """End the current phase now: focus goes to its break, a break to the next focus."""
    _running(engine)
    load = engine.aggregator.current_state()["load_score"]
    return _pomodoro_out(engine.pomodoro.skip(load))


# ── Do Not Disturb ──────────────────────────────────────────────────────────

@router.get("/dnd", response_model=DnDStateOut)
def get_dnd(request: Request, user: UserRecord = Depends(get_current_user)):
    """The student's Do Not Disturb setting, the same on every device."""
    return DnDStateOut(enabled=request.app.state.settings_store.get(user.id)["dnd_enabled"])


@router.post("/dnd", response_model=DnDOut)
def set_dnd(body: DnDRequest, request: Request, user: UserRecord = Depends(get_current_user)):
    """
    Turn Do Not Disturb on or off for the student, and remember it.

    The apps pause CLR's own alerts while it's on. When the engine runs on the
    student's own computer it also changes the computer's setting (Focus
    Assist, Focus, and so on); a hosted engine reports ok=false instead of
    touching the server's OS.
    """
    request.app.state.settings_store.update(user.id, {"dnd_enabled": body.enabled})
    if config.is_production:
        return DnDOut(enabled=body.enabled, ok=False)
    from ...actions.notifications import NotificationController
    nc = NotificationController()
    ok = nc.suppress() if body.enabled else nc.allow()
    return DnDOut(enabled=body.enabled, ok=ok)
