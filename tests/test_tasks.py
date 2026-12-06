"""
Tasks: marking done keeps the task (completed history), undo puts it back,
and tasks can be edited.
"""

from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text

from engine.actions.task_queue import TaskQueueManager
from engine.db.connection import init_db
from engine.db.tasks import TaskStore
from engine.router.scheduler import Difficulty, Task

from .conftest import make_user_token


def new_id() -> str:
    return f"t-{uuid.uuid4().hex[:8]}"


async def add(client, **fields) -> dict:
    body = {"id": new_id(), "title": "Read chapter 5", "difficulty": "medium",
            "estimated_minutes": 30, "tags": ["cs201"], **fields}
    r = await client.post("/actions/tasks", json=body)
    assert r.status_code == 201
    return r.json()


async def queue_ids(client) -> list[str]:
    return [t["id"] for t in (await client.get("/actions/tasks")).json()["tasks"]]


async def done_ids(client, **params) -> list[str]:
    r = await client.get("/actions/tasks/completed", params=params)
    assert r.status_code == 200
    return [t["id"] for t in r.json()["tasks"]]


class TestComplete:
    async def test_done_task_leaves_the_queue_and_is_kept(self, client):
        task = await add(client)
        before = time.time()
        r = await client.post(f"/actions/tasks/{task['id']}/complete")
        assert r.status_code == 200
        assert r.json()["completed_at"] >= before
        assert task["id"] not in await queue_ids(client)
        assert task["id"] in await done_ids(client)

    async def test_open_tasks_have_no_completion_time(self, client):
        task = await add(client)
        assert task["completed_at"] is None

    async def test_completing_twice_keeps_the_first_time(self, client):
        task = await add(client)
        first = (await client.post(f"/actions/tasks/{task['id']}/complete")).json()
        again = (await client.post(f"/actions/tasks/{task['id']}/complete")).json()
        assert again["completed_at"] == first["completed_at"]

    async def test_reopen_puts_it_back(self, client):
        task = await add(client)
        await client.post(f"/actions/tasks/{task['id']}/complete")
        r = await client.post(f"/actions/tasks/{task['id']}/reopen")
        assert r.status_code == 200
        assert r.json()["completed_at"] is None
        assert task["id"] in await queue_ids(client)
        assert task["id"] not in await done_ids(client)

    async def test_adding_a_done_task_again_reopens_it(self, client):
        """Older apps undo by deleting and adding back; adding must still work."""
        task = await add(client)
        await client.post(f"/actions/tasks/{task['id']}/complete")
        await add(client, id=task["id"], title="Read chapter 5 again")
        assert task["id"] in await queue_ids(client)
        assert task["id"] not in await done_ids(client)

    async def test_newest_first_and_since(self, client):
        a, b = await add(client), await add(client)
        await client.post(f"/actions/tasks/{a['id']}/complete")
        cut = time.time()
        await client.post(f"/actions/tasks/{b['id']}/complete")
        ids = await done_ids(client)
        assert ids.index(b["id"]) < ids.index(a["id"])
        recent = await done_ids(client, since=cut)
        assert b["id"] in recent and a["id"] not in recent

    async def test_limit(self, client):
        for _ in range(3):
            t = await add(client)
            await client.post(f"/actions/tasks/{t['id']}/complete")
        assert len(await done_ids(client, limit=2)) == 2

    async def test_delete_a_done_task(self, client):
        task = await add(client)
        await client.post(f"/actions/tasks/{task['id']}/complete")
        r = await client.delete(f"/actions/tasks/{task['id']}")
        assert r.status_code == 200
        assert task["id"] not in await done_ids(client)

    @pytest.mark.parametrize("action", ["complete", "reopen"])
    async def test_unknown_task(self, client, action):
        r = await client.post(f"/actions/tasks/no-such-task/{action}")
        assert r.status_code == 404

    async def test_each_student_sees_only_their_own(self, app, client):
        task = await add(client)
        await client.post(f"/actions/tasks/{task['id']}/complete")
        other = make_user_token(app, "tasks-other@example.com")
        headers = {"Authorization": f"Bearer {other}"}
        r = await client.get("/actions/tasks/completed", headers=headers)
        assert task["id"] not in [t["id"] for t in r.json()["tasks"]]
        r = await client.post(f"/actions/tasks/{task['id']}/reopen", headers=headers)
        assert r.status_code == 404


class TestEdit:
    async def test_change_every_field(self, client):
        task = await add(client)
        r = await client.patch(f"/actions/tasks/{task['id']}", json={
            "title": "  Read chapter 6  ", "difficulty": "hard",
            "estimated_minutes": 45, "tags": ["cs201", "exam"],
        })
        assert r.status_code == 200
        body = r.json()
        assert body["title"] == "Read chapter 6"
        assert body["difficulty"] == "hard"
        assert body["estimated_minutes"] == 45
        assert body["tags"] == ["cs201", "exam"]
        listed = next(
            t for t in (await client.get("/actions/tasks")).json()["tasks"] if t["id"] == task["id"]
        )
        assert listed == body

    async def test_only_sent_fields_change(self, client):
        task = await add(client, difficulty="easy", estimated_minutes=10)
        r = await client.patch(f"/actions/tasks/{task['id']}", json={"title": "Renamed"})
        body = r.json()
        assert body["title"] == "Renamed"
        assert body["difficulty"] == "easy"
        assert body["estimated_minutes"] == 10
        assert body["tags"] == ["cs201"]

    async def test_editing_a_done_task_keeps_it_done(self, client):
        task = await add(client)
        await client.post(f"/actions/tasks/{task['id']}/complete")
        r = await client.patch(f"/actions/tasks/{task['id']}", json={"title": "Done, renamed"})
        assert r.json()["completed_at"] is not None
        assert task["id"] not in await queue_ids(client)

    @pytest.mark.parametrize("patch", [
        {"title": "   "},
        {"title": ""},
        {"difficulty": "impossible"},
        {"estimated_minutes": 0},
        {"estimated_minutes": 481},
    ])
    async def test_rejects_bad_values(self, client, patch):
        task = await add(client)
        r = await client.patch(f"/actions/tasks/{task['id']}", json=patch)
        assert r.status_code == 422

    async def test_unknown_task(self, client):
        r = await client.patch("/actions/tasks/no-such-task", json={"title": "x"})
        assert r.status_code == 404

    async def test_needs_sign_in(self, client):
        r = await client.patch(
            "/actions/tasks/x", json={"title": "x"}, headers={"Authorization": ""}
        )
        assert r.status_code == 401


class TestStorage:
    @pytest.fixture
    def store(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path / 'tasks.db'}")
        init_db(engine)
        return TaskStore(engine)

    def test_done_tasks_survive_a_restart(self, store):
        q = TaskQueueManager(store=store, user_id=1)
        q.add_task(Task(id="a", title="A", difficulty=Difficulty.EASY))
        q.add_task(Task(id="b", title="B", difficulty=Difficulty.HARD))
        q.complete_task("a", at=1000.0)

        fresh = TaskQueueManager(store=store, user_id=1)
        assert [t.id for t in fresh.all_tasks()] == ["b"]
        done = fresh.completed_tasks()
        assert [(t.id, t.completed_at) for t in done] == [("a", 1000.0)]

    def test_old_database_gets_the_new_column(self, tmp_path):
        """A local database made before completed_at existed keeps working."""
        engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
                "task_id VARCHAR(128) NOT NULL, title TEXT NOT NULL, difficulty VARCHAR(16) "
                "NOT NULL, estimated_minutes INTEGER NOT NULL, tags_json TEXT NOT NULL, "
                "created_at FLOAT NOT NULL)"
            ))
            conn.execute(text(
                "INSERT INTO tasks (user_id, task_id, title, difficulty, estimated_minutes, "
                "tags_json, created_at) VALUES (1, 'old', 'Old task', 'easy', 20, '[]', 1.0)"
            ))
        init_db(engine)
        assert "completed_at" in {c["name"] for c in inspect(engine).get_columns("tasks")}
        store = TaskStore(engine)
        assert [t.id for t in store.list(1)] == ["old"]
        store.set_completed(1, "old", 5.0)
        assert [t.id for t in store.list_completed(1)] == ["old"]


class TestWithoutStore:
    """The queue on its own (no database), as unit tests and scripts use it."""

    def test_complete_reopen_edit(self):
        q = TaskQueueManager()
        q.add_task(Task(id="a", title="A", difficulty=Difficulty.EASY))
        assert q.complete_task("a", at=50.0).completed_at == 50.0
        assert q.all_tasks() == []
        assert [t.id for t in q.completed_tasks()] == ["a"]
        q.reopen_task("a")
        assert [t.id for t in q.all_tasks()] == ["a"]
        edited = q.update_task("a", {"title": "A2", "difficulty": "hard"})
        assert edited.title == "A2" and edited.difficulty == Difficulty.HARD
        assert q.all_tasks()[0].title == "A2"

    def test_complete_current_marks_the_top_task_done(self):
        q = TaskQueueManager()
        q.add_task(Task(id="a", title="A", difficulty=Difficulty.MEDIUM))
        assert q.complete_current().id == "a"
        assert [t.id for t in q.completed_tasks()] == ["a"]
