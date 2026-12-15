"""Push tokens: push_tokens.

One row per phone that allowed CLR's notifications: Firebase Cloud Messaging's
address for the app on that phone, which platform it is, and whether the
student keeps the "Load stayed high" alert on there. The engine sends that
alert itself, so it reaches the phone with the app closed.

Safe to run on a database that already has the table (the engine's own startup
creates missing tables in local SQLite databases).

Revision ID: 012
Revises: 011
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "012"
down_revision = "011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "push_tokens" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "push_tokens",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("token", sa.String(512), nullable=False, unique=True),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("overload", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("updated_at", sa.Float, nullable=False),
    )
    op.create_index("ix_push_tokens_user_id", "push_tokens", ["user_id"])


def downgrade() -> None:
    op.drop_table("push_tokens")
