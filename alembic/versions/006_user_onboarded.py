"""Onboarding on the account: users.onboarded_at.

Whether a student had finished onboarding was kept on each device, so a
second phone or browser showed it again. Now it is kept on the account, with
when it was finished (null until then).

Safe to run on a database whose users table already has the column (the
engine's own startup adds it to old local SQLite databases).

Revision ID: 006
Revises: 005
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "onboarded_at" not in columns:
        op.add_column("users", sa.Column("onboarded_at", sa.Float, nullable=True))


def downgrade() -> None:
    op.drop_column("users", "onboarded_at")
