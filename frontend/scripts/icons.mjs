#!/usr/bin/env node
/**
 * Makes the web app's icons from the design system's mark
 * (design/assets/Logos/clr-mark.svg), so they never drift from it:
 *
 *   public/favicon.svg                 rounded tile, for browser tabs
 *   public/icons/favicon-32.png        the same, for browsers without SVG favicons
 *   public/icons/icon-{192,512}.png    rounded tile, for installed-app icons ("any")
 *   public/icons/maskable-{192,512}.png full-bleed tile; Android and others crop it
 *                                      to their own shape (the mark sits in the safe zone)
 *   public/icons/apple-touch-icon.png  full-bleed, 180 px; iOS rounds the corners itself
 *
 * and the Android app's PNGs, for each density (mdpi to xxxhdpi):
 *
 *   mipmap-DENSITY/ic_launcher.png            rounded tile (Android 7 and older)
 *   mipmap-DENSITY/ic_launcher_round.png      round tile (launchers that ask for round icons)
 *   mipmap-DENSITY/ic_launcher_foreground.png the mark on transparency (the adaptive icon
 *                                       itself uses the vector in drawable-v24)
 *   drawable, drawable-port-DENSITY, drawable-land-DENSITY: splash.png  the mark, 96 dp, on the app's background
 *
 * and the extensions' icons (rounded tile):
 *
 *   plugins/browser-extension/icons/icon-{16,32,48,128}.png
 *   plugins/lms-connector/icons/icon-{16,32,48,128}.png
 *   plugins/vscode-extension/icon.png   256 px, for the Marketplace and Open VSX
 *
 * Run from frontend/ after changing the mark: npm run icons
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Resvg } from "@resvg/resvg-js";

const here = dirname(fileURLToPath(import.meta.url));
const frontend = join(here, "..");
const mark = readFileSync(join(frontend, "../design/assets/Logos/clr-mark.svg"), "utf8");

const TILE = '<rect width="108" height="108" fill="#0d0d1f"></rect>';
if (!mark.includes(TILE)) throw new Error("clr-mark.svg changed shape: update the tile match in scripts/icons.mjs");
// Corner radius in the mark's 108-unit space (about 22%, like a launcher icon).
const rounded = mark.replace(TILE, '<rect width="108" height="108" rx="24" fill="#0d0d1f"></rect>');

function png(svg, size) {
  return new Resvg(svg, { fitTo: { mode: "width", value: size } }).render().asPng();
}

const pub = join(frontend, "public");
mkdirSync(join(pub, "icons"), { recursive: true });

writeFileSync(join(pub, "favicon.svg"), rounded.replace(/ width="216" height="216"/, ""));
const out = {
  "icons/favicon-32.png": png(rounded, 32),
  "icons/icon-192.png": png(rounded, 192),
  "icons/icon-512.png": png(rounded, 512),
  "icons/maskable-192.png": png(mark, 192),
  "icons/maskable-512.png": png(mark, 512),
  "icons/apple-touch-icon.png": png(mark, 180),
};
for (const [file, data] of Object.entries(out)) writeFileSync(join(pub, file), data);

console.log(`Wrote favicon.svg and ${Object.keys(out).length} PNG icons to ${pub}`);

// ── Android ─────────────────────────────────────────────────────────────────
const BG = "#0d0d1f";
// The mark's lines and nodes, without its tile, in its 108-unit space.
const art = mark
  .replace(/<svg[^>]*>/, "")
  .replace("</svg>", "")
  .replace(/<title>[\s\S]*?<\/title>/, "")
  .replace(TILE, "")
  .trim();
const svg = (w, h, body) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">${body}</svg>`;
const sized = (svgText, w) => new Resvg(svgText, { fitTo: { mode: "width", value: w } }).render().asPng();

const res = join(frontend, "android/app/src/main/res");
const DENSITIES = { mdpi: 1, hdpi: 1.5, xhdpi: 2, xxhdpi: 3, xxxhdpi: 4 };
const icon = 48; // dp, legacy launcher icon
const round = svg(108, 108, `<circle cx="54" cy="54" r="54" fill="${BG}"/>${art}`);
const foreground = svg(108, 108, art);
let android = 0;
for (const [name, scale] of Object.entries(DENSITIES)) {
  const dir = join(res, `mipmap-${name}`);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "ic_launcher.png"), sized(rounded, icon * scale));
  writeFileSync(join(dir, "ic_launcher_round.png"), sized(round, icon * scale));
  writeFileSync(join(dir, "ic_launcher_foreground.png"), sized(foreground, 108 * scale));
  android += 3;
}

// Splash: the screen-sized background with the mark at 96 dp in the middle,
// matching drawable/splash_screen.xml (the launch theme Android 12+ uses).
function splash(w, h, scale) {
  const size = 96 * scale;
  const body = `<rect width="${w}" height="${h}" fill="${BG}"/>` +
    `<g transform="translate(${(w - size) / 2} ${(h - size) / 2}) scale(${size / 108})">${art}</g>`;
  return sized(svg(w, h, body), w);
}
const PORTRAIT = { mdpi: [320, 480], hdpi: [480, 800], xhdpi: [720, 1280], xxhdpi: [960, 1600], xxxhdpi: [1280, 1920] };
for (const [name, [w, h]] of Object.entries(PORTRAIT)) {
  const scale = DENSITIES[name];
  for (const [orient, W, H] of [["port", w, h], ["land", h, w]]) {
    const dir = join(res, `drawable-${orient}-${name}`);
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, "splash.png"), splash(W, H, scale));
    android += 1;
  }
}
writeFileSync(join(res, "drawable/splash.png"), splash(480, 320, 1));
android += 1;
console.log(`Wrote ${android} Android icons and splash screens to ${res}`);

// ── Extensions ──────────────────────────────────────────────────────────────
const plugins = join(frontend, "../plugins");
let ext = 0;
for (const name of ["browser-extension", "lms-connector"]) {
  const dir = join(plugins, name, "icons");
  mkdirSync(dir, { recursive: true });
  for (const size of [16, 32, 48, 128]) {
    writeFileSync(join(dir, `icon-${size}.png`), png(rounded, size));
    ext += 1;
  }
}
writeFileSync(join(plugins, "vscode-extension/icon.png"), png(rounded, 256));
ext += 1;
console.log(`Wrote ${ext} extension icons to ${plugins}`);
