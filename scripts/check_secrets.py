"""
Look for secrets in the repository: API keys, tokens, private keys, database
URLs with passwords, signing passwords and key files. Prints where, never what.

    python scripts/check_secrets.py            # the files git tracks
    python scripts/check_secrets.py --history  # every commit, on every branch

Exit status 1 if anything is found. tests/test_security.py runs the first
form on every push.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

ROOT = Path(__file__).resolve().parents[1]

PATTERNS: Dict[str, re.Pattern] = {
    name: re.compile(pattern)
    for name, pattern in {
        "Resend API key": r"\bre_[A-Za-z0-9]{16,}_[A-Za-z0-9]{8,}",
        "AWS access key": r"\bAKIA[0-9A-Z]{16}\b",
        "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{30,}",
        "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        "Slack token": r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
        "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}\b",
        "Stripe live key": r"\b[sr]k_live_[A-Za-z0-9]{16,}",
        "database URL with a password": (
            r"postgres(?:ql)?(?:\+\w+)?://[^:\s/]+:(?!password@|p@)[^@\s]{6,}@"
            r"(?!h/|host\b|localhost\b)[A-Za-z0-9.\-]+"
        ),
        "JWT secret": r"CLR_JWT_SECRET\s*=\s*['\"]?(?!replace-this|dev-secret)[A-Za-z0-9]{20,}",
        "Postmark token": r"POSTMARK_SERVER_TOKEN\s*=\s*['\"]?[0-9a-f]{8}-[0-9a-f]{4}-",
        # Gradle: storePassword "…" or = "…", but not one read from a file, the
        # environment or a function call (signingValue('CLR_…', 'storePassword')).
        "signing password": (
            r"\b(storePassword|keyPassword)\s*[=:]?\s*['\"]?"
            r"(?!\$|System|keystoreProperties|project\.|findProperty|[A-Za-z_]\w*\s*\()"
            r"[^\s'\"]{6,}"
        ),
        "a signed-in token (JWT)": (
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
        ),
    }.items()
}

# Files that are secrets by their name alone.
SECRET_FILES = re.compile(
    r"(^|/)(\.env(\.(?!example$)[\w.-]+)?|[^/]+\.(jks|keystore|pem|p12)|keystore\.properties"
    r"|google-services\.json|GoogleService-Info\.plist)$"
)

# Dependencies, and this file (its own patterns would match themselves).
SKIP = re.compile(r"(^|/)(node_modules|package-lock\.json$)|^scripts/check_secrets\.py$")


def find(lines: Iterable[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """(kind, path) for each (path, line) that looks like a secret; each pair once."""
    found: List[Tuple[str, str]] = []
    for path, line in lines:
        if SKIP.search(path):
            continue
        for name, pattern in PATTERNS.items():
            if pattern.search(line) and (name, path) not in found:
                found.append((name, path))
    return found


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, errors="replace", check=True
    ).stdout


def tracked() -> List[Tuple[str, str]]:
    found = [("secret file", p) for p in _git("ls-files").splitlines() if SECRET_FILES.search(p)]
    lines = []
    for row in _git("grep", "-n", "-I", "-E", ".").splitlines():
        path, _, rest = row.partition(":")
        lines.append((path, rest.partition(":")[2]))
    return found + find(lines)


def history() -> List[Tuple[str, str]]:
    added = _git("log", "--all", "--diff-filter=A", "--name-only", "--format=")
    found = sorted({("secret file", p) for p in added.splitlines() if SECRET_FILES.search(p)})
    lines, path = [], ""
    for row in _git("log", "--all", "-p", "--no-color", "-U0").splitlines():
        if row.startswith("+++ b/"):
            path = row[6:]
        elif row.startswith("+") and not row.startswith("+++"):
            lines.append((path, row[1:]))
    return found + find(lines)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--history", action="store_true", help="every commit, not just the files")
    args = parser.parse_args(argv)
    found = history() if args.history else tracked()
    for kind, path in found:
        print(f"{kind}: {path}")
    print("No secrets found." if not found else f"{len(found)} possible secret(s): remove them, "
          "rotate them, and add the file to .gitignore.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
