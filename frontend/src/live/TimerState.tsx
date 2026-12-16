/* Focus mode and the Pomodoro, shared by the Focus screen, the mini-player and
   the sidebar timer row. Polls the engine every 2 s and counts down locally in
   between so the ring moves once a second. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Capacitor } from "@capacitor/core";
import { Haptics, ImpactStyle } from "@capacitor/haptics";
import {
  endSiteBlock as apiEndSiteBlock,
  getFocusState,
  getPomodoro,
  pausePomodoro as apiPausePomodoro,
  resumePomodoro as apiResumePomodoro,
  skipPomodoro as apiSkipPomodoro,
  startFocus as apiStartFocus,
  startPomodoro as apiStartPomodoro,
  stopFocus as apiStopFocus,
  stopPomodoro as apiStopPomodoro,
  setSiteBlock as apiSetSiteBlock,
  takeBreak as apiTakeBreak,
  updateFocus,
} from "../api/client";
import type { FocusState, PomodoroState, SiteBlock } from "../types";
import type { PomodoroPhase } from "../types/ui";
import { useToast } from "../components/Toast";
import { useLiveStore } from "./LiveState";

export type Haptic = "light" | "medium";

/** A short vibration on phones, unless the student turned Vibrate off in Settings. */
export async function haptic(kind: Haptic) {
  if (!Capacitor.isNativePlatform()) return;
  try {
    if (localStorage.getItem("clr_vibrate") === "0") return;
  } catch {
    /* storage blocked: vibrate */
  }
  await Haptics.impact({ style: kind === "light" ? ImpactStyle.Light : ImpactStyle.Medium }).catch(() => {});
}

export interface PhaseChange {
  from: PomodoroPhase;
  to: PomodoroPhase;
  sessionsCompleted: number;
  /** A focus phase ran its course (or was skipped) and counts as done; false
   * when the student took a break in its place. */
  finished: boolean;
  /** The phase that ended was a standalone break (taken with no Pomodoro running). */
  standalone: boolean;
}

interface TimerApi {
  pomodoro: PomodoroState | null;
  focus: FocusState | null;
  /** Remaining seconds, counted down locally between polls. */
  pomodoroRemaining: number;
  focusRemaining: number;
  /** Load when the current Pomodoro phase started (drives the why line). */
  loadAtStart: number | null;
  confidenceAtStart: number;
  paused: boolean;
  /** Seconds since focus mode started, and its full length including added time. */
  focusElapsed: number;
  focusTotal: number;
  error: boolean;
  startPomodoro: () => Promise<void>;
  stopPomodoro: () => Promise<void>;
  pause: () => Promise<void>;
  resume: () => Promise<void>;
  /** End the current phase now: focus goes to its break, a break to the next focus. */
  skip: () => Promise<void>;
  startFocus: (minutes: number, blockTabs: boolean) => Promise<void>;
  stopFocus: () => Promise<void>;
  /** Add time to the running session; it keeps its id, start and passes. */
  addFocusMinutes: (minutes: number) => Promise<void>;
  /** Turn tab blocking on or off for the running session. */
  setFocusBlocking: (on: boolean) => Promise<void>;
  /** Sites blocked for days or months, while that lasts; null when none. */
  siteBlock: SiteBlock | null;
  /** Block sites until `untilMs`, or change the running block. */
  setSiteBlock: (sites: string[], untilMs: number) => Promise<void>;
  /** End the block early. */
  endSiteBlock: () => Promise<void>;
  onPhaseChange: (fn: (c: PhaseChange) => void) => () => void;
  /** A break now, on the engine: standalone with no Pomodoro running ("Take 5
   * minutes"), in place of a focus phase, or a new length for the current break. */
  takeBreak: (opts?: { minutes?: number; long?: boolean }) => Promise<void>;
}

const TimerContext = createContext<TimerApi | null>(null);
const POLL_MS = 2000;
const FOCUS_MIN_KEY = "clr_focus_minutes";
const BLOCK_KEY = "clr_block_tabs";

const isBreakPhase = (p: PomodoroPhase) => p === "short_break" || p === "long_break";

/** The last focus length and block-tabs choice (Start focus reuses them; default 50 min, blocking on). */
export function lastFocusChoice(): { minutes: number; blockTabs: boolean } {
  try {
    const m = Number(localStorage.getItem(FOCUS_MIN_KEY));
    const b = localStorage.getItem(BLOCK_KEY);
    return { minutes: m >= 5 && m <= 180 ? m : 50, blockTabs: b == null ? true : b === "1" };
  } catch {
    return { minutes: 50, blockTabs: true };
  }
}

function rememberFocusChoice(minutes: number, blockTabs: boolean) {
  try {
    localStorage.setItem(FOCUS_MIN_KEY, String(minutes));
    localStorage.setItem(BLOCK_KEY, blockTabs ? "1" : "0");
  } catch {
    /* storage blocked */
  }
}

export function TimerProvider({ children }: { children: ReactNode }) {
  const live = useLiveStore();
  const [pomodoro, setPomodoro] = useState<PomodoroState | null>(null);
  const [focus, setFocus] = useState<FocusState | null>(null);
  const [polledAt, setPolledAt] = useState(Date.now());
  const [now, setNow] = useState(Date.now());
  const [loadAtStart, setLoadAtStart] = useState<number | null>(null);
  const [confidenceAtStart, setConfidenceAtStart] = useState(1);
  const [error, setError] = useState(false);
  const listeners = useRef(new Set<(c: PhaseChange) => void>());
  const prevPhase = useRef<PomodoroPhase | null>(null);
  const prevCompleted = useRef(0);
  const prevStandalone = useRef(false);

  const refresh = useCallback(async () => {
    try {
      const [p, f] = await Promise.all([getPomodoro(), getFocusState()]);
      setPomodoro(p);
      setFocus(f);
      setPolledAt(Date.now());
      setError(false);
    } catch {
      setError(true);
    }
  }, []);

  useEffect(() => {
    refresh();
    const poll = window.setInterval(refresh, POLL_MS);
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    return () => {
      window.clearInterval(poll);
      window.clearInterval(tick);
    };
  }, [refresh]);

  // Phase changes: record the load at phase start and tell listeners (alerts, haptics).
  useEffect(() => {
    const phase = (pomodoro?.phase ?? "idle") as PomodoroPhase;
    const completed = pomodoro?.sessions_completed ?? 0;
    const prev = prevPhase.current;
    // A focus phase counts as done when the count goes up; a break taken in its place doesn't.
    const finished = prev === "work" && completed > prevCompleted.current;
    const wasStandalone = prevStandalone.current;
    prevPhase.current = phase;
    prevCompleted.current = completed;
    prevStandalone.current = pomodoro?.standalone ?? false;
    if (prev === phase) return;
    // A break that only changed length keeps the load it started with.
    if (!(prev && isBreakPhase(prev) && isBreakPhase(phase))) {
      const s = live.get().state;
      setLoadAtStart(s ? s.load_score : null);
      setConfidenceAtStart(s?.confidence ?? 0);
    }
    if (prev === null) return;
    // The timer ending: a focus phase done, or a standalone break over.
    if (finished || (wasStandalone && phase === "idle")) haptic("medium");
    listeners.current.forEach((l) => l({ from: prev, to: phase, sessionsCompleted: completed, finished, standalone: wasStandalone }));
  }, [pomodoro?.phase, pomodoro?.sessions_completed, pomodoro?.standalone, live]);

  const elapsed = Math.max(0, (now - polledAt) / 1000);
  const paused = pomodoro?.paused ?? false;
  // Count down between polls, except while idle or paused (the engine holds the time still).
  const pomodoroRemaining = pomodoro
    ? Math.max(0, pomodoro.remaining_seconds - (pomodoro.phase === "idle" || paused ? 0 : elapsed))
    : 0;
  const focusRemaining = focus?.active
    ? Math.max(0, (focus.duration_minutes - focus.elapsed_minutes) * 60 - elapsed)
    : 0;
  // The engine's length includes any time added, so elapsed + remaining = total.
  const focusTotal = focus?.active ? focus.duration_minutes * 60 : 0;
  const focusElapsed = focus?.active ? Math.max(0, focusTotal - focusRemaining) : 0;

  const startPomodoro = useCallback(async () => {
    haptic("light");
    await apiStartPomodoro();
    await refresh();
  }, [refresh]);

  const stopPomodoro = useCallback(async () => {
    await apiStopPomodoro();
    await refresh();
  }, [refresh]);

  // Pause, resume and skip act on the engine, so every device shows the same timer.
  const pause = useCallback(async () => {
    haptic("light");
    await apiPausePomodoro();
    await refresh();
  }, [refresh]);

  const resume = useCallback(async () => {
    haptic("light");
    await apiResumePomodoro();
    await refresh();
  }, [refresh]);

  const skip = useCallback(async () => {
    await apiSkipPomodoro();
    await refresh();
  }, [refresh]);

  const startFocus = useCallback(
    async (minutes: number, blockTabs: boolean) => {
      haptic("light");
      rememberFocusChoice(minutes, blockTabs);
      await apiStartFocus(minutes, blockTabs);
      await refresh();
    },
    [refresh]
  );

  const stopFocus = useCallback(async () => {
    await apiStopFocus();
    await refresh();
  }, [refresh]);

  // Both change the running session on the engine, so it keeps its id, its
  // start time and the passes taken in the browser.
  const addFocusMinutes = useCallback(
    async (minutes: number) => {
      if (!focus?.active) return;
      setFocus(await updateFocus({ add_minutes: minutes }));
      setPolledAt(Date.now());
    },
    [focus]
  );

  const setFocusBlocking = useCallback(
    async (on: boolean) => {
      if (!focus?.active) return;
      rememberFocusChoice(lastFocusChoice().minutes, on);
      setFocus(await updateFocus({ block_tabs: on }));
      setPolledAt(Date.now());
    },
    [focus]
  );

  // A long block rides on the focus state, which the extension polls too.
  const siteBlock = focus?.site_block?.active && (focus.site_block.until ?? 0) * 1000 > now ? focus.site_block : null;
  const applyBlock = useCallback(
    (block: SiteBlock) => {
      setFocus((f) => (f ? { ...f, site_block: block.active ? block : null } : f));
      if (!focus) refresh();
    },
    [focus, refresh]
  );
  const setSiteBlock = useCallback(
    async (sites: string[], untilMs: number) => applyBlock(await apiSetSiteBlock(sites, Math.round(untilMs / 1000))),
    [applyBlock]
  );
  const endSiteBlock = useCallback(async () => applyBlock(await apiEndSiteBlock()), [applyBlock]);

  const onPhaseChange = useCallback((fn: (c: PhaseChange) => void) => {
    listeners.current.add(fn);
    return () => {
      listeners.current.delete(fn);
    };
  }, []);

  const takeBreak = useCallback(
    async (opts: { minutes?: number; long?: boolean } = {}) => {
      haptic("light");
      setPomodoro(await apiTakeBreak(opts));
      setPolledAt(Date.now());
    },
    []
  );

  const api = useMemo<TimerApi>(
    () => ({
      pomodoro,
      focus,
      pomodoroRemaining,
      focusRemaining,
      loadAtStart,
      confidenceAtStart,
      paused,
      focusElapsed,
      focusTotal,
      error,
      startPomodoro,
      stopPomodoro,
      pause,
      resume,
      skip,
      startFocus,
      stopFocus,
      addFocusMinutes,
      setFocusBlocking,
      siteBlock,
      setSiteBlock,
      endSiteBlock,
      onPhaseChange,
      takeBreak,
    }),
    [pomodoro, focus, pomodoroRemaining, focusRemaining, loadAtStart, confidenceAtStart, paused, focusElapsed, focusTotal, error, startPomodoro, stopPomodoro, pause, resume, skip, startFocus, stopFocus, addFocusMinutes, setFocusBlocking, siteBlock, setSiteBlock, endSiteBlock, onPhaseChange, takeBreak]
  );
  return <TimerContext.Provider value={api}>{children}</TimerContext.Provider>;
}

export function useTimer(): TimerApi {
  const v = useContext(TimerContext);
  if (!v) throw new Error("useTimer must be used inside <TimerProvider>");
  return v;
}

/** What the mini-player shows: the Pomodoro if it runs, else focus mode, else nothing. */
export function useRunningTimer() {
  const t = useTimer();
  const toast = useToast();
  if (t.pomodoro && t.pomodoro.phase !== "idle") {
    const title = t.paused ? "Couldn't resume" : "Couldn't pause";
    return {
      phase: t.pomodoro.phase as PomodoroPhase,
      remainingSeconds: t.pomodoroRemaining,
      totalSeconds: t.pomodoro.duration_seconds,
      paused: t.paused,
      toggle: () => {
        (t.paused ? t.resume() : t.pause()).catch(() =>
          toast.show({ key: "pause", title, body: "Check your connection and try again.", tone: "critical" })
        );
      },
    };
  }
  if (t.focus?.active) {
    return {
      phase: "focus_mode" as const,
      remainingSeconds: t.focusRemaining,
      totalSeconds: t.focusTotal,
      paused: false,
      toggle: undefined,
    };
  }
  return null;
}
