"""
Task Difficulty Scheduler — reorders the student's task queue based on
current cognitive load, applying the principle of optimal difficulty matching.

High load  → easy/review tasks first
Medium load → medium tasks
Low load   → hard/new-concept tasks

Whatever the load, tasks due within a day come first, soonest first.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from ..settings import SettingsProvider, defaults_provider


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    REVIEW = "review"


@dataclass
class Task:
    id: str
    title: str
    difficulty: Difficulty
    estimated_minutes: int = 25
    tags: List[str] = field(default_factory=list)
    # When it was marked done (epoch seconds); None while it is in the queue.
    completed_at: Optional[float] = None
    # When it is due (epoch seconds), e.g. an assignment imported from the LMS.
    due_at: Optional[float] = None
    # Where to open it (the assignment page in the LMS).
    url: Optional[str] = None


# Tasks due within this many seconds (or already overdue) go to the top.
DUE_SOON_SECONDS = 24 * 3600

# Ids the LMS connector gives the deadlines it imports.
IMPORTED_PREFIX = "lms-"


class TaskScheduler:
    """
    Given the current load score and a list of pending tasks, returns
    a reordered queue optimized for cognitive state.

    ``settings`` returns the user's settings dict (thresholds); it defaults to
    the built-in defaults for callers with no user.
    """

    def __init__(self, settings: Optional[SettingsProvider] = None):
        self._settings = settings or defaults_provider

    def reorder(
        self,
        tasks: List[Task],
        load_score: float,
        defer_hard: bool = True,
        now: Optional[float] = None,
    ) -> List[Task]:
        """``defer_hard=False`` (the student undid "Hard tasks deferred") keeps
        the normal order at high load instead of moving hard tasks down.

        Tasks due within a day come first, soonest first, whatever the load:
        a deadline matters more than the best difficulty for right now. Among
        the rest, the load decides, and a dated task goes before an undated one
        of the same difficulty."""
        if not tasks:
            return []

        s = self._settings()
        high_threshold = s["high_load_threshold"]

        priority_order: List[Difficulty]

        if load_score >= high_threshold and defer_hard:
            # High load: easy → review → medium → hard
            priority_order = [Difficulty.EASY, Difficulty.REVIEW,
                              Difficulty.MEDIUM, Difficulty.HARD]
        elif load_score >= 0.4:
            # Medium load: medium → hard → review → easy
            priority_order = [Difficulty.MEDIUM, Difficulty.HARD,
                              Difficulty.REVIEW, Difficulty.EASY]
        else:
            # Low load: hard → medium → review → easy
            priority_order = [Difficulty.HARD, Difficulty.MEDIUM,
                              Difficulty.REVIEW, Difficulty.EASY]

        rank = {d: i for i, d in enumerate(priority_order)}
        soon = (time.time() if now is None else now) + DUE_SOON_SECONDS

        def key(t: Task):
            due = t.due_at if t.due_at is not None else math.inf
            if due <= soon:
                return (0, due, 0)
            return (1, rank.get(t.difficulty, 99), due)

        return sorted(tasks, key=key)

    def suggest_pomodoro_duration(self, load_score: float) -> int:
        """Return recommended focus interval in minutes based on load."""
        s = self._settings()
        fatigue = s["fatigue_threshold"]
        high    = s["high_load_threshold"]
        if load_score >= fatigue:
            return 10   # fatigue: very short interval
        if load_score >= high:
            return 15   # high load
        if load_score >= 0.45:
            return 25   # standard Pomodoro
        return 35       # low load: extend deep work window
