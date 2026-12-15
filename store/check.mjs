#!/usr/bin/env node
// Checks the phone app's store listings (store/listings.json) against each
// store's limits, and the images (store/images.json, made by make-images.mjs)
// against the sizes Google Play and App Store Connect take: 24-bit RGB PNGs
// with no alpha channel. Run from the repo root: node store/check.mjs
import { existsSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const dir = "store";
let failures = 0;
const fail = (msg) => {
  console.error(`✗ ${msg}`);
  failures += 1;
};

// ── Text ────────────────────────────────────────────────────────────────────
const L = JSON.parse(readFileSync(join(dir, "listings.json"), "utf8"));
const LIMITS = {
  googlePlay: { title: 30, shortDescription: 80, fullDescription: 4000 },
  appStore: { name: 30, subtitle: 30, promotionalText: 170, description: 4000, keywords: 100 },
  // Chrome Web Store and Firefox Add-ons: the tighter of the two limits (a
  // Chrome summary is 132 characters, a Firefox name 50).
  browserExtension: { name: 50, summary: 132, description: 16000 },
  lmsConnector: { name: 50, summary: 132, description: 16000 },
};
for (const [store, fields] of Object.entries(LIMITS)) {
  for (const [field, max] of Object.entries(fields)) {
    const text = L[store]?.[field];
    if (typeof text !== "string" || !text.trim()) fail(`${store}.${field} is empty`);
    else if ([...text].length > max) fail(`${store}.${field} is ${[...text].length} characters; the limit is ${max}`);
  }
}
// App Store keywords: comma-separated, no spaces after commas (they count).
if (/,\s/.test(L.appStore.keywords)) fail("appStore.keywords: no spaces after commas");
// Neither store allows a claim that CLR diagnoses or treats anything.
for (const [store, fields] of Object.entries(LIMITS)) {
  for (const field of Object.keys(fields)) {
    const text = (L[store]?.[field] ?? "").toLowerCase();
    if (/\b(cures?|treats?|diagnos(e|es|is)|adhd|anxiety|clinically)\b/.test(text.replace("doesn't diagnose anything", ""))) {
      fail(`${store}.${field} makes a health claim`);
    }
  }
}
for (const key of ["privacyPolicyUrl", "accountDeletionUrl"]) {
  if (!/^https:\/\//.test(L.googlePlay[key] ?? "")) fail(`googlePlay.${key} must be an https address`);
}
// The extension stores show the manifest's name and description, so the
// listing has to say the same thing.
for (const [store, folder] of [["browserExtension", "browser-extension"], ["lmsConnector", "lms-connector"]]) {
  const manifest = JSON.parse(readFileSync(join("plugins", folder, "manifest.json"), "utf8"));
  if (manifest.name !== L[store].name) fail(`${store}.name differs from plugins/${folder}/manifest.json`);
  if (manifest.description !== L[store].summary) fail(`${store}.summary differs from the description in plugins/${folder}/manifest.json`);
  for (const key of ["homepageUrl", "privacyPolicyUrl"]) {
    if (!/^https:\/\//.test(L[store][key] ?? "")) fail(`${store}.${key} must be an https address`);
  }
}
// The VS Code Marketplace and Open VSX read package.json.
const vsc = JSON.parse(readFileSync(join("plugins", "vscode-extension", "package.json"), "utf8"));
if (!vsc.description || vsc.description.length > 200) fail("plugins/vscode-extension/package.json: description is empty or over 200 characters");
if (!Array.isArray(vsc.keywords) || vsc.keywords.length > 30) fail("plugins/vscode-extension/package.json: the Marketplace takes at most 30 keywords");
if (/telemetry/i.test(`${vsc.description} ${L.browserExtension.summary} ${L.lmsConnector.summary}`)) {
  fail('Say what a source notices in plain words: no "telemetry" in a store summary');
}

// ── Images ──────────────────────────────────────────────────────────────────
const SIZES = {
  "google-play/phone-": [[1080, 1920]],
  "google-play/feature-graphic": [[1024, 500]],
  "google-play/icon-512": [[512, 512]],
  "app-store/iphone-6.9-": [[1320, 2868], [1290, 2796]],
};
function pngHeader(buf) {
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (buf.length < 29 || sig.some((b, i) => buf[i] !== b)) return null;
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20), depth: buf[24], color: buf[25] };
}
const { images } = JSON.parse(readFileSync(join(dir, "images.json"), "utf8"));
const count = (prefix) => images.filter((i) => i.file.startsWith(prefix)).length;
for (const img of images) {
  const path = join(dir, img.file);
  if (!existsSync(path)) {
    fail(`${img.file} is listed but missing. Run node store/make-images.mjs`);
    continue;
  }
  const head = pngHeader(readFileSync(path));
  const sizes = Object.entries(SIZES).find(([p]) => img.file.startsWith(p))?.[1];
  if (!head) fail(`${img.file} isn't a PNG`);
  else if (!sizes) fail(`${img.file}: no store takes this kind of image`);
  else {
    if (!sizes.some(([w, h]) => w === head.width && h === head.height)) fail(`${img.file} is ${head.width}×${head.height}`);
    // The Play icon may have alpha; screenshots and the feature graphic may not.
    if (!img.file.includes("icon-512") && (head.depth !== 8 || head.color !== 2)) fail(`${img.file}: must be 24-bit RGB with no alpha`);
  }
  if (statSync(path).size > 8 * 1024 * 1024) fail(`${img.file} is over 8 MB`);
  if (!img.alt || img.alt.length < 10) fail(`${img.file}: describe it in "alt"`);
}
if (count("google-play/phone-") < 2 || count("google-play/phone-") > 8) fail("Google Play takes 2 to 8 phone screenshots");
if (count("app-store/iphone-6.9-") < 1 || count("app-store/iphone-6.9-") > 10) fail("App Store Connect takes 1 to 10 iPhone screenshots");
if (!count("google-play/feature-graphic")) fail("Google Play needs a feature graphic (1024×500)");

// The landing page shows the Play screenshots; its copies must be the same files.
for (let n = 1; n <= 4; n++) {
  const copy = join(dir, "..", "frontend/public/about/screens", `phone-${n}.png`);
  const original = join(dir, `google-play/phone-${n}.png`);
  if (!existsSync(copy) || !readFileSync(copy).equals(readFileSync(original))) {
    fail(`frontend/public/about/screens/phone-${n}.png differs from store/google-play/phone-${n}.png. Run node store/make-images.mjs`);
  }
}

if (failures) {
  console.error(`\n${failures} problem(s) with the store listings`);
  process.exit(1);
}
console.log(`Store listings are ready (Google Play, App Store and extension text, ${images.length} images)`);
