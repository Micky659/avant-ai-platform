// Options scored by the parties they affect. One row for each party, never an average.
import { api, area, button, field, h, input, mount, note, svg } from "./core.js";
import { rowsEditor, seatLink, setupBox } from "./decide.js";

export function options(w, body) {
  const { x, owner } = w;
  if (!owner) return entry(w, body, x.actors[0]);
  if (w.actor) return entry(w, body, x.actors.find((a) => a.id === w.actor));
  const r = x.results, entered = r.actors.filter((a) => a.state === "entered");
  mount(body, h("div", { class: "stack s3" }, r.problems.length ? note("plain", h("ul", { style: { paddingLeft: "1.1em" } }, r.problems.map((p) => h("li", {}, p)))) : h("section", { class: "stack" }, h("p", { class: "verdict-line" }, r.line),
    h("div", { class: "stack" }, r.actors.map((a) => (a.state === "entered" ? result(w, a) : h("section", { class: "paper pad row", style: { justifyContent: "space-between" } }, h("div", {}, h("h2", {}, a.name), h("p", { class: "soft" }, "Invited, no answer yet.")), h("div", { class: "row tight" }, button("Link", { kind: "small", ic: "link", onClick: () => seatLink(w, a.actor, a.name) }), button("Enter for them", { kind: "small", onClick: () => { w.actor = a.actor; w.draw(); } })))))),
    entered.length ? h("p", { class: "help" }, "Each bar runs from the lowest to the highest result that fits what the party entered. The mark is the middle. For “firm” the weights and values were moved around what was entered ten thousand times. Parties are not averaged: that would hide the disagreement.") : null), setup(w)));
}

function turns(a) {
  const t = a.switching[0];
  return t ? `“${a.runner_up}” would draw level if the weight on “${t.criterion}” ${t.to > t.from ? "rose" : "fell"} from ${t.from.toFixed(2)} to ${t.to.toFixed(2)}.` : a.what_turns_it;
}
function result(w, a) {
  const { x } = w, order = [...a.options].sort((p, q) => p.rank - q.rank);
  return h("section", { class: "paper pad stake" }, h("div", { class: "stake-head" }, h("div", {}, h("h2", {}, a.name), h("p", {}, h("b", {}, a.leader), ` comes first. The lead is ${a.firm}.`), h("p", { class: "soft" }, turns(a))),
    h("div", { class: "row tight" }, button("Entry", { kind: "small", onClick: () => { w.actor = a.actor; w.draw(); } }), button("Link", { kind: "small", ic: "link", onClick: () => seatLink(w, a.actor, a.name) }))),
  h("div", { class: "scale soft", "aria-hidden": "true" }, h("span", {}), h("span", {}, h("i", {}, "worst"), h("i", {}, "best")), h("span", {})), h("ol", { class: "ranges" }, order.map((o) => h("li", { class: o.rank === 1 ? "first" : "" }, h("span", {}, o.name), range(o), h("span", { class: "soft num" }, `first in ${Math.round(o.first * 100)} of 100`)))),
  h("details", {}, h("summary", {}, "Weights and reasons"), h("div", { class: "scroll-x", tabindex: "0", role: "region", "aria-label": `Entry of ${a.name}` }, table(x, a)), h("p", { class: "help" }, `Entered by ${a.entered_by}.${a.blanks.length ? ` Left blank: ${a.blanks.join("; ")}. A blank stays a blank and widens the bar.` : ""}`)));
}
function range(o) {
  const at = (v) => `${(v * 100).toFixed(1)}%`, said = `${o.name}: from ${o.low.toFixed(2)} to ${o.high.toFixed(2)}, middle ${o.mid.toFixed(2)}, on a scale from 0 (worst) to 1 (best)`;
  return svg("svg", { class: "range", role: "img", "aria-label": said }, svg("title", {}, said), svg("line", { x1: "0%", x2: "100%", y1: 13, y2: 13, class: "axis" }), svg("rect", { x: at(o.low), y: 7, width: at(Math.max(0.012, o.high - o.low)), height: 12, rx: 3, class: "span" }), svg("line", { x1: at(o.mid), x2: at(o.mid), y1: 3, y2: 23, class: "mid" }));
}
function table(x, a) {
  const e = x.entries[a.actor];
  return h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Criterion"), h("th", { scope: "col" }, "Weight"), x.options.map((o) => h("th", { scope: "col" }, o.name)))), h("tbody", {}, x.criteria.map((c) => h("tr", {}, h("th", { scope: "row" }, c.name, h("span", { class: "help", style: { display: "block", fontWeight: 400 } }, scale(c))), h("td", { class: "num" }, e.weights[c.id] ?? "blank"), x.options.map((o) => { const v = e.cells[`${o.id}|${c.id}`]; return h("td", {}, v ? [h("b", { class: "num" }, v.low === v.high ? num2(v.low) : `${num2(v.low)} to ${num2(v.high)}`), h("p", { class: "soft" }, v.reason), v.passage ? h("p", { class: "doc" }, v.passage) : null] : "blank"); })))));
}
const num2 = (v) => new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(v);
const scale = (c) => `${num2(c.worst)} (worst) to ${num2(c.best)} (best)${c.unit ? ` ${c.unit}` : ""}`;

function entry(w, body, a) {
  const { x, owner } = w, old = x.entries[a.id] || { weights: {}, cells: {}, by: "" }, v = { weights: { ...old.weights }, cells: structuredClone(old.cells || {}) }, by = input({ value: old.by || "", autocomplete: "name" });
  if (!x.criteria.length || x.options.length < 2) return mount(body, note("plain", "The options and criteria are not ready yet. Come back later."));
  const send = async (done) => { const next = await api.put(`${w.url}/entries/${a.id}`, { ...v, by: by.value, done }); if (owner) w.actor = null; await w.save(Promise.resolve(next), done ? "Entered." : "Draft saved."); };
  const cell = (o, c) => {
    const key = `${o.id}|${c.id}`, d = (v.cells[key] ||= { low: null, high: null, reason: "", passage: "" }), n = (k, label) => input({ type: "number", step: "any", value: d[k] ?? "", placeholder: label, "aria-label": `${o.name}, ${c.name}, ${label}`, oninput: (e) => { d[k] = e.target.value === "" ? null : Number(e.target.value); } });
    return h("div", { class: "score" }, h("b", {}, o.name), h("div", { class: "row tight" }, n("low", "from"), n("high", "to")), input({ value: d.reason, placeholder: "Reason", "aria-label": `${o.name}, ${c.name}, reason`, oninput: (e) => { d.reason = e.target.value; } }));
  };
  mount(body, h("div", { class: "stack", style: { maxWidth: "940px" } }, h("div", {}, h("h2", {}, owner ? `Entry for ${a.name}` : `You answer for ${a.name}`), h("p", { class: "lead" }, "For each criterion: how much is the step from worst to best worth to you? Give the most important step 100 and set the others against it. Then say where each option lands. If you are unsure, give a range. Leave blank what you do not know.")),
    x.criteria.map((c) => { const out = h("output", { class: "num" }, v.weights[c.id] ?? "not set"); return h("section", { class: "paper pad stack" }, h("div", { class: "weigh" }, h("div", {}, h("h3", {}, c.name), h("p", { class: "soft" }, `From ${scale(c)}`)), h("label", {}, h("span", { class: "soft" }, "This step is worth ", out), h("input", { type: "range", min: 0, max: 100, step: 5, value: v.weights[c.id] ?? 0, "aria-label": `Weight of ${c.name}`, oninput: (e) => { v.weights[c.id] = Number(e.target.value); out.textContent = e.target.value; } }))), x.options.map((o) => cell(o, c))); }),
    h("section", { class: "paper pad stack" }, field("Who enters this?", by, "The name is shown with the result.", "short"), h("div", { class: "row" }, button("Finish", { kind: "primary", onClick: () => send(true) }), button("Save as a draft", { onClick: () => send(false) }), owner ? button("Back", { kind: "quiet", onClick: () => { w.actor = null; w.draw(); } }) : null), !owner && old.done ? note("plain", "Your entry is in. You can still change it.") : null)));
}

function setup(w) {
  const { x } = w, q = area({ rows: 2 }, x.question), o = rowsEditor(x.options, [{ k: "name", label: "Option" }], "Add an option"), a = rowsEditor(x.actors, [{ k: "name", label: "Party" }], "Add a party"), c = rowsEditor(x.criteria, [{ k: "name", label: "Criterion", w: "1.5fr" }, { k: "unit", label: "Unit", w: "1.2fr" }, { k: "worst", label: "Worst", type: "number", w: "96px" }, { k: "best", label: "Best", type: "number", w: "96px" }], "Add a criterion");
  return setupBox("Question, options, criteria and parties", x.results.problems.length > 0, field("Question", q), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Options"), o.box), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Criteria with their range"), h("p", { class: "help" }, "The worst and the best value that any option could reach. A weight belongs to this step. Without a range it means nothing."), c.box), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Parties"), a.box),
    h("div", {}, button("Save", { kind: "primary", onClick: () => w.save(api.put(w.url, { question: q.value, options: o.rows(), actors: a.rows(), criteria: c.rows() }), "Saved.") })));
}
