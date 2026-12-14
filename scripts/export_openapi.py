"""
The engine's API description, for the interactive API docs the web app publishes.

    python scripts/export_openapi.py           # writes frontend/public/api-docs/openapi.json
    python scripts/export_openapi.py --check   # fails if that file is out of date (CI)

The hosted engine doesn't serve its own /docs pages (engine/api/app.py), so the
web app carries this file and shows it at /api-docs/, where "Try it" sends real
requests to the hosted engine.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "frontend/public/api-docs/openapi.json"
ENGINE = "https://cognitive-inference-engine-production.up.railway.app"


def spec() -> dict:
    sys.path.insert(0, str(ROOT))
    from engine.api.app import create_app

    doc = create_app().openapi()
    doc["servers"] = [{"url": ENGINE, "description": "The hosted engine"}]
    doc["info"]["description"] = (
        "CLR's engine: telemetry in, load and directives out. Most routes need a "
        "sign-in: POST /auth/login gives an access token, sent as "
        "`Authorization: Bearer <token>`. The live state also streams over the "
        'WebSocket at /state/ws, whose first message must be {"type": "auth", '
        '"token": "<token>"}; it isn\'t listed here.'
    )
    return doc


def render(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)
    text = render(spec())
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print(
                f"{OUT.relative_to(ROOT)} is out of date: run python scripts/export_openapi.py",
                file=sys.stderr,
            )
            return 1
        print(f"{OUT.relative_to(ROOT)} matches the engine.")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
