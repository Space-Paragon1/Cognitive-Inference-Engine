import { describe, expect, it } from "vitest";
import { checkTsx, pxText } from "./a11y.mjs";
import { check, ratio, themes } from "./contrast.mjs";

describe("contrast", () => {
  it("measures WCAG contrast", () => {
    expect(ratio("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(ratio("#ffffff", "#ffffff")).toBe(1);
    expect(ratio("#767676", "#ffffff")).toBeGreaterThanOrEqual(4.5);
  });
  it("reads both themes, light falling back to dark", () => {
    const t = themes(':root, [data-theme="dark"] {\n  --ink: #ffffff;\n  --bg: #000000;\n}\n[data-theme="light"] {\n  --ink: #000000;\n}\n');
    expect(t.dark).toEqual({ ink: "#ffffff", bg: "#000000" });
    expect(t.light).toEqual({ ink: "#000000", bg: "#000000" });
  });
  it("fails a pair below AA", () => {
    const css = ':root, [data-theme="dark"] {\n  --ink: #333333;\n  --bg: #000000;\n}\n[data-theme="light"] {\n}\n';
    expect(check(css).failures.some((f) => f.includes("--ink on --bg"))).toBe(true);
  });
});

describe("text in rem", () => {
  it("finds px font sizes and line heights", () => {
    const css = ".a {\n  font-size: 13px;\n}\n.b {\n  line-height: 20px;\n}\n.c {\n  font: 500 14px/20px var(--font);\n}\n.d {\n  font-size: 0.8125rem;\n  padding: 12px;\n  font-size: min(0.75rem, 14px);\n}\n";
    expect(pxText(css).map((p) => p.line)).toEqual([2, 5, 8]);
  });
  it("ignores comments", () => {
    expect(pxText("--text-body: 400 0.9375rem/1.375rem var(--f); /* 16px minimum */")).toEqual([]);
  });
});

describe("names on controls", () => {
  it("wants aria-label on icon-only buttons", () => {
    expect(checkTsx(`<Button iconOnly icon={X} onClick={() => a > b} />`)).toEqual([[1, "icon-only <Button> without aria-label"]]);
    expect(checkTsx(`<Button iconOnly icon={X} aria-label="Close" />`)).toEqual([]);
    expect(checkTsx(`<Button variant="ghost">Close</Button>`)).toEqual([]);
  });
  it("wants alt on images and type on buttons", () => {
    expect(checkTsx(`<img src="a.png" />\n<button onClick={go}>Go</button>`)).toEqual([
      [1, "<img> without alt"],
      [2, "<button> without type"],
    ]);
    expect(checkTsx(`<img src="a.png" alt="" />\n<button type="button">Go</button>`)).toEqual([]);
  });
  it("wants a label on meters, sliders and progress bars", () => {
    expect(checkTsx(`<span role="meter" aria-valuenow={3}>`)).toEqual([[1, 'role="meter" without aria-label']]);
    expect(checkTsx(`<div role="progressbar" aria-labelledby="t">`)).toEqual([]);
  });
});
