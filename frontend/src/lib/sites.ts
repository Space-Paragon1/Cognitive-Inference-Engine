/* Site addresses for the blocked-sites list. The same rules as the engine's
   normalize_site (engine/settings.py), so the app can explain a bad entry
   before it is saved. */

export const MAX_BLOCKED_SITES = 100;

const HOSTNAME = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$/;

/** "https://www.Reddit.com/r/x" -> "reddit.com". Null if it isn't a site address. */
export function normalizeSite(raw: string): string | null {
  let text = raw.trim().toLowerCase();
  if (!text) return null;
  if (!text.includes("://")) text = `http://${text}`;
  let host: string;
  try {
    // URL also turns names in other scripts into their ASCII form, as the engine does.
    host = new URL(text).hostname;
  } catch {
    return null;
  }
  host = host.replace(/\.+$/, "");
  if (host.startsWith("www.")) host = host.slice(4);
  return HOSTNAME.test(host) ? host : null;
}

/** "3 sites", "1 site". */
export function siteCount(n: number): string {
  return `${n} site${n === 1 ? "" : "s"}`;
}
