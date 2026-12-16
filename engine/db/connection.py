"""
Database engine factory.

Reads DATABASE_URL (via config) to decide which backend to use:
  - Empty / unset  →  SQLite at data/timeline.db  (local desktop default)
  - postgresql://… →  PostgreSQL                  (hosted / production)

All other modules import `get_engine()` or use the `metadata` / table
objects defined here.  Raw SQL is avoided in favour of SQLAlchemy Core so
the same queries run on both backends without changes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine

from ..config import config

# ---------------------------------------------------------------------------
# Shared metadata — single source of truth for the schema
# ---------------------------------------------------------------------------

metadata = MetaData()

users_table = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String(255), nullable=False, unique=True),
    Column("hashed_password", Text, nullable=False),
    Column("created_at", Float, nullable=False),
    # When the student finished (or skipped) onboarding; null until then.
    Column("onboarded_at", Float, nullable=True),
    # When the student confirmed the email address (a link sent to it, or a
    # password reset through it); null until then.
    Column("email_verified_at", Float, nullable=True),
    # An id is never given out again after its account is deleted (Postgres
    # sequences already work this way; SQLite needs AUTOINCREMENT).
    sqlite_autoincrement=True,
)

password_reset_table = Table(
    "password_reset_tokens",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("token", String(64), nullable=False, unique=True),
    Column("expires_at", Float, nullable=False),
    Column("used", Boolean, nullable=False, default=False),
)

# Where a student is signed in: one row per sign-in on the app or web app (paired
# plugins use device tokens instead). Only hashes of the refresh token are kept.
# The row goes when the student signs out there, or 30 days after it was last used.
sign_ins_table = Table(
    "sign_ins",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    # The token it replaced, still accepted for a few seconds (two tabs refreshing
    # at once); after that, using it again ends the sign-in, as it was copied.
    Column("previous_hash", String(64), nullable=True, index=True),
    Column("rotated_at", Float, nullable=True),
    Column("label", String(64), nullable=False),     # "Chrome on macOS", "CLR app on Android"
    Column("created_at", Float, nullable=False),
    Column("last_used_at", Float, nullable=False),
    Column("expires_at", Float, nullable=False),
    # Access tokens name their sign-in by id, so an id is never given out twice.
    sqlite_autoincrement=True,
)

feedback_table = Table(
    "feedback",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("kind", String(16), nullable=False),           # problem | idea | other
    Column("message", Text, nullable=False),
    # The student said CLR may email them about it (their address stays in users).
    Column("may_contact", Boolean, nullable=False, default=False),
    Column("client", String(16), nullable=True),          # web | android | ios
    Column("created_at", Float, nullable=False),
)

# "How loaded do you feel?" check-ins: what the student said, next to what CLR
# estimated and the rhythm features it estimated from, as labels for retraining.
check_ins_table = Table(
    "check_ins",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("created_at", Float, nullable=False),
    Column("felt", Integer, nullable=False),               # 1 very light … 5 overloaded
    Column("load_score", Float, nullable=True),            # CLR's estimate; null: no reading
    Column("context", String(32), nullable=True),
    Column("confidence", Float, nullable=True),
    Column("estimator", String(8), nullable=True),         # ml | v1
    Column("features_json", Text, nullable=True),          # the estimator's inputs then
    # The app asked (true), or the student checked in on their own.
    Column("prompted", Boolean, nullable=False, default=False),
    Column("client", String(16), nullable=True),           # web | android | ios
)

# "Not helpful" (or helpful) on a week's reflection, one row per week, with the
# rules that wrote it, so the rules that don't help can be found and changed.
reflection_feedback_table = Table(
    "reflection_feedback",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("week", String(10), nullable=False),            # its Monday, YYYY-MM-DD
    Column("helpful", Boolean, nullable=False),
    Column("observations_json", Text, nullable=False, default="[]"),  # rule ids
    Column("writer", String(16), nullable=False, default="rules"),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
    UniqueConstraint("user_id", "week", name="uq_reflection_feedback_user_week"),
)

# Where to send push notifications: one row per phone that allowed them. The
# token is Firebase Cloud Messaging's address for this app on that phone.
push_tokens_table = Table(
    "push_tokens",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("token", String(512), nullable=False, unique=True),
    Column("platform", String(16), nullable=False),        # android | ios
    # The student's "Load stayed high" alert switch on that phone.
    Column("overload", Boolean, nullable=False, default=True),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)

timeline_table = Table(
    "timeline",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("timestamp", Float, nullable=False, index=True),
    Column("source", String(64), nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("load_score", Float, nullable=False, default=0.0),
    Column("context", String(64), nullable=False, default="unknown"),
    Column("metadata_json", Text, nullable=False, default="{}"),
    Column("user_id", Integer, nullable=True),
    Index("idx_timeline_user_ts", "user_id", "timestamp"),
)

# Long-lived tokens that plugins (browser extension, VS Code, desktop agent,
# LMS connector) use instead of a user's JWT. Only the SHA-256 hash is stored.
device_tokens_table = Table(
    "device_tokens",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("name", String(128), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_at", Float, nullable=False),
    Column("last_seen_at", Float, nullable=True),
    Column("revoked", Boolean, nullable=False, default=False),
)

# Short-lived, single-use codes shown in the dashboard and typed into a plugin
# to exchange for a device token. Only the SHA-256 hash is stored.
pairing_codes_table = Table(
    "pairing_codes",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("code_hash", String(64), nullable=False, unique=True),
    Column("expires_at", Float, nullable=False),
    Column("used", Boolean, nullable=False, default=False),
)

user_settings_table = Table(
    "user_settings",
    metadata,
    Column("user_id", Integer, primary_key=True, autoincrement=False),
    Column("settings_json", Text, nullable=False, default="{}"),
    Column("updated_at", Float, nullable=False),
)

tasks_table = Table(
    "tasks",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, index=True),
    Column("task_id", String(128), nullable=False),
    Column("title", Text, nullable=False),
    Column("difficulty", String(16), nullable=False),
    Column("estimated_minutes", Integer, nullable=False, default=25),
    Column("tags_json", Text, nullable=False, default="[]"),
    Column("created_at", Float, nullable=False),
    # Done tasks are kept (with when they were done) instead of deleted.
    Column("completed_at", Float, nullable=True),
    # When it is due and where to open it (deadlines imported from the LMS).
    Column("due_at", Float, nullable=True),
    Column("url", Text, nullable=True),
    # An imported deadline the student deleted: kept (hidden) so importing
    # again doesn't bring it back.
    Column("dismissed_at", Float, nullable=True),
    UniqueConstraint("user_id", "task_id", name="uq_tasks_user_task"),
    Index("idx_tasks_user_completed", "user_id", "completed_at"),
)

# Directives a student paused ("Pause" on Notifications silenced, "Undo" on Hard
# tasks deferred), with when each pause ends.
directive_pauses_table = Table(
    "directive_pauses", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("action_type", String(48), nullable=False),
    Column("until", Float, nullable=False),
    UniqueConstraint("user_id", "action_type", name="uq_directive_pauses_user_type"),
)

# A long block: sites the student blocked for days or months ("Block sites for
# longer" on Focus), one per student. The browser extension covers them until
# `until`, focus session or not.
site_blocks_table = Table(
    "site_blocks", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False, unique=True),
    Column("sites_json", Text, nullable=False),
    Column("started_at", Float, nullable=False),
    Column("until", Float, nullable=False),
)

# Focus-mode and Pomodoro sessions, for Today's sessions and so a running focus
# session (and its passes) survives an engine restart.
timer_sessions_table = Table(
    "timer_sessions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, nullable=False),
    Column("session_id", String(32), nullable=False, unique=True),
    Column("kind", String(16), nullable=False),           # focus | pomodoro
    Column("started_at", Float, nullable=False),
    Column("ended_at", Float, nullable=True),             # None while running
    Column("planned_minutes", Integer, nullable=True),    # focus: length, with time added
    Column("added_minutes", Integer, nullable=False, default=0),
    Column("block_tabs", Boolean, nullable=False, default=True),
    Column("reason", Text, nullable=False, default=""),
    Column("pomodoros", Integer, nullable=False, default=0),   # finished focus phases
    Column("passes_used", Integer, nullable=False, default=0),
    Column("passes_json", Text, nullable=False, default="{}"),  # {site: until}
    Column("updated_at", Float, nullable=False),
    Index("idx_timer_sessions_user_started", "user_id", "started_at"),
)

# ---------------------------------------------------------------------------
# Engine factory
# ---------------------------------------------------------------------------

_engine: Optional[Engine] = None


def get_engine(db_path: Optional[Path] = None) -> Engine:
    """
    Return (and cache) the SQLAlchemy engine.

    Priority:
      1. config.database_url  (set via CLR_DATABASE_URL env var or config.json)
      2. db_path argument     (SQLite file path, used by tests and lifespan)
      3. default SQLite       (data/timeline.db)
    """
    global _engine
    if _engine is not None:
        return _engine

    if config.database_url:
        url = config.database_url
    else:
        path = db_path or (config.data_dir / config.timeline_db)
        url = f"sqlite:///{path}"

    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    _engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    if url.startswith("sqlite"):
        event.listen(_engine, "connect", _sqlite_wal)
    return _engine


def _sqlite_wal(dbapi_connection, _record) -> None:
    """
    Write-ahead logging, so reads don't wait for writes (or writes for reads):
    with many students at once, every request otherwise queues on one lock.
    (A hosted engine uses Postgres; this is for engines run on a computer.)
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def reset_engine() -> None:
    """Dispose and clear the cached engine. Used in tests to get a fresh instance."""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


# Columns added to existing tables after they were first created. create_all()
# never alters a table, so a local SQLite database made by an older version
# gets them here; on Railway, Alembic migrations add them first.
_ADDED_COLUMNS = [
    ("tasks", "completed_at", "FLOAT"),
    ("tasks", "due_at", "FLOAT"),
    ("tasks", "url", "TEXT"),
    ("tasks", "dismissed_at", "FLOAT"),
    ("users", "onboarded_at", "FLOAT"),
    ("users", "email_verified_at", "FLOAT"),
]


def init_db(engine: Engine) -> None:
    """Create all tables if they don't exist, and add newer columns to old tables."""
    metadata.create_all(engine)
    inspector = inspect(engine)
    for table, column, sql_type in _ADDED_COLUMNS:
        if column not in {c["name"] for c in inspector.get_columns(table)}:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
    _sqlite_users_autoincrement(engine)


def _sqlite_users_autoincrement(engine: Engine) -> None:
    """
    A local SQLite database made before accounts could be deleted has a users
    table without AUTOINCREMENT, so a deleted account's id could be given to the
    next sign-up. SQLite can't alter that, so the table is rebuilt (same rows,
    same ids) in one transaction.
    """
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        ddl = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'")
        ).scalar()
        if not ddl or "AUTOINCREMENT" in ddl.upper():
            return
        columns = ", ".join(c.name for c in users_table.columns)
        conn.execute(text("ALTER TABLE users RENAME TO users_before_autoincrement"))
        users_table.create(conn)
        conn.execute(text(
            f"INSERT INTO users ({columns}) SELECT {columns} FROM users_before_autoincrement"
        ))
        conn.execute(text("DROP TABLE users_before_autoincrement"))
