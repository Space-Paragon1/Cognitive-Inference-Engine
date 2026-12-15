// Checks the LMS connector's school addresses (plugins/lms-connector/lms-sites.js):
// what it accepts and how it words a refusal, and that adding, re-syncing and
// removing a site registers and unregisters the content script with a stand-in
// for the browser. Run from the repo root: node plugins/scripts/check-lms-sites.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";

const src = readFileSync("plugins/lms-connector/lms-sites.js", "utf8");
let failures = 0;
const fail = (msg) => {
  console.error(`✗ ${msg}`);
  failures += 1;
};

/** A stand-in for the browser: storage, permissions and registered scripts. */
function fakeChrome({ grant = () => true } = {}) {
  const store = {};
  const granted = new Set();
  let scripts = [];
  return {
    granted,
    get scripts() {
      return scripts;
    },
    storage: {
      local: {
        get: async (key) => (key in store ? { [key]: structuredClone(store[key]) } : {}),
        set: async (obj) => Object.assign(store, structuredClone(obj)),
      },
    },
    permissions: {
      contains: async ({ origins }) => origins.every((o) => granted.has(o) || grant(o)),
      remove: async ({ origins }) => origins.forEach((o) => granted.delete(o)),
    },
    scripting: {
      getRegisteredContentScripts: async () => structuredClone(scripts),
      registerContentScripts: async (list) => {
        for (const s of list) {
          if (scripts.some((x) => x.id === s.id)) throw new Error(`Duplicate script ID '${s.id}'`);
        }
        scripts = scripts.concat(structuredClone(list));
      },
      unregisterContentScripts: async ({ ids }) => {
        scripts = scripts.filter((s) => !ids.includes(s.id));
      },
    },
  };
}

function load(chrome) {
  const ctx = vm.createContext({ chrome, URL, structuredClone });
  vm.runInContext(src, ctx);
  return ctx;
}

/* What the student types → the site, or the start of the refusal. */
const { lmsSite } = load(fakeChrome());
const cases = [
  ["canvas.myschool.edu", { host: "canvas.myschool.edu", pattern: "https://canvas.myschool.edu/*", id: "lms-canvas.myschool.edu" }],
  ["  https://Moodle.Uni.ac.uk/course/view.php?id=4  ", { host: "moodle.uni.ac.uk", pattern: "https://moodle.uni.ac.uk/*" }],
  ["http://lms.college.edu:8080/", { host: "lms.college.edu", pattern: "http://lms.college.edu/*" }],
  ["learn.school.edu.", { host: "learn.school.edu" }],
  ["", { error: "Enter your LMS address" }],
  ["not a url at all", { error: "That doesn't look like a web address" }],
  ["ftp://files.school.edu", { error: "That doesn't look like a web address" }],
  ["localhost", { error: "Enter the LMS's name" }],
  ["10.0.0.4", { error: "Enter the LMS's name" }],
  ["myschool.instructure.com", { notice: "myschool.instructure.com already works", error: undefined }],
  ["https://school.moodlecloud.com/", { notice: "school.moodlecloud.com already works", error: undefined }],
  ["instructure.com.evil.example", { host: "instructure.com.evil.example" }],
];
for (const [input, want] of cases) {
  const got = lmsSite(input);
  for (const [k, v] of Object.entries(want)) {
    const ok = (k === "error" || k === "notice") && v !== undefined
      ? typeof got[k] === "string" && got[k].startsWith(v)
      : got[k] === v;
    if (!ok) fail(`lmsSite(${JSON.stringify(input)}).${k}: got ${JSON.stringify(got[k])}, want ${JSON.stringify(v)}`);
  }
}

/* Adding, syncing and removing. */
const chrome = fakeChrome();
const lms = load(chrome);
const site = lms.lmsSite("canvas.myschool.edu");
chrome.granted.add(site.pattern);
await lms.clrAddLmsSite(site);
await lms.clrAddLmsSite(site); // adding it twice keeps one
if ((await lms.clrLmsSites()).length !== 1) fail("adding a site twice should keep one");
if (chrome.scripts.length !== 1 || chrome.scripts[0].matches[0] !== site.pattern || chrome.scripts[0].js[0] !== "content.js") {
  fail(`the content script should run on ${site.pattern}: ${JSON.stringify(chrome.scripts)}`);
}
await lms.clrSyncLmsSites(); // the browser starting again: nothing doubles up
if (chrome.scripts.length !== 1) fail("syncing again should not register the script twice");

const other = fakeChrome({ grant: () => false });
const lms2 = load(other);
await other.storage.local.set({ lmsSites: [site] });
await other.scripting.registerContentScripts([{ id: site.id, matches: [site.pattern], js: ["content.js"] }]);
await lms2.clrSyncLmsSites(); // permission taken back in the browser's settings
if (other.scripts.length !== 0) fail("a site whose permission was taken back should stop being read");

await lms.clrRemoveLmsSite(site.id);
if (chrome.scripts.length !== 0) fail("removing a site should unregister its script");
if (chrome.granted.has(site.pattern)) fail("removing a site should give back its permission");
if ((await lms.clrLmsSites()).length !== 0) fail("removing a site should forget it");

if (failures) process.exit(1);
console.log(`School LMS addresses work (${cases.length} addresses; add, sync and remove)`);
