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
 * and the iOS app's, in ios/App/App/Assets.xcassets (no alpha channel, which the App Store refuses):
 *
 *   AppIcon.appiconset/AppIcon-512@2x.png       full-bleed, 1024 px; iOS rounds the corners itself
 *   Splash.imageset/splash-2732x2732{-2,-1,}.png the mark, about 96 pt, on the app's background (1x, 2x, 3x)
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

// ── iOS ─────────────────────────────────────────────────────────────────────
// Resvg writes RGBA; the App Store refuses an icon with an alpha channel, so
// these are written as RGB PNGs.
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
// Node's zlib output differs between versions and machines, and CI checks that
// the committed images match this script byte for byte, so the pixels are
// compressed here: one deflate block with the fixed codes, where each run
// repeats the pixel to the left or the row above. Every zlib reads it.
const LEN_BASE = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258];
const LEN_EXTRA = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0];
const DIST_BASE = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577];
const DIST_EXTRA = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13];
function lastBelow(table, v) {
  let i = table.length - 1;
  while (table[i] > v) i--;
  return i;
}
function zlibDeflate(data, stride) {
  const out = [];
  let acc = 0;
  let nbits = 0;
  const bits = (value, n) => { // least significant bit first
    for (let k = 0; k < n; k++) {
      acc |= ((value >>> k) & 1) << nbits;
      if (++nbits === 8) { out.push(acc); acc = 0; nbits = 0; }
    }
  };
  const code = (value, n) => { // Huffman codes go most significant bit first
    for (let k = n - 1; k >= 0; k--) bits((value >>> k) & 1, 1);
  };
  const symbol = (s) => {
    if (s < 144) code(0x30 + s, 8);
    else if (s < 256) code(0x190 + s - 144, 9);
    else if (s < 280) code(s - 256, 7);
    else code(0xc0 + s - 280, 8);
  };
  const runAt = (i, d) => {
    if (i < d) return 0;
    let n = 0;
    while (n < 258 && i + n < data.length && data[i + n] === data[i + n - d]) n++;
    return n;
  };
  out.push(0x78, 0x01);
  bits(1, 1); // the last block
  bits(1, 2); // fixed codes
  for (let i = 0; i < data.length; ) {
    const left = runAt(i, 3);
    const up = left === 258 ? 0 : runAt(i, stride);
    const [len, dist] = up > left ? [up, stride] : [left, 3];
    if (len < 3) {
      symbol(data[i]);
      i += 1;
      continue;
    }
    const l = lastBelow(LEN_BASE, len);
    symbol(257 + l);
    bits(len - LEN_BASE[l], LEN_EXTRA[l]);
    const d = lastBelow(DIST_BASE, dist);
    code(d, 5);
    bits(dist - DIST_BASE[d], DIST_EXTRA[d]);
    i += len;
  }
  symbol(256);
  if (nbits) out.push(acc);
  let a = 1;
  let b = 0;
  for (const x of data) {
    a = (a + x) % 65521;
    b = (b + a) % 65521;
  }
  out.push(b >>> 8, b & 0xff, a >>> 8, a & 0xff);
  return Buffer.from(out);
}
function rgbPng(svgText, w) {
  const img = new Resvg(svgText, { fitTo: { mode: "width", value: w } }).render();
  const { width, height, pixels } = img;
  const rows = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++) {
    const o = y * (width * 3 + 1);
    rows[o] = 0; // no filter
    for (let x = 0, i = y * width * 4, j = o + 1; x < width; x++, i += 4, j += 3) {
      rows[j] = pixels[i];
      rows[j + 1] = pixels[i + 1];
      rows[j + 2] = pixels[i + 2];
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr.set([8, 2, 0, 0, 0], 8); // 8-bit RGB
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", zlibDeflate(rows, width * 3 + 1)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}
const assets = join(frontend, "ios/App/App/Assets.xcassets");
writeFileSync(join(assets, "AppIcon.appiconset/AppIcon-512@2x.png"), rgbPng(mark, 1024));
const SPLASH = 2732;
for (const [file, scale] of [["splash-2732x2732-2.png", 1], ["splash-2732x2732-1.png", 2], ["splash-2732x2732.png", 3]]) {
  const size = 96 * scale;
  const body = `<rect width="${SPLASH}" height="${SPLASH}" fill="${BG}"/>` +
    `<g transform="translate(${(SPLASH - size) / 2} ${(SPLASH - size) / 2}) scale(${size / 108})">${art}</g>`;
  writeFileSync(join(assets, "Splash.imageset", file), rgbPng(svg(SPLASH, SPLASH, body), SPLASH));
}
console.log(`Wrote the iOS icon and 3 splash screens to ${assets}`);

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
