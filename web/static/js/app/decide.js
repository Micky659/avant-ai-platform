// Tools for the people who decide. This file holds the register, what all tools share, votes, published positions and challenge rounds.
import { KIND, api, area, button, confirmBox, copy, dialog, drop, fail, field, form, go, h, input, menu, mount, needModel, note, passage, plural, select, shape, title, toast, when } from "./core.js";
import { options } from "./options.js";
import { envelope } from "./envelope.js";

export const TOOLS = {
  options: { name: "Options", one: "comparison", lead: "Compare options with the parties they affect. Each party enters its own weights and scores with a reason. You see where each one stands and what would change its mind. Parties are never averaged.", make: "Compare options" },
  vote: { name: "Votes", one: "vote", lead: "Fix the rule, then send each member a personal link. The result is names and counts.", make: "Prepare a vote" },
  envelope: { name: "Sealed envelopes", one: "envelope", lead: "Write down the objections you expect to a paper and seal them. Collect the real ones. Then compare, and learn what you did not see coming.", make: "Prepare an envelope" },
  positions: { name: "Published positions", one: "collection", lead: "What has each organisation really published on your question? Quoted word for word and linked. Where nothing is found, it says so and nobody guesses.", make: "Collect positions" },
  challenge: { name: "Challenge rounds", one: "round", lead: "Invite people to challenge single sentences of a sealed report. Every challenge gets an answer with a name before the round can close.", make: "Prepare a round" },
};

export async function list(view, cf, kind) {
  const t = TOOLS[kind];
  if (!t) throw new Error("There is no such tool.");
  title(t.name);
  const rows = await api.get(`/decide/${kind}`);
  const example = async () => { const x = await api.post(`/decide/${kind}/example`); go(`#/decide/${kind}/${x.id}`); };
  mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, t.name), h("p", { class: "lead" }, t.lead)), h("div", { class: "row" }, button("Open an example", { onClick: example }), button(t.make, { kind: "primary", onClick: () => make(kind) }))),
    rows.length ? h("ul", { class: "register paper" }, rows.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/decide/${kind}/${r.id}` }, r.title), h("p", { class: "soft" }, `Last change ${when(r.updated)}.`)))))
      : h("div", { class: "paper empty" }, h("h2", {}, `No ${t.one} yet`), h("p", {}, "The example is filled in with an invented case, so you see the result before you type anything."), button("Open the example", { kind: "primary", onClick: example }))));
}

async function make(kind) {
  const v = { title: "", check: "" }, checks = ["envelope", "challenge"].includes(kind) ? await api.get("/checks") : [];
  const usable = checks.filter((c) => kind === "envelope" || c.status === "released");
  const d = dialog(TOOLS[kind].make, h("div", { class: "stack" }, field("Title", input({ oninput: (e) => { v.title = e.target.value; } })),
    ["envelope", "challenge"].includes(kind) ? field(kind === "envelope" ? "The paper" : "The sealed report", select([["", "Not in Avant, I enter the sentences myself"], ...usable.map((c) => [c.id, c.title])], "", (x) => { v.check = x; }), kind === "challenge" ? "Only released reports are listed." : null) : null),
  [button("Create", { kind: "primary", onClick: async () => { const x = await api.post(`/decide/${kind}`, v); d.close(); go(`#/decide/${kind}/${x.id}`); } })], "narrow");
}

/* `w.save(promise)` stores the new state and draws again. */
export async function item(view, cf, kind, id) {
  const w = { view, cf, kind, id, url: `/decide/${kind}/${id}`, x: await api.get(`/decide/${kind}/${id}`), tab: null, dead: false };
  w.owner = w.x.role === "owner";
  w.save = async (p, said) => { const next = await p; if (next?.id && next.kind) w.x = next; if (said) toast(said); draw(); return next; };
  const page = { options, vote, envelope, positions, challenge }[kind];
  function draw() {
    if (w.dead) return;
    title(w.x.title);
    const body = h("div", {});
    mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, w.x.title), w.x.question ? h("p", { class: "lead" }, w.x.question) : null, w.x.example ? h("p", { style: { marginTop: "8px" } }, h("span", { class: "tag made-up" }, "An invented example")) : null),
      w.owner ? h("div", { class: "row" }, menu("More", [{ label: "Rename", onClick: rename }, { label: w.x.hold ? "End the legal hold" : "Put on legal hold", help: w.x.hold ? "It can be deleted again" : "Nothing is deleted while a dispute is open", onClick: () => w.save(api.put(w.url, { hold: !w.x.hold })) },
        { label: "Delete", kind: "danger", off: w.x.hold, onClick: async () => { if (await confirmBox("Delete this?", "All entries and answers are deleted. This cannot be undone.", "Delete", "danger")) { await api.del(w.url); go(`#/decide/${kind}`); } } }])) : null), body));
    page(w, body);
  }
  function rename() {
    const t = input({ value: w.x.title }), d = dialog("Rename", field("Title", t), [button("Save", { kind: "primary", onClick: async () => { await w.save(api.put(w.url, { title: t.value })); d.close(); } })], "narrow");
  }
  w.draw = draw;
  draw();
  return () => { w.dead = true; };
}

/* A small table that a person edits. */
export function rowsEditor(rows, cols, addLabel) {
  const data = rows.map((r) => ({ ...r })), box = h("div", { class: "stack s2" });
  if (!data.length) data.push({}, {});
  const draw = (focus) => {
    mount(box, data.map((r, i) => h("div", { class: "edit-row", style: { gridTemplateColumns: `${cols.map((c) => c.w || "1fr").join(" ")} 40px` } }, cols.map((c) => input({ value: r[c.k] ?? "", type: c.type || "text", step: "any", placeholder: c.label, "aria-label": `${c.label}, row ${i + 1}`, oninput: (e) => { r[c.k] = c.type === "number" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value; } })),
      button("", { kind: "quiet small", ic: "x", "aria-label": `Remove row ${i + 1}`, onClick: () => { data.splice(i, 1); draw(); } }))), h("div", {}, button(addLabel, { kind: "small", ic: "plus", onClick: () => { data.push({}); draw(true); } })));
    if (focus) box.querySelectorAll(".edit-row")[data.length - 1]?.querySelector("input").focus();
  };
  draw();
  return { box, rows: () => data };
}
export async function seatLink(w, seat, name) {
  const { key } = await api.post(`${w.url}/invite/${seat}`), url = `${location.origin}/app#/decide/${w.kind}/${w.id}?k=${key}`;
  const d = dialog(`Link for ${name}`, h("div", { class: "stack" }, h("p", {}, "Send it yourself. Avant contacts nobody. Whoever has the link acts as this person."), field("Link", input({ value: url, readonly: true, onfocus: (e) => e.target.select() }))), [button("Copy link", { kind: "primary", ic: "copy", onClick: async () => { await copy(url, "Link copied."); d.close(); } })]);
}
export const setupBox = (heading, open, ...body) => h("details", { class: "paper pad", open }, h("summary", {}, heading), h("div", { class: "stack" }, body));

/* ---------------------------------------------------------------------- vote */
function vote(w, body) {
  const { x } = w, t = x.tally, me = x.seat, names = Object.entries(x.answers);
  const ballot = (seat) => {
    const old = x.votes[seat]; let pick = old?.answer || "";
    const why = area({ rows: 3 }, old?.reason || "");
    return h("div", { class: "stack" }, h("div", { class: "choices", role: "radiogroup", "aria-label": "Your vote" }, names.map(([k, l]) => h("label", { class: "choice" }, h("input", { type: "radio", name: `v${seat}`, checked: pick === k, onchange: () => { pick = k; } }), h("b", {}, l)))), field("Reason", why, "Needed for “Yes, with changes” and “No”."),
      h("div", {}, button("Cast the vote", { kind: "primary", onClick: () => (pick ? w.save(api.post(`${w.url}/votes`, { seat, answer: pick, reason: why.value }), "Vote recorded.") : toast("Choose an answer.", true)) })));
  };
  if (me) {
    const seat = x.seats.find((s) => s.id === me);
    return mount(body, h("div", { class: "paper pad stack", style: { maxWidth: "640px" } }, h("p", {}, `You vote as ${seat.name}${seat.role ? `, ${seat.role}` : ""}. Rule: ${t.rule || "not fixed yet"}.`), t.decided !== null && t.line ? h("p", { class: "label" }, t.line) : null, x.votes[me] ? note("plain", "Your vote is in. You can change it while the round is open. You see the others when enough people have voted.") : null, ballot(me)));
  }
  const seats = rowsEditor(x.seats, [{ k: "name", label: "Name" }, { k: "role", label: "Role" }], "Add a member"), q = area({ rows: 2 }, x.question);
  let rule = x.rule;
  const begun = Object.keys(x.votes).length > 0;
  mount(body, h("div", { class: "stack s3" }, x.seats.length && x.rule ? h("section", { class: "paper pad" }, h("p", { class: "verdict-line" }, t.line), h("p", { class: "soft" }, `Rule: ${t.rule}. ${t.note}`),
    h("div", { class: "columns" }, names.map(([k, l]) => h("div", {}, h("h2", { class: "h3" }, `${l}: ${t.names[k].length}`), h("ul", {}, t.names[k].map((n) => { const s = x.seats.find((y) => y.name === n), v = x.votes[s.id]; return h("li", {}, h("b", {}, n), s.role ? h("span", { class: "soft" }, `, ${s.role}`) : null, v.reason ? h("p", {}, v.reason) : null, v.from !== "guest link" ? h("p", { class: "help" }, "Entered by the owner") : null); }))))),
    t.missing.length ? h("p", { class: "soft", style: { marginTop: "14px" } }, `No answer yet: ${t.missing.join(", ")}.`) : null) : null,
  x.seats.length && x.rule ? h("section", { class: "stack s2" }, h("h2", {}, "Members"), h("ul", { class: "register paper" }, x.seats.map((s) => h("li", { class: "plain" }, h("div", {}, h("b", {}, s.name), h("p", { class: "soft" }, s.role || "Member")), h("div", { class: "row tight" }, button("Link", { kind: "small", ic: "link", onClick: () => seatLink(w, s.id, s.name) }), button("Enter a vote", { kind: "small", onClick: () => { dialog(`Vote of ${s.name}`, ballot(s.id)); } })))))) : null,
  setupBox("Question, rule and members", !x.seats.length || !x.rule, begun ? note("plain", "Voting has begun, so the rule and the members are fixed.") : null, field("Question", q), begun ? null : h("fieldset", {}, h("legend", { class: "label" }, "Rule"), h("div", { class: "choices rules" }, Object.entries(x.rules).map(([k, l]) => h("label", { class: "choice" }, h("input", { type: "radio", name: "rule", checked: rule === k, onchange: () => { rule = k; } }), h("b", {}, l))))),
    begun ? null : h("div", { class: "stack s2" }, h("p", { class: "label" }, "Members"), seats.box), h("div", {}, button("Save", { kind: "primary", onClick: () => w.save(api.put(w.url, { question: q.value, ...(begun ? {} : { rule, seats: seats.rows() }) }), "Saved.") })))));
}

/* ----------------------------------------------------------------- positions */
const STANCE = { for: "For it", against: "Against it", "with conditions": "With conditions", unclear: "Unclear" };
function positions(w, body) {
  const { x, cf } = w, q = area({ rows: 2 }, x.question), opts = rowsEditor(x.options, [{ k: "name", label: "Option" }], "Add an option"), who = rowsEditor(x.actors, [{ k: "name", label: "Organisation or group" }], "Add one");
  const open = async (s, quote) => { const t = await api.get(`${w.url}/sources/${s.id}/text`); const el = h("div", { class: "paper source doc", style: { padding: "30px 36px" } }, t.blocks.map((b) => { const i = quote ? b.text.indexOf(quote) : -1; return b.kind === "heading" ? h("h3", { style: { margin: "1.1em 0 .3em" } }, b.text) : i < 0 ? h("p", {}, b.text) : h("div", { id: "hit" }, passage({ text: b.text, sentence: quote, at: Array.from(b.text.slice(0, i)).length, marks: [] })); })); dialog(t.title, el, s.link ? [h("a", { class: "btn", href: s.link, target: "_blank", rel: "noopener noreferrer" }, "Open where it was published")] : [], "wide"); el.querySelector("#hit")?.scrollIntoView({ block: "center" }); };
  const find = async (a) => { const got = await api.post(`${w.url}/find`, { who: a.id }); if (got.job) await api.job(got.job); await w.save(api.get(w.url)); };
  const addDoc = (a) => { const link = input({ placeholder: "https://…" }); const d = dialog(`A document by ${a.name}`, h("div", { class: "stack" }, h("p", {}, "Only what the organisation has published itself: a statement, a letter, a page on its own site."), field("Link", link), h("div", {}, button("Fetch the link", { kind: "primary", onClick: async () => { await w.save(api.post(`${w.url}/links`, { who: a.id, url: link.value })); d.close(); } })), cf.uploads === "sample" ? null : drop("Or drop the file here", "PDF, Word or text", { accept: ".pdf,.docx,.md,.txt,.html", cls: "slim blue", onFiles: async (f) => { try { await w.save(api.post(`${w.url}/files/${a.id}`, form(f, "file"))); d.close(); } catch (e) { fail(e); } } }))); };
  mount(body, h("div", { class: "stack s3" }, x.actors.length ? h("div", { class: "stack" }, x.actors.map((a) => {
    const docs = x.sources.filter((s) => s.who === a.id), f = x.found[a.id];
    return h("section", { class: "paper pad stack" }, h("div", { class: "row", style: { justifyContent: "space-between" } }, h("h2", {}, a.name), h("div", { class: "row tight" }, button("Add a document", { kind: "small", ic: "plus", onClick: () => { addDoc(a); } }), button(f ? "Look again" : "Look for statements", { kind: `small${f ? "" : " primary"}`, onClick: () => find(a) }))),
      f && f.statements.length ? h("div", { class: "quotes" }, f.statements.map((s) => h("blockquote", { class: "paper source src" }, h("p", { class: "tag" }, STANCE[s.stance]), h("p", { class: "doc", style: { margin: "9px 0" } }, `“${s.quote}”`), s.about ? h("p", { class: "from", style: { margin: 0 } }, `On: ${s.about}`) : null, h("p", {}, h("button", { type: "button", class: "linklike", onclick: () => open(x.sources.find((y) => y.id === s.source), s.quote).catch(fail) }, `${x.sources.find((y) => y.id === s.source)?.title || "Document"}${s.page ? `, page ${s.page}` : ""}`)))))
        : f ? h("p", { class: "silent" }, x.silent) : h("p", { class: "soft" }, docs.length ? "Not searched yet." : "No document yet."),
      docs.length ? h("details", {}, h("summary", {}, plural(docs.length, "document")), h("ul", { class: "stack s2", style: { paddingLeft: "1.1em" } }, docs.map((s) => h("li", {}, h("button", { type: "button", class: "linklike", onclick: () => open(s).catch(fail) }, s.title), " ", button("Remove", { kind: "quiet small", onClick: () => w.save(api.del(`${w.url}/sources/${s.id}`)) }))))) : null);
  }), h("p", { class: "help" }, "A model looks for the statements. Code drops every quotation that is not in the document word for word."), needModel(cf)) : null,
  setupBox("Question, options and organisations", !x.actors.length, field("Question", q), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Options, if there are any"), opts.box), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Organisations and groups"), who.box), h("div", {}, button("Save", { kind: "primary", onClick: () => w.save(api.put(w.url, { question: q.value, options: opts.rows(), actors: who.rows() }), "Saved.") })))));
}

/* ----------------------------------------------------------------- challenge */
const ANSWER = { accepted: "Accepted", rebutted: "Rebutted", open: "Left open" };
export function answerBox(w, c, done) {
  let pick = c.answer || "accepted";
  const why = area({ rows: 3 }, c.reason), by = input({ value: c.by || sessionStorage.getItem("avant.name") || "", autocomplete: "name" });
  const d = dialog("Answer", h("div", { class: "stack" }, h("p", { class: "doc" }, c.text), h("div", { class: "choices", role: "radiogroup", "aria-label": "Answer" }, Object.entries(ANSWER).map(([k, l]) => h("label", { class: "choice" }, h("input", { type: "radio", name: "ans", checked: pick === k, onchange: () => { pick = k; } }), h("b", {}, l)))), field("Reason", why, "Needed unless you accept."), field("Your name", by)),
    [button("Save the answer", { kind: "primary", onClick: async () => { sessionStorage.setItem("avant.name", by.value); await w.save(api.patch(`${w.url}/comments/${c.id}`, { answer: pick, reason: why.value, by: by.value })); d.close(); done?.(); } })]);
}
export const answered = (c) => (c.answer ? h("p", {}, h("b", {}, `${ANSWER[c.answer]}`), `, ${c.by}${c.reason ? `: ${c.reason}` : ""}`) : h("p", { class: "st look" }, shape(KIND.worth_a_look), "No answer yet"));

function challenge(w, body) {
  const { x, owner } = w, me = x.seats.find((s) => s.id === x.seat), closed = x.closed;
  const write = (claim) => { const v = { author: "", link: "" }, t = area({ rows: 4 }); const d = dialog("Challenge this sentence", h("div", { class: "stack" }, h("p", { class: "doc" }, claim.text), field("What is wrong with it?", t), field("Link to a source, if you have one", input({ oninput: (e) => { v.link = e.target.value; } })), owner ? field("Who says this?", input({ oninput: (e) => { v.author = e.target.value; } })) : null), [button("Send the challenge", { kind: "primary", onClick: async () => { await w.save(api.post(`${w.url}/comments`, { ...v, claim: claim.id, text: t.value })); d.close(); } })]); };
  const waiting = x.comments.filter((c) => !c.answer).length, seats = rowsEditor(x.seats, [{ k: "name", label: "Name" }, { k: "role", label: "Role or organisation" }], "Add a person"), closes = input({ type: "date", value: x.closes }), claims = rowsEditor(x.claims, [{ k: "text", label: "Sentence" }], "Add a sentence");
  const hit = x.claims.filter((c) => x.comments.some((y) => y.claim === c.id)), rest = x.claims.filter((c) => !hit.includes(c));
  mount(body, h("div", { class: "stack s3" }, me ? h("p", {}, `You take part as ${me.name}. ${x.closes ? `The round closes on ${x.closes}. ` : ""}You see your own challenges and the answers to them.`) : null,
    closed ? h("section", { class: "paper slip" }, h("h2", {}, "This round is closed"), h("p", { class: "soft" }, `${when(closed.at)}. ${plural(x.comments.length, "challenge")}, all answered.`), h("p", { class: "seal hash", style: { marginTop: "14px" } }, closed.seal.match(/.{1,4}/g).join(" "))) : owner && x.claims.length ? h("section", { class: "paper pad row", style: { justifyContent: "space-between" } }, h("p", {}, x.comments.length ? `${plural(x.comments.length, "challenge")}, ${waiting ? `${waiting} without an answer` : "all answered"}.` : "No challenge yet."), button("Close and seal the round", { kind: "primary", disabled: waiting > 0 || !x.comments.length || null, onClick: () => w.save(api.post(`${w.url}/close`), "Closed and sealed.") })) : null,
    hit.map((c) => h("section", { class: "paper pad stack" }, h("p", { class: "doc quote-top" }, c.text), x.comments.filter((y) => y.claim === c.id).map((y) => h("div", { class: "exchange" }, h("div", {}, h("b", {}, y.author), h("p", {}, y.text), y.link ? h("a", { href: y.link, target: "_blank", rel: "noopener noreferrer" }, "Source given") : null), h("div", { class: "reply" }, answered(y), owner && !closed ? button(y.answer ? "Change the answer" : "Answer", { kind: `small${y.answer ? " quiet" : " primary"}`, onClick: () => { answerBox(w, y); } }) : null))), closed ? null : h("div", {}, button("Challenge it too", { kind: "small quiet", onClick: () => { write(c); } })))),
    rest.length ? h("section", { class: "stack s2" }, h("h2", {}, hit.length ? "Not challenged" : "Sentences"), h("ul", { class: "register paper" }, rest.map((c) => h("li", { class: "plain" }, h("div", {}, h("p", { class: "doc" }, c.text), c.where ? h("p", { class: "soft" }, c.where) : null), closed ? null : button("Challenge", { kind: "small", "aria-label": `Challenge: ${c.text.slice(0, 60)}`, onClick: () => { write(c); } }))))) : null,
    owner && x.seats.length && !closed ? h("section", { class: "stack s2" }, h("h2", {}, "People invited"), h("ul", { class: "register paper" }, x.seats.map((s) => h("li", { class: "plain" }, h("div", {}, h("b", {}, s.name), h("p", { class: "soft" }, s.role)), button("Link", { kind: "small", ic: "link", onClick: () => seatLink(w, s.id, s.name) }))))) : null,
    owner && !closed ? setupBox("People, closing date and sentences", !x.seats.length || !x.claims.length, h("div", { class: "stack s2" }, h("p", { class: "label" }, "People"), seats.box), field("The round closes on", closes, null, "short"), x.check ? h("p", { class: "soft" }, "The sentences come from the sealed report.") : h("div", { class: "stack s2" }, h("p", { class: "label" }, "Sentences"), claims.box), h("div", {}, button("Save", { kind: "primary", onClick: () => w.save(api.put(w.url, { seats: seats.rows(), closes: closes.value, ...(x.check ? {} : { claims: claims.rows() }) }), "Saved.") }))) : null));
}
