"""
Per-user engine registry.

Each signed-in user gets their own UserEngine (aggregator, focus mode,
Pomodoro, task queue, policy engine). Engines are created on first use and
dropped from memory after ``idle_ttl_s`` with no telemetry or API calls,
unless a focus session or Pomodoro is still running. Nothing is lost on
eviction: the timeline, tasks, settings, timer sessions and directive pauses
live in the database, and a focus session that was running is picked up again.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Deque, Dict, List, Optional, Set, Tuple

from .actions.focus_mode import FocusModeController
from .actions.pomodoro import AdaptivePomodoro
from .actions.task_queue import TaskQueueManager
from .db.pauses import DirectivePauseStore
from .db.sessions import TimerSessionStore
from .db.tasks import TaskStore
from .router.pauses import DirectivePauses
from .router.policy_engine import PolicyEngine
from .settings import SettingsStore
from .telemetry.aggregator import TelemetryAggregator
from .telemetry.timeline import CognitiveTimeline, TimelineEntry

if TYPE_CHECKING:
    from .push.service import PushService

log = logging.getLogger(__name__)


@dataclass
class UserEngine:
    user_id: int
    aggregator: TelemetryAggregator
    focus: FocusModeController
    pomodoro: AdaptivePomodoro
    task_queue: TaskQueueManager
    policy: PolicyEngine
    pauses: DirectivePauses = field(default_factory=DirectivePauses)
    last_used: float = field(default_factory=time.time)

    def touch(self) -> None:
        self.last_used = time.time()

    @property
    def is_busy(self) -> bool:
        return self.focus.is_busy or self.pomodoro.is_busy


class TickStats:
    """
    How long the last rounds of ticks took (every active engine, one after
    another). A round longer than the tick interval means the engine can't keep
    up: readings come late. Reported on /health.
    """

    def __init__(self, keep: int = 150) -> None:
        self._rounds: Deque[Tuple[float, int]] = deque(maxlen=keep)
        self._lock = threading.Lock()

    def record(self, seconds: float, engines: int) -> None:
        with self._lock:
            self._rounds.append((seconds, engines))

    def summary(self, interval_s: float) -> Dict[str, object]:
        with self._lock:
            rounds = list(self._rounds)
        if not rounds:
            return {"rounds": 0}
        ms = sorted(s * 1000 for s, _ in rounds)
        return {
            "rounds": len(rounds),
            "engines": rounds[-1][1],
            "last_ms": round(rounds[-1][0] * 1000, 1),
            "p95_ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))], 1),
            "max_ms": round(ms[-1], 1),
            "late": sum(1 for s, _ in rounds if s > interval_s),
        }


class AccountClosed(LookupError):
    """The account was deleted: no engine is made for it again."""


class EngineRegistry:
    def __init__(
        self,
        timeline: CognitiveTimeline,
        settings_store: SettingsStore,
        task_store: TaskStore,
        idle_ttl_s: float = 1800,
        control_os_notifications: bool = False,
        session_store: Optional[TimerSessionStore] = None,
        pause_store: Optional[DirectivePauseStore] = None,
        push: Optional["PushService"] = None,
    ):
        self._timeline = timeline
        self._push = push
        self._sessions = session_store
        self._pauses = pause_store
        self._settings = settings_store
        self._tasks = task_store
        self._idle_ttl_s = idle_ttl_s
        self._control_os = control_os_notifications
        self._engines: Dict[int, UserEngine] = {}
        self._closed: Set[int] = set()
        self.tick_stats = TickStats()
        self._lock = threading.Lock()

    def get(self, user_id: int) -> UserEngine:
        """Return the user's engine, creating it on first use."""
        with self._lock:
            if user_id in self._closed:
                raise AccountClosed(user_id)
            engine = self._engines.get(user_id)
            if engine is None:
                engine = self._create(user_id)
                self._engines[user_id] = engine
        engine.touch()
        return engine

    def peek(self, user_id: int) -> Optional[UserEngine]:
        with self._lock:
            return self._engines.get(user_id)

    def _create(self, user_id: int) -> UserEngine:
        settings = self._settings.provider_for(user_id)
        aggregator = TelemetryAggregator(self._timeline, user_id=user_id, settings=settings)
        focus = FocusModeController(
            control_os_notifications=self._control_os, store=self._sessions, user_id=user_id
        )
        pomodoro = AdaptivePomodoro(settings, store=self._sessions, user_id=user_id)
        pauses = DirectivePauses(self._pauses, user_id)
        task_queue = TaskQueueManager(
            settings, store=self._tasks, user_id=user_id,
            defer_hard=lambda: not pauses.is_paused("delay_hard_tasks"),
        )

        push = self._push

        def _on_tick(estimate, context):
            task_queue.update_load(estimate.score)
            focus.tick()
            pomodoro.tick(estimate.score)
            if push is not None and push.configured:
                s = settings()
                push.on_tick(
                    user_id, estimate.score, estimate.confidence,
                    fatigue=float(s["fatigue_threshold"]),
                    muted=bool(s["dnd_enabled"]),
                    resting=pomodoro.state.is_break,
                )

        aggregator.register_listener(_on_tick)
        return UserEngine(
            user_id=user_id,
            aggregator=aggregator,
            focus=focus,
            pomodoro=pomodoro,
            task_queue=task_queue,
            policy=PolicyEngine(),
            pauses=pauses,
        )

    def engines(self) -> List[UserEngine]:
        with self._lock:
            return list(self._engines.values())

    def tick_all(self) -> None:
        started = time.perf_counter()
        engines = self.engines()
        readings: List[TimelineEntry] = []
        for engine in engines:
            try:
                engine.aggregator.tick(sink=readings)
            except Exception:
                import traceback
                traceback.print_exc()
        # Every student's reading in one transaction: on a hosted database each
        # transaction is a few network round trips, and a round must fit in the
        # tick interval. Not for an account deleted during the round (its data
        # may already be erased).
        with self._lock:
            readings = [r for r in readings if r.user_id not in self._closed]
        try:
            self._timeline.append_many(readings)
        except Exception:
            log.warning("Couldn't store %d readings", len(readings), exc_info=True)
        self.tick_stats.record(time.perf_counter() - started, len(engines))

    def evict_idle(self, now: Optional[float] = None) -> int:
        now = now or time.time()
        with self._lock:
            stale = [
                uid for uid, e in self._engines.items()
                if now - e.last_used > self._idle_ttl_s and not e.is_busy
            ]
            for uid in stale:
                del self._engines[uid]
        return len(stale)

    def drop(self, user_id: int) -> None:
        """
        The account is being deleted: forget its engine (so it stops ticking and
        writing) and never make another, even for a socket that is still open.
        """
        with self._lock:
            self._closed.add(user_id)
            self._engines.pop(user_id, None)
        if self._push is not None:
            self._push.watch.forget(user_id)

    def reopen(self, user_id: int) -> None:
        """Deleting the account failed, so it carries on."""
        with self._lock:
            self._closed.discard(user_id)

    def __len__(self) -> int:
        with self._lock:
            return len(self._engines)
