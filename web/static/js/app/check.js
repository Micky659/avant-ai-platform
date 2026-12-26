// Checks: the register, setting one up, working through the findings, and the paper as a whole. Release and delivery are in release.js.
import { api, area, button, chars, confirmBox, copy, dialog, drop, fail, field, form, go, h, icon, input, KIND, linkBtn, loading, menu, modelName, mount, needModel, note, num, passage, path, plural, RESULT, select, settings, shape, showTab, status, title, toast, when, withKey } from "./core.js";
import { tie } from "../tie.js";
import { delivery, release } from "./release.js";

const TYPES = ".docx,.pdf,.md,.txt", SOURCE_TYPES = `${TYPES},.html,.csv,.json`;
const STATUS = { new: "Not checked yet", draft: "Not checked yet", checking: "Check is running", checked: "Checked", returned: "Returned for changes", released: "Released" };
const ORDER = ["source_says_otherwise", "worth_a_look", "could_not_check", "no_problem_found", "not_checked"];
const SHORT = { source_says_otherwise: "Source says otherwise", worth_a_look: "Worth a look", could_not_check: "Could not check", no_problem_found: "No problem found", not_checked: "No factual claim" };
const PROBLEM = ["source_says_otherwise", "worth_a_look"];

export const locked = (cf) => (cf.uploads === "sample" ? note("warn", "This public site only works with the sample report, so that nobody uploads a confidential draft to it. ", h("a", { href: cf.repo_url }, "Install Avant"), " to check your own reports.") : null);

/* ------------------------------------------------------------------ register */
export async function list(view, cf) {
  title("Checks");
  const rows = await api.get("/checks");
  const tally = (c) => c && h("span", { class: "tally" }, PROBLEM.filter((k) => c[k]).map((k) => h("span", { class: `st ${KIND[k]}`, title: SHORT[k] }, shape(KIND[k]), h("span", {}, c[k], h("span", { class: "sr" }, ` ${SHORT[k]}`)))),
    !c.source_says_otherwise && !c.worth_a_look ? h("span", { class: "soft" }, "Nothing flagged") : null);
  mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Checks"), h("p", { class: "lead" }, "Each check is one report with the documents it cites. Only you see the findings until you release the report.")),
    h("div", { class: "row" }, rows.length ? linkBtn("Open the sample", "#/sample") : null, rows.length ? linkBtn("Check a report", "#/checks/new", "primary") : null)),
  rows.length ? h("ul", { class: "register paper" }, rows.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/check/${r.id}` }, r.title),
    h("p", { class: "soft" }, `${STATUS[r.status]}${r.version > 1 ? `, version ${r.version}` : ""}. Last change ${when(r.updated)}.${r.recorded ? " Recorded sample." : ""}${r.hold ? " On legal hold." : ""}`)), tally(r.counts))))
    : h("div", { class: "two" }, start(cf), h("div", { class: "paper empty" }, h("h2", {}, "See a finished one first"),
      h("p", {}, "The sample is an options paper about e-scooters in an invented city. It has five sources and seven planted mistakes. You can work through it, seal it and test it. No key needed."), linkBtn("Open the sample check", "#/sample", "primary")))));
}

function start(cf) {
  const upload = async (files) => { try { const c = await api.post("/checks", form(files, "file")); go(`#/check/${c.id}`); } catch (e) { fail(e); } };
  return cf.uploads === "sample" ? locked(cf) : drop("Drop your finished report here", "Word, PDF, Markdown or text. Word files come back with comments and tracked changes.", { accept: TYPES, onFiles: upload, cls: "big" });
}
export function fresh(view, cf) {
  title("New check");
  mount(view, h("div", { class: "page narrow" }, h("h1", {}, "Check a report"), h("p", { class: "lead" }, "Start with the report. You add the documents it cites on the next page."), h("div", { style: { marginTop: "26px" } }, start(cf)),
    h("p", { class: "help", style: { marginTop: "14px" } }, "To compare them, the text of your report and its sources goes to the language model named in Settings. ", cf.keep_hours ? `The files stay on this server for ${cf.keep_hours} hours after your last visit, and only this browser can open them. ` : "", "Leave out what must stay secret, or ", h("a", { href: cf.repo_url }, "run Avant on your own machine"), "."),
    h("p", {}, "Nothing at hand? ", h("a", { href: "#/sample" }, "Work through the sample"), ". It has seven planted mistakes and needs no key.")));
}

/* ----------------------------------------------------------------- workspace */
export async function workspace(view, cf, id, tab, query) {
  const key = query.get("k"), tail = key ? `?k=${encodeURIComponent(key)}` : "";
  const at = (t = "") => `#/check/${id}${t ? `/${t}` : ""}${tail}`;
  const w = { view, cf, id, tab, at, c: await api.get(`/checks/${id}`), sel: query.get("s"), stopTie: null, dead: false, timer: 0 };
  w.owner = w.c.role === "owner";
  w.call = async (fn, said) => { const next = await fn; if (next?.id) w.c = next; if (said) toast(said); if (next?.errors?.length) toast(next.errors.join(" "), true); await w.draw(); return next; };
  w.draw = () => draw(w);
  await w.draw();
  return () => { w.dead = true; clearTimeout(w.timer); w.stopTie?.(); document.removeEventListener("keydown", w.keys); };
}

async function draw(w) {
  if (w.dead) return;
  const { c, tab, view } = w;
  w.stopTie?.(); w.stopTie = null;
  document.removeEventListener("keydown", w.keys);
  title(c.title);
  const ready = c.findings.length > 0;
  const tabs = [["", "Findings"], ["sources", `Sources (${c.sources.length})`], ["whole", "Paper as a whole"], ["release", "Release"], ["delivery", "Delivery"]]
    .filter(([t]) => (w.owner || ["", "release"].includes(t)) && (ready || ["", "sources"].includes(t)) && (t !== "delivery" || c.releases.length));
  const page = tabs.some(([t]) => t === tab) ? tab : "";
  const body = h("div", { class: "ws-body" });
  const flow = !(page === "" && ready && c.status !== "checking");
  mount(view, h("div", { class: `ws${flow ? " flow" : ""}` }, way(w, page), header(w), notices(w), body));
  view.querySelector(".ws-head").append(ready ? h("nav", { class: "tabs", "aria-label": "Parts of this check" }, tabs.map(([t, l]) => h("a", { href: w.at(t), "aria-current": t === page ? "page" : null }, l))) : h("div", { style: { height: "16px" } }));
  showTab(view);
  if (c.status === "checking") return running(w, body);
  if (page === "release") return release(w, body);
  if (page === "delivery") return delivery(w, body);
  if (page === "whole") return whole(w, body);
  if (page === "sources" || !ready) return ready ? sourcesPage(w, body) : setup(w, body);
  return findings(w, body);
}

/* Where the report stands. A draft that Avant wrote keeps the way back to its question, its plan and its run. */
function way({ c, at, owner }, page) {
  const o = c.origin, built = o && o.run !== "recorded" && owner, ready = c.findings.length > 0;
  return path(page === "release" ? "seal" : page === "delivery" ? "test" : "check", { ask: built ? `#/build/project/${o.project}` : null, build: o ? `#/build/run/${o.run}` : null, check: at(), seal: ready ? at("release") : null, test: c.releases.length && owner ? at("delivery") : null }, o ? "ask" : "check");
}

function header(w) {
  const { c, id, owner } = w, r = c.report;
  const fixed = c.findings.filter((f) => f.decision?.what === "fixed").length;
  const facts = [`Version ${r.version}`, r.pages ? plural(r.pages, "page") : null, plural(r.sentences, "sentence"), c.releases.some((x) => x.version === r.version) ? "released" : null].filter(Boolean).join(", ");
  let main = null;
  if (owner && c.status !== "checking" && c.findings.length) {
    if (c.todo.length) main = button(`Check ${c.todo.length === 1 ? "the changed sentence" : `the ${c.todo.length} changed sentences`}`, { kind: "primary", onClick: () => run(w) });
    else if (c.sources_changed) main = button("Check again with the new sources", { kind: "primary", onClick: () => run(w, true) });
    else if (fixed && r.kind !== "pdf") main = button(`Write ${plural(fixed, "correction")} into the file`, { kind: "primary", onClick: () => w.call(api.post(`/checks/${id}/apply`), "Version made. The changed sentences are ready to be checked.") });
    else if (!c.open && w.tab !== "release" && c.status !== "released") main = linkBtn("Go to release", w.at("release"), "primary");
  }
  const word = r.kind === "docx", text = r.kind === "md" || r.kind === "txt", file = (n) => withKey(`/api/checks/${id}/files/${n}`);
  return h("div", { class: "ws-head" }, h("div", { class: "top" }, h("div", {}, h("h1", {}, c.title), h("p", {}, `${r.file}. ${facts}.${c.recorded ? ` A recorded result of ${modelName(c.recorded.model)}. The city and all figures are invented.` : ""}`)),
    h("div", { class: "row" }, main, c.findings.length ? menu("Download", [
      word && { label: "Word file with comments", help: "Corrections as tracked changes", href: file("comments"), download: "" },
      (word || text) && { label: word ? "Corrected Word file" : "Corrected file", help: "The corrections you accepted, without comments", href: file("clean"), download: "" },
      { label: "List of findings", help: "Markdown", href: file("findings"), download: "" }, { label: "The report as uploaded", href: file("draft"), download: "" }], { small: false }) : null,
    owner ? menu("More", [
      { label: "New version of the report", help: "Only changed sentences are checked again", off: w.cf.uploads === "sample", onClick: () => newVersion(w) },
      c.findings.length && { label: "Check everything again", onClick: () => run(w, true) },
      { label: "Rename", onClick: () => rename(w) }, c.findings.length && { label: "Ask someone to review", help: "A link to the findings and the release page", onClick: () => invite(w) },
      { label: c.hold ? "End the legal hold" : "Put on legal hold", help: c.hold ? "It can be deleted again" : "Nothing is deleted while a dispute is open", onClick: () => w.call(api.patch(`/checks/${id}`, { hold: !c.hold }), c.hold ? "Legal hold ended." : "On legal hold. Nothing will be deleted.") },
      { label: "Delete this check", kind: "danger", off: c.hold, onClick: async () => { if (await confirmBox("Delete this check?", "The report, its sources, all decisions and any claim record on this server are deleted. This cannot be undone.", "Delete", "danger")) { await api.del(`/checks/${id}`); go("#/checks"); } } }]) : null)));
}

function notices(w) {
  const { c } = w, out = [];
  if (c.error) out.push(note("bad", c.error));
  if (!w.owner) out.push(note("plain", "You are reviewing this check. The author decides about the findings. You can release the report or return it."));
  if (c.expires && !c.recorded && c.expires * 1000 - Date.now() < 86400000) out.push(note("warn", `This check will be deleted on ${when(c.expires)} unless you change something or put it on legal hold.`));
  return h("div", { class: "notices", hidden: !out.length }, out);
}

async function run(w, full = false) {
  if (!settings.hasModel() && !w.c.recorded) { document.dispatchEvent(new Event("avant:open-settings")); return; }
  const { job } = await api.post(`/checks/${w.id}/run`, { full });
  w.c = await api.get(`/checks/${w.id}`);
  if (!job) toast("Checked.");
  if (w.tab) go(w.at()); else await w.draw();
}

function running(w, body) {
  const p = w.c.progress || { done: 0, total: 0, since: Date.now() / 1000 };
  const line = h("i", { style: { width: `${p.total ? Math.max(4, (100 * p.done) / p.total) : 4}%` } }), said = h("p", { role: "status" }, "");
  const say = (q) => { said.textContent = q.total && q.done >= q.total ? "All sentences are compared. Now the paper as a whole: contradictions, sums and missing points." : q.total ? `${q.done} of ${q.total} sentences compared.` : "The model is reading the report beside its sources."; line.style.width = `${q.total ? Math.max(4, (100 * q.done) / q.total) : 4}%`; };
  say(p);
  mount(body, h("div", { class: "paper pad", style: { maxWidth: "720px" } }, h("div", { class: "stack" }, h("h2", {}, "Checking"), h("div", { class: "progress" }, line), said,
    h("p", { class: "soft" }, "One model reads the draft with its sources. Code then looks up every quotation the model gives and drops those that are not in a source. It also compares figures, names, negations and direction. You can close this page and come back."))));
  const poll = async () => {
    if (w.dead) return;
    try { const c = await api.get(`/checks/${w.id}`); w.c = c; if (c.status !== "checking") return w.draw(); if (c.progress) say(c.progress); } catch { /* try again below */ }
    w.timer = setTimeout(poll, 1200);
  };
  w.timer = setTimeout(poll, 900);
}

/* -------------------------------------------------------------- report and sources */
function setup(w, body) {
  const { c, id } = w, has = c.sources.some((s) => s.supplied);
  const est = h("p", {}, "");
  if (has) api.get(`/checks/${id}/estimate`).then((e) => { est.textContent = `${plural(e.sentences, "sentence")}, about ${plural(e.calls, "model call")} and ${num(Math.round(e.tokens / 1000) * 1000)} tokens. This usually takes one to three minutes.`; }).catch(() => {});
  mount(body, h("div", { class: "setup" }, h("div", { class: "paper report-card" }, h("p", { class: "soft" }, "The report"), h("h2", {}, c.title), h("p", {}, `${c.report.file}, ${plural(c.report.sentences, "sentence")}`),
    h("div", { class: "row" }, button("Take another file", { kind: "small", onClick: () => newVersion(w) }), button("Rename", { kind: "small", onClick: () => rename(w) }))),
  h("div", { class: "paper source" }, sourceList(w)),
  h("div", { class: "go-strip on-petrol" }, has ? h("div", { style: { flex: "1 1 300px" } }, est, needModel(w.cf)) : h("p", {}, "Add at least one document that the report cites. What you do not have, you can name. The record will say so."),
    button("Start the check", { kind: "mark big", ...(has ? {} : { disabled: true }), onClick: () => run(w) }))));
}
function sourcesPage(w, body) { mount(body, h("div", { class: "stack", style: { maxWidth: "900px" } }, h("div", { class: "paper source pad" }, sourceList(w)), watchBox(w))); }

/* Reports age because their sources change. This looks again, also after the release. */
const WATCH = { same: ["clear", "Unchanged"], changed: ["clear", "The document changed. The passages you use are still in it."], gone: ["otherwise", "Passages you use are no longer in it."], other: ["look", "The link now leads to a different text, perhaps a summary or a login page. Look at it yourself."], unreachable: ["unknown", "Could not be opened"], no_link: ["aside", "No link to a full copy, so there is nothing to compare"] };
function watchBox(w) {
  const { c, id } = w, m = c.watch, name = (sid) => c.sources.find((s) => s.id === sid)?.title || "A source that was removed", says = h("p", { class: "soft", role: "status" });
  const again = button(m ? "Look again" : "Look now", { kind: m ? "" : "primary", onClick: async () => { const { job } = await api.post(`/checks/${id}/watch`); await api.job(job, (t) => { says.textContent = t; }); await w.call(api.get(`/checks/${id}`)); } });
  const claim = (fid) => { const f = c.findings.find((x) => x.id === fid); return f ? h("li", { class: "doc" }, f.text) : null; };
  return h("section", { class: "paper pad stack" }, h("div", {}, h("h2", {}, "Are the sources still the same?"), h("p", { class: "soft" }, "Avant opens every linked source again, looks for the passages your report rests on, and asks OpenAlex whether a cited paper has been retracted. Useful before you send the report, and months later.")),
    h("div", { class: "row" }, again, says), m ? [h("p", { class: "help" }, `Last looked ${when(m.at)}.${m.retractions_asked ? "" : " OpenAlex did not answer, so retractions are unknown."}`), h("ul", { class: "watch" }, m.sources.map((s) => { const [k, t] = s.retracted ? ["otherwise", "This paper has been retracted."] : WATCH[s.state]; return h("li", {}, h("b", {}, name(s.id)), h("p", { class: `st ${k}` }, shape(k), h("span", {}, t)), s.claims.length ? h("details", { open: s.claims.length < 4 }, h("summary", {}, `${plural(s.claims.length, "sentence")} of your report ${s.claims.length === 1 ? "rests" : "rest"} on it`), h("ul", { class: "plainlist" }, s.claims.map(claim))) : null); }))] : null);
}

function sourceList(w) {
  const { c, id, cf } = w, add = (files) => w.call(api.post(`/checks/${id}/sources`, form(files))).catch(fail);
  const about = (s) => (s.supplied ? [s.publisher, s.date, s.kind === "md" && c.origin ? null : s.kind.toUpperCase(), s.pages ? plural(s.pages, "page") : null, s.label ? `cited as ${s.label}` : null] : ["Not supplied. Sentences that rest on it cannot be checked"]).filter(Boolean).join(", ");
  return h("div", { class: "stack" }, h("div", {}, h("h2", {}, "Its sources"), h("p", { class: "soft" }, "The documents the report cites. A sentence is compared with these and nothing else.")),
    c.sources.length ? h("ul", { class: "sources" }, c.sources.map((s) => h("li", { class: s.supplied ? "" : "missing" }, h("div", {}, h("b", {}, s.title), h("p", { class: "soft" }, `${about(s)}.`), s.notes?.length && !c.origin ? h("p", { class: "soft" }, s.notes.join(" ")) : null),
      h("div", { class: "row tight" }, s.supplied ? button("Read", { kind: "small", onClick: () => openSource(w, s.id) }) : null, button("Edit", { kind: "small", "aria-label": `Edit ${s.title}`, onClick: () => editSource(w, s) }),
        button("", { kind: "small quiet danger", ic: "bin", "aria-label": `Remove ${s.title}`, onClick: () => w.call(api.del(`/checks/${id}/sources/${s.id}`), "Source removed.") }))))) : null,
    cf.uploads === "sample" ? locked(cf) : drop("Add documents", "PDF, Word, text, web page. Several at once is fine.", { accept: SOURCE_TYPES, multiple: true, onFiles: add, cls: "blue slim" }),
    h("div", { class: "row" }, cf.uploads === "sample" ? null : button("Fetch from links", { kind: "small", ic: "link", onClick: () => addLinks(w) }), button("Name a source you do not have", { kind: "small", onClick: () => addMissing(w) })));
}
function addLinks(w) {
  const t = area({ rows: 5, placeholder: "https://…" });
  const d = dialog("Fetch from links", field("One address per line", t, "The server downloads each page or PDF once and notes the date. Pages behind a login do not work."), [button("Fetch", { kind: "primary", onClick: async () => {
    await w.call(api.post(`/checks/${w.id}/sources/links`, { urls: t.value.split(/\s+/).filter(Boolean) })); d.close(); } })]);
}
function addMissing(w) {
  const v = { title: "", link: "", label: "" }, inp = (k, a = {}) => input({ oninput: (e) => { v[k] = e.target.value; }, ...a });
  const d = dialog("A source you do not have", h("div", { class: "stack" }, field("Title", inp("title")), h("div", { class: "two" }, field("Link, if there is one", inp("link")), field("How the report cites it", inp("label"), "For example [4] or Miller 2023"))),
    [button("Add", { kind: "primary", onClick: async () => { await w.call(api.post(`/checks/${w.id}/sources/missing`, v)); d.close(); } })]);
}
function editSource(w, s) {
  const v = {}, inp = (k) => input({ value: s[k] || "", oninput: (e) => { v[k] = e.target.value; } });
  const share = h("input", { type: "checkbox", checked: s.share, onchange: (e) => { v.share = e.target.checked; } });
  const d = dialog("Edit source", h("div", { class: "stack" }, field("Title", inp("title")), h("div", { class: "two" }, field("Publisher", inp("publisher")), field("Date of the document", inp("date")), field("Link", inp("link")), field("How the report cites it", inp("label"), "For example [4]. Then a sentence with [4] is compared with this source first.")),
    s.supplied ? h("label", { class: "checkline" }, share, h("span", {}, "Put this file into the delivery, so that the reader can open it. Only do this if you may pass it on.")) : null),
  [button("Save", { kind: "primary", onClick: async () => { await w.call(api.patch(`/checks/${w.id}/sources/${s.id}`, v), "Saved."); d.close(); } })]);
}
function newVersion(w) {
  const d = dialog("New version of the report", h("div", { class: "stack" }, h("p", {}, "Unchanged sentences keep their result and your decisions. Only new and changed ones are checked again."),
    drop("Drop the new file here", "Word, PDF, Markdown or text", { accept: TYPES, onFiles: async (f) => { try { await w.call(api.post(`/checks/${w.id}/draft`, form(f, "file"))); d.close(); } catch (e) { fail(e); } } })));
}
function rename(w) {
  const t = input({ value: w.c.title });
  const d = dialog("Rename", field("Title of the report", t), [button("Save", { kind: "primary", onClick: async () => { await w.call(api.patch(`/checks/${w.id}`, { title: t.value })); d.close(); } })], "narrow");
}
async function invite(w) {
  const { key } = await api.post(`/checks/${w.id}/share`), url = `${location.origin}/app#/check/${w.id}/release?k=${key}`;
  const d = dialog("Ask someone to review", h("div", { class: "stack" }, h("p", {}, "Whoever has this link sees the report, its sources and all findings. They can release the report or return it. They cannot change your decisions."), field("Link", input({ value: url, readonly: true, onfocus: (e) => e.target.select() }))),
    [button("Withdraw all links", { kind: "danger", onClick: async () => { await api.del(`/checks/${w.id}/share`); d.close(); toast("The links no longer work."); } }), button("Copy link", { kind: "primary", ic: "copy", onClick: () => copy(url, "Link copied.") })]);
}

/* ------------------------------------------------------------------ findings */
const verdict = (f) => ({ fixed: f.fix && !f.decision.own_words ? `Corrected to ${f.fix.to}` : "Reworded", kept: "Kept, with a reason", not_a_fact: "Set aside by you", is_fact: "Marked as a claim" }[f.decision?.what]);

async function findings(w, body) {
  const { c } = w;
  if (!w.paper || w.paperVersion !== c.report.version) { mount(body, loading("Opening the report")); w.paper = await api.get(`/checks/${w.id}/document`); w.paperVersion = c.report.version; }
  const rank = (f) => (PROBLEM.includes(f.result) ? -f.score * 1000 + f.n : f.n);
  const groups = ORDER.map((k) => [k, c.findings.filter((f) => f.result === k).sort((a, b) => rank(a) - rank(b))]).filter(([, r]) => r.length);
  const flat = groups.flatMap(([, r]) => r);
  if (!flat.some((f) => f.id === w.sel)) w.sel = (flat.find((f) => PROBLEM.includes(f.result) && !f.decision) || flat[0])?.id;
  const col = h("div", { class: "findings", role: "navigation", "aria-label": "Findings" }), sheet = h("div", { class: "reader-col", tabindex: "-1" }), side = h("div", { class: "side", "aria-live": "polite" });
  const box = h("div", { class: "three-up", "data-pane": w.pane || "list" }, col, sheet, side);
  mount(body, box);

  const opened = w.groups || new Set([...PROBLEM, "could_not_check"]);
  w.groups = opened;
  mount(col, h("p", { class: "soft" }, `${plural(c.counts.facts, "factual sentence")}. ${c.open ? `${c.open} still need${c.open === 1 ? "s" : ""} your decision.` : "Every flagged sentence has a decision."}`),
    button("Read the whole report", { kind: "small mobile-only", ic: "page", onClick: () => { box.dataset.pane = w.pane = "doc"; } }),
    c.counts.source_says_otherwise === 0 && c.counts.worth_a_look === 0 ? note("plain", "Nothing was flagged. That is a result of software. It does not say that the report is right.") : null,
    groups.map(([k, rows]) => h("details", { open: opened.has(k) || rows.some((f) => f.id === w.sel), ontoggle: (e) => (e.target.open ? opened.add(k) : opened.delete(k)) }, h("summary", {}, status(k, SHORT[k]), h("b", {}, rows.length)),
      k === "source_says_otherwise" ? h("p", { style: { padding: "0 11px 6px" } }, h("span", { class: "tag beta" }, "beta"), h("span", { class: "help" }, " Not yet tested on real reports by people.")) : null,
      k === "no_problem_found" ? h("p", { class: "help", style: { padding: "0 11px 6px" } }, "By software only.") : null,
      rows.map((f) => item(w, f, pick)))),
    c.notes?.length ? h("details", {}, h("summary", {}, h("span", { class: "st unknown" }, icon("info"), "About this check")), h("div", { class: "help stack s2", style: { padding: "0 11px" } }, c.model ? h("p", {}, `Model: ${modelName(c.model)}.`) : null, c.usage?.calls ? h("p", {}, `${plural(c.usage.calls, "call")}, ${num(c.usage.tokens_in + c.usage.tokens_out)} tokens.`) : null, c.notes.map((n) => h("p", {}, n)))) : null);
  paper(w, sheet, pick);

  const line = tie(box, { from: () => (w.dead ? null : sheet.querySelector(".s.on")), to: () => side.querySelector(".src mark") || side.querySelector(".src .hl-soft"), clipA: () => sheet, clipB: () => side.querySelector(".src"), kind: () => KIND[c.findings.find((f) => f.id === w.sel)?.result] || "clear" });
  w.stopTie = () => line.stop();

  function pick(id, { scroll = true, list: inList = true, pane = true } = {}) {
    w.sel = id;
    for (const b of col.querySelectorAll(".fi")) { const on = b.dataset.id === id; if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current"); if (on) { const g = b.closest("details"); if (!g.open) g.open = true; if (inList) b.scrollIntoView({ block: "nearest" }); } }
    for (const s of sheet.querySelectorAll(".s")) s.classList.toggle("on", s.dataset.id === id);
    const s = sheet.querySelector(".s.on");
    if (scroll && s) { const r = s.getBoundingClientRect(), p = sheet.getBoundingClientRect(); if (r.top < p.top + 70 || r.bottom > p.bottom - 110) sheet.scrollTop += r.top - p.top - p.height * 0.32; }
    if (pane && matchMedia("(max-width: 960px)").matches) { box.dataset.pane = w.pane = "one"; scrollTo(0, 0); }
    detail(w, side, c.findings.find((f) => f.id === id), { flat, pick, back: () => { box.dataset.pane = w.pane = "list"; } });
    requestAnimationFrame(() => line.draw(true));
  }
  w.keys = (e) => {
    if (e.target.closest?.("input, textarea, select, dialog, [contenteditable]") || document.querySelector("dialog[open]") || e.ctrlKey || e.metaKey || e.altKey || !["ArrowDown", "ArrowUp", "j", "k"].includes(e.key)) return;
    if (e.key.startsWith("Arrow") && !col.contains(document.activeElement)) return;
    const step = e.key === "ArrowDown" || e.key === "j" ? 1 : -1, next = flat[flat.findIndex((f) => f.id === w.sel) + step];
    if (!next) return;
    e.preventDefault();
    pick(next.id);
    if (col.contains(document.activeElement)) col.querySelector(`.fi[data-id="${next.id}"]`)?.focus();
  };
  document.addEventListener("keydown", w.keys);
  if (w.sel) pick(w.sel, { pane: false });
}

/* The list only names the problem. The quotation is in the passage beside it. */
const brief = (t) => t.replace(/ stands in another place:.*$/s, " stands in another place.");

function item(w, f, pick) {
  const done = f.decision && f.decision.what !== "is_fact", flagged = PROBLEM.includes(f.result);
  return h("button", { class: `fi${done ? " done" : ""}`, type: "button", "data-id": f.id, onclick: () => pick(f.id, { list: false }) }, flagged || f.result === "could_not_check" ? h("b", {}, brief(f.headline)) : null, h("span", { class: "q" }, f.text),
    h("span", { class: "meta" }, h("span", {}, f.where), done ? h("span", { class: "verdict" }, verdict(f)) : null));
}

function paper(w, sheet, pick) {
  const { blocks } = w.paper, by = new Map();
  for (const f of w.c.findings) by.set(f.block, [...(by.get(f.block) || []), f]);
  const out = [];
  let page = blocks[0]?.page;
  blocks.forEach((b, i) => {
    if (b.page && page && b.page !== page) { page = b.page; out.push(h("p", { class: "pageno" }, `Page ${page}`)); }
    const t = chars(b.text), rows = (by.get(i) || []).sort((a, z) => a.start - z.start), parts = [];
    let at = 0;
    for (const f of rows) {
      if (f.start < at) continue;
      const k = KIND[f.result], shown = f.decision?.what === "fixed" && f.fix ? changed(f) : t.slice(f.start, f.end).join("");
      parts.push(t.slice(at, f.start).join(""), h("span", { class: `s ${k}`, role: "button", tabindex: PROBLEM.includes(f.result) ? "0" : "-1", "data-id": f.id, title: RESULT[f.result], onclick: () => pick(f.id, { scroll: false }), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(f.id, { scroll: false }); } } }, shown));
      at = f.end;
    }
    parts.push(t.slice(at).join(""));
    out.push(i === 0 && b.kind === "heading" ? h("h2", {}, parts) : b.kind === "heading" ? h("h3", {}, parts) : h("p", { class: b.kind === "cell" ? "cell" : b.kind === "list" ? "item" : null }, parts));
  });
  mount(sheet, h("div", { class: "mobile-only row", style: { marginBottom: "14px" } }, button("Back to the findings", { kind: "small", ic: "prev", onClick: () => { sheet.parentElement.dataset.pane = w.pane = "list"; } })), h("article", { class: "paper doc" }, out));
}
/* The sentence as it will read. Only what differs is marked. */
function changed(f) {
  if (f.decision?.own_words || !f.text.includes(f.fix.from)) return [h("del", {}, f.text), " ", h("ins", {}, f.fix.to)];
  const i = f.text.indexOf(f.fix.from);
  return [f.text.slice(0, i), h("del", {}, f.fix.from), h("ins", {}, f.fix.to), f.text.slice(i + f.fix.from.length)];
}

function detail(w, side, f, { flat, pick, back }) {
  if (!f) return mount(side, h("p", { class: "soft" }, "Select a sentence."));
  const { c, id } = w, k = flat.indexOf(f), src = (sid) => c.sources.find((s) => s.id === sid), n = flat.length;
  const act = (body, said) => w.call(api.patch(`/checks/${id}/findings/${f.id}`, body), said).catch(fail);
  const decideAnd = async (body, said) => { const next = PROBLEM.includes(f.result) ? flat.find((x, i) => i > k && PROBLEM.includes(x.result) && !x.decision) || flat.find((x) => x !== f && PROBLEM.includes(x.result) && !x.decision) : null; if (next) w.sel = next.id; await act(body, said); };
  let shown = 0;
  const card = h("div", {});
  const evidence = f.evidence.length ? f.evidence : f.passage?.text ? [{ ...f.passage, sentence: "", marks: [] }] : [];
  const drawCard = () => {
    const e = evidence[shown], s = e && src(e.source);
    if (!e) return mount(card, f.is_fact ? h("div", { class: "paper source src" }, h("p", {}, "No passage was found for this sentence in the sources you supplied."), w.owner ? h("div", { class: "foot" }, button("Give the passage yourself", { kind: "small", onClick: () => givePassage(w, f) })) : null) : null);
    mount(card, h("article", { class: "paper source src" }, h("h3", {}, s?.title || "Source"), h("p", { class: "from" }, [s?.publisher, e.page ? `page ${e.page}` : null, e.section ? `section “${e.section}”` : null].filter(Boolean).join(", ") || "Source text"),
      passage(e), h("div", { class: "foot" }, button("Open in the source", { kind: "small", ic: "page", onClick: () => openSource(w, e.source, e) }),
        evidence.length > 1 ? h("span", { class: "mini", role: "group", "aria-label": "Passages" }, evidence.map((_, i) => h("button", { type: "button", "aria-pressed": String(i === shown), "aria-label": `Passage ${i + 1}`, onclick: () => { shown = i; drawCard(); } }, i + 1))) : null,
        w.owner && f.result !== "source_says_otherwise" ? button("Another passage", { kind: "small quiet", onClick: () => givePassage(w, f) }) : null)));
  };
  drawCard();
  mount(side, h("div", { class: "steps-nav mobile-only" }, button("All findings", { kind: "small", ic: "prev", onClick: back }), h("span", { class: "row tight" }, button("", { kind: "small", ic: "prev", "aria-label": "Previous sentence", disabled: k <= 0 || null, onClick: () => { pick(flat[k - 1].id); } }), button("", { kind: "small", ic: "next", "aria-label": "Next sentence", disabled: k >= n - 1 || null, onClick: () => { pick(flat[k + 1].id); } }))),
    h("div", {}, status(f.result, PROBLEM.includes(f.result) || f.result === "could_not_check" ? f.headline : RESULT[f.result])), h("div", { class: "paper act mobile-only", style: { display: "grid" } }, h("p", { class: "soft" }, f.where), h("p", { class: "doc" }, f.text)),
    f.result === "not_checked" && f.why_not_fact ? h("p", { class: "soft" }, `Not compared: ${f.why_not_fact}.`) : null, card, w.owner ? decide(w, f, act, decideAnd) : f.decision ? h("div", { class: "paper act" }, h("b", {}, verdict(f)), f.decision.reason ? h("p", {}, f.decision.reason) : null) : null);
  side.querySelector(".st").classList.add("lead-st");
}

function decide(w, f, act, decideAnd) {
  const box = h("div", { class: "paper act" }), flagged = PROBLEM.includes(f.result), d = f.decision, quoted = f.fix && !f.fix.to.includes(" ") ? f.fix.to : null;
  const write = (label, help, start, save, fn) => { const t = area({ rows: 4 }, start); mount(box, field(label, t, help), h("div", { class: "row" }, button(save, { kind: "primary", onClick: () => fn(t.value) }), button("Back", { kind: "quiet", onClick: () => { base(); } }))); t.focus(); };
  const reword = () => write("Your wording", "The old sentence is replaced in your file, as a tracked change.", f.fix && f.decision?.own_words ? f.fix.to : f.text, "Use this wording", (text) => decideAnd({ what: "reword", text }));
  const keep = () => write("Why does the sentence stay as it is?", "The reader will see this reason in the claim record.", d?.reason || "", "Keep the sentence", (reason) => decideAnd({ what: "keep", reason }));
  const base = () => {
    if (d && d.what !== "is_fact") {
      return mount(box, h("b", {}, verdict(f)), d.what === "fixed" && f.fix ? h("p", { class: "doc after" }, changed(f)) : null, d.reason ? h("p", {}, d.reason) : null, h("div", { class: "row" }, button("Undo", { kind: "small", ic: "redo", onClick: () => act({ what: "undo" }) })));
    }
    if (f.result === "not_checked") return mount(box, h("p", {}, "Is it a claim after all?"), h("div", { class: "row" }, button("Treat it as a factual claim", { kind: "small", onClick: () => act({ what: "is_fact" }, "It will be compared in the next full check.") })));
    mount(box, f.fix ? [h("p", { class: "soft" }, "Your sentence would read"), h("p", { class: "doc after" }, changed(f))] : flagged ? h("p", { class: "soft" }, "What do you want to do with this sentence?") : null,
      h("div", { class: "row" }, f.fix ? button(quoted ? `Use ${quoted}` : "Use this correction", { kind: "primary", onClick: () => decideAnd({ what: "fix" }) }) : null, button("Write it differently", { ic: "pen", kind: flagged ? "" : "small", onClick: () => { reword(); } }), flagged ? button("Keep it and say why", { onClick: () => { keep(); } }) : null,
        f.result !== "source_says_otherwise" ? button("Not a factual claim", { kind: "quiet small", onClick: () => decideAnd({ what: "not_a_fact" }) }) : null));
  };
  base();
  return box;
}

function givePassage(w, f) {
  const own = w.c.sources.filter((s) => s.supplied), v = { source: f.passage?.source || own[0]?.id, text: "", page: null };
  if (!own.length) return toast("Add a source first.", true);
  const d = dialog("Give the passage yourself", h("div", { class: "stack" }, h("p", { class: "doc" }, f.text), field("Source", select(own.map((s) => [s.id, s.title]), v.source, (x) => { v.source = x; })), field("Passage", area({ rows: 5, oninput: (e) => { v.text = e.target.value; } }), "Copy it word for word. The server looks it up in the source."), field("Page, if there is one", input({ type: "number", min: 1, style: { width: "120px" }, oninput: (e) => { v.page = Number(e.target.value) || null; } }))),
    [button("Read the source", { onClick: () => openSource(w, v.source) }), button("Save the passage", { kind: "primary", onClick: async () => { await w.call(api.put(`/checks/${w.id}/findings/${f.id}/passage`, v), "Passage saved."); d.close(); } })]);
}

export async function openSource(w, sid, e) {
  const s = w.c.sources.find((x) => x.id === sid), src = await api.get(`/checks/${w.id}/sources/${sid}/text`), body = h("div", {});
  const text = () => {
    const want = e?.text, hit = want ? src.blocks.findIndex((b) => b.text === want || b.text.includes(e.sentence || want)) : -1;
    mount(body, h("div", { class: "paper source doc", style: { padding: "34px 40px" } }, src.blocks.map((b, i) => (b.kind === "heading" ? h("h3", { style: { margin: "1.2em 0 .3em" } }, b.text) : i === hit ? h("div", { id: "hit" }, passage({ ...e, text: b.text, at: chars(b.text.slice(0, Math.max(0, b.text.indexOf(e.sentence)))).length, marks: b.text === want ? e.marks : [] })) : h("p", {}, b.text)))));
    body.querySelector("#hit")?.scrollIntoView({ block: "center" });
  };
  const image = (n) => mount(body, h("div", { class: "row", style: { marginBottom: "12px" } }, button("Previous page", { kind: "small", disabled: n <= 1 || null, onClick: () => { image(n - 1); } }), h("span", {}, `Page ${n} of ${src.pages}`), button("Next page", { kind: "small", disabled: n >= src.pages || null, onClick: () => { image(n + 1); } })), h("img", { class: "page-img", alt: `Page ${n} of ${s.title}. The text version is available with the button below.`, src: withKey(`/api/checks/${w.id}/sources/${sid}/page/${n}${n === e?.page ? `?find=${encodeURIComponent(e.sentence || e.text)}` : ""}`) }));
  const pdf = src.kind === "pdf" && src.pages;
  dialog(s.title, body, [s.link && /^https?:/.test(s.link) ? h("a", { class: "btn", href: s.link, target: "_blank", rel: "noopener noreferrer" }, "Open where it was published") : null, pdf ? button("As text", { onClick: () => { text(); } }) : null, pdf ? button("As pages", { onClick: () => { image(e?.page || 1); } }) : null].filter(Boolean), "wide");
  if (pdf) image(e?.page || 1); else text();
}

/* ----------------------------------------------------------- paper as a whole */
function whole(w, body) {
  const { c, id } = w, g = c.whole, by = (fid) => c.findings.find((f) => f.id === fid);
  const crit = input({ value: (g?.criteria || ["cost", "safety", "public support", "climate and environment", "fairness and access", "legal basis", "time and effort"]).join(", ") });
  const ask = async () => { const { job } = await api.post(`/checks/${id}/whole`, { criteria: crit.value.split(",").map((x) => x.trim()).filter(Boolean) }); await api.job(job); await w.call(api.get(`/checks/${id}`)); };
  const showIds = (o, cell) => dialog(`${o.label}: ${cell.criterion}`, h("ul", { class: "stack", style: { paddingLeft: "1.1em" } }, cell.ids.map((x) => by(x)).filter(Boolean).map((f) => h("li", {}, h("p", { class: "doc" }, f.text), h("p", { class: "help" }, RESULT[f.result])))));
  const form_ = h("div", { class: "paper pad stack" }, field("Criteria, separated by commas", crit), h("div", { class: "row" }, button(g ? "Ask again" : "Ask", { kind: g ? "" : "primary", onClick: ask }), needModel(w.cf)));
  if (!g) return mount(body, h("div", { class: "stack", style: { maxWidth: "860px" } }, h("h2", {}, "Two questions about the whole paper"), h("p", { class: "lead" }, "Which option has no evidence on what? And what do your own sources say against the recommendation? A model proposes, code drops every quotation that is not in the text. You get gaps, never a score."), form_));
  mount(body, h("div", { class: "stack s3", style: { maxWidth: "1100px" } },
    g.recommendation ? h("section", { class: "paper pad" }, h("p", { class: "soft" }, "The recommendation"), h("p", { class: "doc", style: { fontSize: "1.24rem", maxWidth: "38em" } }, g.recommendation)) : null,
    g.against.length ? h("section", { class: "stack" }, h("div", {}, h("h2", {}, "What your sources say against it"), h("p", { class: "soft" }, "A reader who opens the sources can find these. Does the report answer them?")), h("div", { class: "two" }, g.against.map((a) => h("article", { class: "paper source src" }, h("p", { class: "doc" }, h("span", { class: "hl-soft" }, a.quote)), h("p", { style: { marginTop: "10px" } }, a.why), h("p", { class: "from", style: { margin: "8px 0 0" } }, c.sources.find((s) => s.id === a.source)?.title || "From the report itself"))))) : null,
    g.options.length ? h("section", { class: "stack" }, h("div", {}, h("h2", {}, "Which option has evidence on what"), h("p", { class: "soft" }, "The number is how many sentences say something about it. Select one to read them.")), h("div", { class: "paper scroll-x", tabindex: "0", role: "region", "aria-label": "Options and criteria" }, h("table", { class: "grid-gaps" }, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Option"), g.criteria.map((x) => h("th", { scope: "col" }, x)))),
      h("tbody", {}, g.options.map((o) => h("tr", {}, h("th", { scope: "row" }, o.label, h("span", {}, o.name)), o.cells.map((x) => h("td", {}, x.state === "none" ? h("span", { class: "none" }, "none") : h("button", { type: "button", onclick: () => showIds(o, x), "aria-label": `${x.ids.length}${x.state === "doubtful" ? " in doubt" : ""}: ${o.label}, ${x.criterion}` }, x.ids.length, x.state === "doubtful" ? " in doubt" : "")))))))),
    g.gaps.length ? h("ul", { style: { paddingLeft: "1.2em" } }, g.gaps.map((x) => h("li", {}, x))) : null) : null,
    h("section", { class: "stack" }, h("h2", {}, "Ask with other criteria"), form_, h("p", { class: "help" }, `Proposed by ${modelName(g.model)}. A model can overlook evidence that is there.`))));
}
