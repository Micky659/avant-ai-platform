// The release screen, the delivery, and what readers send back.
import { api, area, button, copy, drop, fail, field, form, go, h, input, linkBtn, mount, note, plural, status, tick, toast, when, withKey } from "./core.js";

const OUTCOME = { released: "Released", released_with_reservations: "Released with reservations" };
const fact = (name, ...body) => h("div", {}, h("dt", {}, name), h("dd", {}, body));
const spaced = (seal) => seal.replace(/^sha256:/, "").match(/.{1,4}/g).join(" ");

export async function release(w, body) {
  const s = await api.get(`/checks/${w.id}/release`), v = { name: "", role: "", organisation: "", read_full_report: false, sections_read: [], reservations: "" };
  const said = (id) => s.titles[id]?.text || id, list = (ids, reason) => h("ul", {}, ids.map((id) => h("li", {}, h("span", { class: "doc" }, said(id)), reason && s.titles[id]?.reason ? h("span", { class: "soft" }, ` Reason: ${s.titles[id].reason}`) : null)));
  const open = s.contradictions_open.length + s.look_open.length;
  const part = h("div", { class: "stack s2", hidden: true, style: { paddingLeft: "29px" } }, s.sections.map((x) => tick(x, false, (on) => { v.sections_read = on ? [...v.sections_read, x] : v.sections_read.filter((y) => y !== x); })));
  const read = (value, label) => h("label", { class: "checkline" }, h("input", { type: "radio", name: "read", onchange: () => { v.read_full_report = value; part.hidden = value; } }), h("span", {}, label));
  const reservations = area({ rows: 3, oninput: (e) => { v.reservations = e.target.value; } });
  const send = async (outcome) => {
    if (outcome !== "returned" && !v.read_full_report && !v.sections_read.length) return toast("Say what you read: the full report, or which sections.", true);
    if (outcome !== "released" && !v.reservations.trim()) { reservations.focus(); return toast(outcome === "returned" ? "Say what has to change." : "Write down the reservations.", true); }
    const out = await api.post(`/checks/${w.id}/release`, { ...v, sections_read: v.read_full_report ? [] : v.sections_read, outcome, file_sha256: s.report.sha256 });
    w.c = out;
    if (outcome === "returned") { toast("Returned to the author."); return w.draw(); }
    toast("Sealed.");
    if (w.owner) go(w.at("delivery")); else await w.draw();
  };
  const done = s.releases.find((r) => r.version === s.report.version);
  const canSeal = !s.blockers.length;
  mount(body, h("div", { class: "stack" },
    done ? note("plain", `${done.name} released this version on ${when(done.at)}. You can seal it again, for example with other reservations. `, w.owner ? h("a", { href: w.at("delivery") }, "Go to the delivery") : null) : null,
    h("section", { class: "paper slip" }, h("h2", {}, s.report.title), h("p", { class: "soft" }, `Version ${s.report.version}. ${plural(s.facts, "factual claim")}, ${plural(s.sources, "source")}.`),
      h("dl", { class: "facts" },
        fact("Still open", !open && !s.contradictions_kept.length ? "Nothing" : null, s.contradictions_open.length ? [status("source_says_otherwise", `${plural(s.contradictions_open.length, "contradiction")} without a decision`), list(s.contradictions_open)] : null, s.contradictions_kept.length ? [h("span", {}, `${plural(s.contradictions_kept.length, "contradiction")} kept by the author, with a reason`), list(s.contradictions_kept, true)] : null, s.look_open.length ? [status("worth_a_look", `${plural(s.look_open.length, "sentence")} worth a look, without a decision`), list(s.look_open)] : null),
        fact("Not checked", s.not_checked.length || s.sources_missing.length ? `${plural(s.not_checked.length, "claim")}${s.sources_missing.length ? `. ${plural(s.sources_missing.length, "source was", "sources were")} not supplied: ${s.sources_missing.join("; ")}` : ""}` : "Every claim was compared with the sources", h("span", { class: "soft" }, "Compared by software. “No problem found” does not mean that a sentence is right.")),
        fact("Changed since the check", s.changed ? [`${plural(s.changed, "sentence")}`, w.owner ? h("a", { href: w.at() }, "Check those now") : null] : s.fixed_unchecked.length ? [`${plural(s.fixed_unchecked.length, "correction")} not yet written into the file`, w.owner ? h("a", { href: w.at() }, "Finish them first") : null] : "Nothing"),
        s.returned.length ? fact("Returned before", s.returned.map((r) => h("div", {}, `Version ${r.version}, ${r.name}, ${when(r.at)}: ${r.what}`))) : null),
      s.blockers.length ? h("div", { class: "stack s2", style: { marginBottom: "22px" } }, s.blockers.map((b) => note("bad", b))) : null,
      h("form", { onsubmit: (e) => e.preventDefault() },
        h("fieldset", { class: "stack s2" }, h("legend", { class: "label", style: { marginBottom: "8px" } }, "I read"), read(true, "the full report"), read(false, "these sections"), part),
        h("div", { class: "three" }, field("Name", input({ autocomplete: "name", oninput: (e) => { v.name = e.target.value; } }), `In the record: ${s.identity}`), field("Role", input({ autocomplete: "organization-title", oninput: (e) => { v.role = e.target.value; } })), field("Organisation", input({ autocomplete: "organization", oninput: (e) => { v.organisation = e.target.value; } }))),
        field("Reservations, or what has to change", reservations, "Needed for the second and third button. The reader sees reservations."),
        h("div", { class: "row" }, button("Seal and release", { kind: "primary big", disabled: !canSeal || null, onClick: () => send("released") }), button("Release with reservations", { kind: "big", disabled: !canSeal || null, onClick: () => send("released_with_reservations") }), button("Return for changes", { kind: "big quiet", onClick: () => send("returned") })),
        h("p", { class: "help" }, "Sealing makes the claim record. It names you, what you read and what stayed open. A record can be demanded once there is a dispute, and from then on nothing may be deleted. ", h("a", { href: "/record" }, "What the record holds")))),
    w.owner ? aiUse(w) : null));
}

function aiUse(w) {
  const { c, id } = w, v = { ai_statement: c.ai_statement || "" }, sys = c.ai_systems.length ? c.ai_systems.map((x) => ({ ...x })) : [{ name: "", version: "", purpose: "" }], rows = h("div", { class: "stack s2" });
  const draw = () => mount(rows, sys.map((x, i) => h("div", { class: "three" }, ["name", "version", "purpose"].map((k) => input({ value: x[k] || "", placeholder: { name: "Name of the tool", version: "Version", purpose: "Used for" }[k], "aria-label": `Tool ${i + 1}: ${k}`, oninput: (e) => { x[k] = e.target.value; } })))));
  draw();
  return h("details", { class: "paper pad", style: { maxWidth: "860px" } }, h("summary", {}, "Say how AI was used in the report"), h("div", { class: "stack" }, h("p", { class: "soft" }, "Goes into the claim record. The check by Avant is listed there in any case."), field("Statement", area({ rows: 3, oninput: (e) => { v.ai_statement = e.target.value; } }, v.ai_statement)), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Tools"), rows, h("div", {}, button("One more", { kind: "small", ic: "plus", onClick: () => { sys.push({ name: "", version: "", purpose: "" }); draw(); } }))),
    h("div", {}, button("Save", { onClick: () => w.call(api.patch(`/checks/${id}`, { ...v, ai_systems: sys }), "Saved.") }))));
}

export function delivery(w, body) {
  const { c, id } = w, rel = c.releases.at(-1), file = (n) => withKey(`/api/checks/${id}/files/${n}`), shared = c.sources.filter((s) => s.supplied && s.share).length;
  const newer = c.report.version > rel.version;
  mount(body, h("div", { class: "stack s3", style: { maxWidth: "980px" } }, newer ? note("warn", `Version ${c.report.version} of the report is newer than the sealed version ${rel.version}. Seal it before you send it.`) : null,
    h("section", { class: "paper slip" }, h("h2", {}, `${OUTCOME[rel.outcome]}: version ${rel.version}`), h("p", { class: "soft" }, `${rel.name}${rel.role ? `, ${rel.role}` : ""}, ${when(rel.at)}. ${plural(rel.facts, "factual claim")}.`),
      h("div", { class: "stack", style: { marginTop: "20px" } }, h("div", {}, h("p", { class: "label" }, "Seal"), h("p", { class: "seal hash" }, spaced(rel.seal))), h("div", { class: "row" }, linkBtn("Download the delivery", file("delivery"), "primary big", { download: "" }), button("Copy the seal", { kind: "big", ic: "copy", onClick: () => copy(rel.seal, "Seal copied.") })),
        h("p", { class: "soft" }, `The delivery holds the report, the claim record, the same record as an Excel file and one page of instructions.${shared ? ` ${plural(shared, "source file")} go with it.` : " No source files go with it. You can change that under Sources."}`),
        h("p", {}, "Single files: ", h("a", { href: file("record"), download: "" }, "claim record"), ", ", h("a", { href: file("sheet"), download: "" }, "Excel file"), "."))),
    h("section", { class: "stack" }, h("h2", {}, "How to send it"), h("ol", { class: "stack s2", style: { paddingLeft: "1.3em", maxWidth: "70ch" } }, h("li", {}, "Send the delivery to the person who ordered the report. One seal belongs to one delivery."), h("li", {}, "Send the seal a second way, for example by phone or in the contract. Then nobody can swap the file and the record together."), h("li", {}, "Agree beforehand what happens after a draw. For a report that a public decision rests on, draw 20 sentences instead of 10."), h("li", {}, "The reader opens the ", h("a", { href: "/reader" }, "reader page"), ", or the copy in their own archive, and tests the report without you."))),
    h("section", { class: "stack" }, h("div", {}, h("h2", {}, "Results that readers sent back"), h("p", { class: "soft" }, "A result file is recomputed here. The draw follows from the seal and the reader’s random number, so nobody can choose the sentences afterwards.")),
      c.draws.map((x) => result(x)), drop("Drop a result file here", "The JSON file from the reader page", { accept: ".json", cls: "slim", onFiles: (f) => w.call(api.post(`/checks/${id}/draws`, form(f, "file")), "Recomputed.").catch(fail) })),
    c.releases.length > 1 ? h("section", { class: "stack s2" }, h("h2", {}, "Earlier seals"), h("ul", { style: { paddingLeft: "1.2em" } }, c.releases.slice(0, -1).reverse().map((r) => h("li", {}, `Version ${r.version}, ${OUTCOME[r.outcome].toLowerCase()} by ${r.name}, ${when(r.at)}. `, h("span", { class: "hash" }, `${r.seal.slice(0, 16)}…`))))) : null));
}
function result(x) {
  return h("article", { class: "paper pad stack s2" }, h("h3", {}, x.reader ? `${x.reader}, ${when(x.at)}` : `Without a name, ${when(x.at)}`), x.ok ? [h("p", {}, x.sentence || "Only sentences that the reader chose, so there is no result for the whole report."), x.next ? h("p", { class: "label" }, x.next) : null] : note("bad", `This file does not add up. ${x.issues.join(" ")}`),
    x.misses.length ? h("div", {}, h("p", { class: "label" }, "Not backed, according to the reader"), h("ul", { style: { paddingLeft: "1.2em" } }, x.misses.map((m) => h("li", {}, h("span", { class: "doc" }, m.text), h("span", { class: "soft" }, ` (${m.where})`), m.note ? h("p", {}, m.note) : null)))) : null, x.comment ? h("p", {}, `Comment: ${x.comment}`) : null);
}
