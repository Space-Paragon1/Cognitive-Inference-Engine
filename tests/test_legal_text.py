"""
The privacy policy (frontend/src/components/Legal/PrivacyPolicy.tsx) states
how long CLR keeps things and what the event log stores. These tests fail when
the engine changes and the policy doesn't, so the text stays true.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from engine.auth.ratelimit import default_limiters
from engine.auth.service import EMAIL_LINK_HOURS
from engine.config import Config
from engine.db.devices import PAIRING_CODE_TTL_S
from engine.db.erase import USER_TABLES
from engine.db.users import UsersDB
from engine.telemetry import event_log

POLICY = (
    Path(__file__).resolve().parents[1]
    / "frontend" / "src" / "components" / "Legal" / "PrivacyPolicy.tsx"
)


def _text() -> str:
    # Join the JSX lines into prose, so a phrase split over two lines still matches.
    return re.sub(r"\s+", " ", POLICY.read_text())


def test_retention_matches_the_engine():
    config, text = Config(), _text()
    assert f"Site and app names from your sources: {config.source_events_keep_days} days." in text
    assert f"for {config.timeline_downsample_after_days} days, then one a minute" in text
    assert config.load_history_keep_days == 365
    assert "then one a minute, for 1 year." in text
    assert f"Every {config.inference_interval_ms // 1000} seconds while you're using CLR" in text
    assert f"A sign-in: until you sign out there, or {config.sign_in_days} days after" in text
    # Feedback has no shorter rule, so it falls under "Everything else".
    assert "<h3>Feedback you send</h3>" in POLICY.read_text()
    assert "Everything else: until you delete it or your account." in text


def test_link_and_code_lifetimes_match():
    reset_s = inspect.signature(UsersDB.create_reset_token).parameters["ttl_seconds"].default
    assert reset_s == 3600 and "Password-reset links work for 1 hour" in _text()
    assert f"email confirmation links for {EMAIL_LINK_HOURS} hours" in _text()
    assert f"pairing codes for {PAIRING_CODE_TTL_S // 60} minutes" in _text()


def test_attempt_limits_are_held_for_at_most_an_hour():
    longest = max(limiter.window_s for limiter in default_limiters().values())
    assert longest <= 3600 and "in memory for up to an hour" in _text()


def test_the_event_log_keeps_only_a_site_or_app_name():
    # The policy says only the site or app name is kept: no addresses or titles.
    source = inspect.getsource(event_log.log_metadata)
    assert set(re.findall(r'return \{"(\w+)"', source)) == {"site", "app"}


def test_everything_the_policy_lists_is_what_deletion_removes():
    # "What CLR collects" covers each table that holds a student's rows.
    names = {t.name for t in USER_TABLES}
    assert names == {
        "timeline", "tasks", "timer_sessions", "directive_pauses", "user_settings",
        "device_tokens", "pairing_codes", "password_reset_tokens", "sign_ins", "feedback",
        "check_ins", "push_tokens", "reflection_feedback", "site_blocks",
    }, "a new table holds student data: describe it in the privacy policy"
