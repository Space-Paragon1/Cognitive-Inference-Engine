"""
Adaptive Pomodoro Timer — adjusts interval length based on cognitive load.

With a store, each run (from start to stop) is saved as a timer session, with
how many focus phases it finished, for Today's sessions.

A break can also be taken on demand, with a chosen length: during a Pomodoro
it replaces the current phase and the next focus follows; with the timer idle
it is a standalone break, and the timer goes back to idle when it ends.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from ..db.sessions import POMODORO, TimerSession, TimerSessionStore, new_session_id
from ..router.scheduler import TaskScheduler
from ..settings import SettingsProvider, defaults_provider


class PomodoroPhase(str, Enum):
    WORK = "work"
    SHORT_BREAK = "short_break"
    LONG_BREAK = "long_break"
    IDLE = "idle"


@dataclass
class PomodoroState:
    phase: PomodoroPhase = PomodoroPhase.IDLE
    started_at: Optional[float] = None
    duration_seconds: int = 1500      # 25 min default
    sessions_completed: int = 0
    # Set while paused. Time spent paused doesn't count toward the phase.
    paused_at: Optional[float] = None
    paused_seconds: float = 0.0
    # A break taken with no Pomodoro running: when it ends the timer goes idle.
    standalone: bool = False

    @property
    def is_break(self) -> bool:
        return self.phase in (PomodoroPhase.SHORT_BREAK, PomodoroPhase.LONG_BREAK)

    @property
    def paused(self) -> bool:
        return self.paused_at is not None

    def elapsed_seconds(self, now: Optional[float] = None) -> float:
        if not self.started_at:
            return 0.0
        end = self.paused_at if self.paused_at is not None else (now or time.time())
        return max(0.0, end - self.started_at - self.paused_seconds)

    def remaining_seconds(self, now: Optional[float] = None) -> float:
        return max(0.0, self.duration_seconds - self.elapsed_seconds(now))

    def is_complete(self, now: Optional[float] = None) -> bool:
        return self.started_at is not None and self.elapsed_seconds(now) >= self.duration_seconds


class AdaptivePomodoro:

    def __init__(
        self,
        settings: Optional[SettingsProvider] = None,
        store: Optional[TimerSessionStore] = None,
        user_id: Optional[int] = None,
    ):
        self._settings = settings or defaults_provider
        self._scheduler = TaskScheduler(self._settings)
        self._store = store
        self._user_id = user_id
        self.run: Optional[TimerSession] = None   # the run being recorded
        self.state = PomodoroState()
        self._close_stale_runs()

    def start_work(self, load_score: float) -> PomodoroState:
        self._ensure_run()
        duration_min = self._scheduler.suggest_pomodoro_duration(load_score)
        self.state = PomodoroState(
            phase=PomodoroPhase.WORK,
            started_at=time.time(),
            duration_seconds=duration_min * 60,
            sessions_completed=self.state.sessions_completed,
        )
        return self.state

    def start_break(self, long: bool = False) -> PomodoroState:
        self._ensure_run()
        s = self._settings()
        duration_s = s["long_break_seconds"] if long else s["short_break_seconds"]
        self.state = PomodoroState(
            phase=PomodoroPhase.LONG_BREAK if long else PomodoroPhase.SHORT_BREAK,
            started_at=time.time(),
            duration_seconds=duration_s,
            sessions_completed=self.state.sessions_completed,
        )
        return self.state

    def take_break(
        self, minutes: Optional[int] = None, long: Optional[bool] = None
    ) -> PomodoroState:
        """A break now, ``minutes`` long (or the student's short or long break).

        It is a long break when ``long`` says so, or, with ``long`` left out,
        when ``minutes`` reaches the long-break length. During a focus phase the
        break replaces it (that phase doesn't count as finished) and the next
        focus follows. On a break, the break changes length and keeps its start.
        With the timer idle it is a standalone break: no Pomodoro run is
        recorded, and the timer goes idle again when it ends.
        """
        s = self._settings()
        if long is None:
            long = minutes is not None and minutes * 60 >= s["long_break_seconds"]
        duration_s = minutes * 60 if minutes else (
            s["long_break_seconds"] if long else s["short_break_seconds"]
        )
        phase = PomodoroPhase.LONG_BREAK if long else PomodoroPhase.SHORT_BREAK
        if self.state.is_break:
            self.state.phase = phase
            self.state.duration_seconds = duration_s
            return self.state
        standalone = self.state.phase == PomodoroPhase.IDLE
        if not standalone:
            self._ensure_run()
        self.state = PomodoroState(
            phase=phase,
            started_at=time.time(),
            duration_seconds=duration_s,
            sessions_completed=self.state.sessions_completed,
            standalone=standalone,
        )
        return self.state

    def reset(self) -> PomodoroState:
        """Return to idle without incrementing session count. Ends the run."""
        if self.run:
            self.run.ended_at = time.time()
            self._save_run()
            self.run = None
        self.state = PomodoroState()
        return self.state

    def pause(self) -> PomodoroState:
        """Freeze the current phase. Pausing twice changes nothing."""
        if self.is_busy and not self.state.paused:
            self.state.paused_at = time.time()
        return self.state

    def resume(self) -> PomodoroState:
        """Continue a paused phase from where it stopped."""
        if self.state.paused_at is not None:
            self.state.paused_seconds += time.time() - self.state.paused_at
            self.state.paused_at = None
        return self.state

    def skip(self, load_score: float) -> PomodoroState:
        """End the current phase now, as if its time were up: focus goes to its
        break (and counts as a finished session), a break goes to the next focus."""
        if self.is_busy:
            self._advance(load_score)
        return self.state

    @property
    def is_busy(self) -> bool:
        return self.state.phase != PomodoroPhase.IDLE

    def tick(self, load_score: float) -> PomodoroState:
        if self.state.is_complete():
            self._advance(load_score)
        return self.state

    def _advance(self, load_score: float) -> None:
        if self.state.phase == PomodoroPhase.WORK:
            self.state.sessions_completed += 1
            if self.run:
                self.run.pomodoros += 1
            long_break = self.state.sessions_completed % 4 == 0
            self.start_break(long=long_break)
        elif self.state.standalone:
            self.state = PomodoroState(sessions_completed=self.state.sessions_completed)
        else:
            self.start_work(load_score)

    # ── Recording ─────────────────────────────────────────────────────────

    def _ensure_run(self) -> None:
        """Start recording a run when the timer starts from idle; a phase that
        follows another belongs to the same run (and saves its progress)."""
        if self.run is None:
            self.run = TimerSession(id=new_session_id(), kind=POMODORO, started_at=time.time())
            if self._store:
                self._store.add(self._user_id, self.run)
        else:
            self._save_run()

    def _save_run(self) -> None:
        if self._store and self.run:
            self._store.save(self._user_id, self.run)

    def _close_stale_runs(self) -> None:
        """Runs left open when the engine last stopped can't be resumed (the
        timer lives in memory), so they end at their last recorded change."""
        if not self._store:
            return
        for run in self._store.running(self._user_id, POMODORO):
            run.ended_at = self._store.last_update(self._user_id, run.id) or run.started_at
            self._store.save(self._user_id, run)
