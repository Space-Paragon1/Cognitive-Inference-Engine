"""Keep done tasks: tasks.completed_at.

Done tasks used to be deleted. Now they stay, with when they were done, so
the apps can show what was finished and undo it from any device.

Safe to run on a database whose tasks table already has the column (the
engine's own startup adds it to old local SQLite databases).

Revision ID: 003
Revises: 002
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if "completed_at" not in _columns("tasks"):
        op.add_column("tasks", sa.Column("completed_at", sa.Float, nullable=True))
    if "idx_tasks_user_completed" not in _indexes("tasks"):
        op.create_index("idx_tasks_user_completed", "tasks", ["user_id", "completed_at"])


def downgrade() -> None:
    op.drop_index("idx_tasks_user_completed", table_name="tasks")
    op.drop_column("tasks", "completed_at")
