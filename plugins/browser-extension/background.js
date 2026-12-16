/**
 * Background Service Worker — collects tab and idle events, buffers them,
 * and flushes them to the CLR engine with this device's token.
 */

// Chrome runs this as a service worker; Firefox as an event page that loads
// clr-client.js first (its manifest lists both scripts).
if (typeof importScripts === "function") importScripts("clr-client.js");

const FLUSH_INTERVAL_MS = 5000;
const FLUSH_AT = 100;          // flush early once this many events are queued
const MAX_BUFFER_SIZE = 500;   // engine limit per batch; oldest events dropped beyond this

let eventBuffer = [];
let flushing = false;
let lastTabId = null;
let lastTabUrl = "";

// ── Tab switching ──────────────────────────────────────────────────────────

chrome.tabs.onActivated.addListener(async (activeInfo) => {
  try {
    const tab = await chrome.tabs.get(activeInfo.tabId);
    pushEvent({
      source: "browser",
      type: "TAB_SWITCH",
      data: { fromUrl: lastTabUrl, toUrl: tab.url || "" },
    });
    lastTabId = activeInfo.tabId;
    lastTabUrl = tab.url || "";
  } catch (_) {}
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete" && tabId === lastTabId) {
    pushEvent({ source: "browser", type: "NAVIGATION", data: { url: tab.url || "" } });
    lastTabUrl = tab.url || "";
  }
});

// ── Idle detection ─────────────────────────────────────────────────────────

chrome.idle.setDetectionInterval(30);
chrome.idle.onStateChanged.addListener((state) => {
  if (state === "idle" || state === "locked") {
    pushEvent({ source: "browser", type: "IDLE_START", data: { state } });
  } else if (state === "active") {
    pushEvent({ source: "browser", type: "IDLE_END", data: {} });
  }
});

// ── Messages from the content script and popup ─────────────────────────────

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message.type === "PAGE_SCROLL") {
    pushEvent({
      source: "browser",
      type: "PAGE_SCROLL",
      data: { deltaY: message.deltaY, velocity: message.velocity, url: message.url },
    });
  } else if (message.type === "CLR_PAIRED" || message.type === "CLR_FOCUS_CHANGED") {
    checkFocusMode();
  } else if (message.type === "CLR_BACK_TO_WORK") {
    backToWork(sender.tab);
  } else if (message.type === "CLR_TAKE_PASS") {
    takePass(message.site);
  } else if (message.type === "CLR_END_PASS") {
    endPass(message.site);
  } else if (message.type === "CLR_STOP_FOCUS") {
    stopFocus();
  }
});

// ── Buffer & flush ────────────────────────────────────────────────────────

function pushEvent(event) {
  event.timestamp = Date.now() / 1000;
  eventBuffer.push(event);
  if (eventBuffer.length > MAX_BUFFER_SIZE) {
    eventBuffer.splice(0, eventBuffer.length - MAX_BUFFER_SIZE);
  }
  if (eventBuffer.length >= FLUSH_AT) flush();
}

async function flush() {
  if (flushing || eventBuffer.length === 0) return;
  flushing = true;
  const batch = eventBuffer.splice(0, eventBuffer.length);
  try {
    const res = await clrFetch("/telemetry/batch", { method: "POST", body: batch });
    if (res === null) {
      // Not paired yet: keep nothing (we don't collect for nobody).
    } else if (res.ok) {
      // The popup's footer shows "Sent 4s ago".
      chrome.storage.local.set({ lastSentAt: Date.now() });
    } else if (res.status >= 500) {
      requeue(batch);   // engine error — try again next flush
    }
    // 401/403/4xx: drop; the popup shows "reconnect" for 401.
  } catch (_) {
    requeue(batch);     // engine unreachable — retry later
  } finally {
    flushing = false;
  }
}

function requeue(batch) {
  eventBuffer = batch.concat(eventBuffer).slice(-MAX_BUFFER_SIZE);
}

// ── Focus mode state (for the blocked-tab overlay) ─────────────────────────
// Content scripts read these keys from chrome.storage:
//   focusActive, blockTabs, focusDuration (min), focusStartedAt (ms)
//   blockedSites: the student's list ("reddit.com"), null from an engine too old to send it
//   passes { site: untilMs } and passesUsed: the 5-minute passes, 3 per session.
//   siteBlock { sites, startedAt, until (ms) }: sites blocked for days or months, session or
//   not, with no passes. Kept while the engine can't be reached, so the block holds.
// The engine counts passes per session (focusSessionId), so every browser and
// the app agree; an older engine without session ids gets the local count.

const PASS_MS = 5 * 60 * 1000;
const MAX_PASSES = 3;

/** What to store for the engine's focus state, given what was stored before. */
function focusUpdate(state, prev, now) {
  const update = {
    focusActive: state.active,
    blockTabs: state.block_tabs,
    focusDuration: state.duration_minutes,
    blockedSites: Array.isArray(state.blocked_sites) ? state.blocked_sites : null,
    focusSessionId: state.session_id || null,
    siteBlock: state.site_block && state.site_block.active && Array.isArray(state.site_block.sites)
      ? {
          sites: state.site_block.sites,
          startedAt: state.site_block.started_at ? state.site_block.started_at * 1000 : null,
          until: state.site_block.until * 1000,
        }
      : null,
  };
  if (!state.active) {
    update.passes = {};
    return update;
  }
  if (state.session_id) {
    update.focusStartedAt = state.started_at ? state.started_at * 1000 : now - state.elapsed_minutes * 60000;
    update.passes = Object.fromEntries(
      Object.entries(state.passes || {}).map(([site, until]) => [site, until * 1000]).filter(([, until]) => until > now)
    );
    update.passesUsed = state.passes_used || 0;
    return update;
  }
  // An older engine has no session id, so a session is known by its start time.
  // A start more than 90 s away from the stored one is a new session: passes reset.
  const startedAt = now - state.elapsed_minutes * 60000;
  const same = prev.focusActive && prev.focusStartedAt && Math.abs(prev.focusStartedAt - startedAt) < 90000;
  update.focusStartedAt = same ? prev.focusStartedAt : startedAt;
  if (same) {
    update.passes = Object.fromEntries(Object.entries(prev.passes || {}).filter(([, until]) => until > now));
  } else {
    update.passes = {};
    update.passesUsed = 0;
  }
  return update;
}

async function storeFocus(state) {
  const prev = await chrome.storage.local.get(["focusActive", "focusStartedAt", "passes"]);
  await chrome.storage.local.set(focusUpdate(state, prev, Date.now()));
}

async function checkFocusMode() {
  try {
    const res = await clrFetch("/actions/focus");
    if (!res || !res.ok) {
      const update = { focusActive: false, passes: {} };
      // Not paired, or signed out: the block goes. An engine error leaves it in place.
      if (!res || res.status === 401 || res.status === 403) update.siteBlock = null;
      await chrome.storage.local.set(update);
      return;
    }
    await storeFocus(await res.json());
  } catch (_) {}
}

async function takePass(site) {
  if (!site) return;
  const { focusActive, focusSessionId, passesUsed = 0, passes = {} } = await chrome.storage.local.get([
    "focusActive", "focusSessionId", "passesUsed", "passes",
  ]);
  if (!focusActive) return;
  if (focusSessionId) {
    try {
      const res = await clrFetch("/actions/focus/passes", { method: "POST", body: { site } });
      if (res && res.ok) return storeFocus(await res.json());
      if (res) return checkFocusMode();   // 409: no passes left, or the session ended
    } catch (_) {}
    // The engine can't be reached: don't keep the student stuck behind the block.
  }
  if (passesUsed >= MAX_PASSES) return;
  await chrome.storage.local.set({ passes: { ...passes, [site]: Date.now() + PASS_MS }, passesUsed: passesUsed + 1 });
}

async function endPass(site) {
  const { focusSessionId, passes = {} } = await chrome.storage.local.get(["focusSessionId", "passes"]);
  delete passes[site];
  await chrome.storage.local.set({ passes });
  if (focusSessionId) {
    try {
      const res = await clrFetch(`/actions/focus/passes/${encodeURIComponent(site)}`, { method: "DELETE" });
      if (res && res.ok) await storeFocus(await res.json());
    } catch (_) {}
  }
}

/** "Back to work": close the blocked tab, or go back when it's the window's only tab. */
async function backToWork(tab) {
  if (!tab || tab.id == null) return;
  try {
    const others = await chrome.tabs.query({ windowId: tab.windowId });
    if (others.length > 1) {
      await chrome.tabs.remove(tab.id);
      return;
    }
    await chrome.tabs.goBack(tab.id);
  } catch (_) {
    const cfg = await clrGetConfig();
    chrome.tabs.update(tab.id, { url: cfg.dashboardUrl }).catch(() => {});
  }
}

async function stopFocus() {
  try {
    await clrFetch("/actions/focus/stop", { method: "POST" });
  } catch (_) {}
  await checkFocusMode();
}

// setInterval runs while the worker is awake; the alarm wakes it at least
// every 30 s (Chrome's minimum) so buffered events and focus state stay fresh.
setInterval(flush, FLUSH_INTERVAL_MS);
setInterval(checkFocusMode, 3000);
chrome.alarms.create("clr-tick", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "clr-tick") {
    flush();
    checkFocusMode();
  }
});
