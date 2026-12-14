"""Check-ins: check_ins.

"How loaded do you feel?" answers from the app: what the student said (1 to 5),
what CLR estimated at that moment and the rhythm features it estimated from,
whether the app asked or the student chose to, and which app. They are the
labels for retraining the load estimator on real data.

Safe to run on a database that already has the table (the engine's own startup
creates missing tables in local SQLite databases).

Revision ID: 011
Revises: 010
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "011"
down_revision = "010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "check_ins" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "check_ins",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("felt", sa.Integer, nullable=False),
        sa.Column("load_score", sa.Float, nullable=True),
        sa.Column("context", sa.String(32), nullable=True),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("estimator", sa.String(8), nullable=True),
        sa.Column("features_json", sa.Text, nullable=True),
        sa.Column("prompted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("client", sa.String(16), nullable=True),
    )
    op.create_index("ix_check_ins_user_id", "check_ins", ["user_id"])


def downgrade() -> None:
    op.drop_table("check_ins")
