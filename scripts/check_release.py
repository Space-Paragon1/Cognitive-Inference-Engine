"""
One version for CLR's engine and apps, and a changelog entry for it.

    python scripts/check_release.py                  # do the versions agree?
    python scripts/check_release.py --tag v0.4.0     # ...and match this tag?
    python scripts/check_release.py --notes          # print this version's changelog

The version lives in five places, which must agree: pyproject.toml, the
engine's VERSION (engine/api/app.py, shown on /health), frontend/package.json
and its lock file (the Android app's versionName comes from there), and the
iOS app's MARKETING_VERSION. CHANGELOG.md needs a "## [x.y.z] - YYYY-MM-DD"
section for it. CI runs the first form on every push; the release workflow
runs the second and third when a v* tag is pushed.

The browser extension, LMS connector and VS Code extension have their own
versions, set by each store's rules.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def versions(root: Path = ROOT) -> dict[str, list[str]]:
    """Every place the version is written, and what each says."""
    found: dict[str, list[str]] = {}
    pyproject = (root / "pyproject.toml").read_text()
    found["pyproject.toml"] = re.findall(r'(?m)^version = "([^"]+)"', pyproject)[:1]
    app = (root / "engine/api/app.py").read_text()
    found["engine/api/app.py VERSION"] = re.findall(r'(?m)^VERSION = "([^"]+)"', app)
    pkg = json.loads((root / "frontend/package.json").read_text())
    found["frontend/package.json"] = [pkg["version"]]
    lock = json.loads((root / "frontend/package-lock.json").read_text())
    found["frontend/package-lock.json"] = [lock["version"], lock["packages"][""]["version"]]
    pbx = (root / "frontend/ios/App/App.xcodeproj/project.pbxproj").read_text()
    found["iOS MARKETING_VERSION"] = re.findall(r"MARKETING_VERSION = ([^;]+);", pbx)
    return found


def changelog_section(version: str, root: Path = ROOT) -> Optional[str]:
    """The text under "## [version] - date", up to the next version's heading."""
    text = (root / "CHANGELOG.md").read_text()
    m = re.search(
        rf"(?ms)^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\n(.*?)(?=^## \[|\Z)", text
    )
    return m.group(1).strip() if m else None


def problems(tag: Optional[str] = None, root: Path = ROOT) -> tuple[Optional[str], list[str]]:
    found = versions(root)
    errors = []
    for where, values in found.items():
        if not values:
            errors.append(f"No version found in {where}")
    every = {v for values in found.values() for v in values}
    if len(every) != 1:
        listed = "; ".join(f"{w}: {', '.join(v) or 'none'}" for w, v in found.items())
        return None, errors + [f"The versions disagree: {listed}"]
    [version] = every
    if not _SEMVER.match(version):
        errors.append(f"{version} isn't a version like 1.2.3")
    if changelog_section(version, root) is None:
        errors.append(f'CHANGELOG.md has no "## [{version}] - YYYY-MM-DD" section')
    if tag is not None and tag != f"v{version}":
        errors.append(f"The tag {tag} doesn't match the version {version} (expected v{version})")
    return version, errors


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tag", help="the release tag, e.g. v0.4.0")
    parser.add_argument("--notes", action="store_true", help="print the changelog section")
    args = parser.parse_args(argv)
    version, errors = problems(args.tag)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if errors:
        return 1
    if args.notes:
        print(changelog_section(version))
    else:
        print(f"CLR {version}: the versions agree and CHANGELOG.md has its entry.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
