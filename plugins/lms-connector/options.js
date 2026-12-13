/* global clrGetConfig, clrFetch, clrPair, clrUnpair, clrOriginPattern, clrDeviceName, CLR_DEFAULTS,
          lmsSite, clrLmsSites, clrAddLmsSite, clrRemoveLmsSite */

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

async function renderSites(message = "") {
  $("lmsError").textContent = message;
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
      renderSites(`Added. Reload any ${site.host} tab that's open.`);
    } catch (e) {
      renderSites(e.message || "Couldn't add it.");
    }
  });
};

render();
renderSites();
