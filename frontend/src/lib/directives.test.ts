import { describe, expect, it } from "vitest";
import type { ActionDirective, Task } from "../types";
import { breakMinutes, directiveReason, pausedCards, toCards } from "./directives";
import type { DirectiveContext } from "./directives";
import { clock } from "./format";
import { countSending, sendingSources, sourcesLine } from "./sources";

const task = (title: string, difficulty: Task["difficulty"]): Task => ({ id: title, title, difficulty, estimated_minutes: 25, tags: [] });
const d = (action_type: string, params: Record<string, unknown> = {}): ActionDirective => ({
  action_type,
  params,
  priority: 1,
  reason: "engine note",
});
const ctx = (over: Partial<DirectiveContext> = {}): DirectiveContext => ({
  load: 0.5,
  context: "deep_focus",
  fatigue: 0.85,
  tasks: [],
  inSession: false,
  ...over,
});

describe("directiveReason", () => {
  it("words silenced notifications by context", () => {
    expect(directiveReason(d("suppress_notifications"), ctx())).toBe("Protecting your deep-focus window.");
    expect(directiveReason(d("suppress_notifications"), ctx({ context: "stuck" }))).toMatch(/work this out/);
  });
  it("says how long the load has been high before a break", () => {
    const r = directiveReason(d("recommend_break", { duration_min: 10 }), ctx({ minutesAboveFatigue: 6.2 }));
    expect(r).toBe("Load has been above 85% for 6 minutes. 10 minutes away will help.");
  });
  it("names a review task when the engine asks for review", () => {
    const tasks = [task("Essay draft", "hard"), task("Flashcards", "review")];
    expect(directiveReason(d("suggest_task", { type: "review" }), ctx({ tasks }))).toBe("“Flashcards” fits how you are doing right now.");
  });
  it("names the hard task it moved", () => {
    expect(directiveReason(d("delay_hard_tasks"), ctx({ tasks: [task("Proofs", "hard")] }))).toBe("Proofs moved down until your load settles.");
  });
  it("falls back to the engine's note for unknown types", () => {
    expect(directiveReason(d("something_new"), ctx())).toBe("engine note");
  });
});

describe("toCards", () => {
  const since = new Date(2026, 11, 6, 21, 42).getTime();
  const tracked = (type: string) => [{ directive: d(type), since, fresh: false }];
  it("counts the blocked sites on the tab-blocking card", () => {
    const [card] = toCards(tracked("block_distracting_tabs"), ctx({ blockedSites: 3 }));
    expect(card.meta).toBe(`3 sites · since ${clock(since)}`);
  });
  it("leaves the count out until settings load", () => {
    const [card] = toCards(tracked("block_distracting_tabs"), ctx());
    expect(card.meta).toBe(`Since ${clock(since)}`);
  });
  it("adds the action for its type", () => {
    const edit = { label: "Edit", onClick: () => {} };
    const [card] = toCards(tracked("block_distracting_tabs"), ctx(), { block_distracting_tabs: edit });
    expect(card.action).toBe(edit);
  });
});

describe("pausedCards", () => {
  const until = new Date(2026, 11, 6, 15, 40).getTime() / 1000;
  const paused = (type: string, priority = 1): ActionDirective => ({ ...d(type), priority, paused_until: until });

  it("says what a pause means, until when, and offers a way back", () => {
    const resumed: string[] = [];
    const [notes, hard] = pausedCards([paused("delay_hard_tasks", 2), paused("suppress_notifications")], (t) => resumed.push(t));
    expect(notes).toMatchObject({ type: "suppress_notifications", label: "Silencing paused", reason: "Messages can come through for now.", paused: true });
    expect(notes.meta).toBe(`Until ${clock(until * 1000)}`);
    expect(notes.action?.label).toBe("Resume");
    expect(hard).toMatchObject({ label: "Hard tasks in place", reason: "You undid the deferral, so hard tasks keep their usual place." });
    hard.action?.onClick();
    expect(hard.action?.label).toBe("Defer again");
    expect(resumed).toEqual(["delay_hard_tasks"]);
  });
  it("words other pauses plainly and skips unknown types", () => {
    const cards = pausedCards([paused("recommend_break"), paused("something_new")], () => {});
    expect(cards).toHaveLength(1);
    expect(cards[0]).toMatchObject({ label: "Take a break, paused", reason: "Paused for now.", action: { label: "Resume" } });
  });
});

describe("sources", () => {
  const now = 1_000_000 * 1000;
  it("counts a source as sending for two minutes", () => {
    const s = sendingSources({ ide: 1_000_000 - 60, browser: 1_000_000 - 200, toaster: 1_000_000 }, now);
    expect(s).toEqual({ vscode: true });
    expect(countSending(s)).toBe(1);
  });
  it("writes the sources line", () => {
    expect(sourcesLine(0)).toBe("No sources sending");
    expect(sourcesLine(1)).toBe("1 source");
    expect(sourcesLine(3)).toBe("3 sources");
  });
});

describe("breakMinutes", () => {
  it("takes the directive's length", () => {
    expect(breakMinutes({ duration_min: 15 })).toBe(15);
  });

  it("falls back to 5 minutes and stays within 1 to 60", () => {
    expect(breakMinutes({})).toBe(5);
    expect(breakMinutes({ duration_min: "15" })).toBe(5);
    expect(breakMinutes({ duration_min: 0.2 })).toBe(1);
    expect(breakMinutes({ duration_min: 90 })).toBe(60);
    expect(breakMinutes({ duration_min: 7.6 })).toBe(8);
  });
});
