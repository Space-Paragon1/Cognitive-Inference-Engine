"""
Timer session store: each focus-mode or Pomodoro session a student runs, with
when it started and ended. Today's sessions lists them, and a running focus
session is restored from here after an engine restart.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from sqlalchemy import and_, select
from sqlalchemy.engine import Engine

from .connection import timer_sessions_table

FOCUS = "focus"
POMODORO = "pomodoro"


def new_session_id() -> str:
    return uuid.uuid4().hex


@dataclass
class TimerSession:
    id: str
    kind: str                                # FOCUS | POMODORO
    started_at: float
    ended_at: Optional[float] = None         # None while running
    planned_minutes: Optional[int] = None    # focus mode: its length, with time added
    added_minutes: int = 0
    block_tabs: bool = True
    reason: str = ""
    pomodoros: int = 0                       # finished Pomodoro focus phases
    passes_used: int = 0
    passes: Dict[str, float] = field(default_factory=dict)   # site -> pass ends (epoch s)

    @property
    def running(self) -> bool:
        return self.ended_at is None


def _session(r) -> TimerSession:
    return TimerSession(
        id=r.session_id,
        kind=r.kind,
        started_at=r.started_at,
        ended_at=r.ended_at,
        planned_minutes=r.planned_minutes,
        added_minutes=r.added_minutes or 0,
        block_tabs=bool(r.block_tabs),
        reason=r.reason or "",
        pomodoros=r.pomodoros or 0,
        passes_used=r.passes_used or 0,
        passes=json.loads(r.passes_json or "{}"),
    )


def _values(s: TimerSession) -> dict:
    return dict(
        ended_at=s.ended_at,
        planned_minutes=s.planned_minutes,
        added_minutes=s.added_minutes,
        block_tabs=s.block_tabs,
        reason=s.reason,
        pomodoros=s.pomodoros,
        passes_used=s.passes_used,
        passes_json=json.dumps(s.passes),
        updated_at=time.time(),
    )


class TimerSessionStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def _where(self, user_id: int, session_id: str):
        return and_(
            timer_sessions_table.c.user_id == user_id,
            timer_sessions_table.c.session_id == session_id,
        )

    def add(self, user_id: int, s: TimerSession) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                timer_sessions_table.insert().values(
                    user_id=user_id, session_id=s.id, kind=s.kind, started_at=s.started_at,
                    **_values(s),
                )
            )

    def save(self, user_id: int, s: TimerSession) -> None:
        """Write the session's changeable fields (end, length, passes, ...)."""
        with self._engine.begin() as conn:
            conn.execute(
                timer_sessions_table.update().where(self._where(user_id, s.id)).values(**_values(s))
            )

    def get(self, user_id: int, session_id: str) -> Optional[TimerSession]:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(timer_sessions_table).where(self._where(user_id, session_id))
            ).fetchone()
        return _session(row) if row else None

    def running(self, user_id: int, kind: Optional[str] = None) -> List[TimerSession]:
        query = select(timer_sessions_table).where(
            timer_sessions_table.c.user_id == user_id,
            timer_sessions_table.c.ended_at.is_(None),
        )
        if kind:
            query = query.where(timer_sessions_table.c.kind == kind)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(timer_sessions_table.c.started_at)).fetchall()
        return [_session(r) for r in rows]

    def last_update(self, user_id: int, session_id: str) -> Optional[float]:
        with self._engine.connect() as conn:
            return conn.execute(
                select(timer_sessions_table.c.updated_at).where(self._where(user_id, session_id))
            ).scalar()

    def list(
        self, user_id: int, since: Optional[float] = None, limit: int = 50
    ) -> List[TimerSession]:
        """Sessions that started at or after ``since``, newest first."""
        query = select(timer_sessions_table).where(timer_sessions_table.c.user_id == user_id)
        if since is not None:
            query = query.where(timer_sessions_table.c.started_at >= since)
        query = query.order_by(
            timer_sessions_table.c.started_at.desc(), timer_sessions_table.c.id.desc()
        ).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(query).fetchall()
        return [_session(r) for r in rows]
