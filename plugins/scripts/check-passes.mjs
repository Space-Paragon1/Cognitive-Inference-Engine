// Checks how the browser extension stores focus state and passes: with an
// engine that counts passes per session, the engine's count and running passes
// win; with an older engine (no session id), passes are kept for the same
// session and reset for a new one. Runs background.js's own focusUpdate().
// Run from the repo root: node plugins/scripts/check-passes.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";

const file = "plugins/browser-extension/background.js";
const src = readFileSync(file, "utf8");
const m = src.match(/function focusUpdate\(state, prev, now\) \{[\s\S]*?\n\}/);
if (!m) {
  console.error(`✗ ${file}: could not find focusUpdate()`);
  process.exit(1);
}
const focusUpdate = (state, prev, now) =>
  vm.runInNewContext(`${m[0]}\nfocusUpdate(state, prev, now);`, { state, prev, now });

const now = 1_800_000_000_000; // ms
const s = now / 1000;
const engineState = {
  active: true, session_id: "abc", started_at: s - 600, elapsed_minutes: 10, duration_minutes: 50,
  block_tabs: true, blocked_sites: ["reddit.com"], passes_used: 2,
  passes: { "reddit.com": s + 120, "x.com": s - 1 },
};

const checks = [
  ["the engine's passes are used, in ms, without ended ones", () => {
    const u = focusUpdate(engineState, { passes: { "youtube.com": now + 1e6 }, passesUsed: 0 }, now);
    return JSON.stringify(u.passes) === JSON.stringify({ "reddit.com": (s + 120) * 1000 });
  }],
  ["the engine's count is used", () => focusUpdate(engineState, { passesUsed: 0 }, now).passesUsed === 2],
  ["the session's start comes from the engine", () =>
    focusUpdate(engineState, {}, now).focusStartedAt === (s - 600) * 1000],
  ["the session id is stored", () => focusUpdate(engineState, {}, now).focusSessionId === "abc"],
  ["no session: no passes", () => {
    const u = focusUpdate({ ...engineState, active: false }, { passes: { "a.com": now + 1 } }, now);
    return u.focusActive === false && Object.keys(u.passes).length === 0;
  }],
  ["a long block is stored in ms, session or not", () => {
    const u = focusUpdate({ ...engineState, active: false, site_block: { active: true, sites: ["instagram.com"], started_at: s - 60, until: s + 86400 } }, {}, now);
    return JSON.stringify(u.siteBlock) === JSON.stringify({ sites: ["instagram.com"], startedAt: (s - 60) * 1000, until: (s + 86400) * 1000 });
  }],
  ["no long block, or an engine too old to send one: none stored", () =>
    focusUpdate({ ...engineState, site_block: null }, {}, now).siteBlock === null && focusUpdate(engineState, {}, now).siteBlock === null],
  ["older engine, same session: passes kept", () => {
    const old = { active: true, elapsed_minutes: 10, duration_minutes: 50, block_tabs: true };
    const prev = { focusActive: true, focusStartedAt: now - 600_000 + 5000, passes: { "a.com": now + 1000, "b.com": now - 1 } };
    const u = focusUpdate(old, prev, now);
    return u.focusSessionId === null && JSON.stringify(u.passes) === JSON.stringify({ "a.com": now + 1000 }) && !("passesUsed" in u);
  }],
  ["older engine, new session: passes reset", () => {
    const old = { active: true, elapsed_minutes: 1, duration_minutes: 50, block_tabs: true };
    const prev = { focusActive: true, focusStartedAt: now - 3_600_000, passes: { "a.com": now + 1000 } };
    const u = focusUpdate(old, prev, now);
    return u.passesUsed === 0 && Object.keys(u.passes).length === 0;
  }],
];

let failed = 0;
for (const [what, ok] of checks) {
  if (!ok()) {
    failed++;
    console.error(`✗ ${what}`);
  }
}
if (failed) process.exit(1);
console.log(`Focus passes are stored the right way (${checks.length} cases)`);
