"""
/actions — query active directives, control focus mode, manage task queue, Pomodoro.

Everything here acts on the caller's own engine. Focus-mode endpoints also
accept device tokens, because the browser extension polls focus state to
block tabs and its popup can start/stop a session.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ...api.schemas import (
    ActionDirectiveOut,
    ActiveActionsOut,
    CompletedTasksOut,
    DnDOut,
    DnDRequest,
    DnDStateOut,
    FocusModeRequest,
    FocusModeStateOut,
    PomodoroStateOut,
    TaskIn,
    TaskOut,
    TaskPatch,
    TaskQueueOut,
)
from ...auth.service import get_current_user
from ...config import config
from ...db.users import UserRecord
from ...router.scheduler import Difficulty, Task
from ...runtime import UserEngine
from ..deps import principal_engine, user_engine

router = APIRouter(prefix="/actions", tags=["actions"])


def _focus_out(state, request: Request, engine: UserEngine) -> FocusModeStateOut:
    sites = request.app.state.settings_store.get(engine.user_id)["blocked_sites"]
    return FocusModeStateOut(
        active=state.active,
        elapsed_minutes=state.elapsed_minutes(),
        duration_minutes=state.duration_minutes,
        block_tabs=state.block_tabs,
        reason=state.reason,
        blocked_sites=sites,
    )


def _pomodoro_out(state) -> PomodoroStateOut:
    return PomodoroStateOut(
        phase=state.phase.value,
        elapsed_seconds=state.elapsed_seconds(),
        remaining_seconds=state.remaining_seconds(),
        sessions_completed=state.sessions_completed,
        duration_seconds=state.duration_seconds,
        paused=state.paused,
    )


# ── Directives ──────────────────────────────────────────────────────────────

@router.get("/directives", response_model=ActiveActionsOut)
def get_directives(engine: UserEngine = Depends(user_engine)):
    """Return the routing engine's current action directives."""
    agg = engine.aggregator
    state = agg.current_state()
    estimate = agg.latest_estimate
    directives = (
        engine.policy.evaluate(estimate, agg.latest_context) if estimate and state["active"] else []
    )
    return ActiveActionsOut(
        directives=[
            ActionDirectiveOut(
                action_type=d.action_type,
                params=d.params,
                priority=d.priority,
                reason=d.reason,
            )
            for d in directives
        ],
        load_score=state["load_score"],
        context=state["context"],
    )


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


# ── Task Queue ──────────────────────────────────────────────────────────────

@router.get("/tasks", response_model=TaskQueueOut)
def get_tasks(engine: UserEngine = Depends(user_engine)):
    q = engine.task_queue
    return TaskQueueOut(
        tasks=[TaskOut(**t.__dict__) for t in q.all_tasks()],
        recommended_duration_minutes=q.recommended_duration(),
    )


@router.post("/tasks", response_model=TaskOut, status_code=201)
def add_task(task: TaskIn, engine: UserEngine = Depends(user_engine)):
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
    )
    engine.task_queue.add_task(t)
    return TaskOut(**t.__dict__)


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
def get_pomodoro(engine: UserEngine = Depends(user_engine)):
    load = engine.aggregator.current_state()["load_score"]
    return _pomodoro_out(engine.pomodoro.tick(load))


@router.post("/pomodoro/stop", response_model=PomodoroStateOut)
def stop_pomodoro(engine: UserEngine = Depends(user_engine)):
    return _pomodoro_out(engine.pomodoro.reset())


@router.post("/pomodoro/start", response_model=PomodoroStateOut)
def start_pomodoro(engine: UserEngine = Depends(user_engine)):
    load = engine.aggregator.current_state()["load_score"]
    return _pomodoro_out(engine.pomodoro.start_work(load))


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
