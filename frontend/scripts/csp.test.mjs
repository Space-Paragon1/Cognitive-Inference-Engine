import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contentSecurityPolicy, cspCaddy, engineSources, inlineScriptHashes } from "./csp.mjs";

const sha = (s) => `'sha256-${createHash("sha256").update(s, "utf8").digest("base64")}'`;

describe("the web app's Content-Security-Policy", () => {
  it("allows the page's inline script by its hash, and no other inline script", () => {
    const html = '<head><script>\n  setTheme();\n</script></head><body><script type="module" crossorigin src="/assets/index-x.js"></script></body>';
    expect(inlineScriptHashes(html)).toEqual([sha("\n  setTheme();\n")]);
    const policy = contentSecurityPolicy(html, "");
    expect(policy).toContain(`script-src 'self' ${sha("\n  setTheme();\n")}`);
    expect(policy).not.toContain("unsafe-inline");
    expect(policy).not.toContain("unsafe-eval");
  });

  it("covers the theme script in index.html (Vite copies it unchanged)", () => {
    const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
    const hashes = inlineScriptHashes(html);
    expect(hashes).toHaveLength(1);
  });

  it("lets the app reach only itself and its engine, over HTTPS and secure websockets", () => {
    expect(engineSources("https://engine.example.app")).toEqual(["https://engine.example.app", "wss://engine.example.app"]);
    expect(engineSources("http://127.0.0.1:8765")).toEqual(["http://127.0.0.1:8765", "ws://127.0.0.1:8765"]);
    expect(engineSources("")).toEqual([]);
    expect(() => engineSources("javascript:alert(1)")).toThrow();
    const policy = contentSecurityPolicy("", "https://engine.example.app");
    expect(policy).toContain("connect-src 'self' https://engine.example.app wss://engine.example.app");
  });

  it("can't be framed and loads no plugins", () => {
    const policy = contentSecurityPolicy("", "");
    for (const d of ["frame-ancestors 'none'", "object-src 'none'", "base-uri 'none'", "default-src 'self'"]) {
      expect(policy).toContain(d);
    }
  });

  it("writes one Caddy header line with no quotes inside", () => {
    const line = cspCaddy("<script>x()</script>", "https://e.example");
    expect(line.startsWith('header Content-Security-Policy "')).toBe(true);
    expect(line.trim().endsWith('"')).toBe(true);
    expect(line.slice(32, -2)).not.toContain('"');
  });
});
