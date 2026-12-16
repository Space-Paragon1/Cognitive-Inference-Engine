"""Long site blocks: site_blocks.

Sites a student blocked for days or months, and until when; one row per student.

Safe to run on a database that already has the table (the engine's own startup
creates missing tables in local SQLite databases).

Revision ID: 014
Revises: 013
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "site_blocks" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "site_blocks",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False, unique=True),
        sa.Column("sites_json", sa.Text, nullable=False),
        sa.Column("started_at", sa.Float, nullable=False),
        sa.Column("until", sa.Float, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("site_blocks")
