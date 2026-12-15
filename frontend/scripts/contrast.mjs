// WCAG 2.1 AA contrast for CLR's colour tokens, in both themes.
//
//   node scripts/contrast.mjs          # check (CI); exits 1 on a failure
//   node scripts/contrast.mjs --table  # print every pair with its ratio
//
// Reads src/styles/tokens.css (dark: `:root, [data-theme="dark"]`; light:
// `[data-theme="light"]`, falling back to dark for a token it doesn't set) and
// checks the pairs the tokens promise in their comments: text at 4.5:1 (1.4.3),
// control edges and chart marks that carry meaning at 3:1 (1.4.11).
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const TOKENS = fileURLToPath(new URL("../src/styles/tokens.css", import.meta.url));

/** The `--name: value` pairs in the first block whose selector starts with `selector`. */
export function block(css, selector) {
  const at = css.indexOf(`${selector} {`) >= 0 ? css.indexOf(`${selector} {`) : css.indexOf(selector);
  if (at < 0) throw new Error(`tokens.css has no ${selector} block`);
  const body = css.slice(css.indexOf("{", at) + 1, css.indexOf("}", at));
  const out = {};
  for (const m of body.matchAll(/--([\w-]+):\s*([^;]+);/g)) out[m[1]] = m[2].trim();
  return out;
}

export function themes(css) {
  const dark = block(css, ':root, [data-theme="dark"]');
  const light = { ...dark, ...block(css, '[data-theme="light"]') };
  return { dark, light };
}

function rgb(hex) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) throw new Error(`not a #rrggbb colour: ${hex}`);
  return [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
}

function luminance(hex) {
  const [r, g, b] = rgb(hex).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** The WCAG contrast ratio of two #rrggbb colours, 1 to 21. */
export function ratio(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const TEXT = 4.5;
const UI = 3;
const CONTEXTS = ["deep-focus", "shallow-work", "stuck", "fatigue", "recovering", "unknown"];

/** [foreground, background, minimum, what it is]. */
export const PAIRS = [
  ...["ink", "ink-muted", "ink-subtle"].flatMap((fg) =>
    ["bg", "surface", "surface-raised"].map((bg) => [fg, bg, TEXT, "text"])
  ),
  ["ink", "surface-hover", TEXT, "text on a hovered row"],
  ["ink-muted", "surface-hover", TEXT, "text on a hovered row"],
  ["ink-subtle", "surface-sunken", TEXT, "captions in wells"],
  ["ink", "accent-soft", TEXT, "text on the reflection card and active nav"],
  ["ink-muted", "accent-soft", TEXT, "text on the reflection card"],
  ["ink-subtle", "accent-soft", TEXT, "captions on the reflection card"],
  ["ink-inverse", "surface-inverse", TEXT, "chart tooltips"],
  ...["bg", "surface", "accent-soft"].map((bg) => ["accent", bg, TEXT, "links and accent text"]),
  ["on-accent", "accent", TEXT, "primary button label"],
  ["on-accent", "accent-hover", TEXT, "primary button label, hovered"],
  ["on-critical", "critical", TEXT, "danger button label"],
  ...CONTEXTS.flatMap((c) =>
    ["surface", "surface-raised", `ctx-${c}-soft`].map((bg) => [`ctx-${c}`, bg, TEXT, "context label"])
  ),
  ...["positive", "caution", "critical"].flatMap((t) =>
    ["surface", `${t}-soft`].map((bg) => [t, bg, TEXT, "status text"])
  ),
  ["rest-ink", "rest-surface", TEXT, "break screen text"],
  ["rest-ink", "rest-surface-raised", TEXT, "break screen text"],
  ["rest-ink-muted", "rest-surface", TEXT, "break screen text"],
  ["rest-accent", "rest-surface", TEXT, "break screen accent text"],
  ["line-strong", "bg", UI, "control borders"],
  ["line-strong", "surface", UI, "control borders"],
  ["accent", "surface", UI, "focus ring and toggles"],
  ...CONTEXTS.filter((c) => c !== "unknown").map((c) => [`ctx-${c}-chart`, "surface", UI, "chart series"]),
  ["chart-threshold", "surface", UI, "threshold lines"],
];

export function check(css) {
  const failures = [];
  const rows = [];
  for (const [name, t] of Object.entries(themes(css))) {
    for (const [fg, bg, min, what] of PAIRS) {
      if (!(fg in t) || !(bg in t)) {
        failures.push(`${name}: --${fg} or --${bg} is missing`);
        continue;
      }
      const r = ratio(t[fg], t[bg]);
      rows.push({ theme: name, fg, bg, ratio: r, min, what });
      if (r < min) failures.push(`${name}: --${fg} on --${bg} is ${r.toFixed(2)}:1, needs ${min}:1 (${what})`);
    }
  }
  return { failures, rows };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { failures, rows } = check(readFileSync(TOKENS, "utf8"));
  if (process.argv.includes("--table")) {
    for (const r of rows) console.log(`${r.theme.padEnd(5)} ${r.ratio.toFixed(2).padStart(5)}:1 (≥${r.min}) --${r.fg} on --${r.bg}: ${r.what}`);
  }
  if (failures.length) {
    console.error(`Colour contrast below WCAG 2.1 AA:\n  ${failures.join("\n  ")}`);
    process.exit(1);
  }
  console.log(`Colour contrast meets WCAG 2.1 AA: ${rows.length} pairs in light and dark.`);
}
