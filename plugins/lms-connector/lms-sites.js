/**
 * A school's own LMS address (canvas.myschool.edu, moodle.uni.ac.uk, …).
 *
 * The manifest runs the connector on the hosted Canvas, Blackboard and Moodle
 * addresses. For any other, the student adds it on the options page: the
 * connector asks for that one site, then registers its content script there.
 * content.js recognises the LMS from the page itself.
 *
 * Shared by the options page and the background worker (which re-registers the
 * sites when the browser starts). Kept in chrome.storage.local as "lmsSites".
 */

/* exported lmsSite, clrLmsSites, clrAddLmsSite, clrRemoveLmsSite, clrSyncLmsSites */

const LMS_SITES_KEY = "lmsSites";
const LMS_SCRIPT_PREFIX = "lms-";
/** The hosted addresses the manifest already covers. */
const HOSTED_LMS = /(^|\.)(instructure\.com|canvas\.com|blackboard\.com|moodle\.org|moodlecloud\.com)$/;

/**
 * Reads what the student typed. Returns { host, pattern, id } for a site to
 * add, or { error } in words for the options page.
 */
function lmsSite(input) {
  let text = String(input || "").trim();
  if (!text) return { error: "Enter your LMS address, like canvas.yourschool.edu." };
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = "https://" + text;
  let url;
  try {
    url = new URL(text);
  } catch (_) {
    return { error: "That doesn't look like a web address." };
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return { error: "That doesn't look like a web address." };
  }
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  if (!host.includes(".") || /^[\d.]+$/.test(host) || host.startsWith("[")) {
    return { error: "Enter the LMS's name, like canvas.yourschool.edu." };
  }
  // Not a mistake: the hosted addresses are read already. Good news, not an error.
  if (HOSTED_LMS.test(host)) return { notice: `${host} already works, with nothing to add.` };
  return { host, pattern: `${url.protocol}//${host}/*`, id: LMS_SCRIPT_PREFIX + host };
}

/** The sites the student added: [{ host, pattern, id }]. */
async function clrLmsSites() {
  const got = await chrome.storage.local.get(LMS_SITES_KEY);
  return Array.isArray(got[LMS_SITES_KEY]) ? got[LMS_SITES_KEY] : [];
}

/** Registers the content script on every added site CLR may read, and only those. */
async function clrSyncLmsSites() {
  const sites = await clrLmsSites();
  const registered = await chrome.scripting.getRegisteredContentScripts();
  const have = new Set(registered.map((s) => s.id));
  const want = new Set();
  for (const site of sites) {
    if (!(await chrome.permissions.contains({ origins: [site.pattern] }))) continue;
    want.add(site.id);
    if (have.has(site.id)) continue;
    await chrome.scripting.registerContentScripts([
      { id: site.id, matches: [site.pattern], js: ["content.js"], runAt: "document_idle", persistAcrossSessions: true },
    ]);
  }
  const stale = registered.map((s) => s.id).filter((id) => id.startsWith(LMS_SCRIPT_PREFIX) && !want.has(id));
  if (stale.length) await chrome.scripting.unregisterContentScripts({ ids: stale });
}

/** Saves a site the browser has already allowed, and starts reading it. */
async function clrAddLmsSite(site) {
  const sites = (await clrLmsSites()).filter((s) => s.id !== site.id);
  sites.push(site);
  await chrome.storage.local.set({ [LMS_SITES_KEY]: sites });
  await clrSyncLmsSites();
}

/** Stops reading a site and gives back the permission for it. */
async function clrRemoveLmsSite(id) {
  const sites = await clrLmsSites();
  const site = sites.find((s) => s.id === id);
  await chrome.storage.local.set({ [LMS_SITES_KEY]: sites.filter((s) => s.id !== id) });
  await clrSyncLmsSites();
  if (site) {
    try {
      await chrome.permissions.remove({ origins: [site.pattern] });
    } catch (_) {
      /* Also the engine's address, or already gone: keep it. */
    }
  }
}
