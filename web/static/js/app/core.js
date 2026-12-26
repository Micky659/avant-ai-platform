// Helpers for every view. Text always goes in as text nodes, so a source document can never inject markup.

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k === "value" && tag !== "option" && tag !== "input") el.value = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, children);
  return el;
}
function add(el, children) {
  for (const c of children.flat(Infinity)) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : String(c));
}
export function mount(el, ...children) {
  el.replaceChildren(); add(el, children);
  return showTab(el);
}
export function showTab(el) {   // on a phone the open tab may lie outside the row
  const tab = el.querySelector(".tabs > [aria-current]"), row = tab?.parentElement;
  if (row && row.scrollWidth > row.clientWidth) row.scrollLeft = tab.offsetLeft - row.offsetLeft - 24;
  return el;
}

const NS = "http://www.w3.org/2000/svg";
export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) el.setAttribute(k, v);
  for (const c of children.flat(Infinity)) if (c) el.append(c instanceof Node ? c : String(c));
  return el;
}
const ICONS = {
  up: "M10 14V4M6 8l4-4 4 4M4 16.500h12", down: "M10 3.500v10M6 9.500l4 4 4-4M4 16.500h12", plus: "M10 4v12M4 10h12", x: "M5 5l10 10M15 5L5 15",
  bin: "M4 6h12M8 6V4h4v2M6 6l.8 11h6.400L14 6", pen: "M12.500 4.500l3 3-8 8H4.500v-3z", link: "M8 12l4-4M7 9l-2 2a2.800 2.800 0 004 4l2-2M13 11l2-2a2.800 2.800 0 00-4-4L9 7",
  next: "M7 4l6 6-6 6", prev: "M13 4l-6 6 6 6", page: "M5 2.500h7l3.500 3.500v11.500H5zM12 2.500V6h3.500", info: "M10 9v5M10 6.200v.3M10 17.500a7.500 7.500 0 100-15 7.500 7.500 0 000 15z",
  warn: "M10 3l7.500 13.500h-15zM10 8v4M10 14.200v.3", lock: "M6.500 9V7a3.500 3.500 0 017 0v2M5 9h10v8H5z", play: "M6.500 4l9 6-9 6z", stop: "M5.500 5.500h9v9h-9z", redo: "M15.500 10a5.500 5.500 0 11-1.700-4M15.500 3v3.500H12", copy: "M7 7h9v10H7zM4 13V3h9",
};
export const icon = (name, size = 18) => svg("svg", { viewBox: "0 0 20 20", width: size, height: size, "aria-hidden": "true" },
  svg("path", { d: ICONS[name], fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round" }));

/* Status marks differ in shape first and colour second. Software never earns a tick. */
export const KIND = { source_says_otherwise: "otherwise", worth_a_look: "look", no_problem_found: "clear", could_not_check: "unknown", not_checked: "aside" };
export const RESULT = {
  source_says_otherwise: "Source says otherwise", worth_a_look: "Worth a look", could_not_check: "Could not check",
  no_problem_found: "No problem found (by software only)", not_checked: "No factual claim",
};
export function shape(kind, size = 18) {
  const s = (d, w = 1.6) => svg("path", { d, stroke: "#fff", "stroke-width": w, fill: "none", "stroke-linecap": "round" });
  const parts = {
    otherwise: [svg("circle", { cx: 10, cy: 10, r: 8.5, fill: "currentColor" }), s("M6 8h8M6 12h8M12.500 5l-5 10")],
    look: [svg("path", { d: "M10 1.500 18.500 10 10 18.500 1.500 10Z", fill: "currentColor" }), s("M7.800 8.200a2.200 2.200 0 113.300 1.900c-.7.4-1.100.8-1.100 1.600"), svg("circle", { cx: 10, cy: 14, r: 1, fill: "#fff" })],
    clear: [svg("circle", { cx: 10, cy: 10, r: 7, fill: "none", stroke: "currentColor", "stroke-width": 2 })],
    unknown: [svg("circle", { cx: 10, cy: 10, r: 7, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-dasharray": "3 2.800" })],
    aside: [svg("path", { d: "M4 10h12", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round" })],
  };
  return svg("svg", { viewBox: "0 0 20 20", width: size, height: size, "aria-hidden": "true" }, parts[kind]);
}
export const status = (result, text) => h("span", { class: `st ${KIND[result]}` }, shape(KIND[result]), h("span", {}, text || RESULT[result]));

export function button(label, { kind = "", ic, onClick, ...rest } = {}) {
  const b = h("button", { class: `btn ${kind}`, type: "button", ...rest }, ic ? icon(ic) : null, label);
  if (onClick) b.addEventListener("click", async (e) => {
    if (b.disabled) return;
    const got = onClick(e);
    if (!(got instanceof Promise)) return;
    const before = [...b.childNodes];
    b.disabled = true;
    mount(b, h("span", { class: "spin", "aria-hidden": "true" }), label);
    try { await got; } catch (err) { fail(err); } finally { if (b.isConnected) { b.disabled = false; mount(b, before); } }
  });
  return b;
}
export const linkBtn = (label, href, kind = "", attrs = {}) => h("a", { class: `btn ${kind}`, href, ...attrs }, label);

export function toast(message, bad = false) {
  const t = h("div", { class: `toast${bad ? " bad" : ""}` }, icon(bad ? "warn" : "info"), h("p", {}, message),
    h("button", { type: "button", "aria-label": "Dismiss", onclick: () => t.remove() }, icon("x", 16)));
  const all = document.getElementById("toasts");
  for (const x of all.querySelectorAll(".toast:not(.bad)")) x.remove();   // one confirmation at a time, errors stay
  all.append(t);
  setTimeout(() => t.remove(), bad ? 12000 : 3500);
}
export function fail(err) { toast(err?.message || String(err), true); if (!err?.status) console.error(err); }

export function dialog(title, body, actions = [], cls = "") {
  const d = h("dialog", { class: cls, "aria-label": title }, h("div", { class: "dlg" },
    h("header", {}, h("h2", {}, title), h("button", { class: "btn quiet small", type: "button", "aria-label": "Close", onclick: () => d.close() }, icon("x"))),
    h("div", { class: "body" }, body),
    actions.length ? h("footer", {}, actions) : null));
  d.addEventListener("close", () => d.remove());
  d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
  document.body.append(d);
  d.showModal();
  return d;
}
export function confirmBox(title, text, yes, kind = "primary") {
  return new Promise((done) => {
    let answer = false;
    const d = dialog(title, h("p", {}, text), [button("Cancel", { onClick: () => { d.close(); } }), button(yes, { kind, onClick: () => { answer = true; d.close(); } })], "narrow");
    d.addEventListener("close", () => done(answer));
  });
}

let ids = 0;
export function field(label, control, help, cls = "") {
  const id = control.id || `f${++ids}`;
  control.id = id;
  const hid = help ? `${id}h` : null;
  if (hid) control.setAttribute("aria-describedby", hid);
  return h("div", { class: `field ${cls}` }, h("label", { for: id }, label), control, help ? h("p", { class: "help", id: hid }, help) : null);
}
export const input = (attrs = {}) => h("input", { class: "input", type: "text", ...attrs });
export const area = (attrs = {}, text = "") => { const t = h("textarea", { class: "textarea", rows: 3, ...attrs }); t.value = text; return t; };
export function select(options, value, onChange, attrs = {}) {
  return h("select", { class: "select", onchange: (e) => onChange?.(e.target.value), ...attrs }, options.map(([v, l]) => h("option", { value: v, selected: v === value }, l)));
}
export const tick = (label, checked, onChange, attrs = {}) => h("label", { class: "checkline" },
  h("input", { type: "checkbox", checked, onchange: (e) => onChange(e.target.checked), ...attrs }), h("span", {}, label));
export const note = (kind, ...body) => h("div", { class: `note ${kind}` }, icon(kind === "bad" || kind === "warn" ? "warn" : "info"), h("div", {}, body));
export const loading = (text) => h("p", { class: "loading", role: "status" }, h("span", { class: "spin", "aria-hidden": "true" }), text);

export function drop(label, hint, { accept, multiple = false, onFiles, cls = "" }) {
  const file = h("input", { type: "file", accept, multiple, class: "sr", onchange: () => { if (file.files.length) onFiles([...file.files]); file.value = ""; } });
  const box = h("label", { class: `drop ${cls}` }, file, icon("up", 26), h("b", {}, label), h("span", {}, hint));
  for (const t of ["dragenter", "dragover"]) box.addEventListener(t, (e) => { e.preventDefault(); box.classList.add("over"); });
  for (const t of ["dragleave", "drop"]) box.addEventListener(t, () => box.classList.remove("over"));
  box.addEventListener("drop", (e) => { e.preventDefault(); const f = [...e.dataTransfer.files]; if (f.length) onFiles(multiple ? f : f.slice(0, 1)); });
  return box;
}

export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const when = (ts) => new Date(ts * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const num = (x) => new Intl.NumberFormat("en").format(x || 0);
export const secs = (s) => (s < 60 ? `${Math.round((s || 0) * 10) / 10} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
export const nice = (s) => { const t = String(s).replaceAll("_", " "); return t[0].toUpperCase() + t.slice(1); };
export const modelName = (label) => { const p = String(label || "").split("·").map((x) => x.trim()); return p[1] || label; };
export const chars = (t) => Array.from(t);   // positions from the server count characters, not UTF-16 units
export async function copy(text, said = "Copied.") { try { await navigator.clipboard.writeText(text); toast(said); } catch { dialog("Copy this", h("p", { class: "hash" }, text)); } }

/* A passage with its sentence in soft yellow and the words that decide in full yellow. */
export function passage(e) {
  const t = chars(e.text), cut = (a, b) => t.slice(a, b).join("");
  if (!e.sentence) return h("p", { class: "doc" }, e.text);
  const start = e.at, end = e.at + chars(e.sentence).length, out = [];
  let at = start;
  for (const [a, b] of (e.marks || []).filter(([a, b]) => a >= start && b <= end)) { out.push(cut(at, a), h("mark", {}, cut(a, b))); at = b; }
  out.push(cut(at, end));
  return h("p", { class: "doc" }, cut(0, start), h("span", { class: "hl-soft" }, out), cut(end));
}

/* ------------------------------------------------------------------ settings and requests */
const KEY = "avant.settings";
let cfg = null;
const DEFAULTS = { mode: "", provider: "anthropic", apiKey: "", model: "", baseUrl: "", embedProvider: "none", embedKey: "" };
export const PROVIDERS = { anthropic: "Anthropic", openai: "OpenAI", openrouter: "OpenRouter", groq: "Groq", together: "Together AI", custom: "Another compatible endpoint" };
export const settings = {
  // Until someone chooses, the free trial answers where the server has one. Without any model a pipeline can only copy sentences.
  get() { let s = {}; try { s = JSON.parse(sessionStorage.getItem(KEY) || "{}"); } catch { /* start afresh */ } s = { ...DEFAULTS, ...s }; s.mode ||= cfg?.demo.enabled ? "demo" : "simulation"; return s; },
  set(v) { sessionStorage.setItem(KEY, JSON.stringify(v)); document.dispatchEvent(new Event("avant:settings")); },
  hasModel: () => settings.get().mode !== "simulation",
};
let shareKey = "";
export const setShareKey = (k) => { shareKey = k || ""; };
export const withKey = (url) => (shareKey ? `${url}${url.includes("?") ? "&" : "?"}k=${encodeURIComponent(shareKey)}` : url);

function headers() {
  const s = settings.get(), out = { "x-avant-provider": s.mode === "own" ? s.provider : s.mode };
  if (s.mode === "own") for (const [k, v] of [["key", s.apiKey], ["model", s.model], ["base-url", s.provider === "custom" ? s.baseUrl : ""]]) if (v) out[`x-avant-${k}`] = v;
  if (s.embedProvider !== "none" && s.embedKey) { out["x-avant-embed-provider"] = s.embedProvider; out["x-avant-embed-key"] = s.embedKey; }
  if (shareKey) out["x-avant-share"] = shareKey;
  return out;
}
export class ApiError extends Error { constructor(code, message) { super(message); this.status = code; } }
async function call(method, path, body) {
  const form = body instanceof FormData, opt = { method, headers: headers(), credentials: "same-origin" };
  if (body !== undefined) { opt.body = form ? body : JSON.stringify(body); if (!form) opt.headers["Content-Type"] = "application/json"; }
  let r;
  try { r = await fetch(`/api${path}`, opt); } catch { throw new ApiError(0, "The server did not answer. Check the connection and try again."); }
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    let m = data?.detail ?? `The server answered with error ${r.status}.`;
    if (Array.isArray(m)) m = m.map((x) => x.msg).join(" ");
    throw new ApiError(r.status, m);
  }
  return data;
}
export const api = {
  get: (p) => call("GET", p), post: (p, b = {}) => call("POST", p, b), put: (p, b) => call("PUT", p, b), patch: (p, b) => call("PATCH", p, b), del: (p) => call("DELETE", p),
  async job(id, onStep) {
    for (;;) {
      const j = await call("GET", `/jobs/${id}`);
      if (j.status === "done") return j.result;
      if (j.status === "failed") throw new ApiError(500, j.error || "The task failed.");
      onStep?.(j.progress);
      await new Promise((r) => setTimeout(r, 900));
    }
  },
};
export const form = (files, name = "files") => { const f = new FormData(); for (const x of files) f.append(name, x); return f; };
export async function config(fresh = false) { if (!cfg || fresh) cfg = await api.get("/config"); return cfg; }
export function title(text) { document.title = text ? `${text} | Avant` : "Avant AI Platform"; }
export function menu(label, items, { ic, small } = {}) {
  const d = h("details", { class: "menu" }, h("summary", { class: `btn${small ? " small" : ""}` }, ic ? icon(ic) : null, label), h("div", {}, items.filter(Boolean).map((x) => {
    const inside = [x.label, x.help ? h("small", {}, x.help) : null];
    if (x.href) return h("a", { href: x.href, download: x.download, class: x.kind }, inside);
    return h("button", { type: "button", class: x.kind, "aria-disabled": x.off ? "true" : null, onclick: async () => { if (x.off) return; d.open = false; try { await x.onClick(); } catch (e) { fail(e); } } }, inside);
  })));
  d.addEventListener("click", (e) => { if (e.target.closest("a")) d.open = false; });
  d.addEventListener("focusout", (e) => { if (d.open && e.relatedTarget && !d.contains(e.relatedTarget)) d.open = false; });
  d.addEventListener("keydown", (e) => { if (e.key === "Escape") { d.open = false; d.querySelector("summary").focus(); } });
  return d;
}
document.addEventListener("pointerdown", (e) => { for (const d of document.querySelectorAll("details.menu[open]")) if (!d.contains(e.target)) d.open = false; });
/* The path of a report. A check that starts from someone else's report enters at "Check". */
const PATH = [["ask", "Ask"], ["plan", "Plan"], ["build", "Build"], ["check", "Check"], ["seal", "Seal"], ["test", "Test"]];
export function path(now, links = {}, from = "ask") {
  const steps = PATH.slice(PATH.findIndex(([k]) => k === from)), at = steps.findIndex(([k]) => k === now);
  return h("nav", { class: "path", "aria-label": "Where this report stands" }, h("ol", {}, steps.map(([k, label], i) => h("li", { class: i < at ? "past" : i === at ? "now" : "" },
    links[k] && i !== at ? h("a", { href: links[k] }, label) : h("span", { "aria-current": i === at ? "step" : null }, label)))));
}
export const go = (hash) => { location.hash = hash; };
export function needModel(cf) {
  if (settings.hasModel()) return null;
  return h("p", { class: "help" }, "This step needs a language model. ", h("button", { class: "linklike", type: "button", onclick: () => document.dispatchEvent(new Event("avant:open-settings")) }, "Choose one in Settings"),
    cf?.demo.enabled ? ". A free trial is available." : ".");
}
