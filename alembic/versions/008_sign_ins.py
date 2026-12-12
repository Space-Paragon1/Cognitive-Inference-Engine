"""Sign-ins: sign_ins.

One row per place a student is signed in (the app or the web app), with a hash
of its refresh token, a label like "Chrome on macOS", and when it was made and
last used. Access tokens now last 15 minutes and name their sign-in, so signing
out of a device ends it straight away.

Safe to run on a database that already has the table (the engine's own startup
creates missing tables in local SQLite databases).

Revision ID: 008
Revises: 007
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "sign_ins" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "sign_ins",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("previous_hash", sa.String(64), nullable=True),
        sa.Column("rotated_at", sa.Float, nullable=True),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("last_used_at", sa.Float, nullable=False),
        sa.Column("expires_at", sa.Float, nullable=False),
    )
    op.create_index("ix_sign_ins_user_id", "sign_ins", ["user_id"])
    op.create_index("ix_sign_ins_previous_hash", "sign_ins", ["previous_hash"])


def downgrade() -> None:
    op.drop_table("sign_ins")
