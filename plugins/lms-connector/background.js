/**
 * CLR LMS Connector — background service worker
 *
 * Receives event batches from the content script and sends them to the CLR
 * engine with this device's token. The content script can't do this itself:
 * requests from a content script are subject to the LMS page's CORS rules.
 *
 * Also imports the student's deadlines (deadlines.js): the Canvas planner that
 * content.js reads, and the calendar feed from the options page, every hour.
 */

// Chrome runs this as a service worker; Firefox as an event page that loads
// clr-client.js, lms-sites.js and deadlines.js first (its manifest lists them all).
if (typeof importScripts === "function") {
  importScripts("clr-client.js", "lms-sites.js", "deadlines.js");
}

const MAX_BUFFER_SIZE = 500;
let buffer = [];
let flushing = false;

// The school LMS addresses the student added (lms-sites.js): registered again
// when the browser starts or the connector updates, in case they were dropped.
chrome.runtime.onStartup.addListener(() => {
  clrSyncLmsSites().catch(() => {});
  clrSyncFeed().catch(() => {});
});

chrome.runtime.onInstalled.addListener(async (details) => {
  clrSyncLmsSites().catch(() => {});
  const cfg = await clrGetConfig();
  if (details.reason === "install" && !cfg.deviceToken) {
    chrome.runtime.openOptionsPage();   // first run: ask the student to pair
  }
});

/** The LMS page a content script is on, from the browser rather than the message. */
function senderOrigin(sender) {
  if (!sender.tab) return null;
  if (sender.origin && sender.origin !== "null") return sender.origin;
  try {
    return new URL(sender.url).origin;
  } catch (_) {
    return null;
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "CLR_EVENTS" && Array.isArray(message.events)) {
    buffer = buffer.concat(message.events).slice(-MAX_BUFFER_SIZE);
    flush();
    return false;
  }
  const origin = senderOrigin(sender);
  if (!origin) return false;
  if (message.type === "CLR_CANVAS_WANTED") {
    clrCanvasWanted(origin)
      .then((want) => sendResponse({ want }))
      .catch(() => sendResponse({ want: false }));
    return true; // answers later
  }
  if (message.type === "CLR_CANVAS_PLANNER" && Array.isArray(message.items)) {
    clrImportCanvas(origin, message.items).catch(() => {});
  }
  return false;
});

async function flush() {
  if (flushing || buffer.length === 0) return;
  flushing = true;
  const batch = buffer.splice(0, buffer.length);
  try {
    const res = await clrFetch("/telemetry/batch", { method: "POST", body: batch });
    if (res && !res.ok && res.status >= 500) requeue(batch);
    // Not paired (null) or 4xx: drop. The options page shows the connection state.
  } catch (_) {
    requeue(batch);   // engine unreachable — retry on the next alarm
  } finally {
    flushing = false;
  }
}

function requeue(batch) {
  buffer = batch.concat(buffer).slice(-MAX_BUFFER_SIZE);
}

chrome.alarms.create("clr-flush", { periodInMinutes: 0.5 });
chrome.alarms.create("clr-deadlines", { periodInMinutes: 60 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "clr-flush") flush();
  if (alarm.name === "clr-deadlines") clrSyncFeed().catch(() => {});
});
