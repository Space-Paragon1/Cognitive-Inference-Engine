/* The web app's Content-Security-Policy, made from the built page so it always
   matches it: the inline theme script is allowed by its hash, and the app may
   talk only to itself and the engine it was built for (VITE_API_URL).

   The Dockerfile runs this after the build and Caddy imports the result:
     node scripts/csp.mjs dist/index.html > csp.caddy
*/
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

/** sha256 sources for every inline <script> (one without a src). */
export function inlineScriptHashes(html) {
  const hashes = [];
  for (const m of html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)) {
    hashes.push(`'sha256-${createHash("sha256").update(m[1], "utf8").digest("base64")}'`);
  }
  return hashes;
}

/** "https://engine.example" and "wss://engine.example" for an API URL; none for the same origin. */
export function engineSources(apiUrl) {
  if (!apiUrl) return [];
  const url = new URL(apiUrl);
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new Error(`VITE_API_URL must be http(s): ${apiUrl}`);
  const ws = url.protocol === "https:" ? "wss:" : "ws:";
  return [url.origin, `${ws}//${url.host}`];
}

export function contentSecurityPolicy(html, apiUrl) {
  const directives = [
    ["default-src", "'self'"],
    ["script-src", "'self'", ...inlineScriptHashes(html)],
    // CSS modules are files; React sets inline styles through the DOM, which CSP allows.
    ["style-src", "'self'"],
    // Vite inlines the smallest font files as data: URLs; exports download as blob: URLs.
    ["font-src", "'self'", "data:"],
    ["img-src", "'self'", "data:", "blob:"],
    ["connect-src", "'self'", ...engineSources(apiUrl)],
    ["worker-src", "'self'"],
    ["manifest-src", "'self'"],
    ["object-src", "'none'"],
    ["base-uri", "'none'"],
    ["form-action", "'self'"],
    ["frame-ancestors", "'none'"],
  ];
  return directives.map((d) => d.join(" ")).join("; ");
}

/** The Caddyfile line. */
export function cspCaddy(html, apiUrl) {
  return `header Content-Security-Policy "${contentSecurityPolicy(html, apiUrl)}"\n`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const page = process.argv[2] ?? "dist/index.html";
  process.stdout.write(cspCaddy(readFileSync(page, "utf8"), process.env.VITE_API_URL ?? ""));
}
