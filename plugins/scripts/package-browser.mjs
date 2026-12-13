#!/usr/bin/env node
/**
 * Packages the browser extension and the LMS connector for the stores, from the
 * same files: a Chrome zip (the manifest as it is) and a Firefox zip.
 *
 * Firefox differs only in its manifest:
 *   - the background runs as an event page from a list of scripts (Firefox has
 *     no background service worker); background.js loads clr-client.js with
 *     importScripts only where that exists;
 *   - an add-on id, and what the add-on collects (data_collection_permissions,
 *     which addons.mozilla.org requires and Firefox 140+ shows at install).
 *
 *   node plugins/scripts/package-browser.mjs          writes plugins/dist/*.zip
 *   node plugins/scripts/package-browser.mjs --check  checks only (CI)
 *
 * Both modes check that every file a manifest names is there.
 */
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync } from "node:child_process";

const plugins = join(dirname(fileURLToPath(import.meta.url)), "..");
const dist = join(plugins, "dist");
const checkOnly = process.argv.includes("--check");

/** Firefox 140 is the first to understand data_collection_permissions (142 on Android). */
const FIREFOX_MIN = "140.0";
const FIREFOX_ANDROID_MIN = "142.0";

const EXTENSIONS = {
  "browser-extension": {
    id: "browser@cognitiveloadrouter.app",
    // Tab and page addresses (the engine keeps the site name only), scrolling and idle.
    collects: ["browsingActivity", "websiteActivity"],
  },
  "lms-connector": {
    id: "lms@cognitiveloadrouter.app",
    // LMS page addresses, course names and page titles, and what the student does there.
    collects: ["browsingActivity", "websiteActivity", "websiteContent"],
  },
};

/** Folders and files that are for development, not the package. */
const LEAVE_OUT = new Set(["scripts", "dist", "node_modules", ".DS_Store"]);

const problems = [];

/** Every file a manifest points at. */
function namedFiles(m) {
  const files = new Set();
  const add = (f) => f && files.add(f);
  add(m.background?.service_worker);
  (m.background?.scripts ?? []).forEach(add);
  Object.values(m.icons ?? {}).forEach(add);
  Object.values(m.action?.default_icon ?? {}).forEach(add);
  add(m.action?.default_popup);
  add(m.options_page);
  add(m.options_ui?.page);
  for (const cs of m.content_scripts ?? []) [...(cs.js ?? []), ...(cs.css ?? [])].forEach(add);
  return [...files];
}

/** The scripts a service worker pulls in with importScripts(...). */
function imported(dir, worker) {
  const src = readFileSync(join(dir, worker), "utf8");
  return [...src.matchAll(/importScripts\(([^)]*)\)/g)].flatMap((m) =>
    [...m[1].matchAll(/["']([^"']+)["']/g)].map((q) => q[1])
  );
}

function firefoxManifest(name, dir, m) {
  const { id, collects } = EXTENSIONS[name];
  const worker = m.background?.service_worker;
  const out = structuredClone(m);
  if (worker) {
    const src = readFileSync(join(dir, worker), "utf8");
    if (/importScripts\(/.test(src) && !/typeof importScripts/.test(src)) {
      problems.push(`${name}/${worker}: guard importScripts (typeof importScripts === "function") so it also runs as a Firefox event page`);
    }
    out.background = { scripts: [...imported(dir, worker), worker] };
  }
  out.browser_specific_settings = {
    gecko: { id, strict_min_version: FIREFOX_MIN, data_collection_permissions: { required: collects } },
    gecko_android: { strict_min_version: FIREFOX_ANDROID_MIN },
  };
  return out;
}

if (!checkOnly) {
  rmSync(dist, { recursive: true, force: true });
  mkdirSync(dist, { recursive: true });
}

for (const name of Object.keys(EXTENSIONS)) {
  const dir = join(plugins, name);
  const chrome = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"));
  const firefox = firefoxManifest(name, dir, chrome);

  for (const [browser, m] of [["chrome", chrome], ["firefox", firefox]]) {
    for (const f of namedFiles(m)) {
      if (!existsSync(join(dir, f))) problems.push(`${name} (${browser}): ${f} is named in the manifest but missing`);
    }
    if (checkOnly) continue;
    const stage = join(dist, browser, name);
    mkdirSync(stage, { recursive: true });
    for (const entry of readdirSync(dir)) {
      if (LEAVE_OUT.has(entry) || entry === "manifest.json") continue;
      cpSync(join(dir, entry), join(stage, entry), { recursive: true });
    }
    writeFileSync(join(stage, "manifest.json"), JSON.stringify(m, null, 2) + "\n");
    const zip = join(dist, `${name}-${browser}-${m.version}.zip`);
    execFileSync("zip", ["-q", "-r", "-X", zip, "."], { cwd: stage });
    console.log(`Wrote ${zip}`);
  }
}

if (problems.length) {
  console.error(problems.map((p) => `✗ ${p}`).join("\n"));
  process.exit(1);
}
console.log(checkOnly ? "Both extensions package for Chrome and Firefox." : `Packages are in ${dist}`);
