"""Focus-mode and Pomodoro sessions: timer_sessions.

Each focus-mode or Pomodoro session gets an id and is kept with when it
started and ended, so the apps can list today's sessions with their type,
and a running focus session (with its passes) survives an engine restart.

Safe to run on a database that already has the table (the engine's own
startup creates missing tables in local SQLite databases).

Revision ID: 004
Revises: 003
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "timer_sessions" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "timer_sessions",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("session_id", sa.String(32), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("started_at", sa.Float, nullable=False),
        sa.Column("ended_at", sa.Float, nullable=True),
        sa.Column("planned_minutes", sa.Integer, nullable=True),
        sa.Column("added_minutes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("block_tabs", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("pomodoros", sa.Integer, nullable=False, server_default="0"),
        sa.Column("passes_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("passes_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.Float, nullable=False),
    )
    op.create_index(
        "idx_timer_sessions_user_started", "timer_sessions", ["user_id", "started_at"]
    )


def downgrade() -> None:
    op.drop_index("idx_timer_sessions_user_started", table_name="timer_sessions")
    op.drop_table("timer_sessions")
