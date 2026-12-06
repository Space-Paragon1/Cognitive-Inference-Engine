// Checks the VS Code status bar's Pomodoro clock: a running phase counts down,
// a paused one holds its time and says so, breaks are marked, and the timer is
// read again just after a phase ends. Runs the extension's compiled timer.js.
// Run from the repo root after compiling the extension:
//   (cd plugins/vscode-extension && npm run compile) && node plugins/scripts/check-statusbar.mjs
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";

const file = resolve("plugins/vscode-extension/out/timer.js");
if (!existsSync(file)) {
  console.error(`✗ ${file} is missing: compile the VS Code extension first`);
  process.exit(1);
}
const { clockText, nextReadIn, secondsLeft, timerFrom } = createRequire(import.meta.url)(file);

const now = 1_800_000_000_000; // ms
const work = timerFrom({ phase: "work", remaining_seconds: 684 }, now);
const paused = timerFrom({ phase: "work", remaining_seconds: 684, paused: true }, now);
const rest = timerFrom({ phase: "short_break", remaining_seconds: 299.6 }, now);

const checks = [
  ["an idle timer shows no clock", () => timerFrom({ phase: "idle", remaining_seconds: 0 }, now) === null],
  ["no reading shows no clock", () => timerFrom(null, now) === null],
  ["a running phase shows its time", () => clockText(work, now).text === "11:24"],
  ["and counts down", () => clockText(work, now + 61_000).text === "10:23"],
  ["and stops at zero", () => secondsLeft(work, now + 3_600_000) === 0],
  ["a break is marked", () => clockText(rest, now).text === "5:00 break"],
  ["a paused phase holds its time", () => clockText(paused, now + 600_000).text === "11:24 paused"],
  ["screen readers hear the minutes left", () => clockText(work, now).spoken === "Pomodoro, 12 minutes left"],
  ["and that it is paused", () => clockText(paused, now).spoken === "Pomodoro paused, 12 minutes left"],
  ["and a last minute in the singular", () => clockText(rest, now + 250_000).spoken === "break, 1 minute left"],
  ["the timer is read every 10 s while idle", () => nextReadIn(null, now, 10_000) === 10_000],
  ["and while paused", () => nextReadIn(paused, now, 10_000) === 10_000],
  ["and just after a phase ends", () => nextReadIn(rest, now + 296_000, 10_000) === 4_100],
  ["but never sooner than a second", () => nextReadIn(rest, now + 400_000, 10_000) === 1_000],
];

let failed = 0;
for (const [name, check] of checks) {
  const ok = check();
  if (!ok) failed++;
  console.log(`${ok ? "✓" : "✗"} ${name}`);
}
if (failed) process.exit(1);
console.log(`The status bar clock works (${checks.length} cases)`);
