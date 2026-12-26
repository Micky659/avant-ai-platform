// The Lab: describe a question, get a plan, change it, approve it, run it. Experimental, and apart from the checker.
import { ApiError, api, area, button, confirmBox, drop, fail, field, form, go, h, input, linkBtn, mount, needModel, num, title, toast, when } from "./core.js";

const GOALS = [
  ["Policy options", "Should Lindenfeld make its shared e-scooter scheme permanent? Weigh the evidence on safety, climate, fairness and the economics of operators for three options: a permanent licence with stricter rules, a ban, a second pilot."],
  ["Themes and scenarios", "Map the themes around shared e-scooters in Lindenfeld, show how they connect in a knowledge graph, and sketch four scenarios for 2035."],
  ["Short evidence brief", "What do the sources say about injuries with e-scooters, and which safety measures work? Every sentence needs its source."],
];
export async function lab(view, cf, a, b) {
  if (!a) return home(view, cf);
  if (a === "project") return project(view, cf, b);
  if (a === "plan") return (await import("./lab-plan.js")).plan(view, cf, b);
  if (a === "spec") return (await import("./lab-plan.js")).spec(view, cf, b);
  if (a === "run") return (await import("./lab-run.js")).run(view, cf, b);
  throw new ApiError(404, "This address does not lead anywhere.");
}
export const beta = () => h("span", { class: "tag beta" }, "Experiment");

async function home(view, cf) {
  title("Research pipelines");
  const rows = await api.get("/projects"), goal = area({ rows: 5, maxlength: 4000 });
  const start = async () => { const p = await api.post("/projects", { goal: goal.value }); go(`#/lab/project/${p.id}`); };
  mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Research pipelines"), h("p", { class: "lead" }, "Say what you want to find out. A planner proposes the steps, methods and tools. You change what you like, and the main run starts only after you approve the plan. ", beta()))),
    h("div", { class: "two" }, h("section", { class: "paper pad stack" }, field("What do you want to find out?", goal, "Name the options, the place and the time span if there are any."), h("div", {}, button("Continue to the sources", { kind: "primary", onClick: start }))),
      h("section", { class: "stack s2" }, h("h2", {}, "Or read a finished run"), h("div", { class: "paper pad stack s2" }, h("p", {}, "A real model wrote it from start to end. It is shown as it came out, with its mistakes."), h("div", {}, linkBtn("Open the recorded run", "#/lab/run/recorded"))),
        h("h2", { style: { marginTop: "16px" } }, "Or start from a question"), h("ul", { class: "register paper" }, GOALS.map(([name, text]) => h("li", { class: "plain" }, h("div", {}, h("b", {}, name), h("p", { class: "soft" }, text)), button("Use", { kind: "small", "aria-label": `Use: ${name}`, onClick: async () => { const p = await api.post("/projects", { goal: text }); await api.post(`/projects/${p.id}/sample`); go(`#/lab/project/${p.id}`); } })))))),
    rows.length ? h("section", { class: "stack s2", style: { marginTop: "34px" } }, h("h2", {}, "Your pipelines"), h("ul", { class: "register paper" }, rows.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/lab/project/${r.id}` }, r.goal.length > 130 ? `${r.goal.slice(0, 130)}…` : r.goal), h("p", { class: "soft" }, when(r.created))))))) : null));
}

const RUN = { queued: "Waiting to start", running: "Working", awaiting_approval: "Waits for a person", done: "Released", failed: "Failed", rejected: "Returned", cancelled: "Stopped", interrupted: "Interrupted" };
export const runState = (s) => RUN[s] || s;

async function project(view, cf, id) {
  let p = await api.get(`/projects/${id}`), dead = false;
  const url = `/projects/${id}`, sampleOnly = cf.uploads === "sample";
  title("Sources and plan");
  const take = (next) => { p = next; draw(); for (const e of next.errors || []) toast(e, true); };
  function draw() {
    if (dead) return;
    const goal = area({ rows: 4, maxlength: 4000 }, p.goal), link = input({ type: "url", placeholder: "https://…" }), says = h("p", { class: "soft", role: "status" });
    const make = async () => {
      if (goal.value.trim() !== p.goal) p = await api.put(url, { goal: goal.value });
      const { job } = await api.post(`${url}/plan`), made = await api.job(job, (t) => { says.textContent = t; });
      go(`#/lab/plan/${made.id}`);
    };
    const addLink = async () => { if (link.value.trim()) take(await api.post(`${url}/urls`, { urls: [link.value.trim()] })); };
    mount(view, h("div", { class: "page" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Question and sources")), button("Delete this pipeline", { kind: "danger", onClick: async () => { if (await confirmBox("Delete this pipeline?", "Its sources, plans and runs are deleted. This cannot be undone.", "Delete", "danger")) { await api.del(url); go("#/lab"); } } })),
      h("div", { class: "two" }, h("section", { class: "paper pad stack" }, field("The question", goal), needModel(cf), h("div", { class: "row" }, button(p.plans.length ? "Write a new plan" : "Write the plan", { kind: "primary", onClick: make }), says), h("p", { class: "help" }, "Planning itself uses a few model calls. Nothing else runs before you approve.")),
        h("section", { class: "paper source pad stack" }, h("h2", {}, "Sources"), p.sources.length ? h("ul", { class: "sources" }, p.sources.map((s) => h("li", {}, h("div", {}, h("b", {}, s.meta?.title || s.name), h("p", { class: "from" }, s.kind === "url" ? "Fetched when the run starts" : `${num(s.chars)} characters`)), button("Remove", { kind: "quiet small", "aria-label": `Remove ${s.meta?.title || s.name}`, onClick: async () => { take(await api.del(`${url}/sources/${s.id}`)); } })))) : h("p", {}, "None yet. A run needs at least one."),
          p.sources.some((s) => s.kind === "sample") ? null : h("div", {}, button("Use the five sample documents", { onClick: async () => { take(await api.post(`${url}/sample`)); } })),
          sampleOnly ? h("p", { class: "from" }, "This public site works with the sample documents only. ", h("a", { href: cf.repo_url }, "Install Avant"), " to use your own.") : [drop("Add files", "PDF, Word, text, HTML or CSV", { accept: ".pdf,.docx,.md,.txt,.html,.csv", multiple: true, cls: "slim blue", onFiles: async (f) => { try { take(await api.post(`${url}/files`, form(f))); } catch (e) { fail(e); } } }), h("div", { class: "row tight nowrap" }, field("Or a link", link), button("Add", { onClick: addLink }))])),
      p.runs.length || p.plans.length ? h("div", { class: "two", style: { marginTop: "30px" } }, p.runs.length ? h("section", { class: "stack s2" }, h("h2", {}, "Runs"), h("ul", { class: "register paper" }, p.runs.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/lab/run/${r.id}` }, runState(r.status)), h("p", { class: "soft" }, when(r.created))))))) : null,
        p.plans.length ? h("section", { class: "stack s2" }, h("h2", {}, "Plans"), h("ul", { class: "register paper" }, p.plans.map((x) => h("li", {}, h("div", {}, h("a", { class: "name", href: `#/lab/plan/${x.id}` }, `Version ${x.version}`), h("p", { class: "soft" }, x.status === "approved" ? "Approved" : "Draft")))))) : null) : null));
  }
  draw();
  return () => { dead = true; };
}
