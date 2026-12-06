"""Directive pauses: directive_pauses.

A student can pause one of the engine's directives for a while ("Pause" on
Notifications silenced, "Undo" on Hard tasks deferred). Each pause is kept
with when it ends, so it holds on every device and across engine restarts.

Safe to run on a database that already has the table (the engine's own
startup creates missing tables in local SQLite databases).

Revision ID: 005
Revises: 004
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "directive_pauses" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "directive_pauses",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("action_type", sa.String(48), nullable=False),
        sa.Column("until", sa.Float, nullable=False),
        sa.UniqueConstraint("user_id", "action_type", name="uq_directive_pauses_user_type"),
    )


def downgrade() -> None:
    op.drop_table("directive_pauses")
