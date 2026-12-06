"""
Directive pause store: which of the engine's directives a student paused, and
until when. Expired pauses are dropped as they are read.
"""

from __future__ import annotations

import time
from typing import Dict

from sqlalchemy import and_, delete, select
from sqlalchemy.engine import Engine

from .connection import directive_pauses_table as t


class DirectivePauseStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def list(self, user_id: int) -> Dict[str, float]:
        """The student's pauses still running: action type -> when it ends (epoch s)."""
        now = time.time()
        with self._engine.begin() as conn:
            conn.execute(delete(t).where(and_(t.c.user_id == user_id, t.c.until <= now)))
            rows = conn.execute(select(t.c.action_type, t.c.until).where(t.c.user_id == user_id))
            return {r.action_type: r.until for r in rows}

    def set(self, user_id: int, action_type: str, until: float) -> None:
        where = and_(t.c.user_id == user_id, t.c.action_type == action_type)
        with self._engine.begin() as conn:
            conn.execute(delete(t).where(where))
            conn.execute(t.insert().values(user_id=user_id, action_type=action_type, until=until))

    def delete(self, user_id: int, action_type: str) -> bool:
        where = and_(t.c.user_id == user_id, t.c.action_type == action_type)
        with self._engine.begin() as conn:
            return conn.execute(delete(t).where(where)).rowcount > 0
