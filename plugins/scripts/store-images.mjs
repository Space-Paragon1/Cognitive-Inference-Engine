#!/usr/bin/env node
/**
 * Makes the store images for the browser extension and the LMS connector
 * (Chrome Web Store, Firefox Add-ons, Edge Add-ons) from the real extension
 * pages, so they never drift from what a student sees:
 *
 *   plugins/store/browser-extension/screenshot-{1,2,3}.png   1280 × 800
 *   plugins/store/browser-extension/promo-small.png          440 × 280
 *   plugins/store/browser-extension/marquee.png              1400 × 560
 *   plugins/store/lms-connector/screenshot-{1,2}.png         1280 × 800
 *   plugins/store/lms-connector/promo-small.png              440 × 280
 *   plugins/store/lms-connector/marquee.png                  1400 × 560
 *   plugins/store/images.json                                what each one is, for check-store-images.mjs
 *
 * Each screenshot loads the extension's own popup, blocked-page overlay or
 * options page with a stand-in for the browser and the engine (sample data,
 * no account), frames it with a caption, and has headless Chrome take the
 * picture. The LMS screenshot of the app runs the web app with its mock engine
 * (VITE_MOCK=1, signed in as the sample student).
 *
 * Needs Google Chrome or Chromium (set CHROME=/path/to/chrome if it isn't found)
 * and the web app's packages (npm ci in frontend/). Run from the repo root:
 *
 *   node plugins/scripts/store-images.mjs
 */
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const ext = join(root, "plugins/browser-extension");
const lms = join(root, "plugins/lms-connector");
const out = join(root, "plugins/store");
const work = mkdtempSync(join(tmpdir(), "clr-store-"));
const url = (p) => pathToFileURL(p).href;

// ── Chrome ──────────────────────────────────────────────────────────────────

function findChrome() {
  const candidates = [
    process.env.CHROME,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
  ].filter(Boolean);
  for (const c of candidates) if (existsSync(c)) return c;
  for (const name of ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]) {
    const which = spawnSync("which", [name], { encoding: "utf8" });
    if (which.status === 0 && which.stdout.trim()) return which.stdout.trim();
  }
  throw new Error("Chrome not found. Set CHROME=/path/to/chrome.");
}
const chrome = findChrome();

function shoot(page, file, width, height, { scale = 1, wait = 4000 } = {}) {
  mkdirSync(dirname(file), { recursive: true });
  const res = spawnSync(
    chrome,
    [
      "--headless=new",
      "--disable-gpu",
      "--hide-scrollbars",
      "--no-first-run",
      "--no-default-browser-check",
      "--allow-file-access-from-files",
      `--user-data-dir=${join(work, "profile")}`,
      `--force-device-scale-factor=${scale}`,
      `--window-size=${width},${height}`,
      `--virtual-time-budget=${wait}`,
      `--screenshot=${file}`,
      page,
    ],
    { encoding: "utf8", timeout: 120000 }
  );
  if (!existsSync(file)) throw new Error(`Chrome didn't write ${file}:\n${res.stderr}`);
}

// ── A stand-in for the browser and the engine ───────────────────────────────

const version = JSON.parse(readFileSync(join(ext, "manifest.json"), "utf8")).version;
const lmsVersion = JSON.parse(readFileSync(join(lms, "manifest.json"), "utf8")).version;

/** chrome.* and fetch for an extension page: storage holds `storage`, GET <path> answers `routes[path]`. */
function stub(storage, routes = {}, manifestVersion = version) {
  // Pictures show where things settle, not mid-animation.
  return `<style>*, *::before, *::after { transition: none !important; animation: none !important; }</style><script>(() => {
  const now = Date.now();
  const store = ${JSON.stringify(storage)};
  // Times given as negative numbers are "this many ms ago".
  for (const [k, v] of Object.entries(store)) if (typeof v === "number" && v < 0) store[k] = now + v;
  if (store.deadlines && store.deadlines.last) store.deadlines.last.at = now + store.deadlines.last.at;
  const routes = ${JSON.stringify(routes)};
  const copy = (v) => JSON.parse(JSON.stringify(v));
  const pick = (keys) => {
    const list = keys == null ? Object.keys(store) : typeof keys === "string" ? [keys] : Array.isArray(keys) ? keys : Object.keys(keys);
    const got = {};
    for (const k of list) if (k in store) got[k] = copy(store[k]);
    return got;
  };
  const later = (cb, v) => { if (typeof cb === "function") setTimeout(() => cb(v)); return Promise.resolve(v); };
  window.chrome = {
    storage: {
      local: {
        get: (keys, cb) => later(cb, pick(keys)),
        set: (obj, cb) => { Object.assign(store, copy(obj)); return later(cb); },
        remove: (keys, cb) => { for (const k of [].concat(keys)) delete store[k]; return later(cb); },
      },
      onChanged: { addListener() {} },
    },
    runtime: {
      getManifest: () => ({ version: ${JSON.stringify(manifestVersion)} }),
      sendMessage: (_m, cb) => later(cb, {}),
      onMessage: { addListener() {} },
      lastError: undefined,
    },
    tabs: { create() {} },
    permissions: { request: (_o, cb) => later(cb, true), contains: () => Promise.resolve(true) },
  };
  window.fetch = async (target) => {
    const path = new URL(String(target), "https://engine.invalid").pathname;
    const body = routes[path];
    if (body === undefined) return new Response("{}", { status: 404 });
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  };
})();</script>`;
}

/** An extension page with the stand-in loaded before its own scripts. */
function extensionPage(htmlFile, name, stubHtml, firstScript) {
  let html = readFileSync(htmlFile, "utf8");
  if (!html.includes(firstScript)) throw new Error(`${htmlFile} changed: no ${firstScript}`);
  html = html.replace(/<head>/i, `<head><base href="${url(dirname(htmlFile))}/">`);
  html = html.replace(firstScript, stubHtml + firstScript);
  const file = join(work, `${name}.html`);
  writeFileSync(file, html);
  return url(file);
}

// ── Sample data (the mock app's sample student) ─────────────────────────────

const STARTER_SITES = ["youtube.com", "reddit.com", "x.com", "instagram.com", "tiktok.com", "facebook.com", "netflix.com"];
const ENGINE_URL = /engineUrl:\s*"([^"]+)"/.exec(readFileSync(join(ext, "clr-client.js"), "utf8"))[1];
const PAIRED = {
  engineUrl: ENGINE_URL,
  deviceToken: "clr_dev_sample",
  userEmail: "sam@uni.edu",
  appTheme: "dark",
  lastSentAt: -12000,
};
const STATE = {
  active: true,
  load_score: 0.63,
  context: "deep_focus",
  confidence: 0.82,
  breakdown: { intrinsic: 0.27, extraneous: 0.15, germane: 0.22 },
};

// ── Frames ──────────────────────────────────────────────────────────────────

const tokens = (() => {
  const ctx = vm.createContext({});
  vm.runInContext(readFileSync(join(ext, "clr-tokens.js"), "utf8") + "\nthis.css = CLR_TOKENS_CSS;", ctx);
  return ctx.css.replace(/:host/g, ":root");
})();
const fonts = ["400", "500", "600"]
  .map((w) => `@font-face { font-family: "Geist"; font-weight: ${w}; src: url("${url(join(ext, `fonts/geist-${w}.woff2`))}") format("woff2"); }`)
  .join("\n");
const markSvg = readFileSync(join(root, "design/assets/Logos/clr-mark.svg"), "utf8").replace(/<title>.*?<\/title>/, "");
const mark = (size) => markSvg.replace(/width="\d+" height="\d+"/, `width="${size}" height="${size}" style="border-radius:${Math.round(size * 0.22)}px;display:block"`);

const BASE_CSS = `
${fonts}
${tokens}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body {
  font-family: "Geist", system-ui, sans-serif; color: var(--ink); background: var(--bg);
  -webkit-font-smoothing: antialiased; overflow: hidden;
  background-image: radial-gradient(900px 600px at 85% 20%, color-mix(in srgb, var(--accent) 18%, transparent), transparent 70%),
                    radial-gradient(700px 500px at 0% 100%, color-mix(in srgb, var(--ctx-deep-focus) 10%, transparent), transparent 70%);
}
.brand { display: flex; align-items: center; gap: 12px; font-weight: 600; font-size: 17px; color: var(--ink-muted); }
h1 { font-weight: 600; letter-spacing: -0.02em; margin: 0; color: var(--ink); }
.lede { color: var(--ink-muted); margin: 0; }
.window {
  position: relative; border-radius: 14px; overflow: hidden; background: #f6f7fb;
  border: 1px solid color-mix(in srgb, var(--ink) 14%, transparent);
  box-shadow: 0 30px 80px rgba(0,0,0,.5), 0 2px 8px rgba(0,0,0,.3);
}
.bar { height: 44px; display: flex; align-items: center; gap: 14px; padding: 0 14px; background: #e7e9f1; border-bottom: 1px solid #d5d8e3; }
.dots { display: flex; gap: 7px; } .dots i { width: 12px; height: 12px; border-radius: 50%; background: #c4c8d6; display: block; }
.address { flex: 1; height: 28px; border-radius: 14px; background: #fff; display: flex; align-items: center; gap: 8px; padding: 0 14px; font-size: 14px; color: #4a5068; }
.address svg { flex: none; }
.ext-btn { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.ext-btn.on { background: #d3d6f6; }
.win-body { position: absolute; left: 0; right: 0; top: 44px; bottom: 0; }
iframe { border: 0; display: block; background: transparent; }
`;
const lock = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>`;

function windowChrome(host, { extOn = false, title = false } = {}) {
  return `<div class="bar"><span class="dots"><i></i><i></i><i></i></span>
    <span class="address"${title ? ' style="background:none;justify-content:center"' : ""}>${title ? "" : lock}${host}</span>
    <span class="ext-btn${extOn ? " on" : ""}">${mark(22)}</span></div>`;
}

/** A course page in the browser window behind the popup. */
const COURSE_PAGE = `
<div style="position:absolute;inset:0;background:#fff;font-family:system-ui,sans-serif;color:#2a2f45">
  <div style="height:56px;background:#2d3b6f;display:flex;align-items:center;padding:0 28px;color:#fff;font-weight:600;font-size:15px">CS 310 · Computer Architecture</div>
  <div style="display:flex">
    <div style="width:180px;padding:22px 20px;border-right:1px solid #e6e8ef;font-size:14px;line-height:2.3;color:#2d3b6f">Home<br>Modules<br><b>Assignments</b><br>Quizzes<br>Grades<br>Discussions</div>
    <div style="flex:1;padding:26px 30px">
      <div style="font-size:24px;font-weight:600;margin-bottom:6px">Week 7: Cache coherence</div>
      <div style="font-size:14px;color:#6a7088;margin-bottom:22px">Reading · about 35 minutes</div>
      ${[100, 96, 92, 98, 70].map((w) => `<div style="height:11px;width:${w * 0.42}%;background:#e3e6ef;border-radius:6px;margin:12px 0"></div>`).join("")}
      <div style="height:150px;width:46%;background:#eef0f6;border-radius:10px;margin:22px 0"></div>
      ${[94, 99, 88].map((w) => `<div style="height:11px;width:${w * 0.42}%;background:#e3e6ef;border-radius:6px;margin:12px 0"></div>`).join("")}
    </div>
  </div>
</div>`;

/** 1280 × 800: caption on the left, the extension on the right. */
function screenshotFrame({ title, lede, product = "Cognitive Load Router", stage }) {
  return `<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><style>${BASE_CSS}
  .frame { height: 100%; display: grid; grid-template-columns: 430px 1fr; gap: 48px; align-items: center; padding: 0 56px 0 72px; }
  .copy { display: grid; gap: 22px; }
  h1 { font-size: 46px; line-height: 1.1; }
  .lede { font-size: 20px; line-height: 1.5; }
  </style></head><body><div class="frame">
    <div class="copy"><div class="brand">${mark(34)}${product}</div><h1>${title}</h1><p class="lede">${lede}</p></div>
    <div>${stage}</div>
  </div></body></html>`;
}

function popupStage(popupUrl, host) {
  return `<div class="window" style="width:700px;height:620px">${windowChrome(host, { extOn: true })}
    <div class="win-body">${COURSE_PAGE}</div>
    <iframe src="${popupUrl}" width="360" height="520" style="position:absolute;top:50px;right:12px;border-radius:12px;box-shadow:0 18px 50px rgba(10,12,30,.45),0 0 0 1px rgba(0,0,0,.25)"></iframe>
  </div>`;
}

// ── Browser extension ───────────────────────────────────────────────────────

const images = [];
function record(file, width, height, alt) {
  images.push({ file: file.slice(out.length + 1), width, height, alt });
}

async function browserExtension() {
  const dir = join(out, "browser-extension");
  const popupHtml = join(ext, "popup/popup.html");
  const first = '<script src="theme.js"></script>';

  // 1. Live load, focus off.
  const live = extensionPage(popupHtml, "popup-live", stub(PAIRED, { "/state": STATE, "/actions/focus": { active: false } }), first);
  let page = join(work, "be-1.html");
  writeFileSync(
    page,
    screenshotFrame({
      title: "See how loaded you are, from the toolbar",
      lede: "CLR reads the rhythm of your work, never what's on the page, and shows your load and what's behind it.",
      stage: popupStage(live, "canvas.state.edu/courses/310"),
    })
  );
  shoot(url(page), join(dir, "screenshot-1.png"), 1280, 800);
  record(join(dir, "screenshot-1.png"), 1280, 800, "The CLR popup over a course page: load 63%, deep focus, and what makes it up");

  // 2. Focus mode on.
  const focus = {
    active: true,
    duration_minutes: 50,
    elapsed_minutes: 18,
    block_tabs: true,
    blocked_sites: STARTER_SITES,
  };
  const on = extensionPage(popupHtml, "popup-focus", stub(PAIRED, { "/state": STATE, "/actions/focus": focus }), first);
  page = join(work, "be-2.html");
  writeFileSync(
    page,
    screenshotFrame({
      title: "Focus with one click",
      lede: "Focus mode blocks the sites you chose and silences notifications until the session ends.",
      stage: popupStage(on, "canvas.state.edu/courses/310"),
    })
  );
  shoot(url(page), join(dir, "screenshot-2.png"), 1280, 800);
  record(join(dir, "screenshot-2.png"), 1280, 800, "Focus mode running in the popup: 18 of 50 minutes, 7 sites blocked");

  // 3. A blocked site during focus: the real content script's overlay.
  const contentStore = {
    focusActive: true,
    blockTabs: true,
    blockedSites: STARTER_SITES,
    focusDuration: 50,
    focusStartedAt: -18 * 60000 - 20000,
    passesUsed: 1,
    passes: {},
    appTheme: "dark",
    dashboardUrl: "https://app.invalid",
  };
  const read = (f) => readFileSync(join(ext, f), "utf8");
  const blocked = join(work, "blocked.html");
  writeFileSync(
    blocked,
    `<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;font-family:system-ui,sans-serif;background:#fff}
     .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:18px;padding:24px}.grid div{aspect-ratio:16/9;background:#e9ebf2;border-radius:10px}</style></head>
     <body><div style="height:56px;border-bottom:1px solid #eee"></div><div class="grid">${"<div></div>".repeat(9)}</div>
     ${stub(contentStore)}
     <script>${read("clr-tokens.js")}</script><script>${read("clr-icons.js")}</script>
     <script>(function (location) {\n${read("content.js")}\n})({ hostname: "www.youtube.com", protocol: "https:", href: "https://www.youtube.com/" });</script>
     </body></html>`
  );
  page = join(work, "be-3.html");
  writeFileSync(
    page,
    screenshotFrame({
      title: "Distracting sites wait until you're done",
      lede: "Only the sites on your list are paused. If you really need one, take a five-minute pass.",
      stage: `<div class="window" style="width:700px;height:620px">${windowChrome("youtube.com")}
        <div class="win-body"><iframe src="${url(blocked)}" style="width:100%;height:100%"></iframe></div></div>`,
    })
  );
  shoot(url(page), join(dir, "screenshot-3.png"), 1280, 800);
  record(join(dir, "screenshot-3.png"), 1280, 800, "A distracting site paused during focus mode, with Back to work and a five-minute pass");

  promo(dir, "Cognitive Load Router", "Focus that fits how loaded you are");
}

// ── LMS connector ───────────────────────────────────────────────────────────

/** Run the web app with its mock engine and photograph the task list. */
async function appTasks(file, width, height) {
  const frontend = join(root, "frontend");
  const port = 5191;
  const vite = spawn(process.execPath, [join(frontend, "node_modules/vite/bin/vite.js"), "--port", String(port), "--strictPort"], {
    cwd: frontend,
    env: { ...process.env, VITE_MOCK: "1" },
    stdio: "ignore",
  });
  try {
    const base = `http://localhost:${port}`;
    for (let i = 0; ; i++) {
      try {
        if ((await fetch(base)).ok) break;
      } catch (_) {
        // not up yet
      }
      if (i > 120) throw new Error("The web app's dev server didn't start");
      await new Promise((r) => setTimeout(r, 500));
    }
    // A first visit compiles the app; a second one is quick.
    shoot(`${base}/?mockauth=in#/tasks`, file, width, height, { scale: 2, wait: 15000 });
    shoot(`${base}/?mockauth=in#/tasks`, file, width, height, { scale: 2, wait: 8000 });
  } finally {
    vite.kill();
  }
}

async function lmsConnector() {
  const dir = join(out, "lms-connector");

  // 1. Deadlines in the app's task list.
  const app = join(work, "app-tasks.png");
  await appTasks(app, 1184, 590);
  let page = join(work, "lms-1.html");
  writeFileSync(
    page,
    `<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><style>${BASE_CSS}
     .frame { height: 100%; padding: 40px 48px 0; display: grid; grid-template-rows: auto 1fr; gap: 28px; }
     .copy { display: flex; align-items: center; gap: 28px; }
     h1 { font-size: 38px; line-height: 1.1; white-space: nowrap; }
     .lede { font-size: 18px; line-height: 1.45; max-width: 560px; }
     .shot { width: 1184px; height: 590px; display: block; }
     </style></head><body><div class="frame">
       <div class="copy">${mark(52)}<div style="display:grid;gap:8px"><h1>Your deadlines, in the right order</h1>
         <p class="lede">Assignments and quizzes from your LMS land in CLR. Anything due within a day goes first.</p></div></div>
       <div class="window" style="width:1184px;height:640px;border-bottom-left-radius:0;border-bottom-right-radius:0">${windowChrome("Tasks · Cognitive Load Router", { title: true })}
         <div class="win-body"><img class="shot" src="${url(app)}" alt=""></div></div>
     </div></body></html>`
  );
  shoot(url(page), join(dir, "screenshot-1.png"), 1280, 800);
  record(join(dir, "screenshot-1.png"), 1280, 800, "The CLR task list with a quiz due today on top and an essay due Thursday, each with a link to the LMS");

  // 2. The connector's options: paired, a school's own Canvas, deadlines on.
  const storage = {
    ...PAIRED,
    lmsSites: [{ id: "lms-site-canvas-state-edu", host: "canvas.state.edu", pattern: "https://canvas.state.edu/*" }],
    deadlines: { enabled: true, feedUrl: "", canvasAt: {}, last: { at: -6 * 60000, source: "Canvas", found: 7, added: 2, updated: 5 } },
  };
  const options = extensionPage(join(lms, "options.html"), "lms-options", stub(storage, { "/devices/whoami": { kind: "lms" } }, lmsVersion), '<script src="clr-client.js"></script>');
  page = join(work, "lms-2.html");
  writeFileSync(
    page,
    screenshotFrame({
      product: "CLR LMS Connector",
      title: "Works with your school's LMS",
      lede: "Canvas works on its own. For Moodle, Blackboard and others, paste your calendar address. It stays in your browser.",
      stage: `<div class="window" style="width:700px;height:752px;background:#0f0f1e">${windowChrome("CLR LMS Connector options", { title: true })}
        <div class="win-body" style="display:grid;justify-content:center"><iframe src="${options}" style="width:470px;height:800px;zoom:.88"></iframe></div></div>`,
    })
  );
  shoot(url(page), join(dir, "screenshot-2.png"), 1280, 800);
  record(join(dir, "screenshot-2.png"), 1280, 800, "The LMS connector's options: connected, a school's own Canvas address, and deadlines imported 6 minutes ago");

  promo(dir, "CLR LMS Connector", "Your deadlines, ordered for how you're doing");
}

// ── Promo tiles ─────────────────────────────────────────────────────────────

function promo(dir, name, line) {
  for (const [file, w, h, size] of [
    ["promo-small.png", 440, 280, "small"],
    ["marquee.png", 1400, 560, "large"],
  ]) {
    const big = size === "large";
    const page = join(work, `${dir.split("/").pop()}-${file}.html`);
    writeFileSync(
      page,
      `<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><style>${BASE_CSS}
       .tile { height: 100%; display: flex; align-items: center; gap: ${big ? 56 : 22}px; padding: 0 ${big ? 120 : 34}px; }
       h1 { font-size: ${big ? 64 : 27}px; line-height: 1.08; }
       .lede { font-size: ${big ? 30 : 15}px; line-height: 1.35; margin-top: ${big ? 18 : 8}px; }
       </style></head><body><div class="tile">${mark(big ? 200 : 88)}<div><h1>${name}</h1><p class="lede">${line}</p></div></div></body></html>`
    );
    shoot(url(page), join(dir, file), w, h);
    record(join(dir, file), w, h, `${name}: ${line}`);
  }
}

try {
  await browserExtension();
  await lmsConnector();
  writeFileSync(join(out, "images.json"), JSON.stringify({ note: "Made by plugins/scripts/store-images.mjs; checked by check-store-images.mjs.", images }, null, 2) + "\n");
  console.log(`Wrote ${images.length} store images to plugins/store/`);
} finally {
  rmSync(work, { recursive: true, force: true });
}
