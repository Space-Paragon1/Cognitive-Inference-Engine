"""The API docs keep up with the engine: docs/api.md and the published openapi.json."""

import re
from pathlib import Path

from scripts.export_openapi import OUT, render, spec

ROOT = Path(__file__).resolve().parent.parent


def test_every_route_is_in_docs_api_md():
    doc = (ROOT / "docs/api.md").read_text()
    missing = []
    for path, operations in spec()["paths"].items():
        written = re.sub(r"\{[^}]+\}", "{id}", path)
        if f"`{path}" not in doc and f"`{written}" not in doc and f"{path}`" not in doc:
            missing.extend(f"{m.upper()} {path}" for m in operations)
    assert missing == [], f"Add these to docs/api.md: {missing}"


def test_every_route_says_what_it_does():
    bare = [
        f"{m.upper()} {path}"
        for path, operations in spec()["paths"].items()
        for m, op in operations.items()
        if not op.get("description")
    ]
    assert bare == [], f"Give these a docstring: {bare}"


def test_the_published_description_is_current():
    assert OUT.read_text() == render(spec()), "Run: python scripts/export_openapi.py"


def test_it_points_at_the_hosted_engine():
    doc = spec()
    assert doc["servers"][0]["url"].startswith("https://")
    assert doc["info"]["version"]
