"""
"Delete my data and account": removes everything CLR stores about a student,
in one transaction, so a failure leaves it all in place.

Account ids are never reused (SQLite AUTOINCREMENT, Postgres sequences), so a
later account can't inherit anything.
"""

from __future__ import annotations

from typing import Dict

from sqlalchemy.engine import Engine

from .connection import (
    check_ins_table,
    device_tokens_table,
    directive_pauses_table,
    feedback_table,
    pairing_codes_table,
    password_reset_table,
    push_tokens_table,
    reflection_feedback_table,
    sign_ins_table,
    site_blocks_table,
    tasks_table,
    timeline_table,
    timer_sessions_table,
    user_settings_table,
    users_table,
)

# Every table with the student's rows, by user_id. (tests/test_delete_account.py
# checks that no table with a user_id column is missing.)
USER_TABLES = (
    timeline_table,
    tasks_table,
    timer_sessions_table,
    directive_pauses_table,
    user_settings_table,
    device_tokens_table,
    pairing_codes_table,
    password_reset_table,
    sign_ins_table,
    feedback_table,
    check_ins_table,
    push_tokens_table,
    reflection_feedback_table,
    site_blocks_table,
)


def delete_account(engine: Engine, user_id: int) -> Dict[str, int]:
    """Delete the account and everything it owns. Returns the rows removed per table."""
    removed: Dict[str, int] = {}
    with engine.begin() as conn:
        for table in USER_TABLES:
            result = conn.execute(table.delete().where(table.c.user_id == user_id))
            removed[table.name] = result.rowcount
        result = conn.execute(users_table.delete().where(users_table.c.id == user_id))
        removed[users_table.name] = result.rowcount
    return removed
