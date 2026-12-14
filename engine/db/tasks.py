"""
Task store — persists each user's tasks so they survive restarts and engine
eviction. Ordering is not stored: the queue is reordered by load at read time.

A task is open (in the queue) until it is marked done; done tasks are kept,
with when they were done, so the apps can list them and put one back.

Deadlines imported from the LMS are stored like any task, with when they are
due and a link; importing them again updates them without reopening done ones.
Deleting one hides it (dismissed_at) instead, so the next import doesn't add it
back; account deletion still removes it with everything else.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, select
from sqlalchemy.engine import Engine

from ..router.scheduler import IMPORTED_PREFIX, Difficulty, Task
from .connection import tasks_table

_visible = tasks_table.c.dismissed_at.is_(None)


def _task(r) -> Task:
    return Task(
        id=r.task_id,
        title=r.title,
        difficulty=Difficulty(r.difficulty),
        estimated_minutes=r.estimated_minutes,
        tags=json.loads(r.tags_json or "[]"),
        completed_at=r.completed_at,
        due_at=r.due_at,
        url=r.url,
    )


class TaskStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def _where(self, user_id: int, task_id: str, visible: bool = True):
        where = and_(tasks_table.c.user_id == user_id, tasks_table.c.task_id == task_id)
        return and_(where, _visible) if visible else where

    def list(self, user_id: int) -> List[Task]:
        """The open tasks (the queue), oldest first."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(tasks_table)
                .where(
                    tasks_table.c.user_id == user_id,
                    tasks_table.c.completed_at.is_(None),
                    _visible,
                )
                .order_by(tasks_table.c.created_at, tasks_table.c.id)
            ).fetchall()
        return [_task(r) for r in rows]

    def list_completed(
        self, user_id: int, since: Optional[float] = None, limit: int = 100
    ) -> List[Task]:
        """Done tasks, most recently done first."""
        query = select(tasks_table).where(
            tasks_table.c.user_id == user_id, tasks_table.c.completed_at.is_not(None), _visible
        )
        if since is not None:
            query = query.where(tasks_table.c.completed_at >= since)
        query = query.order_by(tasks_table.c.completed_at.desc(), tasks_table.c.id.desc())
        with self._engine.connect() as conn:
            rows = conn.execute(query.limit(limit)).fetchall()
        return [_task(r) for r in rows]

    def get(self, user_id: int, task_id: str) -> Optional[Task]:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(tasks_table).where(self._where(user_id, task_id))
            ).fetchone()
        return _task(row) if row else None

    def upsert(self, user_id: int, task: Task) -> None:
        """Insert, or replace the task with the same id (so client retries are safe).
        Adding a task puts it in the queue, so a done task with that id is open again."""
        values = dict(
            title=task.title,
            difficulty=task.difficulty.value,
            estimated_minutes=task.estimated_minutes,
            tags_json=json.dumps(task.tags),
            completed_at=None,
            due_at=task.due_at,
            url=task.url,
            dismissed_at=None,
        )
        with self._engine.begin() as conn:
            updated = conn.execute(
                tasks_table.update()
                .where(self._where(user_id, task.id, visible=False))
                .values(**values)
            )
            if updated.rowcount == 0:
                conn.execute(
                    tasks_table.insert().values(
                        user_id=user_id, task_id=task.id, created_at=time.time(), **values
                    )
                )

    def update(self, user_id: int, task_id: str, fields: Dict[str, Any]) -> Optional[Task]:
        """Change some of a task's fields (title, difficulty, estimated_minutes,
        tags, due_at, url)."""
        values: Dict[str, Any] = {}
        for key in ("title", "estimated_minutes", "due_at", "url"):
            if key in fields:
                values[key] = fields[key]
        if "difficulty" in fields:
            values["difficulty"] = Difficulty(fields["difficulty"]).value
        if "tags" in fields:
            values["tags_json"] = json.dumps(fields["tags"])
        if values:
            with self._engine.begin() as conn:
                conn.execute(
                    tasks_table.update().where(self._where(user_id, task_id)).values(**values)
                )
        return self.get(user_id, task_id)

    def import_deadlines(self, user_id: int, tasks: List[Task]) -> Tuple[int, int]:
        """Add the deadlines that are new; for ones already here (open or done),
        update the title, due date and link only. The student's own changes to
        difficulty, estimate and tags stay, a done task stays done and one they
        deleted stays deleted. Returns (added, updated)."""
        added = updated = 0
        now = time.time()
        with self._engine.begin() as conn:
            for task in tasks:
                result = conn.execute(
                    tasks_table.update()
                    .where(self._where(user_id, task.id))
                    .values(title=task.title, due_at=task.due_at, url=task.url)
                )
                if result.rowcount:
                    updated += 1
                    continue
                dismissed = conn.execute(
                    select(tasks_table.c.id).where(self._where(user_id, task.id, visible=False))
                ).first()
                if dismissed:
                    continue
                conn.execute(
                    tasks_table.insert().values(
                        user_id=user_id,
                        task_id=task.id,
                        title=task.title,
                        difficulty=task.difficulty.value,
                        estimated_minutes=task.estimated_minutes,
                        tags_json=json.dumps(task.tags),
                        created_at=now,
                        completed_at=None,
                        due_at=task.due_at,
                        url=task.url,
                    )
                )
                added += 1
        return added, updated

    def set_completed(
        self, user_id: int, task_id: str, completed_at: Optional[float]
    ) -> Optional[Task]:
        """Mark a task done at ``completed_at``, or open again with None."""
        with self._engine.begin() as conn:
            result = conn.execute(
                tasks_table.update()
                .where(self._where(user_id, task_id))
                .values(completed_at=completed_at)
            )
        return self.get(user_id, task_id) if result.rowcount else None

    def delete(self, user_id: int, task_id: str) -> bool:
        """Delete a task for good; an imported deadline is hidden instead, so
        importing again doesn't bring it back."""
        with self._engine.begin() as conn:
            if task_id.startswith(IMPORTED_PREFIX):
                result = conn.execute(
                    tasks_table.update()
                    .where(self._where(user_id, task_id))
                    .values(dismissed_at=time.time())
                )
            else:
                result = conn.execute(tasks_table.delete().where(self._where(user_id, task_id)))
        return result.rowcount > 0
