"""
Read the feedback students sent from Help and feedback, newest first.

Uses the same database as the engine: CLR_DATABASE_URL if it's set (Railway's
Postgres, for example), or the local data/timeline.db. A student's email is
shown only when they said CLR may email them about it.

Usage:
    python scripts/feedback.py                 # the latest 50
    python scripts/feedback.py --days 7        # the last week
    python scripts/feedback.py --limit 200
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect  # noqa: E402

from engine.db.connection import get_engine  # noqa: E402
from engine.db.feedback import FeedbackEntry, FeedbackStore  # noqa: E402

LABELS = {"problem": "Problem", "idea": "Idea", "other": "Other"}


def describe(entry: FeedbackEntry) -> str:
    when = datetime.fromtimestamp(entry.created_at, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    reply = f"reply to {entry.reply_to}" if entry.reply_to else "no reply wanted"
    kind = LABELS.get(entry.kind, entry.kind)
    head = f"#{entry.id} · {kind} · {when} · {entry.client or 'app'} · {reply}"
    body = "\n".join(f"    {line}" for line in entry.message.splitlines() or [""])
    return f"{head}\n{body}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=50, help="how many to show (50)")
    parser.add_argument("--days", type=float, default=0, help="only the last N days")
    args = parser.parse_args(argv)

    engine = get_engine()
    # Only reads: on a database the engine hasn't migrated yet, say so.
    if "feedback" not in inspect(engine).get_table_names():
        print("No feedback table yet: start the engine once (it runs the migrations).")
        return 1
    since = time.time() - args.days * 86400 if args.days > 0 else 0.0
    entries = FeedbackStore(engine).recent(limit=args.limit, since=since)
    if not entries:
        print("No feedback yet.")
        return 0
    print("\n\n".join(describe(e) for e in entries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
