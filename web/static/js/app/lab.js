// Building a report: the question, its sources, then a plan, a run and a draft that goes on to the checker.
import { ApiError, api, area, button, confirmBox, drop, fail, field, form, go, h, input, linkBtn, menu, mount, needModel, note, num, path, title, toast, when } from "./core.js";
import { finder } from "./finder.js";

const GOALS = [
  ["Policy options", "Should Lindenfeld make its shared e-scooter scheme permanent? Weigh the evidence on safety, climate, fairness and the economics of operators for three options: a permanent licence with stricter rules, a ban, a second pilot.", true],
  ["Themes and scenarios", "Map the themes around shared e-scooters in Lindenfeld, show how they connect in a knowledge graph, and sketch four scenarios for 2035.", true],
  ["Literature brief", "What does recent research say about heat pumps in old, poorly insulated houses: running costs, comfort and what goes wrong? Name where studies disagree."],
  ["What works", "Which measures have reduced food waste in school canteens, by how much, and how strong is the evidence for each?"],
];
export async function lab(view, cf, a, b, query) {
  if (!a) return home(view, cf);
  if (a === "new") {   // from the front page
    const goal = sessionStorage.getItem("avant.goal") || "";
    sessionStorage.removeItem("avant.goal");
    if (!goal) return home(view, cf);
    const p = await api.post("/projects", { goal });
    return location.replace(`#/build/project/${p.id}?find=1`);
  }
  if (a === "project") return project(view, cf, b, query);
  if (a === "plan") return (await import("./lab-plan.js")).plan(view, cf, b);
  if (a === "spec") return (await import("./lab-plan.js")).spec(view, cf, b);
  if (a === "run") return (await import("./lab-run.js")).run(view, cf, b);
  throw new ApiError(404, "This address does not lead anywhere.");
}

async function home(view, cf) {
  title("Build a report");
  const rows = await api.get("/projects"), goal = area({ rows: 5, maxlength: 4000 });
  const start = async () => { const p = await api.post("/projects", { goal: goal.value }); go(`#/build/project/${p.id}?find=1`); };
  const example = async (text, sample) => { const p = await api.post("/projects", { goal: text }); if (sample) await api.post(`/projects/${p.id}/sample`); go(`#/build/project/${p.id}${sample ? "" : "?find=1"}`); };
  mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Build a report"), h("p", { class: "lead" }, "Say what you want to find out. Avant proposes sources and a plan with a reason for each step. You change what you like. Nothing is written before you approve."))),
    h("div", { class: "two wide-left" }, h("section", { class: "paper pad stack" }, field("What do you want to find out?", goal, "Name the options, the place and the time span if there are any."), h("div", {}, button("Find sources and plan", { kind: "primary", onClick: start }))),
      h("section", { class: "stack s2" }, h("h2", {}, "Read a finished one"), h("p", {}, "A real model built it from start to end. You can open each step, each model call and the mistakes it made."), h("div", {}, linkBtn("Open the recorded run", "#/build/run/recorded")))),
    h("section", { class: "stack s2 after" }, h("h2", {}, "Or start from an example"), h("ul", { class: "register paper" }, GOALS.map(([name, text, sample]) => h("li", { class: "plain" }, h("div", {}, h("b", {}, name), h("p", { class: "soft" }, text), h("p", { class: "help" }, sample ? "Uses five documents about an invented city." : "Looks for real research.")), button("Use", { kind: "small", "aria-label": `Use: ${name}`, onClick: () => example(text, sample) }))))),
    rows.length ? h("section", { class: "stack s2 after" }, h("h2", {}, "Your reports"), h("ul", { class: "register paper" }, rows.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/build/project/${r.id}` }, r.goal.length > 130 ? `${r.goal.slice(0, 130)}…` : r.goal), h("p", { class: "soft" }, when(r.created))), h("span", { class: "soft" }, r.run ? runState(r.run) : ""))))) : null));
}

const RUN = { queued: "Waiting to start", running: "Working", awaiting_approval: "Waits for a person", done: "Released", failed: "Failed", rejected: "Returned", cancelled: "Stopped", interrupted: "Interrupted" };
export const runState = (s) => RUN[s] || s;

async function project(view, cf, id, query) {
  let p = await api.get(`/projects/${id}`), dead = false;
  const url = `/projects/${id}`, sampleOnly = cf.uploads === "sample", sampled = () => p.sources.some((s) => s.kind === "sample");
  const auto = query?.get("find") === "1" && !p.sources.length;
  if (query?.get("find")) history.replaceState(null, "", `#/build/project/${id}`);
  title("Question and sources");
  const take = (next) => { p = next; draw(); for (const e of next.errors || []) toast(e, true); };
  function draw() {
    if (dead) return;
    const goal = area({ rows: 4, maxlength: 4000 }, p.goal), link = input({ type: "url", placeholder: "https://…" }), says = h("p", { class: "soft", role: "status" });
    const make = async () => {
      if (!p.sources.length) throw Object.assign(new Error("Add at least one source first. The report may use nothing else."), { status: 400 });
      if (goal.value.trim() !== p.goal) p = await api.put(url, { goal: goal.value });
      const { job } = await api.post(`${url}/plan`), made = await api.job(job, (t) => { says.textContent = t; });
      go(`#/build/plan/${made.id}`);
    };
    const about = (s) => (s.kind === "url" ? "Fetched when the run starts" : [s.meta?.publisher, s.meta?.year, s.meta?.part ? (s.meta.part === "abstract only" ? "abstract only" : "full text") : "", `${num(s.chars)} characters`].filter(Boolean).join(", "));
    const addLink = async (e) => { e.preventDefault(); if (link.value.trim()) try { take(await api.post(`${url}/urls`, { urls: [link.value.trim()] })); } catch (x) { fail(x); } };
    const thin = p.sources.length > 0 && p.sources.every((s) => s.meta?.part === "abstract only");
    mount(view, h("div", { class: "page wide" }, path("ask", { plan: p.plans[0] ? `#/build/plan/${p.plans[0].id}` : null, build: p.runs[0] ? `#/build/run/${p.runs[0].id}` : null }),
      h("div", { class: "head" }, h("div", {}, h("h1", {}, "Question and sources")), menu("More", [{ label: "Delete this report", kind: "danger", onClick: async () => { if (await confirmBox("Delete this report?", "Its sources, plans and runs are deleted. This cannot be undone.", "Delete", "danger")) { await api.del(url); go("#/build"); } } }])),
      h("div", { class: "two" }, h("div", { class: "stack" }, h("section", { class: "paper pad stack" }, field("The question", goal),
        h("div", { class: "stack s2" }, h("h2", {}, `Sources: ${p.sources.length}`), p.sources.length ? h("ul", { class: "sources" }, p.sources.map((s) => h("li", {}, h("div", {}, h("b", {}, s.meta?.url ? h("a", { href: s.meta.url, target: "_blank", rel: "noopener noreferrer" }, s.meta.title || s.name) : s.meta?.title || s.name), h("p", { class: "from" }, about(s), ".")), button("Remove", { kind: "quiet small", "aria-label": `Remove ${s.meta?.title || s.name}`, onClick: async () => { take(await api.del(`${url}/sources/${s.id}`)); } })))) : h("p", { class: "soft" }, "None yet. The report may only use what you put here.")),
        thin ? note("warn", "You have abstracts only. The report can then say what studies conclude, and little about how they got there.") : null, needModel(cf),
        h("div", { class: "row" }, button(p.plans.length ? "Write a new plan" : "Write the plan", { kind: "primary", onClick: make }), says), h("p", { class: "help" }, "Planning takes a few model calls. Nothing else runs before you approve the plan.")),
        p.runs.length || p.plans.length ? h("section", { class: "stack s2" }, h("h2", {}, "So far"), h("ul", { class: "register paper" }, p.runs.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/build/run/${r.id}` }, `Run: ${runState(r.status).toLowerCase()}`), h("p", { class: "soft" }, when(r.created))))), p.plans.map((x) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/build/plan/${x.id}` }, `Plan, version ${x.version}`), h("p", { class: "soft" }, x.status === "approved" ? "Approved" : "Draft")))))) : null),
      h("div", { class: "stack" }, sampled() ? null : finder(cf, p, { auto, onAdded: async () => take(await api.get(url)) }),
        h("section", { class: "paper pad stack" }, h("h2", {}, sampleOnly ? "The sample documents" : "Your own documents"), sampleOnly ? h("p", { class: "from" }, "This server takes no files from visitors. ", h("a", { href: cf.repo_url }, "Install Avant"), " to use your own.") : [drop("Add files", "PDF, Word, text, HTML or CSV", { accept: ".pdf,.docx,.md,.txt,.html,.csv", multiple: true, cls: "slim", onFiles: async (f) => { try { take(await api.post(`${url}/files`, form(f))); } catch (e) { fail(e); } } }), h("form", { onsubmit: addLink }, h("div", { class: "row tight nowrap" }, field("Or a link", link), h("button", { class: "btn", type: "submit" }, "Add"))),
          h("p", { class: "help" }, `Parts of your documents go to the language model you chose. Files are deleted ${cf.keep_hours ? `after ${cf.keep_hours} hours without use` : "when you delete them"}.`)],
          sampled() ? null : h("div", {}, button("Use the five sample documents", { kind: "quiet", onClick: async () => { take(await api.post(`${url}/sample`)); } })))))));
  }
  draw();
  return () => { dead = true; };
}
