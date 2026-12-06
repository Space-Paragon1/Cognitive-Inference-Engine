/* Directive cards for the feed: engine directives + live state -> card props. */
import { useMemo } from "react";
import type { DirectiveCardProps } from "../types/ui";
import { breakMinutes, pausedCards, toCards } from "../lib/directives";
import { orderTasks } from "../lib/order";
import { navigate } from "../lib/router";
import { asContext } from "../lib/domain";
import { useDirectives } from "./DirectivesState";
import { useLive, shallowEqual } from "./LiveState";
import { useSettings } from "./SettingsState";
import { useTasks } from "./TasksState";
import { useTimer } from "./TimerState";
import { useToast } from "../components/Toast";

const ACTIONS: Partial<Record<string, DirectiveCardProps["action"]>> = {
  suggest_task: { label: "Open", onClick: () => navigate("tasks") },
  schedule_hard_task: { label: "Start", onClick: () => navigate("focus") },
  block_distracting_tabs: { label: "Edit", onClick: () => navigate("settings", "blocked") },
};

export function useDirectiveCards(): { cards: DirectiveCardProps[]; loading: boolean; error: boolean } {
  const { items, paused, pause, resume, loading, error } = useDirectives();
  const deferHard = !paused.some((d) => d.action_type === "delay_hard_tasks");
  const { thresholds, settings } = useSettings();
  const blockedSites = settings?.blocked_sites.length;
  const { tasks } = useTasks();
  const timer = useTimer();
  const inSession = Boolean((timer.pomodoro && timer.pomodoro.phase !== "idle") || timer.focus?.active);
  const live = useLive(
    (s) => {
      // Consecutive readings above the fatigue line, newest first, at one per 2 s.
      let run = 0;
      for (let i = s.points.length - 1; i >= 0 && s.points[i].load > thresholds.fatigue; i--) run++;
      return {
        load: s.state ? s.state.load_score : null,
        context: asContext(s.state?.context),
        minutesAboveFatigue: Math.floor((run * 2) / 60),
      };
    },
    shallowEqual
  );

  // "Start break" starts the break the engine recommends (in place of a running
  // focus phase) and opens Focus, which turns into the break screen.
  const toast = useToast();
  const { takeBreak } = timer;
  const recommended = items.find((i) => i.directive.action_type === "recommend_break");
  const minutes = recommended ? breakMinutes(recommended.directive.params) : 5;
  const failed = useMemo(
    () => (title: string) => () => toast.show({ key: "directive", title, body: "Check your connection and try again.", tone: "critical" }),
    [toast]
  );
  const actions = useMemo<typeof ACTIONS>(
    () => ({
      ...ACTIONS,
      // Pause stops the directive for an hour on every device; Undo on the deferral
      // keeps hard tasks in their usual place for that long.
      suppress_notifications: { label: "Pause", onClick: () => void pause("suppress_notifications").catch(failed("Couldn't pause it")) },
      delay_hard_tasks: { label: "Undo", onClick: () => void pause("delay_hard_tasks").catch(failed("Couldn't move hard tasks back")) },
      recommend_break: {
        label: "Start break",
        onClick: () => {
          takeBreak({ minutes })
            .then(() => navigate("focus"))
            .catch(() => toast.show({ key: "break", title: "Couldn't start the break", body: "Check your connection and try again.", tone: "critical" }));
        },
      },
    }),
    [takeBreak, minutes, toast, pause, failed]
  );

  const cards = useMemo(() => {
    const ordered = live.load == null ? tasks : orderTasks(tasks, live.load, thresholds.high, deferHard);
    const active = toCards(
      items,
      { load: live.load, context: live.context, fatigue: thresholds.fatigue, tasks: ordered, inSession, minutesAboveFatigue: live.minutesAboveFatigue, blockedSites },
      actions
    );
    const onResume = (type: string) => void resume(type).catch(failed("Couldn't turn it back on"));
    return [...active, ...pausedCards(paused, onResume)];
  }, [items, paused, live, tasks, thresholds, inSession, blockedSites, actions, deferHard, resume, failed]);

  return { cards, loading, error };
}
