import { useRef, useState } from "react";
import { ArrowUpDown, ChevronRight, CircleDashed, ListChecks, Mountain, Plus, RefreshCw, Trash2, WifiOff } from "lucide-react";
import type { Task } from "../../types";
import { useGaugeState } from "../../live/LiveState";
import { useHardTasksDeferred } from "../../live/DirectivesState";
import { useSettings } from "../../live/SettingsState";
import { useLive } from "../../live/LiveState";
import { useTasks } from "../../live/TasksState";
import { useTimer } from "../../live/TimerState";
import { useFlip } from "../../hooks/useFlip";
import { minutes, pct } from "../../lib/format";
import { orderRule, orderTasks } from "../../lib/order";
import { navigate } from "../../lib/router";
import { Banner } from "../Banner";
import { BottomSheet } from "../BottomSheet";
import { Button } from "../Button";
import { Card } from "../Card";
import { EmptyState } from "../EmptyState";
import { SegmentedControl } from "../SegmentedControl";
import { SkeletonRegion, SkeletonRow } from "../Skeleton";
import { useToast } from "../Toast";
import { AddTaskForm } from "./AddTaskForm";
import type { AddTaskFormHandle } from "./AddTaskForm";
import { TaskRow } from "./TaskRow";
import { useThrottledOrder } from "./useThrottledOrder";
import styles from "./TaskQueue.module.css";

type Mode = "auto" | "mine";
const MODE_KEY = "clr_task_order";
function readMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "mine" ? "mine" : "auto";
  } catch {
    return "auto";
  }
}

interface Props {
  /** Open the add form (side card focus on desktop, sheet on mobile). */
  onAdd: () => void;
  /** Phone layout: no card chrome, Add task button under the list. */
  bare?: boolean;
  onWhy?: () => void;
}

/** The queue, reordered for the current load (throttled, FLIP-animated), with done today. */
export function TaskQueue({ onAdd, bare = false, onWhy }: Props) {
  const { tasks, loading, loadError, reload, complete, reopen, restore, remove, doneToday } = useTasks();
  const offline = useLive((s) => s.status === "offline");
  const g = useGaugeState();
  const { thresholds } = useSettings();
  const timer = useTimer();
  const toast = useToast();
  const [mode, setModeState] = useState<Mode>(readMode);
  const [menuFor, setMenuFor] = useState<Task | null>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const editRef = useRef<AddTaskFormHandle>(null);

  const noData = g.load == null;
  const rough = !noData && g.confidence < 0.5;
  const stale = g.status !== "live";
  const effective: Mode = noData ? "mine" : mode;
  const deferHard = useHardTasksDeferred();
  const target = effective === "auto" && g.load != null ? orderTasks(tasks, g.load, thresholds.high, deferHard) : tasks;
  // Low confidence or a stale connection pauses reordering (state matrix).
  const { ordered, moved, applyNow } = useThrottledOrder(target, listRef, rough || stale);
  useFlip(listRef, ordered.map((t) => t.id).join("|"));

  const setMode = (m: Mode) => {
    setModeState(m);
    try {
      localStorage.setItem(MODE_KEY, m);
    } catch {
      /* storage blocked */
    }
    window.setTimeout(applyNow, 0);
  };

  const done = (id: string) => {
    const t = complete(id);
    if (t) toast.show({ key: `done-${id}`, title: "Task done", body: t.title, tone: "positive", actions: [{ label: "Undo", onClick: () => reopen(t) }] });
  };
  const start = async () => {
    if (!timer.pomodoro || timer.pomodoro.phase === "idle") await timer.startPomodoro().catch(() => {});
    navigate("focus");
  };

  const total = tasks.reduce((a, t) => a + t.estimated_minutes, 0);
  const rule = g.load == null ? null : orderRule(g.load, thresholds.high, deferHard);
  // High load, but the student undid "Hard tasks deferred".
  const kept = g.load != null && g.load >= thresholds.high && !deferHard;
  const hard = tasks.find((t) => t.difficulty === "hard");
  // The banner's number changes only when the rule does, so it isn't re-announced every tick.
  const shown = useRef<{ rule: typeof rule; load: number }>({ rule: null, load: 0 });
  if (rule !== shown.current.rule && g.load != null) shown.current = { rule, load: g.load };
  const shownPct = pct(shown.current.load);

  let banner = null;
  if (effective === "auto" && g.load != null && tasks.length > 1) {
    if (rough) {
      banner = <Banner context="unknown" icon={CircleDashed} title="Reordering is paused." body="CLR is still learning how you work today, so your order stays put for now." />;
    } else if (kept) {
      banner = (
        <Banner
          icon={ArrowUpDown}
          title={`Load is high (${shownPct}), but hard tasks keep their place.`}
          body="You undid the deferral, so medium tasks lead with hard work close behind."
          action={onWhy ? { label: "Why?", onClick: onWhy } : undefined}
        />
      );
    } else if (rule === "high") {
      banner = (
        <Banner
          icon={ArrowUpDown}
          title={`Load is high (${shownPct}), so easier tasks are on top.`}
          body={`${hard ? hard.title : "Hard work"} will move back up when you have more headroom.`}
          action={onWhy ? { label: "Why?", onClick: onWhy } : undefined}
        />
      );
    } else if (rule === "low") {
      banner = <Banner context="recovering" icon={Mountain} title={`Load is low (${shownPct}).`} body="Harder tasks are first while you are fresh." action={onWhy ? { label: "Why?", onClick: onWhy } : undefined} />;
    } else {
      banner = (
        <Banner
          context="deep_focus"
          icon={ArrowUpDown}
          title={`Load is steady (${shownPct}).`}
          body="Medium tasks lead, with hard work close behind."
          action={onWhy ? { label: "Why?", onClick: onWhy } : undefined}
        />
      );
    }
  }

  const switcher = !noData && (
    <SegmentedControl
      size="sm"
      label="Task order"
      options={[
        { value: "auto", label: "Auto order" },
        { value: "mine", label: "My order" },
      ]}
      value={mode}
      onChange={setMode}
    />
  );

  const list = (
    <SkeletonRegion
      loading={loading}
      label="Loading tasks"
      fallback={
        <div className={styles.tasks}>
          <SkeletonRow />
          <SkeletonRow />
          <SkeletonRow />
        </div>
      }
    >
      {ordered.length === 0 && loadError ? (
        // The list couldn't load and nothing is cached: never claim it is empty.
        offline ? (
          <EmptyState
            tone="neutral"
            icon={WifiOff}
            title="Your list loads when you are back online"
            body="You can still add tasks. They are kept on this device and sync when you are back."
            actions={
              <Button icon={Plus} onClick={onAdd}>
                Add a task
              </Button>
            }
          />
        ) : (
          <EmptyState
            tone="critical"
            icon={RefreshCw}
            title="Couldn't load your tasks"
            body="Your list is safe. Try again in a moment."
            actions={
              <Button variant="secondary" onClick={reload}>
                Try again
              </Button>
            }
          />
        )
      ) : ordered.length === 0 ? (
        <EmptyState
          icon={ListChecks}
          title="Nothing on your list"
          body="Add what is on your plate. CLR will put the right task on top for how you are doing."
          actions={
            <Button icon={Plus} onClick={onAdd}>
              Add a task
            </Button>
          }
        />
      ) : (
        <ul className={styles.tasks} ref={listRef} aria-label="Your queue">
          {ordered.map((t, i) => (
            <li key={t.id} data-flip-key={t.id}>
              <TaskRow
                id={t.id}
                title={t.title}
                difficulty={t.difficulty}
                minutes={t.estimated_minutes}
                tags={t.tags}
                due={t.due_at}
                url={t.url}
                recommended={i === 0 && effective === "auto" && !noData}
                moved={moved[t.id]}
                onToggleDone={done}
                onStart={start}
                onMenu={(id) => setMenuFor(tasks.find((x) => x.id === id) ?? null)}
              />
            </li>
          ))}
        </ul>
      )}
    </SkeletonRegion>
  );

  const doneList = doneToday.length > 0 && (
    <details className={styles.done}>
      <summary>
        <ChevronRight size={16} aria-hidden="true" className={styles.chev} />
        Done today ({doneToday.length})
      </summary>
      <ul className={styles.tasks}>
        {doneToday.map((t) => (
          <li key={t.id}>
            <TaskRow id={t.id} title={t.title} difficulty={t.difficulty} minutes={t.estimated_minutes} tags={t.tags} done onToggleDone={() => reopen(t)} />
          </li>
        ))}
      </ul>
    </details>
  );

  const deleteTask = () => {
    if (!menuFor) return;
    const t = remove(menuFor.id);
    setMenuFor(null);
    if (t) toast.show({ key: `del-${t.id}`, title: "Task deleted", body: t.title, actions: [{ label: "Undo", onClick: () => restore(t) }] });
  };

  const menu = (
    <BottomSheet
      open={menuFor != null}
      title="Edit task"
      onClose={() => setMenuFor(null)}
      actions={
        <>
          <Button variant="secondary" onClick={() => setMenuFor(null)}>
            Cancel
          </Button>
          <Button onClick={() => editRef.current?.submit()}>Save changes</Button>
        </>
      }
    >
      {menuFor && <AddTaskForm key={menuFor.id} ref={editRef} task={menuFor} hideSubmit onSaved={() => setMenuFor(null)} />}
      <div className={styles.sheetDelete}>
        <Button variant="danger-ghost" size="sm" icon={Trash2} onClick={deleteTask}>
          Delete task
        </Button>
      </div>
    </BottomSheet>
  );

  if (bare) {
    return (
      <div className={styles.bare}>
        {switcher && <div className={styles.bareHead}>{switcher}</div>}
        {banner}
        {list}
        {ordered.length > 0 && (
          <Button variant="secondary" block icon={Plus} onClick={onAdd}>
            Add task
          </Button>
        )}
        {doneList}
        {menu}
      </div>
    );
  }

  return (
    <Card
      title="Your queue"
      titleId="queue-title"
      meta={
        <>
          {tasks.length > 0 && (
            <span className={styles.num}>
              {tasks.length} task{tasks.length === 1 ? "" : "s"} · {minutes(total)}
            </span>
          )}
          {switcher}
        </>
      }
    >
      <div className={styles.body}>
        {banner}
        {list}
        {doneList}
      </div>
      {menu}
    </Card>
  );
}
