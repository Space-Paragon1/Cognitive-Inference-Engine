"""
Long site blocks: sites a student blocked for days or months, and until when.
One per student; an ended or expired block is removed as it is read.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import and_, delete, select
from sqlalchemy.engine import Engine

from .connection import site_blocks_table as t


@dataclass
class SiteBlock:
    sites: List[str]
    started_at: float
    until: float


class SiteBlockStore:
    def __init__(self, engine: Engine):
        self._engine = engine

    def get(self, user_id: int, now: Optional[float] = None) -> Optional[SiteBlock]:
        """The student's block while it lasts, else None."""
        now = time.time() if now is None else now
        with self._engine.begin() as conn:
            conn.execute(delete(t).where(and_(t.c.user_id == user_id, t.c.until <= now)))
            row = conn.execute(select(t).where(t.c.user_id == user_id)).mappings().first()
        if row is None:
            return None
        return SiteBlock(json.loads(row["sites_json"]), row["started_at"], row["until"])

    def set(
        self, user_id: int, sites: List[str], until: float, now: Optional[float] = None
    ) -> SiteBlock:
        """Start a block, or change the running one (it keeps its start)."""
        now = time.time() if now is None else now
        running = self.get(user_id, now)
        started = running.started_at if running else now
        with self._engine.begin() as conn:
            conn.execute(delete(t).where(t.c.user_id == user_id))
            conn.execute(
                t.insert().values(
                    user_id=user_id, sites_json=json.dumps(sites), started_at=started, until=until
                )
            )
        return SiteBlock(sites, started, until)

    def end(self, user_id: int) -> bool:
        """End the block early. False if none was running."""
        with self._engine.begin() as conn:
            return conn.execute(delete(t).where(t.c.user_id == user_id)).rowcount > 0
