// Look for sources in open indexes. A person picks; nothing is added on its own.
import { api, button, fail, h, icon, input, loading, mount, note, num, plural, toast } from "./core.js";

const KIND = { paper: "Paper", preprint: "Preprint, not peer reviewed", report: "Report" };
const kept = new Map();   // results per project, so that a redraw or a step back does not search again

export function finder(cf, p, { onAdded, auto }) {
  const url = `/projects/${p.id}`, q = input({ type: "search", placeholder: "Your own search words", "aria-label": "Your own search words" });
  const box = h("div", { class: "stack", "aria-live": "polite" }), picked = new Set();
  const mine = () => new Set(p.sources.map((s) => s.name));
  const room = () => cf.limits.max_files - p.sources.filter((s) => s.kind !== "url").length;
  let busy = false;

  async function search(query = "") {
    if (busy) return;
    busy = true;
    const says = h("span", {}, "Searching");
    mount(box, h("p", { class: "loading slim", role: "status" }, h("span", { class: "spin", "aria-hidden": "true" }), says));
    try {
      const { job } = await api.post(`${url}/find`, { query });
      kept.set(p.id, await api.job(job, (t) => { says.textContent = t || "Searching"; }));
      picked.clear();
      const worth = (f) => (f.fits === "yes" || (!f.fits && f.close) ? 2 : f.fits === "partly" ? 1 : 0) * (f.file ? 2 : f.abstract ? 1 : 0);
      for (const f of kept.get(p.id).results.filter((f) => !f.retracted && worth(f) > 1).sort((a, b) => worth(b) - worth(a)).slice(0, Math.min(5, room()))) picked.add(f.title);
      results();
    } catch (e) { mount(box); fail(e); } finally { busy = false; }
  }

  function results() {
    const got = kept.get(p.id), have = mine();
    if (!got) return mount(box);
    const add = button("", { kind: "primary", onClick: async () => {
      const { job } = await api.post(`${url}/found`, { items: got.results.filter((f) => picked.has(f.title)) });
      const { errors } = await api.job(job);
      if (errors.length) toast(errors.join(" "), true);
      picked.clear();
      await onAdded();
    } });
    const tell = () => { add.textContent = picked.size ? `Read ${plural(picked.size, "source")} into the report` : "Pick a source"; add.disabled = !picked.size; };
    const row = (f) => {
      const used = have.has(f.title.slice(0, 120));
      const tickbox = h("input", { type: "checkbox", checked: picked.has(f.title) || used, disabled: used, "aria-label": f.title, onchange: (e) => { if (e.target.checked && picked.size >= room()) { e.target.checked = false; return toast(`There is room for ${plural(room(), "more source", "more sources")}.`, true); } e.target.checked ? picked.add(f.title) : picked.delete(f.title); tell(); } });
      return h("li", { class: used ? "used" : "" }, tickbox, h("div", {}, h("a", { class: "name", href: f.url, target: "_blank", rel: "noopener noreferrer" }, f.title),
        h("p", { class: "from" }, [f.publisher, f.year, KIND[f.kind], f.cited ? `cited ${f.cited === 1 ? "once" : `${num(f.cited)} times`}` : ""].filter(Boolean).join(", "), ". ", used ? "Already in your list." : f.file ? "Has an open copy." : f.abstract ? "Probably only the abstract can be read." : "Only the title is open."),
        f.retracted ? h("p", { class: "st otherwise" }, icon("warn", 16), h("span", {}, "This paper was retracted.")) : null,
        f.why ? h("p", { class: "why" }, h("b", {}, { yes: "Fits. ", partly: "Fits in part. ", no: "Does not fit. " }[f.fits]), f.why) : null,
        f.abstract ? h("details", {}, h("summary", {}, "Abstract"), h("p", { class: "doc" }, f.abstract)) : null));
    };
    tell();
    const good = got.results.filter((f) => f.fits !== "no"), off = got.results.filter((f) => f.fits === "no"), FIRST = 8;
    const rest = good.length > FIRST ? h("details", { class: "more" }, h("summary", {}, `Show ${plural(good.length - FIRST, "more")}`.replace("mores", "more")), h("ul", { class: "found" }, good.slice(FIRST).map(row))) : null;
    mount(box, got.results.length ? [h("p", { class: "from" }, `Searched ${got.asked.join(", ")} for: ${got.queries.join("; ")}.`), got.silent.length ? note("warn", `${got.silent.join(" and ")} did not answer, so this list may be too short.`) : null,
      got.results.some((f) => f.fits) ? h("p", { class: "from" }, "A model read the titles and abstracts. Its reasons are a hint. You decide.") : null,
      h("ul", { class: "found" }, good.slice(0, FIRST).map(row)), rest, off.length ? h("details", { class: "more" }, h("summary", {}, `Set aside as not fitting: ${off.length}`), h("ul", { class: "found" }, off.map(row))) : null, h("div", { class: "stick" }, add, h("p", { class: "from" }, `Room for ${room()} more.`))] : note("plain", "Nothing fitting was found. Try other words, or add your own documents."));
  }

  results();
  if (auto && !kept.has(p.id)) search();
  return h("section", { class: "paper source pad stack" }, h("div", {}, h("h2", {}, "Find sources"), h("p", { class: "from" }, "Open indexes of research and policy reports. You pick what the report may use.")),
    h("div", { class: "row tight" }, button("Search for my question", { onClick: () => search() })),
    h("form", { class: "row tight nowrap", onsubmit: (e) => { e.preventDefault(); if (q.value.trim().length > 2) search(q.value.trim()); } }, q, h("button", { class: "btn", type: "submit" }, "Search")), box);
}
