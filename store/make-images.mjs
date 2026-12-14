#!/usr/bin/env node
/**
 * Makes the phone app's store images from the real app, so they never drift
 * from what a student sees. The app runs with its mock engine (VITE_MOCK=1,
 * signed in as the sample student) and headless Chrome takes each picture at
 * a phone's size:
 *
 *   store/google-play/phone-{1..4}.png        1080 × 1920  (360 × 640 at 3×)
 *   store/google-play/feature-graphic.png     1024 × 500
 *   store/google-play/icon-512.png            512 × 512, full-bleed (Play rounds it)
 *   store/app-store/iphone-6.9-{1..4}.png     1320 × 2868  (440 × 956 at 3×, the size App Store Connect asks for)
 *
 * Needs Google Chrome or Chromium (CHROME=/path/to/chrome if it isn't found)
 * and the web app's packages (npm ci in frontend/). From the repo root:
 *
 *   node store/make-images.mjs
 *
 * node store/check.mjs checks them and the listing text in CI.
 */
import { spawn, spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { deflateSync } from "node:zlib";
import { createRequire } from "node:module";

// The web app's own copy of resvg (it draws the icons).
const { Resvg } = createRequire(join(dirname(fileURLToPath(import.meta.url)), "../frontend/package.json"))("@resvg/resvg-js");

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const store = join(root, "store");
const work = mkdtempSync(join(tmpdir(), "clr-store-app-"));

function findChrome() {
  const candidates = [
    process.env.CHROME,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
  ].filter(Boolean);
  for (const c of candidates) if (existsSync(c)) return c;
  for (const name of ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]) {
    const r = spawnSync("which", [name], { encoding: "utf8" });
    if (r.status === 0) return r.stdout.trim();
  }
  throw new Error("Couldn't find Chrome: set CHROME=/path/to/chrome");
}
const chrome = findChrome();

// ── RGB PNGs ────────────────────────────────────────────────────────────────
// Chrome's screenshots have an alpha channel, which the stores don't want.
// Resvg decodes the picture (drawn as an SVG <image>), and it's written back
// as a 24-bit RGB PNG.
const CRC = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}
function rgbPng(png, width, height) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="${width}" height="${height}"><image width="${width}" height="${height}" xlink:href="data:image/png;base64,${png.toString("base64")}"/></svg>`;
  const { pixels } = new Resvg(svg, { fitTo: { mode: "original" } }).render();
  const rows = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++) {
    const o = y * (width * 3 + 1);
    for (let x = 0, i = y * width * 4, j = o + 1; x < width; x++, i += 4, j += 3) {
      rows[j] = pixels[i];
      rows[j + 1] = pixels[i + 1];
      rows[j + 2] = pixels[i + 2];
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(rows, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

function shoot(page, file, width, height, { scale = 3, wait = 6000 } = {}) {
  mkdirSync(dirname(file), { recursive: true });
  const res = spawnSync(
    chrome,
    [
      "--headless=new",
      "--disable-gpu",
      "--hide-scrollbars",
      "--no-first-run",
      "--no-default-browser-check",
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

/** The four screens, in the order the stores show them. */
const SCREENS = [
  ["now", "Now: the live load gauge, the state, and what CLR is doing about it"],
  ["focus", "Focus: a Pomodoro sized to your load, with distractions blocked"],
  ["tasks", "Tasks: ordered by how loaded you are, deadlines first"],
  ["history", "History: your load through the day, and your focus sessions"],
];

const listed = [];

/** A headless Chrome driven over the DevTools protocol, so the page can be
    laid out at a phone's width (a headless window can't be narrower than
    about 500 px). */
async function devtools() {
  const port = 9341;
  const proc = spawn(chrome, [
    "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
    `--user-data-dir=${join(work, "cdp-profile")}`, `--remote-debugging-port=${port}`, "about:blank",
  ], { stdio: "ignore" });
  let targets;
  for (let i = 0; ; i++) {
    try {
      targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      if (targets.some((t) => t.type === "page")) break;
    } catch (_) {
      // not up yet
    }
    if (i > 100) throw new Error("Chrome's DevTools didn't start");
    await new Promise((r) => setTimeout(r, 200));
  }
  const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r, { once: true }));
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", (e) => {
    const msg = JSON.parse(e.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg);
      pending.delete(msg.id);
    }
  });
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const n = ++id;
      pending.set(n, (msg) => (msg.error ? reject(new Error(`${method}: ${msg.error.message}`)) : resolve(msg.result)));
      ws.send(JSON.stringify({ id: n, method, params }));
    });
  return {
    async shoot(url, file, width, height, settle = 3500) {
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 3, mobile: true });
      await send("Page.navigate", { url });
      await new Promise((r) => setTimeout(r, settle));
      const { data } = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
      mkdirSync(dirname(file), { recursive: true });
      // Re-encoded as RGB: the stores want no alpha channel.
      writeFileSync(file, rgbPng(Buffer.from(data, "base64"), width * 3, height * 3));
    },
    close() {
      ws.close();
      proc.kill();
    },
  };
}

async function app() {
  const frontend = join(root, "frontend");
  const port = 5192;
  const vite = spawn(process.execPath, [join(frontend, "node_modules/vite/bin/vite.js"), "--port", String(port), "--strictPort"], {
    cwd: frontend,
    env: { ...process.env, VITE_MOCK: "1" },
    stdio: "ignore",
  });
  let chromeTab;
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
    chromeTab = await devtools();
    // A first visit compiles the app; later ones are quick.
    await chromeTab.shoot(`${base}/?mockauth=in#/now`, join(work, "warm.png"), 360, 640, 15000);
    for (const [set, prefix, w, h] of [
      ["google-play", "phone", 360, 640],
      ["app-store", "iphone-6.9", 440, 956],
    ]) {
      for (const [i, [route, alt]] of SCREENS.entries()) {
        const file = `${set}/${prefix}-${i + 1}.png`;
        await chromeTab.shoot(`${base}/?mockauth=in#/${route}`, join(store, file), w, h);
        listed.push({ file, width: w * 3, height: h * 3, alt });
      }
    }
  } finally {
    chromeTab?.close();
    vite.kill();
  }
}

/** Google Play's feature graphic: the mark and the one-line pitch on the app's navy. */
function featureGraphic() {
  const mark = readFileSync(join(root, "design/assets/Logos/clr-mark.svg"), "utf8")
    .replace(/<title>.*?<\/title>/, "")
    .replace(/width="\d+" height="\d+"/, 'width="220" height="220" style="border-radius:48px;display:block"');
  const page = join(work, "feature.html");
  writeFileSync(
    page,
    `<!doctype html><html><head><meta charset="utf-8"><style>
     html,body{margin:0;width:1024px;height:500px;background:#0d0d1f;color:#f4f4fb;font-family:-apple-system,"Segoe UI",Roboto,sans-serif}
     .tile{display:flex;align-items:center;gap:56px;height:100%;padding:0 80px;box-sizing:border-box}
     h1{font-size:58px;line-height:1.05;margin:0;letter-spacing:-0.02em}
     p{font-size:27px;line-height:1.35;margin:18px 0 0;color:#b9b9d8}
     </style></head><body><div class="tile">${mark}<div><h1>Cognitive Load Router</h1><p>Study with your brain, not against it.</p></div></div></body></html>`
  );
  const file = join(store, "google-play/feature-graphic.png");
  shoot(pathToFileURL(page).href, file, 1024, 500, { scale: 1, wait: 1000 });
  listed.push({ file: "google-play/feature-graphic.png", width: 1024, height: 500, alt: "Cognitive Load Router: Study with your brain, not against it." });
  copyFileSync(join(root, "frontend/public/icons/maskable-512.png"), join(store, "google-play/icon-512.png"));
  listed.push({ file: "google-play/icon-512.png", width: 512, height: 512, alt: "The CLR mark" });
}

try {
  await app();
  featureGraphic();
  writeFileSync(join(store, "images.json"), JSON.stringify({ note: "Made by store/make-images.mjs; checked by store/check.mjs.", images: listed }, null, 2) + "\n");
  // The landing page (frontend/public/about/) shows the same phone screenshots.
  const screens = join(root, "frontend/public/about/screens");
  mkdirSync(screens, { recursive: true });
  for (let n = 1; n <= 4; n++) copyFileSync(join(store, `google-play/phone-${n}.png`), join(screens, `phone-${n}.png`));
  console.log(`Wrote ${listed.length} store images to store/, and the landing page's screenshots`);
} finally {
  rmSync(work, { recursive: true, force: true });
}
