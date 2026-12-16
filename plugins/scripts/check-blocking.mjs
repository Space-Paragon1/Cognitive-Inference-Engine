// Checks which pages the browser extension blocks during focus mode: only sites
// on the student's list (and pages under them), never the CLR app or engine, and
// the engine's starter list when an older engine sends none. Runs content.js's own
// blockedEntry() against sample pages. Run from the repo root:
// node plugins/scripts/check-blocking.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";

const file = "plugins/browser-extension/content.js";
const src = readFileSync(file, "utf8");
const grab = (re, what) => {
  const m = src.match(re);
  if (!m) {
    console.error(`✗ ${file}: could not find ${what}`);
    process.exit(1);
  }
  return m[0];
};
const code = [
  grab(/const DEFAULT_DASHBOARD = "[^"]+";/, "DEFAULT_DASHBOARD"),
  grab(/const DEFAULT_ENGINE = "[^"]+";/, "DEFAULT_ENGINE"),
  grab(/const STARTER_SITES = \[[^\]]*\];/, "STARTER_SITES"),
  grab(/function entryIn\(list\) \{[\s\S]*?\n\}/, "entryIn()"),
  grab(/function blockedEntry\(\) \{[\s\S]*?\n\}/, "blockedEntry()"),
  grab(/function longBlockEntry\(now\) \{[\s\S]*?\n\}/, "longBlockEntry()"),
].join("\n");

const app = "https://pretty-grace-production-e75e9439.up.railway.app";
// [page, the student's list (null: an engine too old to send one), the entry that blocks it]
const cases = [
  ["https://www.youtube.com/watch?v=1", null, "youtube.com"],
  ["https://m.youtube.com/", null, "youtube.com"],
  ["https://stackoverflow.com/q/1", null, null],
  ["https://notyoutube.com/", null, null],
  ["https://youtube.com.example.org/", null, null],
  ["https://old.reddit.com/r/all", ["reddit.com"], "reddit.com"],
  ["https://reddit.com./", ["reddit.com"], "reddit.com"],
  ["https://www.youtube.com/", [], null],
  ["https://www.youtube.com/", ["twitch.tv"], null],
  ["https://www.twitch.tv/", ["twitch.tv"], "twitch.tv"],
  [`${app}/#/focus`, ["up.railway.app"], null],
  ["https://someone-else.up.railway.app/", ["up.railway.app"], "up.railway.app"],
  ["chrome-extension://abcdef/popup.html", ["abcdef"], null],
];

let failed = 0;
for (const [page, list, want] of cases) {
  const { protocol, hostname } = new URL(page);
  const got = vm.runInNewContext(`${code}\nblockedEntry();`, {
    URL,
    location: { protocol, hostname },
    store: { blockedSites: list, dashboardUrl: app },
  });
  if (got !== want) {
    failed++;
    console.error(`✗ ${page} with ${JSON.stringify(list)}: blocked by ${got}, expected ${want}`);
  }
}

// A long block (days or months): its own sites while it lasts, focus session or not.
const now = 1_800_000_000_000;
const block = { sites: ["instagram.com"], startedAt: now - 1e9, until: now + 1e9 };
// [page, the block, the entry that blocks it]
const longCases = [
  ["https://www.instagram.com/explore", block, "instagram.com"],
  ["https://www.youtube.com/", block, null],                        // not in the block
  ["https://www.instagram.com/", { ...block, until: now - 1 }, null], // over
  ["https://www.instagram.com/", null, null],
  ["https://www.instagram.com/", { until: now + 1 }, null],         // no sites
  [`${app}/#/focus`, { ...block, sites: ["up.railway.app"] }, null],
];
for (const [page, siteBlock, want] of longCases) {
  const { protocol, hostname } = new URL(page);
  const got = vm.runInNewContext(`${code}\nlongBlockEntry(now);`, {
    URL,
    now,
    location: { protocol, hostname },
    store: { siteBlock, focusActive: false, dashboardUrl: app },
  });
  if (got !== want) {
    failed++;
    console.error(`✗ long block: ${page} with ${JSON.stringify(siteBlock)}: blocked by ${got}, expected ${want}`);
  }
}
if (failed) process.exit(1);
console.log(`Focus mode and long blocks cover the right pages (${cases.length + longCases.length} cases)`);
