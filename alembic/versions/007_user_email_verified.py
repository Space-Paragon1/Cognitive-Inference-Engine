"""Email confirmation: users.email_verified_at.

When the student confirmed their email address, by opening the link CLR sent
to it or by resetting their password through it (null until then).

Safe to run on a database whose users table already has the column (the
engine's own startup adds it to old local SQLite databases).

Revision ID: 007
Revises: 006
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "email_verified_at" not in columns:
        op.add_column("users", sa.Column("email_verified_at", sa.Float, nullable=True))


def downgrade() -> None:
    op.drop_column("users", "email_verified_at")
