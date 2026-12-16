"""
Load test: many students at once against a local engine.

    # 1. Start an engine of its own (never the live one), e.g.
    CLR_DATA_DIR=/tmp/clr-load CLR_API_PORT=8790 python -m engine.main
    # 2. Make the students in its database and run them for 3 minutes
    python scripts/load_test.py --data-dir /tmp/clr-load --url http://127.0.0.1:8790 \\
        --students 200 --minutes 3

Each student is what CLR sees from a real one: the browser extension sends a
batch of events every 5 seconds and asks about focus mode every 3 seconds (with
its device token), and for half of them the app is open: the live WebSocket
(/state/ws, a state every 2 seconds), the Now screen's reads when it opens, and one visit
to Insights (daily and hourly stats, sessions, the weekly reflection).

It prints each request's latency (median, 95th and 99th percentile), errors,
how far apart the WebSocket's states arrived, and the engine's own tick rounds
from /health. Only runs against 127.0.0.1 or localhost. The students are made
straight in the database (no sign-up rate limits); --data-dir must be the
engine's CLR_DATA_DIR. Results for this machine are in docs/load-test.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASSWORD_HASH_FOR = "load-test-only"


@dataclass
class Student:
    email: str
    access: str
    device: str


@dataclass
class Results:
    latency: Dict[str, List[float]] = field(default_factory=lambda: defaultdict(list))
    errors: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    ws_gaps: List[float] = field(default_factory=list)
    ws_errors: int = 0
    ws_why: Dict[str, int] = field(default_factory=lambda: defaultdict(int))


def make_students(data_dir: str, n: int) -> List[Student]:
    """Accounts, sign-ins and paired browser extensions, straight in the engine's database."""
    os.environ["CLR_DATA_DIR"] = data_dir
    from engine.auth.service import create_access_token, hash_password
    from engine.config import config
    from engine.db.connection import get_engine, init_db
    from engine.db.devices import DevicesDB
    from engine.db.sign_ins import SignInsDB
    from engine.db.users import UsersDB

    db = get_engine(config.data_dir / config.timeline_db)
    init_db(db)
    users, sign_ins, devices = UsersDB(db), SignInsDB(db), DevicesDB(db)
    hashed = hash_password(PASSWORD_HASH_FOR)  # one hash for all: it's slow on purpose
    out = []
    for i in range(n):
        email = f"load{i:04d}@example.test"
        user = users.get_by_email(email) or users.create_user(email, hashed)
        sign_in = sign_ins.create(user.id, "Load test").sign_in
        code, _ = devices.create_pairing_code(user.id)
        _, token = devices.claim_pairing_code(code, "Load test", "browser")
        out.append(Student(email, create_access_token(user.id, sign_in.id), token))
    return out


def batch(now: float) -> list:
    """About 5 seconds of browsing: some tab switches, scrolls and navigation."""
    events = []
    for _ in range(random.randint(4, 20)):
        kind = random.choice(["TAB_SWITCH", "PAGE_SCROLL", "PAGE_SCROLL", "NAVIGATION"])
        data = {
            "TAB_SWITCH": {"fromUrl": "https://a.example.org", "toUrl": "https://arxiv.org/abs/1"},
            "PAGE_SCROLL": {"deltaY": random.randint(-400, 400), "velocity": random.random() * 900},
            "NAVIGATION": {"url": "https://en.wikipedia.org/wiki/Cache"},
        }[kind]
        events.append(
            {
                "source": "browser",
                "type": kind,
                "timestamp": now - random.random() * 5,
                "data": data,
            }
        )
    return events


async def timed(results: Results, name: str, call) -> Optional[object]:
    started = time.perf_counter()
    try:
        res = await call
    except Exception:
        results.errors[name] += 1
        return None
    results.latency[name].append((time.perf_counter() - started) * 1000)
    if res.status_code >= 400:
        results.errors[f"{name} {res.status_code}"] += 1
    return res


async def extension(client, s: Student, results: Results, until: float) -> None:
    auth = {"Authorization": f"Bearer {s.device}"}
    next_batch = next_focus = time.time() + random.random() * 5
    while time.time() < until:
        now = time.time()
        if now >= next_batch:
            next_batch = now + 5
            await timed(
                results,
                "POST /telemetry/batch",
                client.post("/telemetry/batch", json=batch(now), headers=auth),
            )
        if now >= next_focus:
            next_focus = now + 3
            await timed(results, "GET /actions/focus", client.get("/actions/focus", headers=auth))
        await asyncio.sleep(max(0.05, min(next_batch, next_focus) - time.time()))


async def app(client, ws_url: str, s: Student, results: Results, until: float) -> None:
    import websockets

    auth = {"Authorization": f"Bearer {s.access}"}
    await asyncio.sleep(random.random() * 10)
    for path in (
        "/state",
        "/actions/tasks",
        "/timeline/load-history",
        "/actions/directives",
        "/timeline/baseline",
    ):
        await timed(results, f"GET {path}", client.get(path, headers=auth))
    insights_at = time.time() + random.random() * max(1.0, until - time.time() - 10)
    try:
        async with websockets.connect(ws_url, open_timeout=10) as ws:
            await ws.send(json.dumps({"type": "auth", "token": s.access}))
            last = None
            while time.time() < until:
                try:
                    await asyncio.wait_for(ws.recv(), timeout=1.0)
                    now = time.monotonic()
                    if last is not None:
                        results.ws_gaps.append(now - last)
                    last = now
                except asyncio.TimeoutError:
                    pass
                if insights_at and time.time() >= insights_at:
                    insights_at = 0
                    asyncio.create_task(insights(client, auth, results))
    except Exception as e:
        results.ws_errors += 1
        results.ws_why[f"{type(e).__name__}: {str(e)[:80]}"] += 1


async def insights(client, auth: dict, results: Results) -> None:
    now = time.time()
    week = {"since": now - 7 * 86400, "until": now, "tz": "UTC"}
    await asyncio.gather(
        timed(
            results,
            "GET /timeline/stats/daily",
            client.get("/timeline/stats/daily", params=week, headers=auth),
        ),
        timed(
            results,
            "GET /timeline/stats/hourly",
            client.get("/timeline/stats/hourly", params=week, headers=auth),
        ),
        timed(
            results,
            "GET /timeline/sessions",
            client.get("/timeline/sessions", params={"since": week["since"]}, headers=auth),
        ),
        timed(
            results,
            "GET /insights/reflection",
            client.get("/insights/reflection", params={"tz": "UTC"}, headers=auth),
        ),
    )


def pct(values: List[float], p: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))] if values else float("nan")


def report(results: Results, health: dict, students: int, minutes: float) -> str:
    lines = [
        f"{students} students for {minutes:g} min",
        "",
        "| Request | Count | Median ms | p95 ms | p99 ms | Errors |",
        "|---|---|---|---|---|---|",
    ]
    for name in sorted(results.latency):
        v = results.latency[name]
        errs = sum(n for k, n in results.errors.items() if k.startswith(name))
        cells = [f"`{name}`", len(v), f"{statistics.median(v):.0f}"]
        cells += [f"{pct(v, 0.95):.0f}", f"{pct(v, 0.99):.0f}", errs]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    other = {
        k: n
        for k, n in results.errors.items()
        if k not in results.latency and not any(k.startswith(n) for n in results.latency)
    }
    if other:
        lines.append(f"\nOther errors: {other}")
    g = results.ws_gaps
    if results.ws_why:
        lines.append(f"\nWebSocket failures: {dict(results.ws_why)}")
    if g:
        lines.append(
            f"\nWebSocket states: {len(g)} gaps, median {statistics.median(g):.2f} s, "
            f"p95 {pct(g, 0.95):.2f} s, p99 {pct(g, 0.99):.2f} s (should be 2), "
            f"{results.ws_errors} connections failed"
        )
    t = health.get("ticks", {})
    lines.append(
        f"Engine ticks: {t.get('engines')} engines, a round took {t.get('last_ms')} ms "
        f"(p95 {t.get('p95_ms')}, max {t.get('max_ms')}), "
        f"{t.get('late')} of {t.get('rounds')} rounds late"
    )
    return "\n".join(lines)


async def run(url: str, students: List[Student], minutes: float, app_share: float) -> str:
    import httpx

    until = time.time() + minutes * 60
    results = Results()
    ws_url = url.replace("http", "ws", 1) + "/state/ws"
    limits = httpx.Limits(max_connections=1000, max_keepalive_connections=1000)
    async with httpx.AsyncClient(base_url=url, timeout=30, limits=limits) as client:
        tasks = [extension(client, s, results, until) for s in students]
        tasks += [
            app(client, ws_url, s, results, until) for s in students if random.random() < app_share
        ]
        await asyncio.gather(*tasks)
        health = (await client.get("/health")).json()
    return report(results, health, len(students), minutes)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default="http://127.0.0.1:8790")
    parser.add_argument("--data-dir", required=True, help="The engine's CLR_DATA_DIR")
    parser.add_argument("--students", type=int, default=50)
    parser.add_argument("--minutes", type=float, default=2)
    parser.add_argument(
        "--app-share", type=float, default=0.5, help="Share of students with the app open"
    )
    args = parser.parse_args()
    if urlparse(args.url).hostname not in ("127.0.0.1", "localhost"):
        sys.exit("Only against a local engine: --url must be on 127.0.0.1 or localhost.")
    random.seed(7)
    print(f"Making {args.students} students…", flush=True)
    students = make_students(args.data_dir, args.students)
    print(asyncio.run(run(args.url, students, args.minutes, args.app_share)))


if __name__ == "__main__":
    main()
