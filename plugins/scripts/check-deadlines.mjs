// Checks the LMS connector's deadline import (plugins/lms-connector/deadlines.js):
// which Canvas planner items and calendar-feed events become tasks, their ids,
// titles, due times (time zones included) and links, and that importing sends
// them to the engine in batches, at most every 30 minutes for Canvas, with a
// stand-in for the browser. Run from the repo root:
//   node plugins/scripts/check-deadlines.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";

let failures = 0;
const fail = (msg) => {
  console.error(`✗ ${msg}`);
  failures += 1;
};
const same = (got, want, what) => {
  if (JSON.stringify(got) !== JSON.stringify(want)) {
    fail(`${what}\n    got  ${JSON.stringify(got)}\n    want ${JSON.stringify(want)}`);
  }
};

const HOUR = 3600 * 1000;
const DAY = 24 * HOUR;
const NOW = Date.UTC(2027, 0, 10, 12, 0, 0);
const ENGINE_ID = /^lms-[a-z0-9][a-z0-9-]{0,120}$/; // DeadlineIn.id in engine/api/schemas.py

/** A stand-in for the browser and the engine. */
function sandbox({ paired = true, granted = () => true, feed = "" } = {}) {
  const store = paired ? { deviceToken: "clr_dev_test", engineUrl: "https://engine.test" } : {};
  const requests = [];
  const chrome = {
    storage: {
      local: {
        get: async (keys) => {
          const list = Array.isArray(keys) ? keys : [keys];
          return Object.fromEntries(list.filter((k) => k in store).map((k) => [k, structuredClone(store[k])]));
        },
        set: async (obj) => Object.assign(store, structuredClone(obj)),
        remove: async () => {},
      },
    },
    permissions: { contains: async ({ origins }) => origins.every(granted) },
  };
  const fetch = async (url, opts = {}) => {
    if (url.startsWith("https://engine.test/")) {
      const body = JSON.parse(opts.body);
      requests.push({ url, body });
      return { ok: true, status: 200, json: async () => ({ added: body.items.length, updated: 0 }) };
    }
    if (feed && url === feed.url) return { ok: true, status: 200, text: async () => feed.text };
    return { ok: false, status: 404, text: async () => "" };
  };
  const ctx = vm.createContext({ chrome, fetch, URL, Intl, Date, Math, JSON, console, structuredClone, Promise, Object, Array, String, Number });
  for (const file of ["clr-client.js", "deadlines.js"]) {
    vm.runInContext(readFileSync(`plugins/lms-connector/${file}`, "utf8"), ctx, { filename: file });
  }
  return { ctx, store, requests };
}

const { ctx } = sandbox();

// ── Canvas planner ──────────────────────────────────────────────────────────

const iso = (ms) => new Date(ms).toISOString();
const planner = [
  { plannable_type: "assignment", plannable_id: 41, context_name: "CS 201",
    html_url: "/courses/7/assignments/41", plannable: { title: "Problem set 4", due_at: iso(NOW + 2 * DAY) }, submissions: { submitted: false } },
  { plannable_type: "quiz", plannable_id: 9, context_name: "Physics", html_url: "/courses/8/quizzes/9",
    plannable: { title: "Weekly quiz", due_at: iso(NOW + DAY) } },
  { plannable_type: "quiz", plannable_id: 10, plannable: { title: "Midterm Exam", due_at: iso(NOW + 3 * DAY) } },
  { plannable_type: "discussion_topic", plannable_id: 3, html_url: "javascript:alert(1)",
    plannable: { title: "Week 2 discussion", todo_date: null }, plannable_date: iso(NOW + 4 * DAY) },
  { plannable_type: "assignment", plannable_id: 42, plannable: { title: "Handed in", due_at: iso(NOW + DAY) }, submissions: { submitted: true } },
  { plannable_type: "assignment", plannable_id: 43, plannable: { title: "Excused", due_at: iso(NOW + DAY) }, submissions: { excused: true } },
  { plannable_type: "assignment", plannable_id: 44, plannable: { title: "Ticked off", due_at: iso(NOW + DAY) }, planner_override: { marked_complete: true } },
  { plannable_type: "assignment", plannable_id: 45, plannable: { title: "Last week", due_at: iso(NOW - DAY) } },
  { plannable_type: "assignment", plannable_id: 46, plannable: { title: "Next month", due_at: iso(NOW + 20 * DAY) } },
  { plannable_type: "planner_note", plannable_id: 1, plannable: { title: "Buy pens", todo_date: iso(NOW + DAY) } },
  { plannable_type: "calendar_event", plannable_id: 2, plannable: { title: "Lecture" }, plannable_date: iso(NOW + DAY) },
  { plannable_type: "announcement", plannable_id: 5, plannable: { title: "News" }, plannable_date: iso(NOW + DAY) },
  { plannable_type: "assignment", plannable_id: 47, plannable: { title: "  ", due_at: iso(NOW + DAY) } },
];
const canvas = ctx.clrCanvasDeadlines(planner, "https://school.instructure.com", NOW);
same(canvas.map((d) => d.title), ["Problem set 4", "Weekly quiz", "Midterm Exam", "Week 2 discussion"], "Canvas: what is kept");
same(canvas.map((d) => d.kind), ["assignment", "quiz", "exam", "discussion"], "Canvas: kinds");
same(canvas[0].url, "https://school.instructure.com/courses/7/assignments/41", "Canvas: link made absolute");
same(canvas[3].url, null, "Canvas: a javascript: link is dropped");
same(canvas[0].course, "CS 201", "Canvas: course");
same(canvas[0].due_at, (NOW + 2 * DAY) / 1000, "Canvas: due time in seconds");
same(canvas[3].due_at, (NOW + 4 * DAY) / 1000, "Canvas: falls back to the planner date");
for (const d of canvas) if (!ENGINE_ID.test(d.id)) fail(`Canvas id the engine would refuse: ${d.id}`);
same(new Set(canvas.map((d) => d.id)).size, canvas.length, "Canvas: ids are distinct");
same(ctx.clrCanvasDeadlines(planner, "https://school.instructure.com", NOW)[0].id, canvas[0].id, "Canvas: ids are stable");
if (ctx.clrCanvasDeadlines(planner, "https://other.instructure.com", NOW)[0].id === canvas[0].id) {
  fail("Canvas: two schools' assignment 41 must not share an id");
}
same(ctx.clrCanvasDeadlines("not a list", "https://x.instructure.com", NOW), [], "Canvas: junk gives nothing");

// ── Calendar feeds ──────────────────────────────────────────────────────────

const stamp = (ms) => iso(ms).replace(/[-:]/g, "").replace(/\.\d{3}/, "");
const canvasFeed = [
  "BEGIN:VCALENDAR",
  "BEGIN:VEVENT",
  "UID:event-assignment-41",
  `DTSTART:${stamp(NOW + 2 * DAY)}`,
  "SUMMARY:Lab report\\, part 2 [CHEM 110]",
  "URL;VALUE=URI:https://school.instructure.com/calendar?event_id=41&include_contexts=c",
  " ourse_9",
  "END:VEVENT",
  "BEGIN:VEVENT",
  "UID:event-calendar-event-77",
  `DTSTART:${stamp(NOW + DAY)}`,
  "SUMMARY:Lecture 12 [CHEM 110]",
  "END:VEVENT",
  "END:VCALENDAR",
].join("\r\n");
const moodleFeed = [
  "BEGIN:VCALENDAR",
  "BEGIN:VEVENT",
  "UID:1001@moodle.uni.ac.uk",
  "SUMMARY:Essay 1 is due",
  "DTSTART;TZID=Europe/London:20270112T170000",
  "CATEGORIES:HIST101",
  "END:VEVENT",
  "BEGIN:VEVENT",
  "UID:1002@moodle.uni.ac.uk",
  "SUMMARY:Quiz 3 opens",
  "DTSTART:20270111T090000Z",
  "END:VEVENT",
  "BEGIN:VEVENT",
  "UID:1003@moodle.uni.ac.uk",
  "SUMMARY:Quiz 3 closes",
  "DTSTART;TZID=America/New_York:20270113T090000",
  "END:VEVENT",
  "BEGIN:VEVENT",
  "UID:1004@moodle.uni.ac.uk",
  "SUMMARY:Cancelled seminar",
  "STATUS:CANCELLED",
  "DTSTART:20270112T090000Z",
  "END:VEVENT",
  "BEGIN:VTODO",
  "UID:todo-1",
  "SUMMARY:Reading log",
  "DUE;VALUE=DATE:20270114",
  "END:VTODO",
  "BEGIN:VEVENT",
  "UID:1005@moodle.uni.ac.uk",
  "SUMMARY:Final exam",
  "DTSTART;TZID=Not/AZone:20270115T100000",
  "END:VEVENT",
  "END:VCALENDAR",
].join("\n");

const fromCanvasFeed = ctx.clrIcsDeadlines(ctx.clrParseIcs(canvasFeed), "https://school.instructure.com/feeds/calendars/user_x.ics", NOW);
same(fromCanvasFeed.map((d) => [d.title, d.course, d.kind]), [["Lab report, part 2", "CHEM 110", "assignment"]], "Canvas feed: assignments only, course from the brackets");
same(fromCanvasFeed[0].url, "https://school.instructure.com/calendar?event_id=41&include_contexts=course_9", "Canvas feed: folded line joined");

const fromMoodle = ctx.clrIcsDeadlines(ctx.clrParseIcs(moodleFeed), "https://moodle.uni.ac.uk/calendar/export_execute.php?authtoken=t", NOW);
same(fromMoodle.map((d) => d.title), ["Essay 1", "Quiz 3", "Reading log", "Final exam"], "Moodle feed: what is kept and how it is named");
same(fromMoodle.map((d) => d.kind), ["assignment", "quiz", "assignment", "exam"], "Moodle feed: kinds");
same(fromMoodle[0].course, "HIST101", "Moodle feed: course from CATEGORIES");
same(fromMoodle[0].due_at, Date.UTC(2027, 0, 12, 17, 0, 0) / 1000, "TZID Europe/London in winter is UTC");
same(fromMoodle[1].due_at, Date.UTC(2027, 0, 13, 14, 0, 0) / 1000, "TZID America/New_York is UTC-5 in winter");
same(fromMoodle[2].due_at, new Date(2027, 0, 14, 23, 59).getTime() / 1000, "An all-day date is due at the end of the day");
same(fromMoodle[3].due_at, new Date(2027, 0, 15, 10, 0).getTime() / 1000, "An unknown zone falls back to the browser's time");
same(ctx.clrIcsTime("20270701T120000", { TZID: "Europe/London" }), Date.UTC(2027, 6, 1, 11, 0, 0), "Summer time is applied");
for (const d of [...fromCanvasFeed, ...fromMoodle]) if (!ENGINE_ID.test(d.id)) fail(`Feed id the engine would refuse: ${d.id}`);
same(ctx.clrIcsDeadlines(ctx.clrParseIcs(moodleFeed), "https://moodle.uni.ac.uk/other", NOW)[0].id === fromMoodle[0].id, false, "Two feeds don't share ids");
same(ctx.clrIcsDeadlines(ctx.clrParseIcs(moodleFeed), "https://moodle.uni.ac.uk/calendar/export_execute.php?authtoken=t", Date.UTC(2027, 1, 1)), [], "Past events give nothing");
same(ctx.clrParseIcs("not a calendar"), [], "Junk gives nothing");

// ── The calendar address ────────────────────────────────────────────────────

same(ctx.clrFeedAddress("webcal://school.instructure.com/feeds/calendars/user_x.ics"),
  { url: "https://school.instructure.com/feeds/calendars/user_x.ics", pattern: "https://school.instructure.com/*" }, "webcal:// becomes https://");
same(ctx.clrFeedAddress(" ").error, "Paste your LMS's calendar address.", "Empty address");
same(ctx.clrFeedAddress("ftp://x.edu/cal.ics").error, "That doesn't look like a web address.", "Not a web address");
same(ctx.clrFeedAddress("not an address").error, "That doesn't look like a web address.", "Not an address at all");

// ── Sending to the engine ───────────────────────────────────────────────────

async function sending() {
  {
    const { ctx: c, requests, store } = sandbox();
    const items = Array.from({ length: 450 }, (_, i) => ({ id: `lms-x-${i}`, title: `T${i}`, due_at: 1, kind: "assignment" }));
    same(await c.clrImportDeadlines(items, "Calendar"), { added: 450, updated: 0 }, "450 deadlines import");
    same(requests.map((r) => r.body.items.length), [200, 200, 50], "…in batches of at most 200");
    same(requests[0].url, "https://engine.test/actions/tasks/import", "…to the import endpoint");
    same([store.deadlines.last.found, store.deadlines.last.source], [450, "Calendar"], "The options page is told how it went");
  }
  {
    const { ctx: c, requests } = sandbox();
    const live = planner.map((p) => ({ ...p, plannable: { ...p.plannable, due_at: p.plannable.due_at && iso(Date.parse(p.plannable.due_at) - NOW + Date.now()) }, plannable_date: p.plannable_date && iso(Date.parse(p.plannable_date) - NOW + Date.now()) }));
    same(await c.clrCanvasWanted("https://school.instructure.com"), true, "Canvas is read when paired");
    same(await c.clrImportCanvas("https://school.instructure.com", live), { added: 4, updated: 0 }, "Canvas import");
    same(await c.clrCanvasWanted("https://school.instructure.com"), false, "…and not again within 30 minutes");
    same(await c.clrImportCanvas("https://school.instructure.com", live), null, "…even if content.js sends it anyway");
    same(await c.clrCanvasWanted("https://other.instructure.com"), true, "Another Canvas has its own clock");
    same(requests.length, 1, "One request for Canvas");
  }
  {
    const { ctx: c } = sandbox({ paired: false });
    same(await c.clrCanvasWanted("https://school.instructure.com"), false, "Not paired: Canvas isn't read");
    same(await c.clrImportDeadlines([{ id: "lms-a" }], "Canvas"), { error: "Connect the connector to CLR first." }, "Not paired: nothing is sent");
  }
  {
    const { ctx: c, store } = sandbox();
    store.deadlines = { enabled: false };
    same(await c.clrCanvasWanted("https://school.instructure.com"), false, "Turned off: Canvas isn't read");
  }
  {
    const url = "https://moodle.uni.ac.uk/calendar/export_execute.php?authtoken=t";
    const soon = stamp(Date.now() + DAY);
    const text = `BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:9@moodle\nSUMMARY:Essay is due\nDTSTART:${soon}\nEND:VEVENT\nEND:VCALENDAR\n`;
    const { ctx: c, store, requests } = sandbox({ feed: { url, text } });
    same(await c.clrSyncFeed(), null, "No feed saved: nothing happens");
    store.deadlines = { feedUrl: url };
    same(await c.clrSyncFeed(), { added: 1, updated: 0 }, "The feed is read and imported");
    same(requests[0].body.items[0].title, "Essay", "…with its title");
    if (JSON.stringify(requests).includes("authtoken")) fail("The feed address must never be sent to the engine");
    const denied = sandbox({ feed: { url, text }, granted: () => false });
    denied.store.deadlines = { feedUrl: url };
    same(await denied.ctx.clrSyncFeed(), { error: "Allow the connector to read the calendar address again (Save)." }, "Without permission it asks again");
    const wrong = sandbox({ feed: { url, text: "<html>Sign in</html>" } });
    wrong.store.deadlines = { feedUrl: url };
    same(await wrong.ctx.clrSyncFeed(), { error: "That address isn't a calendar feed (.ics)." }, "A sign-in page isn't a feed");
  }
}

await sending();

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
console.log("✓ LMS deadlines: Canvas planner, calendar feeds and importing all check out");
