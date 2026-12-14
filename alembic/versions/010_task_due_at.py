"""Task deadlines: tasks.due_at, tasks.url and tasks.dismissed_at.

The LMS connector imports assignments, quizzes and discussions with their due
date and a link to open them. Tasks due within a day go to the top of the queue.
An imported deadline the student deletes is kept with dismissed_at, hidden, so
importing again doesn't bring it back.

Safe to run on a database whose tasks table already has the columns (the
engine's own startup adds them to old local SQLite databases).

Revision ID: 010
Revises: 009
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "010"
down_revision = "009"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    have = _columns("tasks")
    if "due_at" not in have:
        op.add_column("tasks", sa.Column("due_at", sa.Float, nullable=True))
    if "url" not in have:
        op.add_column("tasks", sa.Column("url", sa.Text, nullable=True))
    if "dismissed_at" not in have:
        op.add_column("tasks", sa.Column("dismissed_at", sa.Float, nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM tasks WHERE dismissed_at IS NOT NULL")
    op.drop_column("tasks", "dismissed_at")
    op.drop_column("tasks", "url")
    op.drop_column("tasks", "due_at")
