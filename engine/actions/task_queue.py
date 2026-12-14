"""
Task Queue Manager — one user's task queue with load-aware reordering.

Tasks are persisted through an optional TaskStore; without one (unit tests)
the queue lives in memory only.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

from ..router.scheduler import IMPORTED_PREFIX, Difficulty, Task, TaskScheduler
from ..settings import SettingsProvider

if TYPE_CHECKING:
    from ..db.tasks import TaskStore


class TaskQueueManager:

    def __init__(
        self,
        settings: Optional[SettingsProvider] = None,
        store: Optional["TaskStore"] = None,
        user_id: Optional[int] = None,
        defer_hard: Optional[Callable[[], bool]] = None,
    ):
        self._scheduler = TaskScheduler(settings)
        # Whether high load moves hard tasks down (False while the student has
        # undone "Hard tasks deferred").
        self._defer_hard = defer_hard or (lambda: True)
        self._store = store
        self._user_id = user_id
        self._lock = threading.Lock()
        self._current_load: float = 0.5
        self._tasks: List[Task] = (
            store.list(user_id) if store is not None and user_id is not None else []
        )
        self._tasks = self._reorder()
        # Done tasks when there is no store (unit tests); the store keeps them otherwise.
        self._done: Dict[str, Task] = {}
        # Imported deadlines deleted when there is no store (the store keeps them hidden).
        self._dismissed: set = set()

    @property
    def _persistent(self) -> bool:
        return self._store is not None and self._user_id is not None

    # ------------------------------------------------------------------
    # Queue management
    # ------------------------------------------------------------------

    def add_task(self, task: Task) -> None:
        task.completed_at = None
        if self._persistent:
            self._store.upsert(self._user_id, task)
        with self._lock:
            self._done.pop(task.id, None)
            self._dismissed.discard(task.id)
            self._tasks = [t for t in self._tasks if t.id != task.id] + [task]
            self._tasks = self._reorder()

    def remove_task(self, task_id: str) -> bool:
        """Delete a task, open or done. False if there was no such task."""
        with self._lock:
            before = len(self._tasks)
            self._tasks = [t for t in self._tasks if t.id != task_id]
            found = len(self._tasks) < before or self._done.pop(task_id, None) is not None
            if found and task_id.startswith(IMPORTED_PREFIX):
                self._dismissed.add(task_id)
        if self._persistent:
            found = self._store.delete(self._user_id, task_id) or found
        return found

    def get_task(self, task_id: str) -> Optional[Task]:
        if self._persistent:
            return self._store.get(self._user_id, task_id)
        with self._lock:
            return next((t for t in self._tasks if t.id == task_id), None) or self._done.get(
                task_id
            )

    def import_deadlines(self, tasks: List[Task]) -> Tuple[int, int]:
        """Add deadlines from the LMS that are new and update the title, due date
        and link of ones already here, open or done. A done task stays done, and
        the student's own difficulty, estimate and tags are kept. Returns
        (added, updated). One the student deleted stays deleted."""
        if self._persistent:
            added, updated = self._store.import_deadlines(self._user_id, tasks)
            with self._lock:
                self._tasks = self._store.list(self._user_id)
                self._tasks = self._reorder()
            return added, updated
        added = updated = 0
        with self._lock:
            for task in tasks:
                fields = dict(title=task.title, due_at=task.due_at, url=task.url)
                if task.id in self._dismissed:
                    continue
                if task.id in self._done:
                    self._done[task.id] = replace(self._done[task.id], **fields)
                    updated += 1
                elif any(t.id == task.id for t in self._tasks):
                    self._tasks = [
                        replace(t, **fields) if t.id == task.id else t for t in self._tasks
                    ]
                    updated += 1
                else:
                    self._tasks.append(replace(task, completed_at=None))
                    added += 1
            self._tasks = self._reorder()
        return added, updated

    def update_task(self, task_id: str, fields: Dict[str, Any]) -> Optional[Task]:
        """Change a task's title, difficulty, estimate or tags. None if there is no such task."""
        if self._persistent:
            updated = self._store.update(self._user_id, task_id, fields)
        else:
            current = self.get_task(task_id)
            updated = replace(current, **fields) if current else None
            if updated and "difficulty" in fields:
                updated.difficulty = Difficulty(fields["difficulty"])
        if updated is None:
            return None
        with self._lock:
            if updated.completed_at is None:
                self._tasks = [updated if t.id == task_id else t for t in self._tasks]
                self._tasks = self._reorder()
            else:
                self._done[task_id] = updated
        return updated

    def complete_task(self, task_id: str, at: Optional[float] = None) -> Optional[Task]:
        """Mark a task done and take it out of the queue; it is kept as done.
        Completing a task that is already done keeps its first time."""
        current = self.get_task(task_id)
        if current is None:
            return None
        if current.completed_at is not None:
            return current
        when = at if at is not None else time.time()
        if self._persistent:
            done = self._store.set_completed(self._user_id, task_id, when)
        else:
            done = replace(current, completed_at=when)
        with self._lock:
            self._tasks = [t for t in self._tasks if t.id != task_id]
            if done is not None and not self._persistent:
                self._done[task_id] = done
        return done

    def reopen_task(self, task_id: str) -> Optional[Task]:
        """Put a done task back in the queue (undo)."""
        current = self.get_task(task_id)
        if current is None:
            return None
        if self._persistent:
            opened = self._store.set_completed(self._user_id, task_id, None)
        else:
            opened = replace(current, completed_at=None)
        if opened is None:
            return None
        with self._lock:
            self._done.pop(task_id, None)
            self._tasks = [t for t in self._tasks if t.id != task_id] + [opened]
            self._tasks = self._reorder()
        return opened

    def completed_tasks(self, since: Optional[float] = None, limit: int = 100) -> List[Task]:
        """Done tasks, most recently done first."""
        if self._persistent:
            return self._store.list_completed(self._user_id, since=since, limit=limit)
        with self._lock:
            done = [t for t in self._done.values() if since is None or t.completed_at >= since]
        return sorted(done, key=lambda t: t.completed_at, reverse=True)[:limit]

    def complete_current(self) -> Optional[Task]:
        """Mark the task at the top of the queue done."""
        top = self.peek()
        return self.complete_task(top.id) if top else None

    # ------------------------------------------------------------------
    # Load-aware ordering
    # ------------------------------------------------------------------

    def update_load(self, load_score: float) -> None:
        with self._lock:
            self._current_load = load_score
            self._tasks = self._reorder()

    def _reorder(self) -> List[Task]:
        return self._scheduler.reorder(self._tasks, self._current_load, self._defer_hard())

    def refresh_order(self) -> None:
        """Re-sort now (after hard-task deferral is undone or comes back)."""
        with self._lock:
            self._tasks = self._reorder()

    def peek(self) -> Optional[Task]:
        with self._lock:
            return self._tasks[0] if self._tasks else None

    def all_tasks(self) -> List[Task]:
        with self._lock:
            return list(self._tasks)

    def recommended_duration(self) -> int:
        return self._scheduler.suggest_pomodoro_duration(self._current_load)
