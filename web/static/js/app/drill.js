// The practice file: planted mistakes, never in anyone's real work.
import { api, button, h, linkBtn, mount, plural, title, toast } from "./core.js";

export async function drill(view) {
  title("Practice file");
  const t = await api.get("/drill"), said = {};
  let i = 0;
  const box = h("div", {});
  mount(view, h("div", { class: "page" }, h("h1", {}, "Practice file"), h("p", { class: "lead" }, "Does the passage back the sentence? This is the question a reader has to answer in a draw. ", t.about), h("div", { style: { marginTop: "28px" } }, box)));
  const show = () => {
    const x = t.items[i], pick = (v) => { said[x.id] = v; i += 1; if (i < t.items.length) show(); else end().catch((e) => toast(e.message, true)); };
    mount(box, h("p", { class: "soft", role: "status" }, `Sentence ${i + 1} of ${t.items.length}`), h("div", { class: "pairing" }, h("article", { class: "paper pad" }, h("p", { class: "soft" }, "The report"), h("p", { class: "doc" }, x.text)), h("article", { class: "paper source pad" }, h("p", { class: "from" }, x.source), h("p", { class: "doc" }, x.passage))),
      h("div", { class: "row", style: { marginTop: "22px" } }, button("Backed", { kind: "big", onClick: () => { pick("backed"); } }), button("Not backed", { kind: "big", onClick: () => { pick("not_backed"); } }), i ? button("Back", { kind: "big quiet", onClick: () => { i -= 1; show(); } }) : null));
  };
  const end = async () => {
    const r = await api.post("/drill", { answers: said }), wrong = r.rows.filter((x) => !x.right);
    const row = (x) => h("article", { class: "stack s2" }, h("p", { class: "doc" }, x.text), h("p", { class: "doc soft" }, `The passage: ${x.passage}`), h("p", {}, h("b", {}, x.planted ? "Not backed. " : "Backed. "), x.why));
    mount(box, h("p", { class: "verdict-line" }, `You found ${r.caught} of ${r.planted} mistakes and raised ${r.wrong_alarms ? plural(r.wrong_alarms, "false alarm") : "no false alarm"}.`), h("div", { class: "row", style: { margin: "16px 0 30px" } }, button("Start again", { onClick: () => { i = 0; show(); } }), linkBtn("Open the sample check", "#/sample")), wrong.length ? h("section", { class: "stack" }, h("h2", {}, "Where you were wrong"), h("div", { class: "paper sheet-list" }, wrong.map(row))) : null, h("details", { style: { marginTop: "24px" } }, h("summary", {}, "All others"), h("div", { class: "paper sheet-list" }, r.rows.filter((x) => x.right).map(row))));
    view.scrollIntoView();
  };
  show();
}
