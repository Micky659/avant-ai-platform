// The Sealed Envelope: predict, seal, collect, open, compare.
import { api, area, button, dialog, drop, fail, field, form, h, input, mount, needModel, note, plural, toast, when } from "./core.js";
import { answerBox, answered, rowsEditor } from "./decide.js";

const spaced = (s) => s.match(/.{1,4}/g).join(" ");

export function envelope(w, body) {
  const { x } = w, stage = !x.claims.length ? 0 : !x.sealed_at ? 1 : !x.opened_at ? 2 : x.report ? 4 : 3;
  const steps = ["Name what must hold", "Seal your predictions", "Collect real objections", "Compare", "Read the result"];
  mount(body, h("div", { class: "stack s3" }, h("ol", { class: "steps" }, steps.map((s, i) => h("li", { class: i < stage ? "past" : i === stage ? "now" : "", "aria-current": i === stage ? "step" : null }, s))), [claims, predict, collect, compare, report][stage](w)));
}

function claims(w) {
  const { x } = w, rows = rowsEditor(x.claims.length ? x.claims : [{}, {}, {}], [{ k: "text", label: "A claim that must hold" }], "Add a claim");
  const pick = async () => {
    const c = await api.get(`/checks/${x.check}`), on = new Set();
    const list = c.findings.filter((f) => f.is_fact).sort((a, b) => (b.flags.includes("summary") - a.flags.includes("summary")) || a.n - b.n);
    const d = dialog("Take claims from the paper", h("div", { class: "choices" }, list.map((f) => h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (e.target.checked ? on.add(f.text) : on.delete(f.text)) }), h("span", { class: "doc" }, f.text)))), [button("Take these", { kind: "primary", onClick: async () => { await w.save(api.put(w.url, { claims: [...rows.rows().filter((r) => r.text), ...[...on].map((text) => ({ text }))].slice(0, 7) })); d.close(); } })]);
  };
  return h("section", { class: "paper pad stack", style: { maxWidth: "820px" } }, h("h2", {}, "Which claims must hold for your advice to stand?"), h("p", {}, "Three to seven. If one of them falls, the advice falls."), rows.box, h("div", { class: "row" }, button("Save", { kind: "primary", onClick: () => w.save(api.put(w.url, { claims: rows.rows() })) }), x.check ? button("Take them from the paper", { onClick: pick }) : null));
}

function predict(w) {
  const { x } = w, own = rowsEditor([{}, {}, {}], [{ k: "text", label: "An objection you expect" }], "Add an objection");
  const seal = async (rows) => { const got = await api.post(`${w.url}/seal`, { own: rows }); if (got.job) await api.job(got.job); await w.save(api.get(w.url), "Sealed."); };
  return h("section", { class: "stack", style: { maxWidth: "900px" } }, h("div", { class: "paper pad" }, h("p", { class: "label" }, "These claims must hold"), h("ol", { style: { paddingLeft: "1.3em", marginTop: "8px" } }, x.claims.map((c) => h("li", { class: "doc" }, c.text))), x.claims.length < 3 ? h("p", { style: { marginTop: "10px" } }, "Three are needed. ") : null, h("p", { style: { marginTop: "10px" } }, button("Change them", { kind: "small", onClick: async () => { x.claims = []; const keep = await api.get(w.url); const rows = rowsEditor(keep.claims, [{ k: "text", label: "A claim that must hold" }], "Add a claim"); const d = dialog("Claims that must hold", rows.box, [button("Save", { kind: "primary", onClick: async () => { await w.save(api.put(w.url, { claims: rows.rows() })); d.close(); } })]); d.addEventListener("close", () => { if (!w.x.claims.length) w.save(api.get(w.url)).catch(fail); }); } }))),
    h("div", { class: "two" }, h("div", { class: "paper pad stack" }, h("h2", {}, "Write them yourself"), h("p", {}, "What will people object to? One specific sentence each."), own.box, h("div", {}, button("Seal my predictions", { kind: "primary", onClick: () => { const rows = own.rows().filter((r) => r.text?.trim()); return rows.length ? seal(rows) : toast("Write at least one objection.", true); } }))),
      h("div", { class: "paper made-up pad stack" }, h("h2", {}, "Let a model predict"), h("p", {}, "It lists up to ten objections to your paper. They stay sealed, and you see them only after you have collected the real ones."), needModel(w.cf), h("div", {}, button("Predict and seal", { onClick: () => seal([]) })))),
    h("p", { class: "help" }, "Three cheap rivals go into the same envelope: a fixed checklist, one plain question to a model, and objections made for a different paper. If they do as well as the real prediction, the prediction was worth little."));
}

function collect(w) {
  const { x } = w, v = { author: "", text: "", about: "" }, inp = (k) => input({ oninput: (e) => { v[k] = e.target.value; } });
  return h("div", { class: "stack s3", style: { maxWidth: "940px" } }, h("section", { class: "paper envelope" }, h("div", {}, h("h2", {}, "Sealed"), h("p", {}, `${plural(x.predictions, "prediction")}, ${when(x.sealed_at)}. Nobody can read them now, you included.`), h("p", { class: "hash soft" }, spaced(x.seal))), button("Open and compare", { kind: "primary", disabled: !x.comments.length || null, onClick: () => w.save(api.post(`${w.url}/open`)) })),
    h("section", { class: "stack" }, h("h2", {}, `Real objections: ${x.comments.length}`), x.comments.length ? h("ul", { class: "register paper" }, x.comments.map((c) => h("li", { class: "plain" }, h("div", {}, h("b", {}, c.author), h("p", {}, c.text), c.about ? h("p", { class: "soft doc" }, `on “${c.about}”`) : null)))) : h("p", { class: "soft" }, "Send the paper to the people it is about and to those who will criticise it. Then enter what they say."),
      h("div", { class: "two" }, h("div", { class: "paper pad stack" }, h("h3", {}, "Enter one"), field("Who said it", inp("author")), field("What they said", area({ rows: 3, oninput: (e) => { v.text = e.target.value; } })), field("About which sentence", inp("about")), h("div", {}, button("Add", { onClick: () => w.save(api.post(`${w.url}/comments`, v)) }))),
        drop("Or drop a commented Word file", "Every comment in the margin becomes one entry", { accept: ".docx", onFiles: (f) => w.save(api.post(`${w.url}/word`, form(f, "file")), "Comments taken over.").catch(fail) }))));
}

function compare(w) {
  const { x } = w, left = x.comments.filter((c) => c.match === null && c.objection), c = left[0], total = x.comments.filter((k) => k.objection).length, on = new Set();
  const save = (body) => w.save(api.patch(`${w.url}/comments/${c.id}`, body));
  const first = x.suggest[c.id] || [], rows = [...x.predictions].sort((a, b) => first.includes(b.id) - first.includes(a.id));
  return h("section", { class: "stack", style: { maxWidth: "900px" } }, h("p", { class: "soft" }, `Objection ${total - left.length + 1} of ${total}. You see all predictions mixed. Where each one came from is shown at the end.`),
    h("div", { class: "paper pad" }, h("p", { class: "label" }, c.author), h("p", { class: "doc", style: { fontSize: "1.2rem" } }, c.text)), h("h2", {}, "Did a prediction say the same thing?"),
    h("div", { class: "row" }, button("None of them", { kind: "primary", onClick: () => (on.size ? toast("You selected predictions. Use the other button, or clear them.", true) : save({ match: [] })) }), button("The selected ones", { onClick: () => (on.size ? save({ match: [...on] }) : toast("Select at least one prediction.", true)) }), button("This is no objection", { kind: "quiet", onClick: () => save({ objection: false, match: [] }) })),
    h("div", { class: "choices" }, rows.map((p) => h("label", { class: "choice" }, h("input", { type: "checkbox", onchange: (e) => (e.target.checked ? on.add(p.id) : on.delete(p.id)) }), h("span", {}, p.text, first.includes(p.id) ? h("span", { class: "help" }, "Shares words with the objection") : null)))));
}

function report(w) {
  const { x } = w, r = x.report, claim = (c) => { const k = x.claims.findIndex((y) => y.id === c.claim); return k < 0 ? null : h("p", { class: "soft" }, `Hits claim ${k + 1}: ${x.claims[k].text}`); };
  const row = (c) => h("article", { class: "stack s2" }, h("p", {}, h("b", {}, c.author), `: ${c.text}`), claim(c), c.predicted?.length ? h("p", { class: "soft" }, `Predicted as: ${c.predicted.join(" ")}`) : null, answered(c), h("div", { class: "row tight" }, button(c.answer ? "Change the answer" : "Answer", { kind: `small${c.answer ? " quiet" : " primary"}`, onClick: () => { answerBox(w, c); } }), hitButton(w, c)));
  const most = Math.max(1, ...Object.values(r.arms).map((a) => a.foreseen), x.comments.length);
  return h("div", { class: "stack s3", style: { maxWidth: "980px" } }, x.seal_holds ? h("p", { class: "soft" }, `The envelope still fits its seal of ${when(x.sealed_at)}: nobody changed the predictions.`) : note("bad", "The predictions no longer fit the seal. Do not use this result."),
    h("section", { class: "stack" }, h("h2", {}, r.missed.length ? `You did not see ${plural(r.missed.length, "objection")} coming` : "You saw every objection coming"), r.missed.length ? h("div", { class: "paper sheet-list" }, r.missed.map(row)) : null),
    r.foreseen.length ? h("section", { class: "stack" }, h("h2", {}, `Foreseen: ${r.foreseen.length}`), h("div", { class: "paper sheet-list" }, r.foreseen.map(row))) : null,
    r.claims_hit.length ? h("section", { class: "paper pad" }, h("h2", {}, "Claims that did not survive"), h("ul", { style: { paddingLeft: "1.2em", marginTop: "8px" } }, r.claims_hit.map((id) => h("li", { class: "doc" }, x.claims.find((c) => c.id === id)?.text)))) : null,
    h("section", { class: "stack" }, h("h2", {}, "Was the prediction worth more than a cheap guess?"), h("div", { class: "paper pad scroll-x", tabindex: "0", role: "region", "aria-label": "Predictions compared" }, h("table", { class: "arms" }, h("thead", {}, h("tr", {}, ["Predictions from", "Foreseen", "Missed", "Never raised"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", {}, Object.entries(r.arms).filter(([, a]) => a.predicted).map(([k, a]) => h("tr", {}, h("th", { scope: "row" }, k === "avant" ? (x.model ? "This paper’s prediction" : "Your prediction") : a.label), h("td", {}, h("span", { class: "dots", "aria-hidden": "true" }, Array.from({ length: most }, (_, i) => h("i", { class: i < a.foreseen ? "on" : "" }))), ` ${a.foreseen}`), h("td", {}, a.missed), h("td", {}, a.invented)))))), h("p", { class: "help" }, r.note)),
    r.invented.length ? h("details", { class: "paper pad" }, h("summary", {}, `Expected, but nobody said it: ${r.invented.length}`), h("ul", { style: { paddingLeft: "1.2em" } }, r.invented.map((p) => h("li", {}, p.text)))) : null);
}
function hitButton(w, c) {
  return button("Which claim does it hit?", { kind: "small quiet", onClick: () => { const d = dialog("Which claim does it hit?", h("div", { class: "choices" }, [{ id: "", text: "None" }, ...w.x.claims].map((k) => h("button", { type: "button", class: "choice", onclick: async () => { d.close(); await w.save(api.patch(`${w.url}/comments/${c.id}`, { claim: k.id })).catch(fail); } }, k.text)))); } });
}
