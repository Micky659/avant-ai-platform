// Small DOM helpers. All text goes through textContent, so source text can never inject markup.

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "html") el.innerHTML = v; // only ever used with static strings written in this codebase
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

export function mount(el, ...children) {
  clear(el);
  append(el, children);
  return el;
}

export function icon(name, size = 16) {
  const paths = {
    check: "M4 10l4 4 8-8",
    x: "M5 5l10 10M15 5L5 15",
    lock: "M6 9V7a4 4 0 118 0v2M5 9h10v8H5z",
    play: "M6 4l10 6-10 6z",
    upload: "M10 14V4M6 8l4-4 4 4M4 16h12",
    link: "M8 12l4-4M7 9l-2 2a3 3 0 004 4l2-2M13 11l2-2a3 3 0 00-4-4L9 7",
    file: "M5 2h7l4 4v12H5zM12 2v4h4",
    trash: "M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11",
    spark: "M10 2l2 6 6 2-6 2-2 6-2-6-6-2 6-2z",
    shield: "M10 2l7 3v5c0 4-3 7-7 8-4-1-7-4-7-8V5z",
    users: "M7 9a3 3 0 100-6 3 3 0 000 6zM1 17c0-3 3-5 6-5s6 2 6 5M14 4a3 3 0 010 5M15 12c2 .5 4 2 4 5",
    graph: "M5 5m-2 0a2 2 0 104 0 2 2 0 10-4 0M15 5m-2 0a2 2 0 104 0 2 2 0 10-4 0M10 15m-2 0a2 2 0 104 0 2 2 0 10-4 0M6.5 6.5l2.5 7M13.5 6.5l-2.5 7M7 5h6",
    doc: "M5 2h10v16H5zM8 6h4M8 9h4M8 12h3",
    gate: "M3 17V7l7-4 7 4v10M7 17v-6h6v6",
    edit: "M13 3l4 4-9 9H4v-4z",
    download: "M10 3v10M6 9l4 4 4-4M4 16h12",
    key: "M12 8a4 4 0 11-1.2-2.8L17 11v3h-3v-2h-2v-2",
    refresh: "M16 10a6 6 0 11-2-4.5M16 3v4h-4",
    flag: "M5 18V3M5 3h9l-2 3 2 3H5",
    eye: "M2 10s3-6 8-6 8 6 8 6-3 6-8 6-8-6-8-6zM10 12a2 2 0 100-4 2 2 0 000 4z",
    stop: "M5 5h10v10H5z",
    plus: "M10 4v12M4 10h12",
    info: "M10 9v5M10 6v.5M10 18a8 8 0 100-16 8 8 0 000 16z",
    alert: "M10 3l8 14H2zM10 8v4M10 14.5v.5",
    clock: "M10 18a8 8 0 100-16 8 8 0 000 16zM10 6v4l3 2",
  };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", paths[name] || paths.info);
  p.setAttribute("fill", "none");
  p.setAttribute("stroke", "currentColor");
  p.setAttribute("stroke-width", "1.8");
  p.setAttribute("stroke-linecap", "round");
  p.setAttribute("stroke-linejoin", "round");
  svg.append(p);
  return svg;
}

export function toast(message, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, message);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), kind === "bad" ? 7000 : 4000);
}

export function modal({ title, body, actions = [], wide = false, onClose }) {
  const root = document.getElementById("modalRoot");
  const close = () => {
    back.remove();
    document.removeEventListener("keydown", esc);
    onClose && onClose();
  };
  const esc = (e) => e.key === "Escape" && close();
  const back = h("div", { class: "modal-back", onclick: (e) => e.target === back && close() },
    h("div", { class: `modal ${wide ? "wide" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "modal-head" }, h("h2", {}, title),
        h("button", { class: "btn ghost sm", onclick: close, "aria-label": "Close" }, icon("x"))),
      h("div", { class: "modal-body" }, body),
      actions.length ? h("div", { class: "modal-foot" }, actions.map((a) =>
        h("button", { class: `btn ${a.kind || ""}`, onclick: () => a.onClick(close) }, a.label))) : null));
  root.append(back);
  document.addEventListener("keydown", esc);
  return close;
}

// Hover popover for citation chips and graph details.
const pop = () => document.getElementById("popover");
export function showPopover(target, content) {
  const p = pop();
  mount(p, content);
  p.hidden = false;
  const r = target.getBoundingClientRect();
  const w = Math.min(440, window.innerWidth - 20);
  let left = Math.min(Math.max(10, r.left + r.width / 2 - w / 2), window.innerWidth - w - 10);
  p.style.left = `${left}px`;
  p.style.width = `${w}px`;
  const below = r.bottom + 8;
  p.style.top = `${below}px`;
  const ph = p.getBoundingClientRect().height;
  if (below + ph > window.innerHeight - 10) p.style.top = `${Math.max(10, r.top - ph - 8)}px`;
}
export function hidePopover() { pop().hidden = true; }

export function loading(text = "Loading…") {
  return h("div", { class: "loading" }, h("div", { class: "spin" }), text);
}

export function button(label, opts = {}) {
  const b = h("button", { class: `btn ${opts.kind || ""} ${opts.size || ""}`, type: "button", title: opts.title,
    disabled: opts.disabled, onclick: opts.onClick }, opts.icon ? icon(opts.icon) : null, label);
  b.busy = (on, text) => {
    b.disabled = on;
    mount(b, on ? h("span", { class: "spin" }) : (opts.icon ? icon(opts.icon) : null), on ? (text || label) : label);
  };
  return b;
}

export const fmt = {
  pct: (x) => `${Math.round((x || 0) * 100)}%`,
  num: (x) => new Intl.NumberFormat("en").format(x || 0),
  secs: (s) => (s < 60 ? `${(s || 0).toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`),
  time: (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
  ago: (ts) => {
    const d = Date.now() / 1000 - ts;
    if (d < 60) return "just now";
    if (d < 3600) return `${Math.floor(d / 60)} min ago`;
    if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
    return `${Math.floor(d / 86400)} d ago`;
  },
  label: (s) => String(s).replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()),
};

export function tabs(items, active, onPick) {
  return h("div", { class: "tabs", role: "tablist" }, items.map((t) =>
    h("button", { class: t.id === active ? "active" : "", role: "tab", "aria-selected": String(t.id === active),
      onclick: () => onPick(t.id) }, t.icon ? icon(t.icon, 15) : null, t.label,
      t.count !== undefined ? h("span", { class: "count" }, t.count) : null)));
}

export function field(label, control, help) {
  return h("div", { class: "field" }, h("label", {}, label), control, help ? h("div", { class: "help" }, help) : null);
}

export function sw(label, checked, onChange, disabled = false) {
  const input = h("input", { type: "checkbox", checked, disabled, onchange: (e) => onChange(e.target.checked) });
  return h("label", { class: "switch" }, input, label);
}

// Render "[S1, S3]" citation markers inside text as chips with a hover preview.
export function withCitations(text, evidenceBySid) {
  const out = [];
  const re = /\[(S\d+(?:\s*,\s*S\d+)*)\]/g;
  let last = 0;
  let m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    for (const sid of m[1].split(/\s*,\s*/)) out.push(citeChip(sid, evidenceBySid));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function citeChip(sid, evidenceBySid) {
  const e = evidenceBySid?.[sid];
  const chip = h("span", { class: "cite", tabindex: "0" }, sid);
  const show = () => showPopover(chip, e
    ? [h("div", { class: "src-title" }, `${sid} · ${e.doc_title}`),
      e.url ? h("div", { class: "tiny muted" }, e.url) : null,
      h("div", { class: "src-text" }, e.text.length > 700 ? e.text.slice(0, 700) + "…" : e.text),
      e.excluded ? h("div", { class: "chip bad", style: { marginTop: "6px" } }, "Excluded by reviewer") : null]
    : h("div", {}, `${sid}: not in the evidence pack`));
  chip.addEventListener("mouseenter", show);
  chip.addEventListener("focus", show);
  chip.addEventListener("mouseleave", hidePopover);
  chip.addEventListener("blur", hidePopover);
  return chip;
}

export function download(name, text, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
