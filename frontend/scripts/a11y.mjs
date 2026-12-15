// Accessibility checks on the app's source, run in CI (WCAG 2.1 AA).
//
//   node scripts/a11y.mjs
//
// - Colour contrast of the tokens in light and dark (scripts/contrast.mjs).
// - Text follows the Text size setting and the browser's font size: font sizes
//   and line heights are in rem, never px (1.4.4).
// - Controls have names: icon-only buttons have aria-label, images have alt,
//   and meters, sliders and progress bars are labelled (4.1.2, 1.1.1).
// - Every <button> says its type, so none submits a form by accident.
// The rest (focus order, focus rings, screen-reader names in the running app,
// layout at 150% text) is checked by hand: see docs/accessibility.md.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { check as checkContrast } from "./contrast.mjs";

const SRC = fileURLToPath(new URL("../src", import.meta.url));

function files(dir, ext) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) return files(p, ext);
    return ext.some((e) => p.endsWith(e)) && !/\.test\.[jt]sx?$/.test(p) ? [p] : [];
  });
}

/** Lines of CSS that size text in px: `font-size: 13px`, `line-height: 20px`, `font: 500 14px/20px …`. */
export function pxText(css) {
  const out = [];
  css.split("\n").forEach((line, i) => {
    const code = line.replace(/\/\*.*?\*\//g, "");
    if (/\b(font-size|line-height)\s*:\s*\d+(\.\d+)?px/.test(code) || /(^|[\s;{])(font|--text-[\w-]+)\s*:[^;]*\b\d+(\.\d+)?px/.test(code)) {
      out.push({ line: i + 1, text: line.trim() });
    }
  });
  return out;
}

/** Every JSX opening tag named `name` in the source, with its attributes text and line. */
export function tags(src, name) {
  const out = [];
  const re = new RegExp(`<${name}(?=[\\s/>])`, "g");
  let m;
  while ((m = re.exec(src))) {
    // Walk to the tag's closing ">", skipping {…} expressions and strings.
    let i = m.index + name.length + 1;
    let depth = 0;
    let quote = null;
    for (; i < src.length; i++) {
      const c = src[i];
      if (quote) {
        if (c === quote) quote = null;
      } else if (c === '"' || c === "'" || c === "`") quote = c;
      else if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === ">" && depth === 0) break;
    }
    out.push({ attrs: src.slice(m.index, i + 1), line: src.slice(0, m.index).split("\n").length });
  }
  return out;
}

const has = (attrs, name) => new RegExp(`(^|[\\s{])${name}(=|[\\s/>}])`).test(attrs) || attrs.includes("{...");

export function checkTsx(src) {
  const problems = [];
  for (const t of tags(src, "Button")) {
    if (/\biconOnly\b/.test(t.attrs) && !has(t.attrs, "aria-label") && !has(t.attrs, "aria-labelledby")) problems.push([t.line, "icon-only <Button> without aria-label"]);
  }
  for (const t of tags(src, "img")) {
    if (!has(t.attrs, "alt")) problems.push([t.line, "<img> without alt"]);
  }
  for (const t of tags(src, "button")) {
    if (!has(t.attrs, "type")) problems.push([t.line, "<button> without type"]);
  }
  for (const tag of ["span", "div", "svg"]) {
    for (const t of tags(src, tag)) {
      const role = /role="(meter|progressbar|slider)"/.exec(t.attrs);
      if (role && !has(t.attrs, "aria-label") && !has(t.attrs, "aria-labelledby")) problems.push([t.line, `role="${role[1]}" without aria-label`]);
    }
  }
  return problems;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const failures = [];
  const contrast = checkContrast(readFileSync(join(SRC, "styles/tokens.css"), "utf8"));
  failures.push(...contrast.failures.map((f) => `contrast: ${f}`));
  for (const f of files(SRC, [".css"])) {
    for (const p of pxText(readFileSync(f, "utf8"))) failures.push(`${relative(SRC, f)}:${p.line}: text sized in px (use rem): ${p.text}`);
  }
  for (const f of files(SRC, [".tsx"])) {
    for (const [line, what] of checkTsx(readFileSync(f, "utf8"))) failures.push(`${relative(SRC, f)}:${line}: ${what}`);
  }
  if (failures.length) {
    console.error(`Accessibility checks failed:\n  ${failures.join("\n  ")}`);
    process.exit(1);
  }
  console.log(`Accessibility checks pass: contrast (${contrast.rows.length} pairs), text in rem, names on icon buttons, images, meters and sliders.`);
}
