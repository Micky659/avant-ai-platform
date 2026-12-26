// A run: what it does now, where it waits for a person, and what came out.
import { api, area, button, confirmBox, copy, dialog, fail, field, go, h, input, linkBtn, loading, menu, mount, nice, note, num, path, plural, secs, shape, tick, title, toast, when, withKey } from "./core.js";
import { graph, route, routeKey } from "./lab-map.js";
import { runState } from "./lab.js";
import { tie } from "../tie.js";

const bare = (t) => t.replace(/\s*\[S\d+(?:\s*,\s*S\d+)*\]/g, "");
const LIVE = ["queued", "running", "awaiting_approval"];
/* How a sentence of the report did in the check. Word counting is never called support. */
const SAID = {
  source_says_otherwise: ["otherwise", "Source says otherwise"], worth_a_look: ["look", "Worth a look"], no_problem_found: ["clear", "No problem found (by software only)"], could_not_check: ["unknown", "Could not check"],
  shares_words: ["unknown", "Shares words with its passage. The meaning was not checked."], few_shared_words: ["look", "Has few words in common with its passage"], invalid_ref: ["otherwise", "Cites a passage nobody approved"], uncited: ["look", "Names no source"],
};
const OWN = { no_problem_found: "Avant’s own check missed it.", could_not_check: "Avant’s own check found no passage for it.", context: "Avant’s own check does not compare advice." };
const MANY = { shares_words: "sharing words with their passage, meaning not checked", few_shared_words: "with few words in common with their passage", uncited: "without a source", invalid_ref: "citing a passage nobody approved" };
const FILES = {
  "report.docx": "The report in Word", "report.pdf": "The report as PDF", "report.html": "The report as a web page", "report.md": "The report as plain text", "evidence.json": "The approved passages", "knowledge_graph.json": "Terms, links and themes",
  "simulated_objections.json": "What the simulated critics said. Not part of the report.", "scenarios.json": "Drivers, axes and scenarios", "run_spec.json": "The approved plan with all instructions", "guardrail_log.json": "What the fixed rules stopped", "trace.json": "Every event and model call", "full_calls.jsonl": "Every request and answer, word for word", "avant_outputs.zip": "All files in one archive",
};

export async function run(view, cf, id) {
  let r = await api.get(`/runs/${id}`), out = null, events = r.events, seq = events.at(-1)?.seq || 0, tab = "", picked = null, timer = 0, dead = false, line = null, drawn = "";
  const owner = r.role === "owner", guest = r.role === "reviewer", recorded = r.role === "visitor", url = `/runs/${id}`;
  const by = () => Object.fromEntries((out?.evidence || []).map((e) => [e.sid, e]));
  const load = async () => { out = await api.get(`${url}/outputs`).catch(() => ({})); };
  if (!["queued", "running"].includes(r.status)) await load();

  /* The draft becomes a check: every document it cites is compared in full, and it can be corrected, sealed and tested. */
  const hand = async () => { const c = await api.post(`/checks/from-run/${id}`); go(`#/check/${c.id}`); };

  /* ------------------------------------------------------------ text with its passages */
  const openPassage = (sid) => { const e = by()[sid]; dialog(e ? e.doc_title : sid, e ? h("div", { class: "paper source doc pad" }, h("p", {}, e.text)) : h("p", {}, "This passage is not in the approved pack."), e?.url ? [linkBtn("Open the page", e.url, "", { target: "_blank", rel: "noopener noreferrer" })] : []); };
  const cited = (text) => String(text || "").split(/(\[S\d+(?:\s*,\s*S\d+)*\])/g).map((part) => (/^\[S\d/.test(part) ? h("span", { class: "cites" }, part.match(/S\d+/g).map((sid) => h("button", { type: "button", "aria-label": `Passage ${sid.slice(1)}`, onclick: () => openPassage(sid) }, sid.slice(1)))) : part));

  /* ----------------------------------------------------------------------------- gates */
  function decide(step) {
    const kind = step.kind, mine = { name: input({ value: sessionStorage.getItem("avant.name") || "", autocomplete: "name" }), role: input({ autocomplete: "organization-title" }), read: input({ placeholder: kind === "retrieve" ? "For example: all passages" : "For example: the whole report" }), comment: area({ rows: 2 }) };
    const drop = new Set((out?.evidence || []).filter((e) => e.excluded).map((e) => e.sid)), count = h("p", { class: "soft", role: "status" }), pack = out?.evidence || [];
    const tell = () => { count.textContent = `${pack.length - drop.size} of ${pack.length} passages stay.`; };
    const send = async (approve) => { sessionStorage.setItem("avant.name", mine.name.value); await api.post(`${url}/gates/${step.id}`, { approve, name: mine.name.value, role: mine.role.value, read: mine.read.value, comment: mine.comment.value, exclude: [...drop] }); drawn = ""; await poll(true); };
    tell();
    const form = h("section", { class: "paper pad stack gate" }, h("h2", {}, kind === "retrieve" ? "Read the passages before anything is written" : kind === "verify" ? "Read the report before it is released" : `Your decision after “${step.title}”`),
      h("p", {}, kind === "retrieve" ? "The report may only use what you leave in. After you approve, the pack is closed and nothing can join it." : kind === "verify" ? "Your name is printed on the report. It is typed, not verified." : "The run waits here because you asked it to."), kind === "retrieve" ? count : null,
      field("Your name", mine.name), field("Your role", mine.role), field("What did you read?", mine.read), field("Comment, if any", mine.comment),
      h("div", { class: "row" }, button(kind === "verify" ? "Release the report" : "Approve and go on", { kind: "primary", onClick: () => send(true) }), button(kind === "verify" ? "Return it" : "Stop the run", { kind: "danger", onClick: () => send(false) })), owner ? h("div", {}, button("Let someone else decide", { kind: "quiet small", ic: "link", onClick: share })) : null);
    if (kind === "verify" && out?.report) return h("div", { class: "decide" }, h("div", {}, report(true)), form);
    if (kind !== "retrieve") return h("div", { style: { maxWidth: "560px" } }, form);
    const card = (e) => { const box = h("article", { class: `paper source src pick${drop.has(e.sid) ? " out" : ""}` }, tick(h("b", {}, `Passage ${e.sid.slice(1)}`), !drop.has(e.sid), (on) => { on ? drop.delete(e.sid) : drop.add(e.sid); box.classList.toggle("out", !on); tell(); }), h("p", { class: "doc" }, e.text), h("p", { class: "from" }, `Found for: ${e.questions.map((q) => r.questions[q]).filter(Boolean).join(" ")}`)); return box; };
    const bySource = Map.groupBy ? Map.groupBy(pack, (e) => e.doc_title) : pack.reduce((m, e) => m.set(e.doc_title, [...(m.get(e.doc_title) || []), e]), new Map());
    return h("div", { class: "decide" }, h("section", { class: "stack", "aria-label": "Passages" }, [...bySource].map(([name, list]) => {
      const box = h("div", { class: "stack s2" }, list.map(card)), all = button("Take out this source", { kind: "small", onClick: () => { const out = !list.every((e) => drop.has(e.sid)); for (const e of list) out ? drop.add(e.sid) : drop.delete(e.sid); mount(box, list.map(card)); all.textContent = out ? "Put it back" : "Take out this source"; tell(); } });
      return h("details", { class: "group", open: true }, h("summary", {}, `${name} `, h("span", { class: "soft" }, plural(list.length, "passage"))), h("div", { class: "row tools" }, all, list[0].url ? h("a", { href: list[0].url, target: "_blank", rel: "noopener noreferrer" }, "Open the source") : null), box);
    })), form);
  }
  async function share() {
    const { key } = await api.post(`${url}/share`), link = `${location.origin}/app#/build/run/${id}?k=${key}`;
    const d = dialog("Link for a second person", h("div", { class: "stack" }, h("p", {}, "Better if the one who releases is not the one who ran it. Send this link yourself. Whoever has it can read this run and decide."), field("Link", input({ value: link, readonly: true, onfocus: (e) => e.target.select() }))), [button("Withdraw the link", { kind: "danger", onClick: async () => { await api.del(`${url}/share`); d.close(); toast("The link no longer works."); } }), button("Copy link", { kind: "primary", ic: "copy", onClick: async () => { await copy(link, "Link copied."); d.close(); } })]);
  }

  /* ---------------------------------------------------------------------------- report */
  function report(plain) {
    const c = out.report.checked, ev = by(), side = h("aside", { class: "passages", tabindex: "0", "aria-label": "Passages behind the sentence", "aria-live": "polite" }), marks = [];
    let on = null, kind = "clear";
    const pick = (el, s, animate = true) => {
      on?.classList.remove("on"); on?.setAttribute("aria-pressed", "false"); on = el; el.classList.add("on"); el.setAttribute("aria-pressed", "true");
      const [k, said] = SAID[s.status] || ["aside", "Advice or a linking sentence. It was not compared with the sources."];
      kind = k;
      const list = s.cites.map((sid) => ev[sid]).filter(Boolean), q = s.quote;
      mount(side, h("div", { class: "mobile-only" }, button("Back to the sentence", { kind: "small", ic: "prev", onClick: () => el.scrollIntoView({ block: "center" }) })), h("p", { class: `st ${k}` }, shape(k), h("span", {}, said)), s.note ? h("p", {}, s.note) : null, s.removed ? h("p", { class: "soft" }, "This sentence was taken out of the report.") : null, origin(s, list),
        list.map((e) => { const i = q ? e.text.indexOf(q) : -1; return h("article", { class: "paper source src" }, h("p", { class: "from" }, `${e.sid.slice(1)}. ${e.doc_title}`), h("p", { class: "doc" }, i < 0 ? e.text : [e.text.slice(0, i), h("mark", {}, q), e.text.slice(i + q.length)])); }), list.length ? null : h("p", { class: "soft" }, "There is no passage to show."));
      requestAnimationFrame(() => line?.draw(animate));
    };
    /* From the sentence back to the question: who searched for what, which document, which request, what the check did. */
    const origin = (s, list) => {
      const asked = [...new Set(list.flatMap((e) => e.questions))].map((i) => r.questions[i]).filter(Boolean), found = r.state.steps[r.steps.find((x) => x.kind === "queries")?.id]?.summary?.queries || {};
      const wrote = (r.calls || []).filter((x) => x.task === "report" && x.ok).at(-1), fixed = (c.repairs || []).find((x) => x.after === s.text), words = asked.flatMap((q) => found[q] || []);
      if (!list.length && !wrote) return null;
      return h("details", { class: "origin" }, h("summary", {}, "How this sentence came about"), h("ol", {},
        asked.length ? h("li", {}, h("b", {}, "Question"), h("p", {}, asked.join(" "))) : null, words.length ? h("li", {}, h("b", {}, "Searched for"), h("p", {}, words.slice(0, 5).join("; "))) : null,
        list.length ? h("li", {}, h("b", {}, "Found in"), h("p", {}, [...new Set(list.map((e) => e.doc_title))].join("; "))) : null,
        wrote ? h("li", {}, h("b", {}, "Written"), h("p", {}, "In one request to the model. ", h("button", { type: "button", class: "linklike", onclick: () => readCall(wrote.id).catch(fail) }, "Read the request and the answer"))) : null,
        fixed ? h("li", {}, h("b", {}, "Repaired after the check"), h("p", {}, h("del", {}, bare(fixed.before)))) : null, h("li", {}, h("b", {}, "Compared with the passage"), h("p", {}, (SAID[s.status] || ["", "Not a statement of fact"])[1]))));
    };
    const sentence = (s) => { const k = SAID[s.status]?.[0] || ""; const el = h("span", { class: `s ${k}${s.removed ? " gone" : ""}`, role: "button", tabindex: "0", "aria-pressed": "false", onclick: () => { pick(el, s); if (matchMedia("(max-width: 960px)").matches) side.scrollIntoView({ block: "start" }); }, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(el, s); } } }, s.text.replace(/\s*\[S\d+(?:\s*,\s*S\d+)*\]/g, "")); marks.push([el, s]); return [el, " "]; };
    const sheet = h("article", { class: "paper doc report-sheet" }, h("h1", {}, out.report.title), (out.report.notices || []).map((n) => h("p", { class: "soft notice" }, n)), h("h2", {}, "Summary"), h("p", {}, c.summary.map(sentence)), c.sections.map((s) => [h("h2", {}, s.heading), s.paragraphs.map((p) => h("p", {}, p.map(sentence)))]), out.report.limitations?.length ? [h("h2", {}, "Limits"), h("ul", {}, out.report.limitations.map((l) => h("li", {}, l)))] : null);
    const n = c.counts, tally = Object.entries(SAID).filter(([k]) => n[k]).map(([k, [sh, said]]) => h("li", { class: `st ${sh}` }, shape(sh), h("span", {}, `${n[k]} ${MANY[k] || said[0].toLowerCase() + said.slice(1)}`)));
    const box = h("div", { class: "pairs" }, sheet, side);
    line?.stop();
    if (plain) { box.classList.add("over"); sheet.classList.add("open"); }
    line = plain ? null : tie(box, { from: () => (dead ? null : on), to: () => side.querySelector(".src mark") || side.querySelector(".src .doc"), clipA: () => sheet, clipB: () => side.querySelector(".src"), kind: () => kind });
    const first = marks.find(([, s]) => ["source_says_otherwise", "invalid_ref"].includes(s.status)) || marks.find(([, s]) => s.status === "worth_a_look") || marks.find(([, s]) => s.cites.length);
    if (first) setTimeout(() => pick(first[0], first[1], false), 0);
    const bad = r.review?.mistakes || [];
    return h("div", { class: "stack" }, bad.length ? h("details", { class: "paper pad known" }, h("summary", {}, `Mistakes found in this report by reading it: ${bad.length}`), h("p", { class: "soft" }, r.review.how, " ", r.review.before),
      h("ul", {}, bad.map((m) => h("li", {}, h("p", { class: "doc" }, m.sentence), h("div", {}, h("p", {}, m.wrong), h("p", { class: "soft" }, OWN[m.status] || "Avant’s own check had marked it.")))))) : null,
      c.repairs?.length ? h("details", { class: "paper pad" }, h("summary", {}, `Repaired before you saw it: ${plural(c.repairs.length, "sentence")}`), h("ul", { class: "plainlist repairs" }, c.repairs.map((x) => h("li", {}, h("p", { class: "doc" }, h("del", {}, bare(x.before)), x.after ? [" ", h("ins", {}, bare(x.after))] : null), h("p", { class: "soft" }, `${x.why || "It named no source."} ${x.after ? "The new wording was checked again." : "No passage supported it, so it was dropped."}`))))) : null,
      h("ul", { class: "tally" }, tally, n.removed ? h("li", { class: "soft" }, `${plural(n.removed, "sentence")} taken out`) : null), h("p", { class: "help" }, "Select a sentence to see its passage. Software wrote this draft. Check it like any other report."), box);
  }

  /* ----------------------------------------------------------------------- other results */
  function evidence() {
    const q = input({ type: "search", placeholder: "Search in the passages", "aria-label": "Search in the passages" }), box = h("div", { class: "stack" });
    const draw = () => { const t = q.value.toLowerCase(), hit = (out.evidence || []).filter((e) => !t || `${e.text} ${e.doc_title}`.toLowerCase().includes(t)); mount(box, hit.length ? hit.map((e) => h("article", { class: `paper source src${e.excluded ? " out" : ""}` }, h("p", {}, h("b", {}, `${e.sid.slice(1)}. ${e.doc_title}`), e.excluded ? " Taken out by a person." : ""), h("p", { class: "doc" }, e.text), h("p", { class: "from" }, `Found for: ${e.questions.map((i) => r.questions[i]).filter(Boolean).join(" ")}`))) : h("p", { class: "soft" }, "No passage has these words.")); };
    q.addEventListener("input", draw); draw();
    return h("div", { class: "stack", style: { maxWidth: "860px" } }, q, box);
  }
  function network() {
    const kg = out.kg, name = Object.fromEntries(kg.nodes.map((n) => [n.id, n.label])), info = h("div", { class: "stack s2", "aria-live": "polite" });
    const g = graph(kg, (n) => pick(n)), list = h("select", { class: "select", "aria-label": "Term", onchange: (e) => (e.target.value ? pick(e.target.value) : rest()) }, h("option", { value: "" }, "All terms"), [...kg.nodes].sort((a, b) => a.label.localeCompare(b.label)).map((n) => h("option", { value: n.id }, n.label)));
    const rest = () => { g.show(); list.value = ""; mount(info, h("p", { class: "soft" }, "Select a term to see what it is linked to, or a theme below.")); };
    const pick = (n) => { g.show({ node: n }); list.value = n; const links = kg.edges.filter((e) => e.source === n || e.target === n).sort((a, b) => b.weight - a.weight); mount(info, h("h3", {}, name[n]), h("ul", { class: "plainlist" }, links.slice(0, 9).map((e) => { const o = e.source === n ? e.target : e.source, s = (e.evidence || []).filter((x) => /^S\d+$/.test(x)).slice(0, 4); return h("li", {}, h("button", { type: "button", class: "linklike", onclick: () => pick(o) }, name[o]), e.relations?.length ? ` (${e.relations.map((x) => x.type).join(", ")})` : "", s.length ? [" ", h("span", { class: "cites" }, s.map((x) => h("button", { type: "button", "aria-label": `Passage ${x.slice(1)}`, onclick: () => openPassage(x) }, x.slice(1))))] : null); })), h("div", {}, button("Show everything", { kind: "small", onClick: rest }))); };
    rest();
    return h("div", { class: "stack s3" }, h("div", { class: "graph-pair" }, h("div", { class: "paper scroll-x", tabindex: "0", role: "region", "aria-label": "Graph" }, g.box), h("div", { class: "paper pad stack" }, field("Find a term", list), info)), h("p", { class: "help" }, "Two terms are linked when they appear in the same passages more often than chance. A link does not say that one causes the other. Larger dots are linked to more of the others."),
      kg.themes?.length ? h("section", { class: "stack" }, h("h2", {}, "Themes"), h("div", { class: "two" }, kg.themes.map((t) => h("article", { class: "paper made-up pad stack s2" }, h("h3", {}, t.label), h("p", {}, cited(t.summary)), h("p", { class: "soft" }, t.terms.slice(0, 6).join(", ")), h("div", {}, button("Show in the graph", { kind: "small", onClick: () => { g.show({ community: t.community }); list.value = ""; mount(info, h("h3", {}, t.label), h("p", { class: "soft" }, `${plural(t.size, "term")} belong to this theme.`), h("div", {}, button("Show everything", { kind: "small", onClick: rest }))); view.querySelector(".graph").scrollIntoView({ block: "center" }); } })))))) : null,
      kg.holes?.length ? h("details", { class: "paper pad" }, h("summary", {}, "Themes that the sources hardly connect"), h("ul", { class: "plainlist" }, kg.holes.slice(0, 5).map((x) => { const t = (i) => kg.themes?.find((y) => y.community === i)?.label || (kg.communities?.find((y) => y.id === i)?.terms || []).slice(0, 2).join(", "); return h("li", {}, `${t(x.a)} and ${t(x.b)}`); }))) : null);
  }
  function critics() {
    const c = out.council;
    return h("div", { class: "stack", style: { maxWidth: "940px" } }, note("warn", `${c.notice} None of this is in the report.`), h("div", {}, h("h2", {}, c.motion), h("p", { class: "soft" }, `Read by ${c.roles.map((x) => x.name).join(", ")}.`)),
      h("div", { class: "paper made-up sheet-list" }, c.objections.map((o) => h("article", { class: "stack s2" }, h("p", { class: "soft" }, `On “${o.option}”, raised by the simulated role ${o.raised_by}`), h("p", { class: "doc" }, o.objection, " ", h("span", { class: "cites" }, (o.sources || []).map((s) => h("button", { type: "button", "aria-label": `Passage ${s.slice(1)}`, onclick: () => openPassage(s) }, s.slice(1))))), h("p", {}, h("b", {}, "What would answer it: "), o.answer_with)))),
      h("details", { class: "paper pad" }, h("summary", {}, "What each role wrote"), h("div", { class: "stack" }, Object.values(c.rounds.at(-1) || {}).map((p) => h("div", { class: "stack s2" }, h("h3", {}, p.role), h("p", {}, cited(p.summary)), p.assessments.map((a) => h("p", {}, h("b", {}, `${a.option}: `), cited(a.rationale))))))),
      c.tool_log?.length ? h("details", { class: "paper pad" }, h("summary", {}, `What the roles looked up: ${c.tool_log.length}`), h("ul", { class: "plainlist" }, c.tool_log.map((t) => h("li", {}, `${t.role}: ${t.args?.query || t.args?.id || t.args?.entity || nice(t.action)}`)))) : null);
  }
  function scenarios() {
    const s = out.scenarios, [ax, ay] = s.axes, at = (i, j) => s.quadrants.find((q) => q.poles[0] === ax.poles[i] && q.poles[1] === ay.poles[j]) || s.quadrants[i * 2 + j];
    const card = (q) => h("article", { class: "paper made-up pad stack s2" }, h("h2", { class: "h3" }, q.name), h("p", { class: "soft poles" }, q.poles.join(", ")), h("p", {}, cited(q.narrative)), q.signposts?.length ? h("div", {}, h("p", { class: "label" }, "Early signs"), h("ul", { class: "plainlist" }, q.signposts.map((x) => h("li", {}, x)))) : null);
    return h("div", { class: "stack s3" }, h("p", { class: "lead" }, `Four pictures of ${s.horizon}, written by a model. They are not forecasts. The two axes are the drivers that code ranked as most important and most uncertain.`),
      h("div", { class: "cross" }, h("p", { class: "axis-x" }, h("b", {}, ax.poles[0]), h("b", {}, ax.poles[1])), h("div", { class: "cross-row" }, h("p", { class: "axis-y" }, h("b", {}, ay.poles[0])), card(at(0, 0)), card(at(1, 0))), h("div", { class: "cross-row" }, h("p", { class: "axis-y" }, h("b", {}, ay.poles[1])), card(at(0, 1)), card(at(1, 1)))),
      s.wildcard ? h("section", { class: "stack" }, h("h2", {}, "One that fits no box"), card({ ...s.wildcard, poles: s.wildcard.themes })) : null,
      h("details", { class: "paper pad" }, h("summary", {}, `The ${s.drivers.length} drivers`), h("div", { class: "scroll-x", tabindex: "0", role: "region", "aria-label": "Drivers" }, h("table", { style: { minWidth: "560px" } }, h("thead", {}, h("tr", {}, ["Driver", "Importance", "Uncertainty", "Between"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", {}, s.drivers.map((d) => h("tr", {}, h("th", { scope: "row" }, d.name), h("td", {}, `${d.importance} of 5`), h("td", {}, `${d.uncertainty} of 5`), h("td", {}, d.poles.join(" and "))))))), h("p", { class: "help" }, "The model gave these marks. Treat them as a guess.")));
  }
  function files() {
    const href = (f) => withKey(`/api${url}/files/${encodeURIComponent(f)}`), order = Object.keys(FILES), list = [...(out.files || [])].sort((a, b) => order.indexOf(a) - order.indexOf(b));
    return h("ul", { class: "register paper", style: { maxWidth: "760px" } }, list.map((f) => h("li", {}, h("div", {}, h("a", { class: "name", href: href(f), download: f }, FILES[f] || f), h("p", { class: "soft" }, f)))));
  }

  /* -------------------------------------------------------------------------- the work */
  const value = (v) => (Array.isArray(v) ? h("ul", { class: "plainlist" }, v.slice(0, 14).map((x) => h("li", {}, typeof x === "object" ? JSON.stringify(x) : String(x)))) : v && typeof v === "object" ? h("ul", { class: "plainlist" }, Object.entries(v).slice(0, 10).map(([k, x]) => h("li", {}, `${k} `, h("span", { class: "soft" }, Array.isArray(x) ? x.join("; ") : typeof x === "object" ? JSON.stringify(x) : String(x))))) : typeof v === "number" ? num(v) : nice(v));
  function work() {
    const st = r.state.steps, now = r.state.awaiting || r.steps.find((s) => st[s.id]?.status === "running")?.id, id0 = picked || now || r.steps.filter((s) => st[s.id]).at(-1)?.id || r.steps[0]?.id, s = r.steps.find((x) => x.id === id0), d = st[id0] || {}, u = r.state.usage || {}, log = r.state.guardrails || [];
    const spec = cf.catalog.steps[s.kind], facts = Object.entries(d.summary || {}).filter(([k]) => k !== "gate_hint");
    return h("div", { class: "planner" }, h("div", { class: "paper" }, routeKey(), route(r.steps, { picked: id0, states: st, onPick: (x) => { picked = x; draw(true); } })),
      h("div", { class: "stack" }, h("section", { class: "paper pad stack" }, h("div", {}, h("h2", {}, s.title), h("p", { class: "soft" }, spec.description)), d.status === "running" ? loading("Working") : null, d.error ? note("bad", d.error) : null, facts.length ? h("dl", { class: "facts" }, facts.map(([k, v]) => h("div", {}, h("dt", {}, nice(k)), h("dd", {}, value(v))))) : d.status ? null : h("p", {}, "Not reached yet."),
        d.gate ? h("p", {}, h("b", {}, d.gate.approved ? "Approved" : "Returned"), ` by ${d.gate.name}${d.gate.role ? `, ${d.gate.role}` : ""} (${d.gate.identity}), ${when(d.gate.at)}.${d.gate.read ? ` Read: ${d.gate.read}.` : ""}${d.gate.comment ? ` “${d.gate.comment}”` : ""}`) : null, d.seconds ? h("p", { class: "help" }, `Took ${secs(d.seconds)}.`) : null),
        h("section", { class: "paper pad stack s2" }, h("h2", {}, "Used so far"), h("dl", { class: "facts" }, [["Model calls", `${num(u.calls)} of at most ${num(u.max_calls)}`], ["Tokens", `${num((u.tokens_in || 0) + (u.tokens_out || 0))} of at most ${num(u.max_tokens)}${r.state.simulated ? " (estimated, nothing was billed)" : ""}`]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))))),
        h("details", { class: "paper pad", open: log.length > 0 && log.length < 4 }, h("summary", {}, `What the fixed rules stopped: ${log.length}`), log.length ? h("ul", { class: "plainlist" }, log.map((x) => h("li", {}, x.message))) : h("p", {}, "Nothing.")),
        r.calls?.length ? h("details", { class: "paper pad" }, h("summary", {}, `Model calls: ${r.calls.length}`), h("div", { class: "scroll-x", tabindex: "0", role: "region", "aria-label": "Model calls" }, h("table", { style: { minWidth: "440px" } }, h("thead", {}, h("tr", {}, ["Task", "Tokens in", "Tokens out", ""].map((t) => h("th", { scope: "col" }, t)))), h("tbody", {}, r.calls.map((c) => h("tr", {}, h("th", { scope: "row" }, nice(c.task), c.ok ? null : h("span", { class: "st otherwise" }, " failed")), h("td", { class: "num" }, num(c.tokens_in)), h("td", { class: "num" }, num(c.tokens_out)), h("td", {}, button("Read", { kind: "small quiet", "aria-label": `Read the call: ${nice(c.task)}`, onClick: () => readCall(c.id) })))))))) : null,
        h("details", { class: "paper pad" }, h("summary", {}, "Log"), h("ul", { class: "plainlist soft" }, events.filter((e) => e.type !== "llm_call").slice(-90).reverse().map((e) => h("li", {}, said(e)))))));
  }
  const said = (e) => { const d = e.data || {}, s = r.steps.find((x) => x.id === e.step)?.title || ""; return ({ run_started: `Started with ${d.model}`, step_started: `${s}: started`, step_done: `${s}: done`, gate_opened: `${s}: waits for a person`, gate_closed: `${s}: ${d.approved ? "approved" : "returned"} by ${d.name}`, guardrail: d.message, error: `Error: ${d.message}`, run_finished: `Ended: ${runState(d.status)}` })[e.type] || d.message || nice(e.type); };
  async function readCall(cid) {
    const c = await api.get(recorded ? `${url}/calls/${cid}` : `/calls/${cid}`), pre = (t) => h("p", { class: "raw" }, t || "Nothing");
    dialog(nice(c.task), h("div", { class: "stack" }, h("p", { class: "soft" }, `${c.model || c.provider}, ${num(c.tokens_in)} tokens in, ${num(c.tokens_out)} out${c.attempt > 1 ? `, attempt ${c.attempt}` : ""}`), c.error ? note("bad", c.error) : null, c.messages.map((m) => h("div", {}, h("h3", {}, m.role === "system" ? "Role and rules" : "Request"), pre(m.content))), h("div", {}, h("h3", {}, "Answer"), pre(c.response))), [], "wide");
  }

  /* ------------------------------------------------------------------------------ page */
  function draw(keep) {
    if (dead) return;
    const y = scrollY, waits = r.status === "awaiting_approval" && r.steps.find((s) => s.id === r.state.awaiting), done = r.status === "done";
    const tabs = [...(waits ? [["gate", "Your decision"]] : []), ...(out?.report && !waits ? [["report", "Report"]] : []), ...(out?.evidence?.length && !(waits && waits.kind === "retrieve") ? [["evidence", "Passages"]] : []), ...(out?.kg ? [["graph", "Graph"]] : []), ...(out?.council?.objections ? [["critics", "Simulated critics"]] : []), ...(out?.scenarios ? [["scenarios", "Scenarios"]] : []), ...(done && !recorded && out?.files?.length ? [["files", "Files"]] : []), ["work", LIVE.includes(r.status) && !waits ? "Progress" : "How it ran"]];
    if (!tabs.some(([t]) => t === tab)) tab = tabs[0][0];
    line?.stop(); line = null;
    title(r.title);
    const body = { gate: () => decide(waits), report, evidence, graph: network, critics, scenarios, files, work }[tab]();
    mount(view, h("div", { class: "page wide" }, path("build", owner ? { ask: `#/build/project/${r.project_id}`, plan: `#/build/plan/${r.plan_id}` } : {}), h("div", { class: "head" }, h("div", {}, h("h1", {}, r.title), h("p", { class: "soft", style: { marginTop: "6px" }, role: "status" }, h("b", {}, recorded ? "Finished" : runState(r.status)), `. ${r.state.simulated ? "No model was used: the sentences are copied from the sources to show how a pipeline works." : `Written with ${String(r.state.model || "").split("·").map((x) => x.trim()).filter((x) => !/(your|demo) key/.test(x)).at(-1) || "a model"}.`}`)),
      h("div", { class: "row" }, owner && LIVE.includes(r.status) ? button("Stop", { kind: "danger", ic: "stop", onClick: async () => { if (await confirmBox("Stop this run?", "What is finished stays in the record.", "Stop the run", "danger")) { await api.post(`${url}/cancel`); await poll(true); } } }) : null, owner && r.status === "interrupted" ? button("Continue", { kind: "primary", ic: "play", onClick: async () => { await api.post(`${url}/resume`); start(); } }) : null, out?.report && done && !guest ? button(recorded ? "Check this report yourself" : "Check it and seal it", { kind: "primary", onClick: hand }) : null, done && !recorded ? linkBtn("Download all", withKey(`/api${url}/files/avant_outputs.zip`), "", { download: "avant_outputs.zip" }) : null, owner ? menu("More", [{ label: "Change the plan", href: `#/build/plan/${r.plan_id}` }, { label: "Question and sources", href: `#/build/project/${r.project_id}` }, { label: "Link for a second person", onClick: share }]) : null)),
    r.state.error ? note("bad", `${r.state.error.step ? `${r.steps.find((s) => s.id === r.state.error.step)?.title || r.state.error.step}: ` : ""}${r.state.error.message}`) : null, recorded ? note("plain", r.about) : null, guest ? note("plain", "You were asked to decide on this run. You see its passages and the draft.") : null, r.status === "rejected" ? note("plain", "A person returned this run. The report stays closed.") : null,
    h("div", { class: "tabs inpage", role: "group", "aria-label": "Parts of this run" }, tabs.map(([t, l]) => h("button", { type: "button", "aria-current": t === tab ? "page" : null, onclick: () => { tab = t; picked = null; draw(); } }, l))), body));
    if (keep) scrollTo(0, y); else if (keep === false) scrollTo(0, 0);
  }
  let busy = false;
  async function poll(force) {
    if (busy && !force) return;
    busy = true;
    try {
      const next = await api.get(`${url}?after=${seq}`);
      if (next.events.length) { events = events.concat(next.events); seq = next.events.at(-1).seq; }
      const now = `${next.status}|${next.state.awaiting}|${JSON.stringify(Object.entries(next.state.steps).map(([k, v]) => [k, v.status]))}`, moved = now !== drawn, stage = next.status !== r.status || next.state.awaiting !== r.state.awaiting;
      r = next;
      if (moved || force) { drawn = now; if (stage || force) { await load(); tab = ""; picked = null; } draw(!(stage || force)); }
      if (!["queued", "running"].includes(r.status) || dead) { clearInterval(timer); timer = 0; }
      if (["queued", "running"].includes(r.status) && !timer && !dead) timer = setInterval(() => poll().catch(() => {}), 1000);
    } finally { busy = false; }
  }
  const start = () => poll(true).catch(fail);
  draw();
  if (["queued", "running"].includes(r.status)) start();
  return () => { dead = true; clearInterval(timer); line?.stop(); };
}
