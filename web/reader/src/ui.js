/* The reader page: load what arrived, check the seal, draw, compare, send the result back. Nothing here talks to a network. */

import { FORMAT, drawOrder, randomNumber, sha256 } from "./seal.js";
import { NEXT_STEP_TEXT, nextStep, resultSentence } from "./limits.js";
import { inspect, isKey } from "./record.js";
import { decode, entries, readDocx, readMarkdown, readReport } from "./report.js";
import { squash, useRules } from "./split.js";
import { tie } from "./tie.js";

const RULES = JSON.parse(document.getElementById("rules").textContent);
useRules(RULES);

/* ------------------------------------------------------------------ small helpers */
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (k === "class") e.className = v;
    else if (["value", "checked", "disabled", "open"].includes(k)) e[k] = v; else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
  return e;
}
function icon(kind) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 20 20"); s.setAttribute("width", "20"); s.setAttribute("height", "20"); s.setAttribute("aria-hidden", "true");
  const add = (n, a) => { const p = document.createElementNS("http://www.w3.org/2000/svg", n); for (const k in a) p.setAttribute(k, a[k]); s.append(p); };
  const line = (d, c = "#fff") => add("path", { d, stroke: c, "stroke-width": 1.7, fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" });
  if (kind === "same") { add("circle", { cx: 10, cy: 10, r: 8.5, fill: "currentColor" }); line("M6 8h8M6 12h8"); }
  if (kind === "differs") { add("circle", { cx: 10, cy: 10, r: 8.5, fill: "currentColor" }); line("M6 8h8M6 12h8M12.5 5l-5 10"); }
  if (kind === "open") { add("path", { d: "M10 1.5 18.5 10 10 18.5 1.5 10Z", fill: "currentColor" }); line("M10 6v4.500M10 13.800v.1"); }
  if (kind === "up") line("M10 14V4M5.500 8.500 10 4l4.500 4.500M3.500 16.500h13", "currentColor");
  return s;
}
const button = (label, onclick, kind = "", more = {}) => h("button", { type: "button", class: `btn ${kind}`, onclick, ...more }, label);
const line = (kind, ...text) => h("li", { class: `fact ${kind}` }, icon(kind), h("div", {}, ...text));
const n = (x, one, many) => `${x} ${x === 1 ? one : many || one + "s"}`;
const day = (iso) => { const d = new Date(`${iso}T12:00:00`); return isNaN(d) ? iso : d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }); };
const main = document.getElementById("main"), live = document.getElementById("live");
let thread = null;
function show(...kids) {
  thread?.stop(); thread = null;
  main.replaceChildren(...kids.flat(9).filter(Boolean));
  scrollTo(0, 0);
  const head = main.querySelector("h1");
  if (head) { head.tabIndex = -1; head.focus({ preventScroll: true }); }
}
function save(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type })), a = h("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/* ------------------------------------------------------------------------ loading */
let S = null;
const fresh = () => ({ files: [], record: null, report: null, info: null, sample: false, draws: [], notes: {}, published: new Set(), nonce: "", saved: true, count: 10, marked: false });
addEventListener("beforeunload", (e) => { if (S && !S.saved) e.preventDefault(); });

async function take(list, sample = false) {
  const add = [];
  for (const f of list) {
    const bytes = f.bytes instanceof Uint8Array ? f.bytes : new Uint8Array(await f.arrayBuffer());   // browsers give File a bytes() method
    if (/\.zip$/i.test(f.name)) for (const e of entries(bytes)) { if (!e.name.endsWith("/")) add.push({ name: e.name.split("/").pop(), bytes: e.read() }); }
    else add.push({ name: f.name, bytes });
  }
  if (!S || S.record) S = fresh();
  S.sample = sample;
  S.files = S.files.filter((f) => !add.some((x) => x.name === f.name)).concat(add);   // the same name again replaces the file
  for (const f of S.files) {
    if (!/\.json$/i.test(f.name)) continue;
    let data = null;
    try { data = JSON.parse(new TextDecoder().decode(f.bytes)); } catch { throw new Error(`${f.name} is not a readable record.`); }
    if (data && data.schema === FORMAT) S.record = data;
    else if (data && data.draws) throw new Error("This is the result of a draw. The author adds it to the check in Avant.");
    else throw new Error(`${f.name} is not a claim record.`);
  }
  if (!S.record) return start(S.files.length ? `Now add claim-record.json. You already added ${S.files.map((f) => f.name).join(", ")}.` : "");
  for (const f of S.files) f.sha = f.sha || sha256(f.bytes);
  const want = S.record.report || {}, sources = new Set((S.record.sources || []).map((x) => x.sha256).filter(Boolean));
  const papers = S.files.filter((f) => /\.(docx|pdf|md|txt)$/i.test(f.name) && !sources.has(f.sha) && f.name !== "HOW_TO_CHECK.txt");
  S.report = papers.find((f) => f.sha === want.sha256) || papers.find((f) => f.name === want.file) || papers[0] || null;
  if (!S.report) { S.record = null; return start(`Now add the report itself, ${want.file || "the file you received"}.`); }
  let rows = null;
  try { rows = readReport(S.report.name, S.report.bytes); } catch { rows = null; }
  S.info = inspect(S.record, S.report.bytes, rows);
  S.rows = rows;
  S.byHash = new Map(S.files.map((f) => [f.sha, f]));
  arrived();
}
async function guarded(list, sample) {
  try { await take(list, sample); } catch (err) { S = null; start(err.message, true); }
}

function start(message = "", bad = false) {
  const pick = h("input", { type: "file", multiple: true, class: "sr", id: "files", accept: ".zip,.json,.docx,.pdf,.md,.txt", onchange: (e) => guarded([...e.target.files]) });
  const drop = h("label", { class: "drop paper", for: "files" }, icon("up"), h("b", {}, "Drop the files you received"), h("span", {}, "The report and claim-record.json, or the ZIP with everything in it"), h("span", { class: "btn" }, "Choose files"), pick);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); guarded([...e.dataTransfer.files]); });
  show(h("div", { class: "opening" },
    h("div", {}, h("h1", {}, "Test the report you received"), h("p", { class: "lead" }, "Draw a few of its sentences at random and compare each one with the passage it rests on. The author cannot know which ones you will get."),
      h("p", { class: "soft" }, "It takes about fifteen minutes. This page works offline: your files stay on this computer."),
      h("div", { class: "row" }, button("Try it with a sample report", () => guarded([{ name: "sample.zip", bytes: sampleZip() }], true), "mark"))),
    h("div", { class: "stack" }, message ? h("p", { class: `note ${bad ? "bad" : "plain"}`, role: "status" }, message) : null, drop)),
  h("details", { class: "about" }, h("summary", {}, "How do I know that this page is genuine?"),
    h("p", {}, "Take it from its publisher, never from the author of the report. A doctored page could pick easy sentences or say that everything matches."),
    h("p", {}, "The publisher prints the page’s fingerprint beside it. Compute the fingerprint of your copy and compare the two:"),
    h("pre", {}, "Windows   certutil -hashfile avant-reader.html SHA256\nMac       shasum -a 256 avant-reader.html\nLinux     sha256sum avant-reader.html")));
}
function sampleZip() { const s = atob(document.getElementById("sample").textContent.trim()), out = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i); return out; }

/* ------------------------------------------------------------- what arrived, and is it the sealed one */
const facts = () => S.record.claims.filter((c) => c.is_fact);
const claim = (id) => S.record.claims.find((c) => c.id === id);
const source = (id) => S.record.sources.find((x) => x.id === id);

function arrived() {
  const r = S.record, rep = r.report, rel = r.release || {}, i = S.info, ok = i.sealOk && i.fileOk, all = facts(), marks = r.claims.filter((c) => !c.is_fact), key = r.claims.filter(isKey);
  const kept = r.claims.filter((c) => c.result === "source_says_otherwise"), seal = String(r.seal || ""), same = h("p", { class: "same", role: "status" });
  const compare = h("input", { class: "input hash", id: "seal", autocomplete: "off", spellcheck: "false", oninput: (e) => {
    const v = e.target.value.replace(/\s/g, "").toLowerCase();
    same.className = "same"; same.textContent = "";
    if (v.length < 8) return;
    const fits = v.length === 64 ? v === seal : seal.startsWith(v);
    same.className = `same ${fits ? "yes" : "no"}`;
    same.textContent = fits ? (v.length === 64 ? "The same seal." : "The same so far.") : "Another seal. This is not the version the author announced.";
  } });
  const size = (v, title, text) => h("label", { class: "choice" }, h("input", { type: "radio", name: "size", value: v, checked: S.count === v, onchange: () => { S.count = v; } }), h("span", {}, h("b", {}, title), h("span", {}, text)));
  const total = r.claims.length, pages = rep.pages;
  show(h("div", { class: "arrive" }, h("div", { class: "stack" },
    S.sample ? h("p", { class: "note plain" }, "A sample. The city, the figures and the names are invented, and the author left some mistakes in.") : null,
    h("section", { class: "paper cover" }, h("h1", {}, rep.title), h("p", {}, `Version ${rep.version}, sealed on ${day(rel.date || rep.date)}`), h("p", { class: "soft" }, `Released by ${rel.name}${rel.role ? `, ${rel.role}` : ""}${rel.organisation ? `, ${rel.organisation}` : ""}. The name was ${rel.identity || "typed, not verified"}.`),
      h("ul", { class: "facts" },
        i.fileOk ? line("same", h("b", {}, "This is the file that was sealed."), ` ${S.report.name}`) : line("differs", h("b", {}, "This is not the file that was sealed."), ` ${S.report.name} differs from the sealed version. Ask the author for the sealed file.`),
        i.sealOk ? line("same", h("b", {}, "The claim record has not changed since it was sealed.")) : line("differs", h("b", {}, "The claim record was changed after it was sealed."), " A draw would prove nothing. Ask the author for the original record."),
        !i.ownList ? line("open", h("b", {}, "This page cannot cut this file into sentences itself."), ` You rely on the author’s list of ${n(total, "sentence")}. Check that it is about as long as the report.`)
          : i.missing.length || i.extra.length ? line("differs", h("b", {}, i.missing.length ? `The author’s list leaves out ${n(i.missing.length, "sentence")} of the report.` : "The author’s list has sentences that are not in the report."), " Ask why before you accept the report.", h("ul", {}, i.missing.slice(0, 6).map((m) => h("li", { class: "doc" }, m.text)), i.extra.slice(0, 6).map((t) => h("li", { class: "doc" }, t, " (not in the report)"))))
            : line("same", h("b", {}, `This page counted ${n(total, "sentence")} itself.`), " The author’s list has the same ones.")),
      h("div", { class: "sealbox" }, h("p", {}, h("b", {}, "Seal "), h("span", { class: "hash" }, seal.match(/.{1,8}/g)?.join(" ") || "none")), h("label", { for: "seal" }, "Compare it with the seal in the author’s email"), compare, same)),
    kept.length || rel.reservations || rel.not_checked?.length ? h("section", { class: "paper cover" }, h("h2", {}, "What the author says is open"),
      kept.map((c) => h("div", { class: "kept" }, h("p", { class: "doc" }, c.text), h("p", {}, h("b", {}, "A source says otherwise. "), c.difference || ""), h("p", {}, h("b", {}, "Why it stayed: "), c.kept_reason))),
      rel.reservations ? h("p", {}, h("b", {}, "Reservations: "), rel.reservations) : null, rel.not_checked?.length ? [h("h3", {}, "Not checked"), h("ul", {}, rel.not_checked.map((x) => h("li", {}, x)))] : null,
      h("h3", {}, "Use of AI"), h("p", {}, r.ai_use?.statement || "Nothing is said about it.")) : null),
  h("aside", { class: "paper cover go" }, ok ? [h("h2", {}, "Draw your sample"),
    h("p", {}, `${all.length} of the ${n(total, "sentence")} state a fact. Those are the claims${pages ? `, about ${Math.round(all.length / pages)} on each of the ${n(pages, "page")}` : ""}. ${key.length} of them stand in the summary or the recommendation, or give a figure.`),
    all.length > 10 ? h("fieldset", { class: "stack2" }, h("legend", {}, "How many?"), size(10, "10 sentences", "For everyday reports"), all.length > 20 ? size(20, "20 sentences", "If a public decision rests on the report") : null) : h("p", {}, `The report is short, so you will see all ${all.length}.`),
    marks.length ? [h("label", { class: "checkline" }, h("input", { type: "checkbox", checked: S.marked, onchange: (e) => { S.marked = e.target.checked; } }), h("span", {}, `Also draw from the ${n(marks.length, "sentence")} that ${marks.length === 1 ? "is" : "are"} marked as “no factual claim”`)),
      h("details", {}, h("summary", {}, "Read those sentences"), h("ul", {}, marks.map((c) => h("li", { class: "doc" }, c.text))))] : null,
    button("Draw my sample", () => { S.nonce = randomNumber(); S.pool = S.marked ? "everything" : "all"; draw(S.pool, S.count); }, "primary big"),
    h("p", { class: "soft" }, "Your browser makes a random number when you press this. The author sealed the report before that number existed."),
    h("details", {}, h("summary", {}, "What follows from the result"), h("ul", {}, h("li", {}, "No miss: accept."), h("li", {}, "One miss: draw 10 more. Return the report on any further miss."), h("li", {}, "Two or more: return it with the list. The author explains or corrects them."), h("li", {}, "A sentence of the summary or the recommendation that its source does not back goes back in any case.")),
      h("p", {}, "This rule is a floor. A long report in which one sentence in ten is unbacked still passes in 48 of 100 cases."))]
    : [h("h2", {}, "There is nothing to draw from yet"), h("p", {}, "A draw only means something if the file and the record are the ones that were sealed."), button("Start again with other files", () => { S = null; start(); }, "primary")])));
}

/* --------------------------------------------------------------------- the draw */
const pools = { all: () => facts(), everything: () => S.record.claims, key: () => S.record.claims.filter(isKey) };
function draw(from, count) {
  const same = S.draws.filter((d) => d.from === from && d.chosen_by === "random"), offset = same.reduce((s, d) => s + d.ids.length, 0);
  const nonce = same[0]?.nonce || (from === S.pool ? S.nonce : randomNumber());
  const order = drawOrder(S.record.seal, nonce, pools[from]().map((c) => c.id));
  look({ draw: S.draws.length + 1, from, chosen_by: "random", nonce, offset, ids: order.slice(offset, offset + count), answers: [] });
}
const ANSWERS = [["backed", "Backed"], ["not_backed", "Not backed"], ["source_does_not_say", "Source does not say"], ["cannot_open", "Cannot open"]];
const SAY = Object.fromEntries(ANSWERS);
const HOW = { all: "drawn at random", everything: "drawn at random", key: "drawn at random from the summary, the recommendation and the figures" };
const squares = (d, at = -1) => h("span", { class: "squares", "aria-hidden": "true" }, d.ids.map((_, i) => h("i", { class: `${!d.answers[i] ? "" : d.answers[i] === "backed" ? "yes" : "no"}${i === at ? " now" : ""}` })));

function look(d, at = 0) {
  S.saved = false;
  const linked = d.ids.filter((id) => source(claim(id).source)?.link).slice(0, 2);
  const step = (i) => {
    const c = claim(d.ids[i]), src = c.source ? source(c.source) : null, k = S.record.claims.indexOf(c), sect = (x) => (x ? x.where.replace(/,? ?(p\.|paragraph) \d+$/, "") : null);
    const near = (x) => (x && sect(x) === sect(c) ? x.text : ""), file = src?.sha256 ? S.byHash.get(src.sha256) : null;
    const answer = (a) => { d.answers[i] = a; live.textContent = `${SAY[a]}.`; if (i + 1 < d.ids.length) step(i + 1); else { S.draws.push(d); result(); } };
    const mark = h("span", { class: "s clear on" }, c.text), passage = h("p", { class: "doc" }, c.passage || "");
    const left = h("article", { class: "paper sheet" }, h("p", { class: "from" }, `The report, ${c.where}`), h("p", { class: "doc" }, near(S.record.claims[k - 1]) ? h("span", { class: "near" }, near(S.record.claims[k - 1]), " ") : null, mark, near(S.record.claims[k + 1]) ? h("span", { class: "near" }, " ", near(S.record.claims[k + 1])) : null), c.is_fact ? null : h("p", { class: "soft" }, "The author marked this sentence as “no factual claim”."));
    const right = src ? h("article", { class: "paper source sheet" }, h("p", { class: "from" }, h("b", {}, src.title), [src.publisher, src.date, c.page ? `p. ${c.page}` : ""].filter(Boolean).map((x) => `, ${x}`).join("")),
      c.passage ? passage : h("p", {}, "The author names this source but gives no passage."),
      h("div", { class: "row" }, file ? button("Open the whole source", () => whole(src, file, c), "small") : null, src.link ? h("a", { class: "btn small", href: /^https?:/.test(src.link) ? src.link : null, target: "_blank", rel: "noopener noreferrer" }, "Open it at the publisher") : null),
      !file && !src.link ? h("p", { class: "soft" }, "The author sent neither the file nor a link. If the passage is not enough for you, answer “Cannot open”.") : null,
      linked.includes(c.id) ? h("label", { class: "checkline" }, h("input", { type: "checkbox", checked: S.published.has(c.id), onchange: (e) => (e.target.checked ? S.published.add(c.id) : S.published.delete(c.id)) }), h("span", {}, "I found the passage at the publisher. Please do this for this sentence: the text above came from the author.")) : null)
      : h("article", { class: "paper sheet none" }, h("p", {}, h("b", {}, "The author gives no source for this sentence.")), h("p", {}, "If you cannot tell where it comes from, answer “Not backed”."));
    const pair = h("div", { class: "pair" }, left, right);
    show(h("div", { class: "at" }, h("h1", {}, `Sentence ${i + 1} of ${d.ids.length}`), h("p", { class: "soft" }, d.chosen_by === "reader" ? "chosen by you" : HOW[d.from]), squares(d, i)),
      pair,
      h("div", { class: "answers" }, h("p", {}, h("b", {}, "Does the passage back the sentence?")), h("div", { class: "row" }, ANSWERS.map(([a, t], x) => h("button", { type: "button", class: "btn", "data-key": x + 1, "aria-pressed": d.answers[i] ? String(d.answers[i] === a) : null, onclick: () => answer(a) }, t))),
        i ? button("Back", () => step(i - 1), "quiet small") : null));
    if (c.passage) { thread = tie(pair, { from: () => mark, to: () => passage, clipA: () => left, clipB: () => right, kind: () => "clear" }); requestAnimationFrame(() => thread?.draw(true)); }
  };
  step(at);
}
addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  main.querySelector(`.answers [data-key="${e.key}"]`)?.click();
});

function whole(src, file, c) {
  const ext = file.name.toLowerCase().split(".").pop(), box = h("div", { class: "whole" }), d = h("dialog", { "aria-label": src.title });
  let url = "";
  if (ext === "pdf") {
    url = URL.createObjectURL(new Blob([file.bytes], { type: "application/pdf" }));
    const at = `${url}#page=${c.page || 1}`;
    box.append(h("p", {}, h("a", { href: at, target: "_blank", rel: "noopener" }, "Open the file in its own tab"), c.page ? ` and go to page ${c.page}.` : "."), h("iframe", { src: at, title: src.title }));
  } else {
    let blocks = [];
    try { blocks = ext === "docx" ? readDocx(file.bytes).blocks : readMarkdown(decode(file.bytes)).blocks; } catch { box.append(h("p", {}, "This page cannot show that file. Open it from the ZIP.")); }
    const find = squash(c.passage || "");
    let hit = null;
    box.append(h("div", { class: "paper source doc text" }, blocks.map((b) => { const i = find ? b.text.indexOf(find) : -1; if (b.kind === "heading") return h("h3", {}, b.text); if (i < 0) return h("p", {}, b.text); hit = h("mark", {}, find); return h("p", {}, b.text.slice(0, i), hit, b.text.slice(i + find.length)); })));
    if (find && !hit) box.prepend(h("p", { class: "note plain" }, "The passage does not stand in this file word for word. Look for it yourself."));
    setTimeout(() => hit?.scrollIntoView({ block: "center" }), 0);
  }
  d.append(h("div", { class: "bar" }, h("h2", {}, src.title), button("Close", () => d.close(), "small")), box);
  d.addEventListener("close", () => { if (url) URL.revokeObjectURL(url); d.remove(); });
  document.body.append(d); d.showModal();
}

/* ------------------------------------------------------------------------ result */
const missesOf = (list) => list.flatMap((d) => d.ids.map((id, i) => [id, d.answers[i], d]).filter(([, a]) => a !== "backed"));
const inHead = (c) => (c.in || []).some((x) => x === "summary" || x === "recommendation");
const drawnOf = (d) => [d.ids.length, d.answers.filter((a) => a !== "backed").length];

function result() {
  const mainDraws = S.draws.filter((d) => d.from === S.pool && d.chosen_by === "random"), total = pools[S.pool]().length, sums = mainDraws.map(drawnOf);
  const drawn = sums.reduce((s, x) => s + x[0], 0), missed = sums.reduce((s, x) => s + x[1], 0), misses = missesOf(S.draws);
  const head = misses.some(([id, a]) => a !== "cannot_open" && inHead(claim(id))), step = nextStep(sums, head), sentence = resultSentence(total, drawn, missed);
  const seen = new Set(S.draws.flatMap((d) => d.ids)), keys = pools.key(), left = keys.filter((c) => !seen.has(c.id)), tops = left.filter(inHead), choose = tops.length >= 3 ? tops : left;
  const chosen = S.draws.filter((d) => d.chosen_by === "reader"), keyDraws = S.draws.filter((d) => d.from === "key" && d.chosen_by === "random"), more = total - drawn;
  const own = (list, text) => { const [a, b] = list.map(drawnOf).reduce((s, x) => [s[0] + x[0], s[1] + x[1]], [0, 0]); return h("div", { class: "also" }, list.map((d) => squares(d)), h("p", {}, `${text} ${a}, ${b ? `${a - b} backed and ${b} not` : "all backed"}. Counted on its own.`)); };
  const picks = new Set(), goPick = button("Compare them", () => look({ draw: S.draws.length + 1, from: "key", chosen_by: "reader", nonce: "", offset: 0, ids: [...picks], answers: [] }), "", { disabled: true });
  const name = h("input", { class: "input", id: "who", autocomplete: "name", value: S.reader || "", oninput: (e) => { S.reader = e.target.value; } }), comment = h("textarea", { class: "textarea", id: "say", oninput: (e) => { S.comment = e.target.value; } }, S.comment || "");
  const text = () => [`Test of “${S.record.report.title}”, version ${S.record.report.version}`, `Seal ${S.record.seal}`, "", sentence, `Next step: ${NEXT_STEP_TEXT[step]}`,
    ...(misses.length ? ["", "Not backed:", ...misses.map(([id, a]) => `- ${claim(id).where}: “${claim(id).text}” ${SAY[a]}.${S.notes[id] ? ` ${S.notes[id]}` : ""}`)] : []), ...(S.comment ? ["", S.comment] : []), "", LIMIT].join("\n");
  const file = () => JSON.stringify({ schema: "claim-draw/0.1", seal: S.record.seal, report: { title: S.record.report.title, version: S.record.report.version }, reader: (S.reader || "").trim(), identity: "typed, not verified", date: new Date().toISOString().slice(0, 10), comment: S.comment || "",
    own_list: S.info.ownList ? { left_out: S.info.missing.length, not_in_report: S.info.extra.length } : null, opened_at_publisher: [...S.published], notes: S.notes, draws: S.draws, result: sentence, next_step: step }, null, 1);
  const copied = h("span", { class: "soft", role: "status" });
  show(h("div", { class: "outcome" }, h("div", { class: "stack" },
    h("section", { class: "paper cover" }, h("div", { class: "squares-row" }, mainDraws.map((d) => squares(d))), h("h1", { class: "said" }, sentence),
      h("div", { class: `next ${step}` }, h("p", {}, h("b", {}, "Next step: "), NEXT_STEP_TEXT[step]), head ? h("p", {}, "A sentence of the summary or the recommendation is not backed. That goes back whatever the count.") : step === "accept" && misses.length ? h("p", {}, "Ask the author to correct or explain the sentences below.") : null,
        step === "draw_more" && more > 0 ? button(`Draw ${Math.min(10, more)} more`, () => draw(S.pool, 10), "primary") : null),
      h("p", { class: "soft" }, LIMIT)),
    misses.length ? h("section", { class: "paper cover" }, h("h2", {}, `What to send back: ${misses.length}`), misses.map(([id, a], i) => h("div", { class: "kept" }, h("p", { class: "doc" }, claim(id).text), h("p", { class: "soft" }, `${SAY[a]}. ${claim(id).where}`), h("label", { for: `note${i}` }, "What is wrong with it?"), h("input", { class: "input", id: `note${i}`, value: S.notes[id] || "", oninput: (e) => { if (e.target.value.trim()) S.notes[id] = e.target.value; else delete S.notes[id]; S.saved = false; } })))) : null,
    chosen.length || keyDraws.length ? h("section", { class: "paper cover" }, h("h2", {}, "Your other samples"), chosen.length ? own(chosen, "You chose") : null, keyDraws.length ? own(keyDraws, "Drawn from the summary, the recommendation and the figures:") : null) : null),
  h("aside", { class: "stack" },
    !chosen.length && choose.length ? h("section", { class: "paper cover" }, h("h2", {}, "Now choose up to three yourself"), h("p", {}, "Take the sentences that your decision hangs on. They are counted on their own, because you chose them."),
      h("div", { class: "picks" }, choose.map((c) => h("label", { class: "checkline" }, h("input", { type: "checkbox", onchange: (e) => { if (e.target.checked && picks.size >= 3) { e.target.checked = false; return; } e.target.checked ? picks.add(c.id) : picks.delete(c.id); goPick.disabled = !picks.size; } }), h("span", { class: "doc" }, c.text)))), goPick) : null,
    left.length ? h("section", { class: "paper cover" }, h("h2", {}, "Look harder where it matters"), h("p", {}, `${left.length} sentences of the summary, the recommendation or with a figure are still unseen. Draw from these alone, so that harmless sentences cannot dilute them.`), button(`Draw ${Math.min(10, left.length)} of them`, () => draw("key", Math.min(10, left.length)))) : null),
    h("section", { class: "paper cover send" }, h("h2", {}, "Send the result back"), h("p", {}, "The author can recompute your draw from the random number in the file."), h("div", { class: "field" }, h("label", { for: "who" }, "Your name"), name), h("div", { class: "field" }, h("label", { for: "say" }, "Comment, if any"), comment),
      h("div", { class: "row" }, button("Save the result file", () => { save(`result-${S.record.seal.slice(0, 8)}.json`, file(), "application/json"); S.saved = true; }, "primary"), button("Copy as text", async () => { try { await navigator.clipboard.writeText(text()); copied.textContent = "Copied."; } catch { save("result.txt", text(), "text/plain"); } })), copied,
      h("p", { class: "soft" }, "This page cannot tell whether someone loaded it again and drew until the result looked good. So the author should not be the one who tests."))));
}
const LIMIT = "This tests whether sources back these sentences. It does not test whether the sources are right or the recommendation is wise.";

start();
