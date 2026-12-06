/* The task queue and today's done tasks, shared by Now (up next), Tasks and the
   sidebar count. Edits apply at once and queue locally while offline or when a
   save fails (handoff.md state matrix: "edits queue locally"). The engine keeps
   done tasks, so "Done today" is the same on every device. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { addTask, completeTask, getCompletedTasks, getTasks, removeTask, reopenTask, updateTask } from "../api/client";
import type { Task, TaskPatch } from "../types";
import { useAuth } from "../auth/AuthContext";

export type Op =
  | { kind: "add"; task: Task }
  | { kind: "remove"; id: string }
  | { kind: "complete"; task: Task }
  | { kind: "reopen"; task: Task }
  | { kind: "update"; id: string; patch: TaskPatch };

export interface NewTask {
  title: string;
  difficulty: Task["difficulty"];
  estimated_minutes: number;
  tags?: string[];
}

interface TasksApi {
  tasks: Task[];
  recommendedMinutes: number | null;
  loading: boolean;
  loadError: boolean;
  /** Edits waiting to reach the engine. */
  queued: number;
  saveError: boolean;
  add: (input: NewTask) => Task;
  /** Mark a task done. Returns it so the caller can offer Undo. */
  complete: (id: string) => Task | undefined;
  /** Put a done task back in the queue (Undo, or unticking it in Done today). */
  reopen: (task: Task) => void;
  /** Add a deleted task back (Undo after Delete). */
  restore: (task: Task) => void;
  /** Delete for good, without marking done. */
  remove: (id: string) => Task | undefined;
  /** Change a task's title, difficulty, estimate or tags. */
  update: (id: string, patch: TaskPatch) => void;
  /** Tasks marked done since midnight here, most recent first, from any device. */
  doneToday: Task[];
  retry: () => void;
  reload: () => void;
}

const TasksContext = createContext<TasksApi | null>(null);

/** Midnight today on this device, in epoch seconds: "Done today" follows the student's own day. */
function startOfToday(): number {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d.getTime() / 1000;
}

// Before the engine kept done tasks, "Done today" lived in clr_done_<date> on each device.
function dropOldDoneLists() {
  try {
    Object.keys(localStorage)
      .filter((k) => k.startsWith("clr_done_"))
      .forEach((k) => localStorage.removeItem(k));
  } catch {
    /* storage blocked */
  }
}
const POLL_MS = 5000;

/* The last list and any edits not yet sent stay on this device, so the list opens
   offline and queued edits survive a restart. Cleared on sign out (AuthContext). */
export const TASKS_CACHE_PREFIX = "clr_tasks_";
const cacheKey = (user: number | undefined) => `${TASKS_CACHE_PREFIX}${user ?? "anon"}`;
interface TaskCache {
  tasks: Task[];
  done?: Task[];
  ops: Op[];
  recommended: number | null;
}
function readCache(user: number | undefined): TaskCache | null {
  try {
    return JSON.parse(localStorage.getItem(cacheKey(user)) ?? "null") as TaskCache | null;
  } catch {
    return null;
  }
}
function writeCache(user: number | undefined, c: TaskCache) {
  try {
    localStorage.setItem(cacheKey(user), JSON.stringify(c));
  } catch {
    /* storage blocked or full: the list still works for this visit */
  }
}

function newId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
}

/** The engine's lists with the edits that haven't reached it yet applied on top. */
export function applyOps(server: Task[], serverDone: Task[], ops: Op[]): { open: Task[]; done: Task[] } {
  let open = server.slice();
  let done = serverDone.slice();
  const without = (list: Task[], id: string) => list.filter((t) => t.id !== id);
  for (const op of ops) {
    switch (op.kind) {
      case "add":
        done = without(done, op.task.id);
        if (!open.some((t) => t.id === op.task.id)) open.push(op.task);
        break;
      case "remove":
        open = without(open, op.id);
        done = without(done, op.id);
        break;
      case "complete":
        open = without(open, op.task.id);
        if (!done.some((t) => t.id === op.task.id)) done = [op.task, ...done];
        break;
      case "reopen":
        done = without(done, op.task.id);
        if (!open.some((t) => t.id === op.task.id)) open.push({ ...op.task, completed_at: null });
        break;
      case "update":
        open = open.map((t) => (t.id === op.id ? { ...t, ...op.patch } : t));
        done = done.map((t) => (t.id === op.id ? { ...t, ...op.patch } : t));
        break;
    }
  }
  return { open, done };
}

/** Send one edit. A task the engine no longer has needs nothing more, except
    reopening, which adds it back so Undo always works. */
async function send(op: Op) {
  const gone = (e: Error) => {
    if (!/^404/.test(e.message)) throw e;
  };
  switch (op.kind) {
    case "add":
      return void (await addTask(op.task));
    case "remove":
      return removeTask(op.id).catch(gone);
    case "complete":
      return void (await completeTask(op.task.id).catch(gone));
    case "reopen":
      return void (await reopenTask(op.task.id).catch(async (e: Error) => {
        gone(e);
        await addTask({ ...op.task, completed_at: undefined });
      }));
    case "update":
      return void (await updateTask(op.id, op.patch).catch(gone));
  }
}

export function TasksProvider({ children }: { children: ReactNode }) {
  const userId = useAuth().user?.id;
  const [cache] = useState(() => readCache(userId));
  const [server, setServer] = useState<Task[]>(cache?.tasks ?? []);
  const [serverDone, setServerDone] = useState<Task[]>(cache?.done ?? []);
  const [recommendedMinutes, setRecommended] = useState<number | null>(cache?.recommended ?? null);
  const [loading, setLoading] = useState(cache == null);
  const [loadError, setLoadError] = useState(false);
  const [ops, setOps] = useState<Op[]>(cache?.ops ?? []);
  const [saveError, setSaveError] = useState(false);
  const opsRef = useRef<Op[]>([]);
  const flushing = useRef(false);
  opsRef.current = ops;

  useEffect(dropOldDoneLists, []);

  const reload = useCallback(async () => {
    try {
      const [q, d] = await Promise.all([getTasks(), getCompletedTasks(startOfToday())]);
      setServer(q.tasks);
      setServerDone(d.tasks);
      setRecommended(q.recommended_duration_minutes);
      setLoadError(false);
    } catch {
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  const flush = useCallback(async () => {
    if (flushing.current || !navigator.onLine) return;
    flushing.current = true;
    try {
      while (opsRef.current.length) {
        await send(opsRef.current[0]);
        opsRef.current = opsRef.current.slice(1);
        setOps(opsRef.current);
      }
      setSaveError(false);
      await reload();
    } catch {
      setSaveError(navigator.onLine);
    } finally {
      flushing.current = false;
    }
  }, [reload]);

  useEffect(() => {
    if (opsRef.current.length) flush();
    else reload();
    const poll = window.setInterval(() => {
      if (!opsRef.current.length) reload();
    }, POLL_MS);
    const online = () => flush();
    window.addEventListener("online", online);
    return () => {
      window.clearInterval(poll);
      window.removeEventListener("online", online);
    };
  }, [reload, flush]);

  const push = useCallback(
    (op: Op) => {
      opsRef.current = [...opsRef.current, op];
      setOps(opsRef.current);
      flush();
    },
    [flush]
  );

  useEffect(() => {
    if (!loading) writeCache(userId, { tasks: server, done: serverDone, ops, recommended: recommendedMinutes });
  }, [userId, server, serverDone, ops, recommendedMinutes, loading]);

  const { open: tasks, done: doneToday } = useMemo(() => applyOps(server, serverDone, ops), [server, serverDone, ops]);
  const tasksRef = useRef(tasks);
  tasksRef.current = tasks;

  const add = useCallback(
    (input: NewTask) => {
      const task: Task = { id: newId(), ...input, tags: input.tags ?? [], title: input.title.trim() };
      push({ kind: "add", task });
      return task;
    },
    [push]
  );

  const remove = useCallback(
    (id: string) => {
      const task = tasksRef.current.find((t) => t.id === id);
      if (task) push({ kind: "remove", id });
      return task;
    },
    [push]
  );

  const complete = useCallback(
    (id: string) => {
      const task = tasksRef.current.find((t) => t.id === id);
      if (task) push({ kind: "complete", task: { ...task, completed_at: Date.now() / 1000 } });
      return task;
    },
    [push]
  );

  const reopen = useCallback((task: Task) => push({ kind: "reopen", task }), [push]);

  // The engine adds a restored task at the end; the screen's order rule puts it where it belongs.
  const restore = useCallback((task: Task) => push({ kind: "add", task: { ...task, completed_at: null } }), [push]);

  const update = useCallback((id: string, patch: TaskPatch) => push({ kind: "update", id, patch }), [push]);

  const api = useMemo<TasksApi>(
    () => ({
      tasks,
      recommendedMinutes,
      loading,
      loadError,
      queued: ops.length,
      saveError,
      add,
      complete,
      reopen,
      restore,
      remove,
      update,
      doneToday,
      retry: flush,
      reload,
    }),
    [tasks, recommendedMinutes, loading, loadError, ops.length, saveError, add, complete, reopen, restore, remove, update, doneToday, flush, reload]
  );
  return <TasksContext.Provider value={api}>{children}</TasksContext.Provider>;
}

export function useTasks(): TasksApi {
  const v = useContext(TasksContext);
  if (!v) throw new Error("useTasks must be used inside <TasksProvider>");
  return v;
}
