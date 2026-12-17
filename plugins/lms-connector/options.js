/* global clrGetConfig, clrFetch, clrPair, clrUnpair, clrOriginPattern, clrDeviceName, CLR_DEFAULTS,
          lmsSite, clrLmsSites, clrAddLmsSite, clrRemoveLmsSite,
          clrDeadlineSettings, clrSaveDeadlineSettings, clrFeedAddress, clrSyncFeed */

const $ = (id) => document.getElementById(id);

async function render(message = "") {
  const cfg = await clrGetConfig();
  $("error").textContent = message;
  if (cfg.deviceToken && !cfg.authError) {
    $("connect").classList.add("hidden");
    $("connected").classList.remove("hidden");
    $("connectedLine").textContent =
      `Connected to ${cfg.engineUrl}` + (cfg.userEmail ? ` as ${cfg.userEmail}` : "") + ".";
    // Confirm the token still works.
    try {
      const res = await clrFetch("/devices/whoami");
      if (res && res.status === 401) render("This connector was disconnected. Pair it again.");
    } catch (_) {
      $("error").textContent = "Engine is not reachable right now; events will be retried.";
    }
  } else {
    $("connected").classList.add("hidden");
    $("connect").classList.remove("hidden");
    $("engineUrl").value = cfg.engineUrl;
    try {
      const u = new URL(cfg.dashboardUrl);
      u.hash = "/settings/sources";
      $("getCode").href = u.href;
    } catch (_) {
      $("getCode").removeAttribute("href");
    }
    if (cfg.authError && !message) {
      $("error").textContent = "This connector was disconnected. Pair it again.";
    }
  }
}

$("connectBtn").onclick = () => {
  const engineUrl = $("engineUrl").value.trim() || CLR_DEFAULTS.engineUrl;
  const code = $("pairCode").value.trim();
  if (!code) {
    $("error").textContent = "Enter the pairing code from the dashboard.";
    return;
  }
  let origin;
  try {
    origin = clrOriginPattern(engineUrl);
  } catch (_) {
    $("error").textContent = "That engine URL doesn't look right.";
    return;
  }
  // Called straight from the click so Chrome treats it as a user gesture.
  chrome.permissions.request({ origins: [origin] }, async (granted) => {
    if (!granted) {
      $("error").textContent = "Permission to reach the engine was declined.";
      return;
    }
    $("connectBtn").disabled = true;
    try {
      await clrPair(engineUrl, code, clrDeviceName("LMS connector"), "lms");
      render();
    } catch (e) {
      $("error").textContent = e.message || "Could not reach the engine.";
    } finally {
      $("connectBtn").disabled = false;
    }
  });
};

$("disconnectBtn").onclick = async () => {
  await clrUnpair();
  render();
};

// ── A school's own LMS address ──────────────────────────────────────────────

/** message: what happened; ok: true for good news (green), false for a problem. */
async function renderSites(message = "", ok = false) {
  const note = $("lmsError");
  note.textContent = message ? (ok ? "✓ " : "") + message : "";
  note.className = ok ? "ok" : "error";
  const list = $("lmsList");
  list.replaceChildren();
  for (const site of await clrLmsSites()) {
    const li = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = site.host;
    const remove = document.createElement("button");
    remove.className = "secondary";
    remove.textContent = "Remove";
    remove.onclick = async () => {
      await clrRemoveLmsSite(site.id);
      renderSites();
    };
    li.append(name, remove);
    list.append(li);
  }
}

$("addLmsBtn").onclick = () => {
  const site = lmsSite($("lmsUrl").value);
  if (site.notice) {
    renderSites(site.notice, true);
    return;
  }
  if (site.error) {
    renderSites(site.error);
    return;
  }
  // Straight from the click, so the browser treats it as the student's choice.
  chrome.permissions.request({ origins: [site.pattern] }, async (granted) => {
    if (!granted) {
      renderSites(`Permission to read ${site.host} was declined.`);
      return;
    }
    try {
      await clrAddLmsSite(site);
      $("lmsUrl").value = "";
      renderSites(`Added. Reload any ${site.host} tab that's open.`, true);
    } catch (e) {
      renderSites(e.message || "Couldn't add it.");
    }
  });
};

// ── Deadlines ──────────────────────────────────────────────────────────────

function ago(ms) {
  const min = Math.round((Date.now() - ms) / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  return h < 24 ? `${h} h ago` : new Date(ms).toLocaleDateString();
}

function describeLast(last) {
  if (!last) return "";
  if (last.error) return `${last.source}, ${ago(last.at)}: ${last.error}`;
  const n = last.found;
  const what = n === 1 ? "1 deadline" : `${n} deadlines`;
  const fresh = last.added ? `, ${last.added} new` : "";
  return `${last.source}, ${ago(last.at)}: ${n ? what : "nothing due"} in the next 14 days${fresh}.`;
}

async function renderDeadlines(message = "") {
  const d = await clrDeadlineSettings();
  $("deadlinesOn").checked = d.enabled;
  $("feedUrl").value = d.feedUrl;
  $("removeFeedBtn").classList.toggle("hidden", !d.feedUrl);
  $("feedError").textContent = message;
  $("deadlineStatus").textContent = d.enabled ? describeLast(d.last) : "";
}

$("deadlinesOn").onchange = async () => {
  await clrSaveDeadlineSettings({ enabled: $("deadlinesOn").checked });
  renderDeadlines();
};

$("saveFeedBtn").onclick = () => {
  const feed = clrFeedAddress($("feedUrl").value);
  if (feed.error) {
    renderDeadlines(feed.error);
    return;
  }
  // Straight from the click, so the browser treats it as the student's choice.
  chrome.permissions.request({ origins: [feed.pattern] }, async (granted) => {
    if (!granted) {
      renderDeadlines("Permission to read the calendar address was declined.");
      return;
    }
    await clrSaveDeadlineSettings({ feedUrl: feed.url });
    $("saveFeedBtn").disabled = true;
    $("feedError").textContent = "Reading your calendar…";
    try {
      const result = await clrSyncFeed();
      renderDeadlines(result && result.error ? result.error : "");
    } finally {
      $("saveFeedBtn").disabled = false;
    }
  });
};

$("removeFeedBtn").onclick = async () => {
  await clrSaveDeadlineSettings({ feedUrl: "", last: null });
  renderDeadlines();
};

render();
renderSites();
renderDeadlines();
