import { describe, expect, it } from "vitest";
import type { Task } from "../types";
import { applyOps } from "./TasksState";

const task = (id: string, extra: Partial<Task> = {}): Task => ({
  id,
  title: `Task ${id}`,
  difficulty: "medium",
  estimated_minutes: 30,
  tags: [],
  ...extra,
});
const ids = (list: Task[]) => list.map((t) => t.id);

describe("applyOps: edits not yet on the engine", () => {
  it("shows a done task in Done today, not the queue", () => {
    const r = applyOps([task("a"), task("b")], [], [{ kind: "complete", task: task("a", { completed_at: 10 }) }]);
    expect(ids(r.open)).toEqual(["b"]);
    expect(ids(r.done)).toEqual(["a"]);
  });

  it("puts the newest done task first", () => {
    const r = applyOps([task("b")], [task("a", { completed_at: 5 })], [{ kind: "complete", task: task("b", { completed_at: 10 }) }]);
    expect(ids(r.done)).toEqual(["b", "a"]);
  });

  it("reopening moves it back to the queue without a completion time", () => {
    const done = task("a", { completed_at: 10 });
    const r = applyOps([], [done], [{ kind: "reopen", task: done }]);
    expect(ids(r.open)).toEqual(["a"]);
    expect(r.open[0].completed_at).toBeNull();
    expect(r.done).toEqual([]);
  });

  it("done then undo before either reaches the engine leaves the task open", () => {
    const a = task("a");
    const r = applyOps([a], [], [
      { kind: "complete", task: { ...a, completed_at: 10 } },
      { kind: "reopen", task: { ...a, completed_at: 10 } },
    ]);
    expect(ids(r.open)).toEqual(["a"]);
    expect(r.done).toEqual([]);
  });

  it("edits a task wherever it is", () => {
    const r = applyOps([task("a")], [task("b", { completed_at: 3 })], [
      { kind: "update", id: "a", patch: { title: "Renamed", estimated_minutes: 45 } },
      { kind: "update", id: "b", patch: { difficulty: "hard" } },
    ]);
    expect(r.open[0]).toMatchObject({ title: "Renamed", estimated_minutes: 45, difficulty: "medium" });
    expect(r.done[0]).toMatchObject({ difficulty: "hard", completed_at: 3 });
  });

  it("delete removes it from both lists", () => {
    const r = applyOps([task("a")], [task("b", { completed_at: 3 })], [
      { kind: "remove", id: "a" },
      { kind: "remove", id: "b" },
    ]);
    expect(r).toEqual({ open: [], done: [] });
  });

  it("adding a done task's id again puts it back in the queue", () => {
    const r = applyOps([], [task("a", { completed_at: 3 })], [{ kind: "add", task: task("a") }]);
    expect(ids(r.open)).toEqual(["a"]);
    expect(r.done).toEqual([]);
  });

  it("doesn't change the engine's lists", () => {
    const open = [task("a")];
    const done: Task[] = [];
    applyOps(open, done, [{ kind: "complete", task: task("a", { completed_at: 1 }) }]);
    expect(ids(open)).toEqual(["a"]);
    expect(done).toEqual([]);
  });
});
