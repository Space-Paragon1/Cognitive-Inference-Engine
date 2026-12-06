"""
Adaptive Pomodoro Timer — adjusts interval length based on cognitive load.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Optional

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

    def __init__(self, settings: Optional[SettingsProvider] = None):
        self._settings = settings or defaults_provider
        self._scheduler = TaskScheduler(self._settings)
        self.state = PomodoroState()

    def start_work(self, load_score: float) -> PomodoroState:
        duration_min = self._scheduler.suggest_pomodoro_duration(load_score)
        self.state = PomodoroState(
            phase=PomodoroPhase.WORK,
            started_at=time.time(),
            duration_seconds=duration_min * 60,
            sessions_completed=self.state.sessions_completed,
        )
        return self.state

    def start_break(self, long: bool = False) -> PomodoroState:
        s = self._settings()
        duration_s = s["long_break_seconds"] if long else s["short_break_seconds"]
        self.state = PomodoroState(
            phase=PomodoroPhase.LONG_BREAK if long else PomodoroPhase.SHORT_BREAK,
            started_at=time.time(),
            duration_seconds=duration_s,
            sessions_completed=self.state.sessions_completed,
        )
        return self.state

    def reset(self) -> PomodoroState:
        """Return to idle without incrementing session count."""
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
            long_break = self.state.sessions_completed % 4 == 0
            self.start_break(long=long_break)
        else:
            self.start_work(load_score)
