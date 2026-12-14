"""
Is CLR up? Checks the hosted engine and web app, the way a student would reach them.

    python scripts/uptime_check.py                 # the production addresses
    python scripts/uptime_check.py --engine URL --web URL
    python scripts/uptime_check.py --markdown      # the report as a Markdown table

Exits 1 if anything is down, or if the engine has had too many errors in the
last hour (engine/api/errors.py). The "Uptime" workflow runs this every 15
minutes and opens a GitHub issue when it fails, then closes it once CLR is
back. Each check is tried three times before it counts as down, so one slow
answer doesn't raise an alarm.

Standard library only, so it runs anywhere Python does.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

ENGINE = "https://cognitive-inference-engine-production.up.railway.app"
WEB = "https://pretty-grace-production-e75e9439.up.railway.app"

# More engine errors than this in an hour raise the alarm; the apps' crash
# reports are shown but don't, since any visitor could send them.
MAX_ENGINE_ERRORS = 5
TRIES = 3
TIMEOUT_S = 15


@dataclass
class Answer:
    status: int
    body: str
    seconds: float


@dataclass
class Result:
    name: str
    url: str
    ok: bool
    detail: str


Fetch = Callable[[str], Answer]


def fetch(url: str) -> Answer:
    req = urllib.request.Request(url, headers={"User-Agent": "clr-uptime-check"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            body = r.read(200_000).decode("utf-8", "replace")
            return Answer(r.status, body, time.monotonic() - start)
    except urllib.error.HTTPError as e:
        return Answer(e.code, "", time.monotonic() - start)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return Answer(0, str(e), time.monotonic() - start)


def check_engine(answer: Answer) -> tuple[bool, str]:
    if answer.status != 200:
        return False, f"answered {answer.status or 'nothing'}"
    try:
        health = json.loads(answer.body)
    except ValueError:
        return False, "answered something that isn't JSON"
    if health.get("status") != "ok":
        return False, f"says it is {health.get('status')!r}"
    errors = health.get("errors_last_hour") or {}
    engine_errors = int(errors.get("engine", 0))
    detail = (
        f"version {health.get('version')}, commit {health.get('commit') or 'unknown'}, "
        f"{engine_errors} engine and {int(errors.get('apps', 0))} app errors in the last hour"
    )
    if engine_errors > MAX_ENGINE_ERRORS:
        return False, f"too many errors: {detail}"
    return True, detail


def check_web_health(answer: Answer) -> tuple[bool, str]:
    if answer.status == 200 and answer.body.strip() == "ok":
        return True, "ok"
    return False, f"answered {answer.status or 'nothing'}"


def check_web_page(answer: Answer) -> tuple[bool, str]:
    if answer.status != 200:
        return False, f"answered {answer.status or 'nothing'}"
    if 'id="root"' not in answer.body:
        return False, "answered a page that isn't the app"
    return True, "the app's page"


def check_download(answer: Answer) -> tuple[bool, str]:
    if answer.status == 200 and "clr-desktop-agent" in answer.body:
        return True, "the desktop agent"
    return False, f"answered {answer.status or 'nothing'}"


def checks(engine: str, web: str) -> list[tuple[str, str, Callable[[Answer], tuple[bool, str]]]]:
    return [
        ("Engine", f"{engine}/health", check_engine),
        ("Web app server", f"{web}/health", check_web_health),
        ("Web app", f"{web}/", check_web_page),
        ("Desktop agent download", f"{web}/downloads/clr-desktop-agent.py", check_download),
    ]


def run(
    engine: str = ENGINE,
    web: str = WEB,
    get: Optional[Fetch] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Result]:
    get = get or fetch
    results = []
    for name, url, judge in checks(engine.rstrip("/"), web.rstrip("/")):
        detail = ""
        for attempt in range(TRIES):
            answer = get(url)
            ok, detail = judge(answer)
            if ok:
                detail = f"{detail} ({answer.seconds:.1f}s)"
                break
            if attempt < TRIES - 1:
                sleep(10)
        results.append(Result(name, url, ok, detail))
    return results


def markdown(results: list[Result]) -> str:
    lines = ["| Check | Up | Detail |", "|---|---|---|"]
    for r in results:
        lines.append(f"| [{r.name}]({r.url}) | {'yes' if r.ok else '**no**'} | {r.detail} |")
    return "\n".join(lines) + "\n"


def sleep(seconds: float) -> None:
    time.sleep(seconds)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--engine", default=ENGINE, help="the engine's address")
    parser.add_argument("--web", default=WEB, help="the web app's address")
    parser.add_argument("--markdown", action="store_true", help="print a Markdown table")
    args = parser.parse_args(argv)
    results = run(args.engine, args.web, sleep=sleep)
    if args.markdown:
        print(markdown(results), end="")
    else:
        for r in results:
            print(f"{'up  ' if r.ok else 'DOWN'}  {r.name}: {r.detail}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
