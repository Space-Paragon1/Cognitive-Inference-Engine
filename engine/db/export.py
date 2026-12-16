"""
"Export my data": everything CLR stores about one student.

The account, settings, tasks (done ones too), focus and Pomodoro sessions,
directive pauses, paired devices, where the student is signed in, the feedback
they sent, their "How loaded do you feel?" check-ins, when reset links and
pairing codes were made (never the secrets themselves) and the whole timeline:
the engine's readings and the events the extensions sent.

The timeline is streamed in batches, so a long history never sits in memory.
Times are Unix seconds (UTC).
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from sqlalchemy import func, select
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
)
from .users import UserRecord

FORMAT = "clr-export"
VERSION = 1
BATCH = 2000

ABOUT = (
    "Everything Cognitive Load Router stores about you. Times are Unix seconds (UTC). "
    "The timeline holds the engine's readings (source \"engine\") and the events your "
    "extensions sent, with at most a site or app name; never page contents, titles, "
    "file names or what you typed."
)

CSV_COLUMNS = [
    "timestamp", "iso_time", "source", "event_type", "load_score", "context", "site", "app",
]

_TIMELINE_COLUMNS = (
    timeline_table.c.timestamp,
    timeline_table.c.source,
    timeline_table.c.event_type,
    timeline_table.c.load_score,
    timeline_table.c.context,
    timeline_table.c.metadata_json,
)


def _iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _json(text: Optional[str], default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return text


def _mine(conn, table, user_id: int, order) -> list:
    return conn.execute(
        select(table).where(table.c.user_id == user_id).order_by(order)
    ).mappings().all()


def export_head(engine: Engine, user: UserRecord, now: float) -> dict:
    """Everything but the timeline's rows."""
    uid = user.id
    with engine.connect() as conn:
        settings = conn.execute(
            select(user_settings_table).where(user_settings_table.c.user_id == uid)
        ).mappings().first()
        tasks = _mine(conn, tasks_table, uid, tasks_table.c.created_at)
        sessions = _mine(conn, timer_sessions_table, uid, timer_sessions_table.c.started_at)
        pauses = _mine(conn, directive_pauses_table, uid, directive_pauses_table.c.until)
        devices = _mine(conn, device_tokens_table, uid, device_tokens_table.c.created_at)
        sign_ins = _mine(conn, sign_ins_table, uid, sign_ins_table.c.created_at)
        feedback = _mine(conn, feedback_table, uid, feedback_table.c.created_at)
        check_ins = _mine(conn, check_ins_table, uid, check_ins_table.c.created_at)
        resets = _mine(conn, password_reset_table, uid, password_reset_table.c.expires_at)
        codes = _mine(conn, pairing_codes_table, uid, pairing_codes_table.c.expires_at)
        phones = _mine(conn, push_tokens_table, uid, push_tokens_table.c.created_at)
        reflections = _mine(
            conn, reflection_feedback_table, uid, reflection_feedback_table.c.created_at
        )
        blocks = _mine(conn, site_blocks_table, uid, site_blocks_table.c.started_at)
        counted = conn.execute(
            select(func.count()).select_from(timeline_table)
            .where(timeline_table.c.user_id == uid)
        ).scalar_one()

    return {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": _iso(now),
        "about": ABOUT,
        "account": {
            "id": uid,
            "email": user.email,
            "created_at": user.created_at,
            "onboarded_at": user.onboarded_at,
            "email_verified_at": user.email_verified_at,
        },
        "settings": None if settings is None else {
            "values": _json(settings["settings_json"], {}),
            "updated_at": settings["updated_at"],
        },
        "tasks": [
            {
                "id": t["task_id"],
                "title": t["title"],
                "difficulty": t["difficulty"],
                "estimated_minutes": t["estimated_minutes"],
                "tags": _json(t["tags_json"], []),
                "created_at": t["created_at"],
                "completed_at": t["completed_at"],
                "due_at": t["due_at"],
                "url": t["url"],
                "dismissed_at": t["dismissed_at"],
            }
            for t in tasks
        ],
        "timer_sessions": [
            {
                "id": s["session_id"],
                "kind": s["kind"],
                "started_at": s["started_at"],
                "ended_at": s["ended_at"],
                "planned_minutes": s["planned_minutes"],
                "added_minutes": s["added_minutes"],
                "block_tabs": bool(s["block_tabs"]),
                "reason": s["reason"],
                "pomodoros": s["pomodoros"],
                "passes_used": s["passes_used"],
                "passes": _json(s["passes_json"], {}),
                "updated_at": s["updated_at"],
            }
            for s in sessions
        ],
        "directive_pauses": [
            {"action_type": p["action_type"], "until": p["until"]} for p in pauses
        ],
        # Sites blocked for days or months (an ended block isn't kept).
        "site_blocks": [
            {
                "sites": _json(b["sites_json"], []),
                "started_at": b["started_at"],
                "until": b["until"],
            }
            for b in blocks
        ],
        "devices": [
            {
                "name": d["name"],
                "kind": d["kind"],
                "created_at": d["created_at"],
                "last_seen_at": d["last_seen_at"],
                "revoked": bool(d["revoked"]),
            }
            for d in devices
        ],
        # Phones that get push notifications, without their push addresses.
        "push_phones": [
            {
                "platform": p["platform"],
                "overload_alert": bool(p["overload"]),
                "created_at": p["created_at"],
                "updated_at": p["updated_at"],
            }
            for p in phones
        ],
        "sign_ins": [
            {
                "label": s["label"],
                "created_at": s["created_at"],
                "last_used_at": s["last_used_at"],
                "expires_at": s["expires_at"],
            }
            for s in sign_ins
        ],
        "feedback": [
            {
                "kind": f["kind"],
                "message": f["message"],
                "may_contact": bool(f["may_contact"]),
                "client": f["client"],
                "created_at": f["created_at"],
            }
            for f in feedback
        ],
        "check_ins": [
            {
                "created_at": c["created_at"],
                "felt": c["felt"],
                "load_score": c["load_score"],
                "context": c["context"],
                "confidence": c["confidence"],
                "estimator": c["estimator"],
                "features": json.loads(c["features_json"]) if c["features_json"] else None,
                "prompted": bool(c["prompted"]),
                "client": c["client"],
            }
            for c in check_ins
        ],
        # What the student said about each week's reflection.
        "reflection_feedback": [
            {
                "week": r["week"],
                "helpful": bool(r["helpful"]),
                "observations": _json(r["observations_json"], []),
                "writer": r["writer"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in reflections
        ],
        "password_reset_links": [
            {"expires_at": r["expires_at"], "used": bool(r["used"])} for r in resets
        ],
        "pairing_codes": [
            {"expires_at": c["expires_at"], "used": bool(c["used"])} for c in codes
        ],
        "timeline_count": counted,
    }


def _timeline_batches(engine: Engine, user_id: int) -> Iterator[list]:
    """The student's timeline, oldest first, a batch of rows at a time."""
    with engine.connect() as conn:
        result = conn.execution_options(stream_results=True, yield_per=BATCH).execute(
            select(*_TIMELINE_COLUMNS)
            .where(timeline_table.c.user_id == user_id)
            .order_by(timeline_table.c.timestamp, timeline_table.c.id)
        )
        for part in result.partitions(BATCH):
            yield part


def _entry(row) -> dict:
    return {
        "timestamp": row.timestamp,
        "source": row.source,
        "event_type": row.event_type,
        "load_score": row.load_score,
        "context": row.context,
        "metadata": _json(row.metadata_json, {}),
    }


def export_json(engine: Engine, head: dict, user_id: int) -> Iterator[str]:
    """
    The export as one JSON document, in pieces: the head (indented), then the
    timeline with one entry per line, so it reads well in a text editor.
    """
    text = json.dumps(head, indent=2, ensure_ascii=False)
    yield text[:-2] + ',\n  "timeline": [\n'
    sep = ",\n    "
    first = True
    for part in _timeline_batches(engine, user_id):
        chunk = sep.join(json.dumps(_entry(r), ensure_ascii=False) for r in part)
        yield ("    " if first else sep) + chunk
        first = False
    yield "\n  ]\n}\n"


def _cell(value: Any) -> Any:
    """Text a spreadsheet would run as a formula gets a leading quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_timeline_csv(engine: Engine, user_id: int) -> Iterator[str]:
    """The timeline as CSV, one row per reading or event, oldest first."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    yield buf.getvalue()
    for part in _timeline_batches(engine, user_id):
        buf.seek(0)
        buf.truncate()
        for row in part:
            meta = _json(row.metadata_json, {})
            meta = meta if isinstance(meta, dict) else {}
            writer.writerow([
                row.timestamp,
                _iso(row.timestamp),
                _cell(row.source),
                _cell(row.event_type),
                f"{row.load_score:.4f}",
                _cell(row.context),
                _cell(meta.get("site", "")),
                _cell(meta.get("app", "")),
            ])
        yield buf.getvalue()


def export_filename(now: float, kind: str = "export", ext: str = "json") -> str:
    return f"clr-{kind}-{datetime.fromtimestamp(now, tz=timezone.utc).date().isoformat()}.{ext}"
