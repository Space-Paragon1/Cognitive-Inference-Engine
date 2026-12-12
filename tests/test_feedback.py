"""
Help and feedback: what a student sends is kept with their account, limited to
5 an hour, exported and deleted with the account, and readable with
scripts/feedback.py (with their email only when they asked for a reply).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from engine.db.connection import feedback_table, metadata
from engine.db.erase import delete_account
from engine.db.export import export_head
from engine.db.feedback import MAX_MESSAGE, FeedbackStore
from tests.conftest import make_user_token

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic" / "versions" / "009_feedback.py"
SCRIPT = ROOT / "scripts" / "feedback.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bearer(app, email: str) -> dict:
    return {"Authorization": f"Bearer {make_user_token(app, email)}"}


# ── The store ───────────────────────────────────────────────────────────────

class TestStore:
    def _store(self):
        engine = create_engine("sqlite:///:memory:")
        metadata.create_all(engine)
        return engine, FeedbackStore(engine)

    def test_newest_first_with_an_email_only_when_a_reply_is_wanted(self):
        engine, store = self._store()
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO users (id, email, hashed_password, created_at) "
                "VALUES (1, 'fb-store@example.com', 'x', 0)"
            )
        store.add(1, "idea", "Dark mode for the widget", False, "web", 100.0)
        store.add(1, "problem", "Timer froze", True, "android", 200.0)
        first, second = store.recent()
        assert (first.kind, first.client) == ("problem", "android")
        assert first.reply_to == "fb-store@example.com"
        assert (second.kind, second.reply_to) == ("idea", None)
        assert [e.kind for e in store.recent(since=150.0)] == ["problem"]
        assert len(store.recent(limit=1)) == 1

    def test_refuses_an_unknown_kind_and_trims_long_messages(self):
        _, store = self._store()
        with pytest.raises(ValueError):
            store.add(1, "rant", "x", False, None, 1.0)
        store.add(1, "other", "x" * (MAX_MESSAGE + 50), False, None, 1.0)
        assert len(store.recent()[0].message) == MAX_MESSAGE


class TestMigration:
    def test_creates_the_table_and_can_run_twice_or_be_undone(self):
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        mod = _load(MIGRATION, "migration_009")
        assert (mod.revision, mod.down_revision) == ("009", "008")
        engine = create_engine("sqlite:///:memory:")

        def run(step):
            with engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):
                    step()

        run(mod.upgrade)
        run(mod.upgrade)
        columns = {c["name"] for c in inspect(engine).get_columns("feedback")}
        assert columns == {c.name for c in feedback_table.columns}
        run(mod.downgrade)
        assert "feedback" not in inspect(engine).get_table_names()


# ── API ─────────────────────────────────────────────────────────────────────

class TestSending:
    async def test_sending_feedback(self, app, client):
        headers = _bearer(app, "fb-send@example.com")
        r = await client.post(
            "/feedback",
            json={
                "kind": "problem",
                "message": "  The break chime is too loud.  ",
                "may_contact": True,
                "client": "ios",
            },
            headers=headers,
        )
        assert r.status_code == 201 and r.json()["received"] is True
        entry = next(e for e in app.state.feedback_store.recent() if e.id == r.json()["id"])
        assert entry.message == "The break chime is too loud."
        assert (entry.kind, entry.may_contact, entry.client) == ("problem", True, "ios")
        assert entry.reply_to == "fb-send@example.com"

    async def test_kind_defaults_to_other_and_no_reply(self, app, client):
        headers = _bearer(app, "fb-default@example.com")
        r = await client.post("/feedback", json={"message": "Nice app"}, headers=headers)
        entry = next(e for e in app.state.feedback_store.recent() if e.id == r.json()["id"])
        assert (entry.kind, entry.may_contact, entry.reply_to) == ("other", False, None)

    @pytest.mark.parametrize("body", [
        {"message": "   "},
        {"message": ""},
        {"message": "x" * (MAX_MESSAGE + 1)},
        {"kind": "rant", "message": "hi"},
        {"message": "hi", "client": "windows-phone"},
        {},
    ])
    async def test_refuses_what_it_cant_keep(self, app, client, body):
        r = await client.post("/feedback", json=body, headers=_bearer(app, "fb-bad@example.com"))
        assert r.status_code == 422

    async def test_needs_a_sign_in(self, client):
        r = await client.post("/feedback", json={"message": "hi"}, headers={"Authorization": ""})
        assert r.status_code == 401
        device = {"Authorization": "Bearer clr_dev_x"}
        r = await client.post("/feedback", json={"message": "hi"}, headers=device)
        assert r.status_code == 403

    async def test_five_an_hour(self, app, client):
        headers = _bearer(app, "fb-limit@example.com")
        for i in range(5):
            r = await client.post("/feedback", json={"message": f"note {i}"}, headers=headers)
            assert r.status_code == 201
        r = await client.post("/feedback", json={"message": "one more"}, headers=headers)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
        # Someone else isn't held up.
        other = _bearer(app, "fb-other@example.com")
        r = await client.post("/feedback", json={"message": "hi"}, headers=other)
        assert r.status_code == 201


class TestWithTheAccount:
    async def test_exported_and_deleted_with_the_account(self, app, client):
        email = "fb-account@example.com"
        body = {"kind": "idea", "message": "Weekly email summary"}
        r = await client.post("/feedback", json=body, headers=_bearer(app, email))
        assert r.status_code == 201
        user = app.state.users_db.get_by_email(email)
        head = export_head(app.state.db_engine, user, 0.0)
        assert [(f["kind"], f["message"], f["may_contact"]) for f in head["feedback"]] == [
            ("idea", "Weekly email summary", False)
        ]
        removed = delete_account(app.state.db_engine, user.id)
        assert removed["feedback"] == 1
        assert all(e.user_id != user.id for e in app.state.feedback_store.recent(limit=1000))


class TestScript:
    def test_prints_feedback_with_an_email_only_for_replies(self, tmp_path, monkeypatch, capsys):
        script = _load(SCRIPT, "feedback_script")
        engine = create_engine(f"sqlite:///{tmp_path / 'fb.db'}")
        metadata.create_all(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO users (id, email, hashed_password, created_at) VALUES "
                "(1, 'fb-reply@example.com', 'x', 0), (2, 'fb-quiet@example.com', 'x', 0)"
            )
        store = FeedbackStore(engine)
        store.add(1, "problem", "Sync stopped\nafter an update", True, "android", 1_800_000_000.0)
        store.add(2, "idea", "More themes", False, "web", 1_800_000_100.0)
        monkeypatch.setattr(script, "get_engine", lambda: engine)
        assert script.main([]) == 0
        out = capsys.readouterr().out
        assert "Problem" in out and "reply to fb-reply@example.com" in out
        assert "    Sync stopped\n    after an update" in out
        assert "fb-quiet@example.com" not in out and "no reply wanted" in out
        assert out.index("More themes") < out.index("Sync stopped")

    def test_says_so_before_the_table_exists(self, tmp_path, monkeypatch, capsys):
        script = _load(SCRIPT, "feedback_script_empty")
        engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
        monkeypatch.setattr(script, "get_engine", lambda: engine)
        assert script.main([]) == 1
        assert "No feedback table yet" in capsys.readouterr().out
