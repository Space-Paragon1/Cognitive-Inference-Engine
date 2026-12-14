"""
Deadlines: tasks with a due date and a link, imported from the LMS connector.

Tasks due within a day go to the top of the queue whatever the load; importing
the same deadline again updates it without reopening a done task or undoing the
student's own changes.
"""

from __future__ import annotations

import importlib.util
import time
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, text

from engine.actions.task_queue import TaskQueueManager
from engine.db.connection import init_db
from engine.db.tasks import TaskStore
from engine.router.scheduler import DUE_SOON_SECONDS, Difficulty, Task, TaskScheduler

from .conftest import make_user_token

NOW = 1_800_000_000.0
DAY = 24 * 3600


def deadline(**fields) -> dict:
    return {
        "id": f"lms-canvas-{uuid.uuid4().hex[:10]}",
        "title": "Problem set 4",
        "due_at": time.time() + 3 * DAY,
        "url": "https://school.instructure.com/courses/1/assignments/4",
        "kind": "assignment",
        "course": "CS 201",
        **fields,
    }


async def queue(client) -> list[dict]:
    return (await client.get("/actions/tasks")).json()["tasks"]


# ── Ordering ────────────────────────────────────────────────────────────────

class TestOrder:
    def order(self, tasks, load):
        return [t.id for t in TaskScheduler().reorder(tasks, load, now=NOW)]

    def test_due_soon_goes_first_even_when_load_is_high(self):
        tasks = [
            Task(id="easy", title="Easy", difficulty=Difficulty.EASY),
            Task(id="exam", title="Exam", difficulty=Difficulty.HARD, due_at=NOW + 3600),
        ]
        assert self.order(tasks, 0.9) == ["exam", "easy"]

    def test_due_soon_tasks_are_soonest_first_and_overdue_counts(self):
        tasks = [
            Task(id="later", title="L", difficulty=Difficulty.EASY, due_at=NOW + 20 * 3600),
            Task(id="overdue", title="O", difficulty=Difficulty.HARD, due_at=NOW - 3600),
            Task(id="soon", title="S", difficulty=Difficulty.MEDIUM, due_at=NOW + 3600),
        ]
        assert self.order(tasks, 0.2) == ["overdue", "soon", "later"]

    def test_a_far_deadline_does_not_jump_the_load_order(self):
        tasks = [
            Task(id="easy", title="Easy", difficulty=Difficulty.EASY),
            Task(id="hard", title="Hard", difficulty=Difficulty.HARD, due_at=NOW + 5 * DAY),
        ]
        assert self.order(tasks, 0.9) == ["easy", "hard"]

    def test_dated_goes_before_undated_of_the_same_difficulty(self):
        tasks = [
            Task(id="plain", title="P", difficulty=Difficulty.MEDIUM),
            Task(id="dated", title="D", difficulty=Difficulty.MEDIUM, due_at=NOW + 4 * DAY),
            Task(id="sooner", title="S", difficulty=Difficulty.MEDIUM, due_at=NOW + 2 * DAY),
        ]
        assert self.order(tasks, 0.5) == ["sooner", "dated", "plain"]

    def test_the_boundary_is_one_day(self):
        tasks = [
            Task(id="plain", title="P", difficulty=Difficulty.EASY),
            Task(id="edge", title="E", difficulty=Difficulty.HARD, due_at=NOW + DUE_SOON_SECONDS),
        ]
        assert self.order(tasks, 0.9) == ["edge", "plain"]


# ── Import through the API (signed-in student) ──────────────────────────────

class TestImport:
    async def test_new_deadlines_join_the_queue(self, client):
        item = deadline(kind="quiz", course="Physics 101")
        r = await client.post("/actions/tasks/import", json={"items": [item]})
        assert r.status_code == 200
        assert r.json() == {"added": 1, "updated": 0}
        task = next(t for t in await queue(client) if t["id"] == item["id"])
        assert task["difficulty"] == "hard"
        assert task["estimated_minutes"] == 30
        assert task["tags"] == ["lms", "Physics 101"]
        assert task["due_at"] == item["due_at"]
        assert task["url"] == item["url"]

    async def test_importing_again_updates_and_keeps_the_students_changes(self, client):
        item = deadline()
        await client.post("/actions/tasks/import", json={"items": [item]})
        await client.patch(
            f"/actions/tasks/{item['id']}", json={"difficulty": "easy", "estimated_minutes": 90}
        )
        moved = {**item, "title": "Problem set 4 (extended)", "due_at": item["due_at"] + DAY}
        r = await client.post("/actions/tasks/import", json={"items": [moved]})
        assert r.json() == {"added": 0, "updated": 1}
        task = next(t for t in await queue(client) if t["id"] == item["id"])
        assert task["title"] == "Problem set 4 (extended)"
        assert task["due_at"] == item["due_at"] + DAY
        assert task["difficulty"] == "easy"
        assert task["estimated_minutes"] == 90

    async def test_a_done_deadline_stays_done(self, client):
        item = deadline()
        await client.post("/actions/tasks/import", json={"items": [item]})
        await client.post(f"/actions/tasks/{item['id']}/complete")
        r = await client.post("/actions/tasks/import", json={"items": [item]})
        assert r.json() == {"added": 0, "updated": 1}
        assert item["id"] not in [t["id"] for t in await queue(client)]
        done = (await client.get("/actions/tasks/completed")).json()["tasks"]
        assert item["id"] in [t["id"] for t in done]

    async def test_a_deleted_deadline_stays_deleted(self, client):
        item = deadline()
        await client.post("/actions/tasks/import", json={"items": [item]})
        assert (await client.delete(f"/actions/tasks/{item['id']}")).status_code == 200
        r = await client.post("/actions/tasks/import", json={"items": [item]})
        assert r.json() == {"added": 0, "updated": 0}
        assert item["id"] not in [t["id"] for t in await queue(client)]
        done = (await client.get("/actions/tasks/completed")).json()["tasks"]
        assert item["id"] not in [t["id"] for t in done]
        assert (await client.delete(f"/actions/tasks/{item['id']}")).status_code == 404
        assert (await client.post(f"/actions/tasks/{item['id']}/complete")).status_code == 404

    async def test_adding_it_by_hand_brings_it_back(self, client):
        item = deadline()
        await client.post("/actions/tasks/import", json={"items": [item]})
        await client.delete(f"/actions/tasks/{item['id']}")
        r = await client.post("/actions/tasks", json={
            "id": item["id"], "title": "Back", "difficulty": "easy",
        })
        assert r.status_code == 201
        assert item["id"] in [t["id"] for t in await queue(client)]

    async def test_the_export_lists_deadlines(self, client):
        item = deadline()
        await client.post("/actions/tasks/import", json={"items": [item]})
        exported = (await client.get("/auth/me/export")).json()
        row = next(t for t in exported["tasks"] if t["id"] == item["id"])
        assert row["due_at"] == item["due_at"]
        assert row["url"] == item["url"]
        assert row["dismissed_at"] is None

    async def test_due_today_is_on_top(self, client):
        await client.post("/actions/tasks", json={
            "id": f"t-{uuid.uuid4().hex[:8]}", "title": "Reading", "difficulty": "hard",
        })
        item = deadline(due_at=time.time() + 2 * 3600, kind="discussion")
        await client.post("/actions/tasks/import", json={"items": [item]})
        assert (await queue(client))[0]["id"] == item["id"]

    @pytest.mark.parametrize("bad", [
        {"url": "javascript:alert(1)"},
        {"url": "data:text/html,hi"},
        {"id": "canvas-1"},
        {"id": "lms-Upper"},
        {"id": "lms-" + "a" * 130},
        {"title": ""},
        {"kind": "lecture"},
    ])
    async def test_bad_items_are_refused(self, client, bad):
        r = await client.post("/actions/tasks/import", json={"items": [deadline(**bad)]})
        assert r.status_code == 422

    async def test_at_most_200_at_a_time(self, client):
        items = [deadline() for _ in range(201)]
        r = await client.post("/actions/tasks/import", json={"items": items})
        assert r.status_code == 422

    async def test_a_task_added_in_the_app_can_have_a_due_date(self, client):
        body = {"id": f"t-{uuid.uuid4().hex[:8]}", "title": "Essay", "difficulty": "medium",
                "due_at": time.time() + 5 * DAY, "url": "https://docs.example.org/essay"}
        r = await client.post("/actions/tasks", json=body)
        assert r.status_code == 201
        assert r.json()["due_at"] == body["due_at"]
        r = await client.post("/actions/tasks", json={**body, "url": "javascript:void(0)"})
        assert r.status_code == 422


# ── Who may import ─────────────────────────────────────────────────────────

@pytest_asyncio.fixture(scope="module")
async def env(app):
    async with app.router.lifespan_context(app):
        token = make_user_token(app, "deadlines@example.com")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, {"Authorization": f"Bearer {token}"}


async def paired(ac, user, kind):
    code = (await ac.post("/devices/pairing-code", headers=user)).json()["code"]
    r = await ac.post("/devices/claim", json={"code": code, "name": f"{kind} test", "kind": kind})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['device_token']}"}


class TestWhoMayImport:
    async def test_the_lms_connector_can(self, env):
        ac, user = env
        device = await paired(ac, user, "lms")
        item = deadline()
        r = await ac.post("/actions/tasks/import", json={"items": [item]}, headers=device)
        assert r.status_code == 200
        tasks = (await ac.get("/actions/tasks", headers=user)).json()["tasks"]
        assert item["id"] in [t["id"] for t in tasks]

    async def test_other_devices_cannot(self, env):
        ac, user = env
        device = await paired(ac, user, "browser")
        r = await ac.post("/actions/tasks/import", json={"items": [deadline()]}, headers=device)
        assert r.status_code == 403

    async def test_nobody_signed_out_can(self, env):
        ac, _ = env
        r = await ac.post("/actions/tasks/import", json={"items": [deadline()]})
        assert r.status_code == 401


# ── Storage ─────────────────────────────────────────────────────────────────

class TestStore:
    @pytest.fixture
    def store(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path / 'tasks.db'}")
        init_db(engine)
        return TaskStore(engine)

    def test_due_dates_and_links_survive_a_restart(self, store):
        q = TaskQueueManager(store=store, user_id=1)
        q.import_deadlines([Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM,
                                 due_at=NOW, url="https://lms.example.edu/a")])
        again = TaskQueueManager(store=store, user_id=1).all_tasks()
        assert [(t.id, t.due_at, t.url) for t in again] == [("lms-a", NOW, "https://lms.example.edu/a")]

    def test_import_in_memory_matches_the_store(self):
        q = TaskQueueManager()
        task = Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM, due_at=NOW)
        assert q.import_deadlines([task]) == (1, 0)
        q.complete_task("lms-a")
        assert q.import_deadlines([Task(id="lms-a", title="A2", difficulty=Difficulty.HARD,
                                        due_at=NOW + 1)]) == (0, 1)
        assert q.all_tasks() == []
        done = q.completed_tasks()
        assert [(t.title, t.due_at, t.difficulty) for t in done] == [
            ("A2", NOW + 1, Difficulty.MEDIUM)
        ]

    def test_deleting_an_imported_deadline_hides_it_and_others_go(self, store):
        q = TaskQueueManager(store=store, user_id=1)
        q.import_deadlines([Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM, due_at=NOW)])
        q.add_task(Task(id="mine", title="Mine", difficulty=Difficulty.EASY))
        assert q.remove_task("lms-a") and q.remove_task("mine")
        assert q.import_deadlines(
            [Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM, due_at=NOW)]
        ) == (0, 0)
        assert TaskQueueManager(store=store, user_id=1).all_tasks() == []
        with store._engine.connect() as conn:
            ids = [r[0] for r in conn.execute(text("SELECT task_id FROM tasks"))]
        assert ids == ["lms-a"]

    def test_deleting_in_memory_works_the_same(self):
        q = TaskQueueManager()
        q.import_deadlines([Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM, due_at=NOW)])
        q.remove_task("lms-a")
        assert q.import_deadlines(
            [Task(id="lms-a", title="A", difficulty=Difficulty.MEDIUM, due_at=NOW)]
        ) == (0, 0)
        assert q.all_tasks() == []

    def test_old_databases_get_the_new_columns(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
                "task_id VARCHAR(128) NOT NULL, title TEXT NOT NULL, difficulty VARCHAR(16) "
                "NOT NULL, estimated_minutes INTEGER NOT NULL, tags_json TEXT NOT NULL, "
                "created_at FLOAT NOT NULL)"
            ))
        init_db(engine)
        columns = {c["name"] for c in inspect(engine).get_columns("tasks")}
        assert {"completed_at", "due_at", "url", "dismissed_at"} <= columns


class TestMigration:
    def test_adds_the_columns_and_can_run_twice_or_be_undone(self):
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "010_task_due_at.py"
        spec = importlib.util.spec_from_file_location("migration_010", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert (mod.revision, mod.down_revision) == ("010", "009")

        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
                "task_id VARCHAR(128) NOT NULL, title TEXT NOT NULL, completed_at FLOAT)"
            ))

        def run(step):
            with engine.begin() as conn:
                with Operations.context(MigrationContext.configure(conn)):
                    step()

        def columns():
            return {c["name"] for c in inspect(engine).get_columns("tasks")}

        run(mod.upgrade)
        run(mod.upgrade)
        assert {"due_at", "url", "dismissed_at"} <= columns()
        run(mod.downgrade)
        assert not {"due_at", "url", "dismissed_at"} & columns()
