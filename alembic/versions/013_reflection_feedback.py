"""Reflection feedback: reflection_feedback.

What a student said about a week's reflection on Insights (helpful or not) and
which of the reflection's rules wrote it, one row per student and week.

Safe to run on a database that already has the table (the engine's own startup
creates missing tables in local SQLite databases).

Revision ID: 013
Revises: 012
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "reflection_feedback" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "reflection_feedback",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("week", sa.String(10), nullable=False),
        sa.Column("helpful", sa.Boolean, nullable=False),
        sa.Column("observations_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("writer", sa.String(16), nullable=False, server_default="rules"),
        sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("updated_at", sa.Float, nullable=False),
        sa.UniqueConstraint("user_id", "week", name="uq_reflection_feedback_user_week"),
    )
    op.create_index("ix_reflection_feedback_user_id", "reflection_feedback", ["user_id"])


def downgrade() -> None:
    op.drop_table("reflection_feedback")
