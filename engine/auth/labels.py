"""
A short name for where a student signed in, like "Chrome on macOS" or "CLR app
on Android", so Settings can list their sign-ins. Only this name is kept: not
the browser's full User-Agent, and not the address.
"""

from __future__ import annotations

from typing import Optional

_APPS = {"android": "CLR app on Android", "ios": "CLR app on iPhone or iPad"}

# Checked in order: Edge and Opera also say "Chrome", Chrome also says "Safari".
_BROWSERS = (
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)

_SYSTEMS = (
    ("Android", "Android"),
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("CrOS", "ChromeOS"),
    ("Mac OS X", "macOS"),
    ("Macintosh", "macOS"),
    ("Windows", "Windows"),
    ("Linux", "Linux"),
)


def sign_in_label(user_agent: Optional[str], client: Optional[str] = None) -> str:
    if client in _APPS:
        return _APPS[client]
    ua = user_agent or ""
    browser = next((name for mark, name in _BROWSERS if mark in ua), None)
    system = next((name for mark, name in _SYSTEMS if mark in ua), None)
    if browser and system:
        return f"{browser} on {system}"
    if browser or system:
        return f"A browser on {system}" if system else browser
    return "Unknown device"
