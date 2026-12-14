/* The interactive API docs: reads openapi.json (written by scripts/export_openapi.py)
   and shows every route, its fields and answers, with "Try it" sending real requests
   to the engine it names. Everything from the description goes in as text, never as
   markup. The token lives in this page's memory only. */
"use strict";

const METHODS = ["get", "post", "put", "patch", "delete"];
const TAG_NAMES = {
  health: "Health and errors",
  auth: "Accounts",
  devices: "Devices",
  state: "Cognitive state",
  telemetry: "Telemetry",
  actions: "Actions",
  timeline: "Timeline",
  settings: "Settings",
  "check-ins": "Check-ins",
  feedback: "Feedback",
};

let spec = null;
let engine = "";

/** h("p", { class: "x" }, "text", child) → an element. */
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : String(c));
  }
  return el;
}

/** Text with `code` spans, as elements. */
function prose(text) {
  return String(text)
    .split(/(`[^`]+`)/)
    .map((part) => (part.startsWith("`") && part.endsWith("`") ? h("code", {}, part.slice(1, -1)) : part));
}

function resolve(schema) {
  let s = schema || {};
  for (let i = 0; s.$ref && i < 10; i++) s = spec.components.schemas[s.$ref.split("/").pop()] || {};
  return s;
}

function typeOf(schema) {
  if (!schema) return "";
  if (schema.$ref) return schema.$ref.split("/").pop();
  if (schema.anyOf) return schema.anyOf.map(typeOf).join(" | ");
  if (schema.enum) return schema.enum.map((v) => JSON.stringify(v)).join(" | ");
  if (schema.const !== undefined) return JSON.stringify(schema.const);
  if (schema.type === "array") return `${typeOf(schema.items) || "any"}[]`;
  if (schema.type === "integer" || schema.type === "number") {
    const range = [schema.minimum ?? schema.exclusiveMinimum, schema.maximum ?? schema.exclusiveMaximum];
    return range.some((v) => v != null) ? `${schema.type} ${range[0] ?? ""}–${range[1] ?? ""}` : schema.type;
  }
  return schema.type || (schema.properties ? "object" : "any");
}

function example(schema, depth = 0) {
  const s = resolve(schema);
  if (s.example !== undefined) return s.example;
  if (s.default !== undefined && s.default !== null) return s.default;
  if (s.enum) return s.enum[0];
  if (s.const !== undefined) return s.const;
  if (s.anyOf) return example(s.anyOf.find((x) => x.type !== "null") || s.anyOf[0], depth);
  if (depth > 4) return null;
  switch (s.type) {
    case "string":
      if (s.format === "email" || /email/i.test(s.title || "")) return "student@example.com";
      if (/password/i.test(s.title || "")) return "your password";
      return "";
    case "integer":
    case "number":
      return s.minimum ?? 0;
    case "boolean":
      return false;
    case "array":
      return [];
    default: {
      const out = {};
      for (const [name, prop] of Object.entries(s.properties || {})) {
        if ((s.required || []).includes(name) || depth === 0) out[name] = example(prop, depth + 1);
      }
      return out;
    }
  }
}

function fieldsTable(schema) {
  const s = resolve(schema);
  const props = Object.entries(s.properties || {});
  if (!props.length) return h("p", { class: "muted" }, typeOf(schema));
  return h(
    "table",
    { class: "fields" },
    h("thead", {}, h("tr", {}, h("th", {}, "Field"), h("th", {}, "Type"), h("th", {}, "About"))),
    h(
      "tbody",
      {},
      props.map(([name, prop]) =>
        h(
          "tr",
          {},
          h("td", {}, h("code", {}, name), (s.required || []).includes(name) ? h("span", { class: "req" }, " required") : null),
          h("td", {}, h("code", {}, typeOf(prop))),
          h("td", {}, prose(resolve(prop).description || prop.description || "")),
        ),
      ),
    ),
  );
}

function bodySchema(op) {
  return op.requestBody?.content?.["application/json"]?.schema;
}

function anchor(op) {
  return `op-${op.operationId}`;
}

function operations() {
  const ops = [];
  for (const [path, item] of Object.entries(spec.paths)) {
    for (const method of METHODS) {
      if (item[method]) ops.push({ path, method, op: item[method] });
    }
  }
  return ops;
}

function grouped() {
  const groups = new Map(Object.keys(TAG_NAMES).map((t) => [t, []]));
  for (const o of operations()) {
    const tag = o.op.tags?.[0] || "other";
    if (!groups.has(tag)) groups.set(tag, []);
    groups.get(tag).push(o);
  }
  return [...groups].filter(([, list]) => list.length);
}

function tryIt({ path, method, op }) {
  const params = op.parameters || [];
  const inputs = new Map();
  const fields = params.map((p) => {
    const input = h("input", {
      type: "text",
      autocomplete: "off",
      spellcheck: "false",
      placeholder: p.required ? "required" : "optional",
      value: example(p.schema) === "" || example(p.schema) == null ? "" : String(example(p.schema)),
    });
    inputs.set(p, input);
    return h("label", { class: "param" }, h("span", {}, h("code", {}, p.name), ` (${p.in})`), input);
  });
  const schema = bodySchema(op);
  const body = schema
    ? h("textarea", { rows: "6", spellcheck: "false", "aria-label": "Request body (JSON)" })
    : null;
  if (body) body.value = JSON.stringify(example(schema), null, 2);
  const result = h("pre", { class: "result", hidden: true, "aria-live": "polite" });
  const send = h("button", { class: "button", type: "submit" }, "Send");

  async function submit(e) {
    e.preventDefault();
    let url = path;
    const query = new URLSearchParams();
    for (const [p, input] of inputs) {
      const v = input.value.trim();
      if (p.in === "path") url = url.replace(`{${p.name}}`, encodeURIComponent(v));
      else if (p.in === "query" && v !== "") query.set(p.name, v);
    }
    const qs = query.toString();
    const headers = {};
    const token = document.getElementById("token").value.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    const init = { method: method.toUpperCase(), headers };
    if (body) {
      try {
        init.body = JSON.stringify(JSON.parse(body.value || "{}"));
      } catch {
        result.hidden = false;
        result.className = "result bad";
        result.textContent = "The body isn't valid JSON.";
        return;
      }
      headers["Content-Type"] = "application/json";
    }
    send.disabled = true;
    result.hidden = false;
    result.className = "result";
    result.textContent = `${init.method} ${url}${qs ? `?${qs}` : ""} …`;
    const started = performance.now();
    try {
      const r = await fetch(`${engine}${url}${qs ? `?${qs}` : ""}`, init);
      const text = await r.text();
      let shown = text;
      try {
        const json = JSON.parse(text);
        shown = JSON.stringify(json, null, 2);
        if (json && typeof json.access_token === "string") {
          document.getElementById("token").value = json.access_token;
          shown += "\n\n(The access token is now filled in above.)";
        }
      } catch {
        /* Not JSON: show it as it came. */
      }
      const ms = Math.round(performance.now() - started);
      result.className = r.ok ? "result ok" : "result bad";
      result.textContent = `${r.status} ${r.statusText} · ${ms} ms\n\n${shown.slice(0, 20000) || "(no body)"}`;
    } catch (err) {
      result.className = "result bad";
      result.textContent = `The request didn't reach the engine (${err.message}). It may be down, or blocking this page.`;
    } finally {
      send.disabled = false;
    }
  }

  return h(
    "details",
    { class: "try" },
    h("summary", {}, "Try it"),
    h(
      "form",
      { onsubmit: submit },
      fields,
      body ? h("label", { class: "param" }, h("span", {}, "Body (JSON)"), body) : null,
      send,
      result,
    ),
  );
}

function card(o) {
  const { path, method, op } = o;
  const locked = Boolean(op.security?.length);
  const params = op.parameters || [];
  const schema = bodySchema(op);
  return h(
    "section",
    { class: "op", id: anchor(op) },
    h(
      "h3",
      {},
      h("span", { class: `method ${method}` }, method.toUpperCase()),
      h("code", { class: "path" }, path),
      locked ? h("span", { class: "lock" }, "Sign-in") : null,
    ),
    op.description ? h("p", {}, prose(op.description)) : null,
    params.length
      ? [
          h("h4", {}, "Parameters"),
          h(
            "table",
            { class: "fields" },
            h("thead", {}, h("tr", {}, h("th", {}, "Name"), h("th", {}, "In"), h("th", {}, "Type"), h("th", {}, "About"))),
            h(
              "tbody",
              {},
              params.map((p) =>
                h(
                  "tr",
                  {},
                  h("td", {}, h("code", {}, p.name), p.required ? h("span", { class: "req" }, " required") : null),
                  h("td", {}, p.in),
                  h("td", {}, h("code", {}, typeOf(p.schema))),
                  h("td", {}, prose(p.description || p.schema?.description || "")),
                ),
              ),
            ),
          ),
        ]
      : null,
    schema ? [h("h4", {}, "Body ", h("code", { class: "muted" }, typeOf(schema))), fieldsTable(schema)] : null,
    h("h4", {}, "Answers"),
    h(
      "ul",
      { class: "answers" },
      Object.entries(op.responses || {}).map(([code, r]) => {
        const s = r.content?.["application/json"]?.schema;
        return h(
          "li",
          {},
          h("code", { class: code.startsWith("2") ? "code ok" : "code" }, code),
          " ",
          r.description || "",
          s ? [" ", h("code", { class: "muted" }, typeOf(s))] : null,
        );
      }),
    ),
    tryIt(o),
  );
}

function render() {
  const intro = document.getElementById("intro");
  intro.replaceChildren(...prose(spec.info.description || ""), " ", h("span", { class: "muted" }, `Version ${spec.info.version}.`));
  engine = (spec.servers?.[0]?.url || "").replace(/\/$/, "");
  document.getElementById("engine").textContent = engine || "this site";

  const toc = document.getElementById("toc");
  const ops = document.getElementById("ops");
  for (const [tag, list] of grouped()) {
    const title = TAG_NAMES[tag] || tag;
    toc.append(
      h(
        "div",
        { class: "group", "data-tag": tag },
        h("p", { class: "group-title" }, title),
        h(
          "ul",
          {},
          list.map(({ path, method, op }) =>
            h(
              "li",
              { "data-search": `${method} ${path} ${title} ${op.description || ""}`.toLowerCase() },
              h("a", { href: `#${anchor(op)}` }, h("span", { class: `method small ${method}` }, method.toUpperCase()), " ", path),
            ),
          ),
        ),
      ),
    );
    ops.append(h("h2", { class: "tag", id: `tag-${tag}`, "data-tag": tag }, title), ...list.map(card));
  }

  document.getElementById("filter").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    for (const li of toc.querySelectorAll("li")) li.hidden = Boolean(q) && !li.dataset.search.includes(q);
    for (const g of toc.querySelectorAll(".group")) g.hidden = ![...g.querySelectorAll("li")].some((li) => !li.hidden);
  });

  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

fetch("/api-docs/openapi.json")
  .then((r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  })
  .then((json) => {
    spec = json;
    render();
  })
  .catch((err) => {
    document.getElementById("intro").textContent = `The API description didn't load (${err.message}). Try reloading the page.`;
  });
