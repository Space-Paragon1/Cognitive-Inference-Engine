"""
"Export my data": GET /auth/me/export (everything, as JSON) and
GET /auth/me/export/timeline.csv. Everything CLR stores about the student,
none of its secrets, and nobody else's data.
"""

from __future__ import annotations

import csv
import io
import json

import pytest
from sqlalchemy import create_engine, insert

from engine.auth.ratelimit import RateLimiter
from engine.db import export as export_mod
from engine.db.connection import (
    directive_pauses_table,
    metadata,
    tasks_table,
    timeline_table,
    timer_sessions_table,
    user_settings_table,
)
from engine.db.export import export_head, export_json, export_timeline_csv
from engine.db.users import UsersDB

from .conftest import make_user_token

T0 = 1_800_000_000.0


def _fill(db, uid: int, tag: str, ticks: int = 3) -> None:
    """One of everything for a student, marked with tag."""
    with db.begin() as conn:
        conn.execute(insert(user_settings_table).values(
            user_id=uid, settings_json=json.dumps({"dnd_enabled": True, "short_break_min": 7}),
            updated_at=T0,
        ))
        conn.execute(insert(tasks_table), [
            dict(user_id=uid, task_id=f"{tag}-1", title=f"{tag} essay", difficulty="hard",
                 estimated_minutes=50, tags_json='["psy"]', created_at=T0, completed_at=None),
            dict(user_id=uid, task_id=f"{tag}-2", title=f"{tag} reading", difficulty="easy",
                 estimated_minutes=20, tags_json="[]", created_at=T0 + 1, completed_at=T0 + 99),
        ])
        conn.execute(insert(timer_sessions_table).values(
            user_id=uid, session_id=f"{tag}-s1", kind="focus", started_at=T0, ended_at=T0 + 1500,
            planned_minutes=25, added_minutes=0, block_tabs=True, reason="", pomodoros=0,
            passes_used=1, passes_json='{"youtube.com": 1800000300}', updated_at=T0 + 1500,
        ))
        conn.execute(insert(directive_pauses_table).values(
            user_id=uid, action_type="silence_notifications", until=T0 + 3600,
        ))
        conn.execute(insert(timeline_table), [
            dict(timestamp=T0 + 2 * i, source="engine", event_type="inference_tick",
                 load_score=0.5, context="deep_focus", metadata_json="{}", user_id=uid)
            for i in range(ticks)
        ] + [dict(timestamp=T0 + 1, source="browser", event_type="tab_switch", load_score=0.6,
                  context="deep_focus", metadata_json=json.dumps({"site": f"{tag}.com"}),
                  user_id=uid)])


# ── The document ────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return engine


def _export(db, user, now=T0 + 7200):
    return json.loads("".join(export_json(db, export_head(db, user, now), user.id)))


class TestDocument:
    def test_everything_stored(self, db):
        users = UsersDB(db)
        me = users.create_user("me@uni.edu", "HASH-SECRET")
        users.mark_onboarded(me.id)
        _fill(db, me.id, "mine")
        doc = _export(db, users.get_by_id(me.id))

        assert doc["format"] == "clr-export" and doc["version"] == 1
        assert doc["exported_at"] == "2027-01-15T10:00:00Z"
        assert doc["account"]["email"] == "me@uni.edu"
        assert doc["account"]["onboarded_at"] is not None
        assert doc["settings"] == {
            "values": {"dnd_enabled": True, "short_break_min": 7}, "updated_at": T0,
        }
        assert [(t["id"], t["completed_at"]) for t in doc["tasks"]] == [
            ("mine-1", None), ("mine-2", T0 + 99),
        ]
        assert doc["tasks"][0]["tags"] == ["psy"]
        [session] = doc["timer_sessions"]
        assert session["passes"] == {"youtube.com": 1800000300} and session["block_tabs"] is True
        assert doc["directive_pauses"] == [
            {"action_type": "silence_notifications", "until": T0 + 3600},
        ]

    def test_the_timeline_oldest_first_with_its_site(self, db):
        users = UsersDB(db)
        me = users.create_user("tl@uni.edu", "h")
        _fill(db, me.id, "mine", ticks=3)
        doc = _export(db, me)
        assert doc["timeline_count"] == len(doc["timeline"]) == 4
        assert [e["timestamp"] for e in doc["timeline"]] == [T0, T0 + 1, T0 + 2, T0 + 4]
        assert doc["timeline"][1]["metadata"] == {"site": "mine.com"}

    def test_a_new_account(self, db):
        users = UsersDB(db)
        me = users.create_user("new@uni.edu", "h")
        doc = _export(db, me)
        assert doc["settings"] is None and doc["tasks"] == [] and doc["timeline"] == []
        assert doc["timeline_count"] == 0

    def test_only_this_students_data(self, db):
        users = UsersDB(db)
        me, other = users.create_user("a@uni.edu", "h"), users.create_user("b@uni.edu", "h")
        _fill(db, me.id, "mine")
        _fill(db, other.id, "theirs")
        text = json.dumps(_export(db, me))
        assert "theirs" not in text and "b@uni.edu" not in text

    def test_no_password_hash(self, db):
        users = UsersDB(db)
        me = users.create_user("hash@uni.edu", "HASH-SECRET")
        users.create_reset_token(me.id)
        doc = _export(db, me)
        assert "HASH-SECRET" not in json.dumps(doc)
        assert [set(r) for r in doc["password_reset_links"]] == [{"expires_at", "used"}]

    def test_many_batches(self, db, monkeypatch):
        monkeypatch.setattr(export_mod, "BATCH", 3)
        users = UsersDB(db)
        me = users.create_user("big@uni.edu", "h")
        _fill(db, me.id, "mine", ticks=10)
        pieces = list(export_json(db, export_head(db, me, T0), me.id))
        assert len(pieces) == 2 + 4                      # head, 11 rows in 4 batches, close
        doc = json.loads("".join(pieces))
        assert len(doc["timeline"]) == 11
        assert doc["timeline"] == sorted(doc["timeline"], key=lambda e: e["timestamp"])


class TestCsv:
    def test_one_row_per_reading_or_event(self, db):
        users = UsersDB(db)
        me = users.create_user("csv@uni.edu", "h")
        _fill(db, me.id, "mine", ticks=2)
        rows = list(csv.reader(io.StringIO("".join(export_timeline_csv(db, me.id)))))
        assert rows[0] == export_mod.CSV_COLUMNS
        assert len(rows) == 1 + 3
        assert rows[1][:6] == [
            str(T0), "2027-01-15T08:00:00Z", "engine", "inference_tick", "0.5000", "deep_focus",
        ]
        assert rows[2][2:] == ["browser", "tab_switch", "0.6000", "deep_focus", "mine.com", ""]

    def test_a_name_a_spreadsheet_would_run_is_quoted(self, db):
        users = UsersDB(db)
        me = users.create_user("formula@uni.edu", "h")
        with db.begin() as conn:
            conn.execute(insert(timeline_table).values(
                timestamp=T0, source="desktop", event_type="window_change", load_score=0.4,
                context="shallow_work", metadata_json=json.dumps({"app": "=HYPERLINK(1)"}),
                user_id=me.id,
            ))
        rows = list(csv.reader(io.StringIO("".join(export_timeline_csv(db, me.id)))))
        assert rows[1][-1] == "'=HYPERLINK(1)"


# ── API ─────────────────────────────────────────────────────────────────────

class TestApi:
    async def test_download_everything(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'export@example.com')}"}
        uid = app.state.users_db.get_by_email("export@example.com").id
        _fill(app.state.db_engine, uid, "exp")
        r = await client.get("/auth/me/export", headers=me)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/json")
        assert r.headers["content-disposition"].startswith('attachment; filename="clr-export-')
        assert r.headers["cache-control"] == "no-store"
        doc = r.json()
        assert doc["account"]["email"] == "export@example.com"
        assert len(doc["tasks"]) == 2 and doc["timeline_count"] == 4

    async def test_paired_devices_are_listed_without_their_tokens(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'export-dev@example.com')}"}
        code = (await client.post("/devices/pairing-code", headers=me)).json()["code"]
        claim = {"code": code, "name": "Lab Mac", "kind": "desktop"}
        token = (await client.post("/devices/claim", json=claim)).json()["device_token"]
        r = await client.get("/auth/me/export", headers=me)
        doc = r.json()
        assert [(d["name"], d["kind"], d["revoked"]) for d in doc["devices"]] == [
            ("Lab Mac", "desktop", False),
        ]
        assert [c["used"] for c in doc["pairing_codes"]] == [True]
        assert token not in r.text and code not in r.text

    async def test_the_timeline_as_csv(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'export-csv@example.com')}"}
        uid = app.state.users_db.get_by_email("export-csv@example.com").id
        _fill(app.state.db_engine, uid, "csvapi")
        r = await client.get("/auth/me/export/timeline.csv", headers=me)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert 'filename="clr-timeline-' in r.headers["content-disposition"]
        assert r.text.count("\n") == 1 + 4 and "csvapi.com" in r.text

    async def test_needs_a_signed_in_student(self, client):
        for path in ("/auth/me/export", "/auth/me/export/timeline.csv"):
            r = await client.get(path, headers={"Authorization": ""})
            assert r.status_code == 401

    async def test_a_paired_device_cannot_export(self, app, client):
        me = {"Authorization": f"Bearer {make_user_token(app, 'export-nodev@example.com')}"}
        code = (await client.post("/devices/pairing-code", headers=me)).json()["code"]
        claim = {"code": code, "name": "Mac", "kind": "desktop"}
        r = await client.post("/devices/claim", json=claim)
        device = {"Authorization": f"Bearer {r.json()['device_token']}"}
        assert (await client.get("/auth/me/export", headers=device)).status_code == 403

    async def test_at_most_so_many_an_hour(self, app, client, monkeypatch):
        monkeypatch.setitem(app.state.rate_limiters, "export_user", RateLimiter(2, 3600))
        me = {"Authorization": f"Bearer {make_user_token(app, 'export-limit@example.com')}"}
        assert (await client.get("/auth/me/export", headers=me)).status_code == 200
        assert (await client.get("/auth/me/export/timeline.csv", headers=me)).status_code == 200
        r = await client.get("/auth/me/export", headers=me)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        other = {"Authorization": f"Bearer {make_user_token(app, 'export-other@example.com')}"}
        assert (await client.get("/auth/me/export", headers=other)).status_code == 200
