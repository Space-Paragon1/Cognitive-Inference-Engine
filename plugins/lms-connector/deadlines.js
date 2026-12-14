/**
 * Deadlines from the student's LMS, put in their CLR task list.
 *
 * Two ways in:
 *   - Canvas: while the student is signed in to Canvas, content.js reads their
 *     planner (/api/v1/planner/items, the same list as Canvas's own To Do) and
 *     the background worker imports it, at most every 30 minutes.
 *   - A calendar feed (iCal): Moodle, Blackboard, Canvas and most other LMSs
 *     give each student a private calendar address. Pasted on the options page,
 *     it is read every hour.
 *
 * Only what is due in the next 14 days is sent, and nothing already submitted.
 * Each deadline gets a stable id (lms-…), so importing again updates it; the
 * engine keeps a task the student marked done as done and one they deleted
 * as deleted. The feed address stays in the browser: it is never sent to the
 * engine.
 *
 * Loaded by the background worker and the options page; plugins/scripts/
 * check-deadlines.mjs tests it in Node.
 */

/* exported clrCanvasDeadlines, clrParseIcs, clrIcsDeadlines, clrFeedAddress,
            clrImportDeadlines, clrSyncFeed, clrDeadlineSettings, clrCanvasWanted,
            clrImportCanvas, DEADLINE_WINDOW_DAYS */

const DEADLINE_WINDOW_DAYS = 14;
const CANVAS_EVERY_MS = 30 * 60 * 1000;
const DEADLINES_KEY = "deadlines"; // { enabled, feedUrl, canvasAt: {origin: ms}, last }
const MAX_PER_REQUEST = 200;

// ── Small helpers ───────────────────────────────────────────────────────────

/** 8 hex characters (FNV-1a) — a short, stable stand-in for a host or a feed UID. */
function clrHash(text) {
  let h = 0x811c9dc5;
  for (const ch of String(text)) {
    h ^= ch.codePointAt(0);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16).padStart(8, "0");
}

/** Lowercase letters, digits and hyphens only, as the engine's ids require. */
function clrIdPart(text) {
  return String(text).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40) || "x";
}

/** quiz, exam, discussion or assignment, from the title. */
function clrDeadlineKind(title, hint) {
  const t = String(title || "");
  if (/\b(exam|midterm|final)\b/i.test(t)) return "exam";
  if (hint === "quiz" || /\b(quiz|test)\b/i.test(t)) return "quiz";
  if (hint === "discussion" || /\b(discussion|forum)\b/i.test(t)) return "discussion";
  return "assignment";
}

function clrWebLink(href, base) {
  try {
    const url = base ? new URL(href, base) : new URL(href);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href.slice(0, 2000) : null;
  } catch (_) {
    return null;
  }
}

function clrInWindow(ms, now) {
  return Number.isFinite(ms) && ms >= now && ms <= now + DEADLINE_WINDOW_DAYS * 86400000;
}

// ── Canvas planner ──────────────────────────────────────────────────────────

const CANVAS_TYPES = {
  assignment: "assignment",
  sub_assignment: "assignment",
  quiz: "quiz",
  discussion_topic: "discussion",
};

/**
 * Canvas planner items → deadlines for the engine. Leaves out notes, pages,
 * calendar events and announcements, and anything submitted, excused or marked
 * done in Canvas.
 */
function clrCanvasDeadlines(items, origin, now = Date.now()) {
  const host = new URL(origin).host;
  const out = [];
  for (const item of Array.isArray(items) ? items : []) {
    const type = CANVAS_TYPES[item && item.plannable_type];
    if (!type) continue;
    const sub = item.submissions;
    if (sub && (sub.submitted || sub.excused)) continue;
    if (item.planner_override && item.planner_override.marked_complete) continue;
    const p = item.plannable || {};
    const due = Date.parse(p.due_at || item.plannable_date || "");
    if (!clrInWindow(due, now)) continue;
    const title = String(p.title || p.name || "").trim();
    if (!title) continue;
    out.push({
      id: `lms-canvas-${clrHash(host)}-${type}-${clrIdPart(item.plannable_id ?? p.id)}`,
      title: title.slice(0, 500),
      due_at: due / 1000,
      url: item.html_url ? clrWebLink(item.html_url, origin) : null,
      kind: clrDeadlineKind(title, type),
      course: item.context_name ? String(item.context_name).slice(0, 200) : null,
    });
  }
  return out;
}

// ── iCal feeds ──────────────────────────────────────────────────────────────

function clrIcsText(value) {
  return value.replace(/\\([\\;,nN])/g, (_, c) => (c === "n" || c === "N" ? "\n" : c));
}

/** Wall-clock time in an IANA time zone → epoch ms (null if the zone is unknown). */
function clrZoned(y, mo, d, h, mi, s, zone) {
  let fmt;
  try {
    fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: zone, hourCycle: "h23",
      year: "numeric", month: "numeric", day: "numeric",
      hour: "numeric", minute: "numeric", second: "numeric",
    });
  } catch (_) {
    return null;
  }
  const wanted = Date.UTC(y, mo - 1, d, h, mi, s);
  let guess = wanted;
  for (let i = 0; i < 3; i++) {
    const parts = Object.fromEntries(fmt.formatToParts(new Date(guess)).map((p) => [p.type, p.value]));
    const shown = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
    guess += wanted - shown;
  }
  return guess;
}

/**
 * An iCal date or date-time → epoch ms. UTC ("…Z"), a TZID zone, or the
 * browser's own time for floating times and zones it doesn't know. An all-day
 * date counts as due at the end of that day.
 */
function clrIcsTime(value, params) {
  const m = /^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?$/.exec(String(value).trim());
  if (!m) return null;
  const [y, mo, d] = [+m[1], +m[2], +m[3]];
  if (m[4] === undefined) return new Date(y, mo - 1, d, 23, 59, 0).getTime();
  const [h, mi, s] = [+m[4], +m[5], +(m[6] || 0)];
  if (m[7]) return Date.UTC(y, mo - 1, d, h, mi, s);
  const zone = params && params.TZID;
  const zoned = zone ? clrZoned(y, mo, d, h, mi, s, zone.replace(/^"|"$/g, "")) : null;
  return zoned !== null ? zoned : new Date(y, mo - 1, d, h, mi, s).getTime();
}

/** The events of an iCal feed: [{ uid, summary, due (ms), url, categories }]. */
function clrParseIcs(text) {
  const lines = String(text).replace(/\r?\n[ \t]/g, "").split(/\r?\n/);
  const events = [];
  let ev = null;
  for (const line of lines) {
    if (/^BEGIN:(VEVENT|VTODO)$/i.test(line)) {
      ev = {};
      continue;
    }
    if (/^END:(VEVENT|VTODO)$/i.test(line)) {
      if (ev) {
        const at = ev.DUE || ev.DTSTART;
        const due = at ? clrIcsTime(at.value, at.params) : null;
        events.push({
          uid: ev.UID ? ev.UID.value : "",
          summary: ev.SUMMARY ? clrIcsText(ev.SUMMARY.value).trim() : "",
          due,
          url: ev.URL ? ev.URL.value.trim() : null,
          categories: ev.CATEGORIES ? clrIcsText(ev.CATEGORIES.value).trim() : "",
          status: ev.STATUS ? ev.STATUS.value.trim().toUpperCase() : "",
        });
      }
      ev = null;
      continue;
    }
    if (!ev) continue;
    const colon = line.indexOf(":");
    if (colon < 1) continue;
    const [name, ...rest] = line.slice(0, colon).split(";");
    const params = {};
    for (const p of rest) {
      const eq = p.indexOf("=");
      if (eq > 0) params[p.slice(0, eq).toUpperCase()] = p.slice(eq + 1);
    }
    const key = name.toUpperCase();
    if (!(key in ev)) ev[key] = { value: line.slice(colon + 1), params };
  }
  return events;
}

/**
 * Feed events → deadlines. From a Canvas feed only assignments are kept (its
 * other events are lectures and the like); Moodle's "… opens" events are left
 * out, and "… is due" / "… closes" become the activity's name.
 */
function clrIcsDeadlines(events, feedUrl, now = Date.now()) {
  const feed = clrHash(feedUrl);
  const out = [];
  for (const ev of events) {
    if (!ev.uid || !ev.summary || ev.status === "CANCELLED") continue;
    if (/^event-/.test(ev.uid) && !/^event-assignment-/.test(ev.uid)) continue;
    if (/\bopens?$/i.test(ev.summary)) continue;
    if (!clrInWindow(ev.due, now)) continue;
    let title = ev.summary;
    let course = ev.categories || null;
    const bracket = /\s*\[([^\]]+)\]\s*$/.exec(title);
    if (bracket) {
      course = course || bracket[1];
      title = title.slice(0, bracket.index);
    }
    title = title.replace(/\s+(is due|closes|due)$/i, "").trim();
    if (!title) continue;
    out.push({
      id: `lms-ics-${feed}-${clrHash(ev.uid)}`,
      title: title.slice(0, 500),
      due_at: ev.due / 1000,
      url: ev.url ? clrWebLink(ev.url) : null,
      kind: clrDeadlineKind(title),
      course: course ? course.slice(0, 200) : null,
    });
  }
  return out;
}

/**
 * The calendar address the student pasted → { url, pattern } for the feed and
 * the permission it needs, or { error } in words. webcal:// works too.
 */
function clrFeedAddress(input) {
  let text = String(input || "").trim();
  if (!text) return { error: "Paste your LMS's calendar address." };
  text = text.replace(/^webcals?:\/\//i, "https://");
  let url;
  try {
    url = new URL(text);
  } catch (_) {
    return { error: "That doesn't look like a web address." };
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return { error: "That doesn't look like a web address." };
  }
  return { url: url.href, pattern: `${url.protocol}//${url.hostname}/*` };
}

// ── Talking to the engine (background worker and options page) ────────────

async function clrDeadlineSettings() {
  const got = await chrome.storage.local.get(DEADLINES_KEY);
  const d = got[DEADLINES_KEY] || {};
  return { enabled: d.enabled !== false, feedUrl: d.feedUrl || "", canvasAt: d.canvasAt || {}, last: d.last || null };
}

async function clrSaveDeadlineSettings(changes) {
  const current = await clrDeadlineSettings();
  await chrome.storage.local.set({ [DEADLINES_KEY]: { ...current, ...changes } });
}

/** Send deadlines to the engine. Returns { added, updated } or { error }, and remembers it for the options page. */
async function clrImportDeadlines(items, source) {
  let result = { added: 0, updated: 0 };
  try {
    for (let i = 0; i < items.length; i += MAX_PER_REQUEST) {
      const res = await clrFetch("/actions/tasks/import", {
        method: "POST",
        body: { items: items.slice(i, i + MAX_PER_REQUEST) },
      });
      if (!res) {
        result = { error: "Connect the connector to CLR first." };
        break;
      }
      if (!res.ok) {
        result = { error: `CLR didn't take them (${res.status}).` };
        break;
      }
      const body = await res.json();
      result.added += body.added;
      result.updated += body.updated;
    }
  } catch (_) {
    result = { error: "CLR isn't reachable right now. It will try again." };
  }
  await clrSaveDeadlineSettings({ last: { at: Date.now(), source, found: items.length, ...result } });
  return result;
}

/** Whether content.js should read the Canvas planner on this origin now. */
async function clrCanvasWanted(origin) {
  const [cfg, d] = await Promise.all([clrGetConfig(), clrDeadlineSettings()]);
  if (!cfg.deviceToken || cfg.authError || !d.enabled) return false;
  return Date.now() - (d.canvasAt[origin] || 0) >= CANVAS_EVERY_MS;
}

/** Import what content.js read from a Canvas planner. */
async function clrImportCanvas(origin, items) {
  if (!(await clrCanvasWanted(origin))) return null;
  const d = await clrDeadlineSettings();
  await clrSaveDeadlineSettings({ canvasAt: { ...d.canvasAt, [origin]: Date.now() } });
  return clrImportDeadlines(clrCanvasDeadlines(items, origin), "Canvas");
}

/** Read the calendar feed, if there is one, and import it. */
async function clrSyncFeed() {
  const [cfg, d] = await Promise.all([clrGetConfig(), clrDeadlineSettings()]);
  if (!d.enabled || !d.feedUrl || !cfg.deviceToken) return null;
  const feed = clrFeedAddress(d.feedUrl);
  if (feed.error) return feed;
  if (!(await chrome.permissions.contains({ origins: [feed.pattern] }))) {
    return { error: "Allow the connector to read the calendar address again (Save)." };
  }
  let text;
  try {
    const res = await fetch(feed.url, { credentials: "omit", cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    text = await res.text();
  } catch (_) {
    const result = { error: "Couldn't read the calendar address. Check it in your LMS." };
    await clrSaveDeadlineSettings({ last: { at: Date.now(), source: "Calendar", ...result } });
    return result;
  }
  if (!/BEGIN:VCALENDAR/i.test(text)) {
    const result = { error: "That address isn't a calendar feed (.ics)." };
    await clrSaveDeadlineSettings({ last: { at: Date.now(), source: "Calendar", ...result } });
    return result;
  }
  return clrImportDeadlines(clrIcsDeadlines(clrParseIcs(text), feed.url), "Calendar");
}
