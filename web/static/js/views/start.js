// Describe: the goal, the sources (uploads, links, sample set) and the model mode.
import { h, mount, icon, toast, button, fmt, loading } from "../ui.js";
import { api, config, ApiError } from "../api.js";
import { settings, openSettings } from "../settings.js";
import { ctx, go } from "../app.js";

const EXAMPLES = [
  { label: "Policy decision with a stakeholder council",
    goal: "Should Lindenfeld make its shared e-scooter scheme permanent? Weigh the evidence on safety, climate, fairness and operator economics, and simulate how industry, researchers, the city and civil society would judge the options: permanent licence with stricter rules; ban; extend the pilot.",
    sample: true },
  { label: "Foresight: themes, signals and scenarios",
    goal: "Map the themes and actors around shared micromobility in Lindenfeld, find weak or bridging signals in the knowledge graph, and sketch contrasting scenarios for 2035.",
    sample: true },
  { label: "Grounded literature brief",
    goal: "Summarise what the sources say about e-scooter injury risks and which safety measures work, with every claim cited.",
    sample: true },
  { label: "Compare options against criteria (MAMCA)",
    goal: "Compare the options for regulating shared e-scooters (permanent licence; ban; extend the pilot) against effectiveness, cost, fairness and feasibility criteria, as weighted by different stakeholder groups.",
    sample: true },
];

const HOW = [
  ["Describe", "State your goal and add files or links (or the sample set)."],
  ["Plan", "A planner agent picks the pipeline, methods, tools and a council if useful. A critic and a policy engine check it."],
  ["Edit & approve", "Change any step, method, parameter, tool, role or guardrail. Nothing runs until you approve."],
  ["Run with gates", "Prewritten functions and templated agents run. You review the evidence and release the report."],
  ["Inspect & download", "Cited report, evidence, knowledge graph, council matrix, scenarios and a full trace."],
];

export async function startView(view, pid) {
  mount(view, loading());
  const cfg = await config();
  const L = cfg.limits;
  let project = null;
  if (pid) {
    try { project = await api.get(`/api/projects/${pid}`); } catch (e) {
      toast(e.message, "bad");
      return go("#/");
    }
    ctx.set({ project: pid });
  }
  let recent = [];
  try { recent = await api.get("/api/projects"); } catch { /* ignore */ }

  const goal = h("textarea", { class: "textarea", id: "goal", maxlength: "4000",
    placeholder: "What do you want to find out or decide? Mention options, stakeholders, a time horizon or relations you care about; the planner uses all of it." },
  project?.goal || "");
  const sourceList = h("div", { class: "source-list" });
  const fileInput = h("input", { type: "file", multiple: true, hidden: true, accept: ".pdf,.docx,.txt,.md,.html,.htm,.csv,.json" });
  const urlInput = h("input", { class: "input", placeholder: "https://example.org/report  (press Enter)", type: "url" });
  const errorsBox = h("div", { class: "col", style: { gap: "6px", marginTop: "8px" } });

  async function ensureProject() {
    const g = goal.value.trim();
    if (g.length < 15) throw new ApiError(400, "Describe your goal in at least a sentence first.");
    if (!project) {
      project = await api.post("/api/projects", { goal: g });
      ctx.set({ project: project.id, plan: null, spec: null, run: null, runDone: false });
      history.replaceState(null, "", `#/project/${project.id}`);
    } else if (project.goal !== g) {
      project = await api.put(`/api/projects/${project.id}`, { goal: g });
    }
    return project;
  }

  function showErrors(errs) {
    errorsBox.replaceChildren(...(errs || []).map((e) => h("div", { class: "note warning" }, icon("alert"), e)));
  }

  function drawSources() {
    const srcs = project?.sources || [];
    const bytes = srcs.reduce((a, s) => a + (s.meta?.bytes || 0), 0);
    sourceList.replaceChildren(
      ...srcs.map((s) => h("div", { class: "source" },
        icon(s.kind === "url" ? "link" : "file"),
        h("span", { class: "name", title: s.name }, s.meta?.title && s.kind !== "url" ? s.meta.title : s.name),
        s.kind === "sample" ? h("span", { class: "chip accent" }, "sample") : null,
        s.kind === "url" ? h("span", { class: "chip" }, "fetched at run time") : h("span", { class: "tiny muted nowrap" }, `${fmt.num(Math.round(s.chars / 6))} words`),
        h("button", { class: "btn ghost sm", "aria-label": `Remove ${s.name}`, onclick: async () => {
          project = await api.del(`/api/projects/${project.id}/sources/${s.id}`);
          drawSources();
        } }, icon("trash", 14)))),
    );
    if (!srcs.length) sourceList.append(h("div", { class: "tiny muted" }, "No sources yet."));
    usage.textContent = `${srcs.filter((s) => s.kind !== "url").length}/${L.max_files} files · ${(bytes / 1048576).toFixed(1)}/${L.max_total_mb} MB · ${srcs.filter((s) => s.kind === "url").length}/${L.max_urls} links`;
  }

  async function uploadFiles(files) {
    if (!files.length) return;
    try {
      await ensureProject();
      const form = new FormData();
      [...files].forEach((f) => form.append("files", f));
      drop.classList.add("over");
      const res = await api.upload(`/api/projects/${project.id}/files`, form);
      project = res;
      showErrors(res.errors);
      drawSources();
    } catch (e) { toast(e.message, "bad"); } finally { drop.classList.remove("over"); }
  }

  async function addUrl() {
    const u = urlInput.value.trim();
    if (!u) return;
    try {
      await ensureProject();
      const res = await api.post(`/api/projects/${project.id}/urls`, { urls: [u] });
      project = res;
      showErrors(res.errors);
      if (!res.errors?.length) urlInput.value = "";
      drawSources();
    } catch (e) { toast(e.message, "bad"); }
  }
  urlInput.addEventListener("keydown", (e) => e.key === "Enter" && addUrl());

  async function loadSample() {
    try {
      await ensureProject();
      project = await api.post(`/api/projects/${project.id}/sample`);
      drawSources();
      toast("Loaded 5 short synthetic documents about a fictional city's e-scooter pilot.", "ok");
    } catch (e) { toast(e.message, "bad"); }
  }

  const drop = h("div", { class: "drop", tabindex: "0", role: "button", "aria-label": "Upload files",
    onclick: () => fileInput.click(), onkeydown: (e) => (e.key === "Enter" || e.key === " ") && fileInput.click() },
  icon("upload", 26),
  h("div", { style: { fontWeight: 650, marginTop: "6px" } }, "Drop files here or click to upload"),
  h("div", { class: "tiny muted" }, `PDF, DOCX, HTML, Markdown, CSV, JSON or text · up to ${L.max_file_mb} MB each`));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); uploadFiles(e.dataTransfer.files); });
  fileInput.addEventListener("change", () => uploadFiles(fileInput.files));
  const usage = h("span", { class: "tiny muted" });

  const planBtn = button("Create plan", { kind: "primary", size: "lg", icon: "spark", onClick: makePlan });

  async function makePlan() {
    try {
      await ensureProject();
      if (!project.sources?.length) {
        toast("Add at least one file or link, or load the sample set, so agents have evidence to cite.", "bad");
        return;
      }
      planBtn.busy(true, "Planning…");
      const stages = ["Reading your goal and sources", "Planner is designing the pipeline", "Policy engine is checking the plan", "Critic is reviewing the plan"];
      const list = h("ol", {}, stages.map((s) => h("li", {}, s)));
      mount(view, h("div", { class: "planning" }, h("div", { class: "orb" }), h("h2", {}, "Designing your pipeline"),
        h("p", { class: "muted" }, settings.get().mode === "simulation" ? "Simulation mode: the planner runs on rules, not a model." : "The planner agent is working. This usually takes 10–60 seconds."),
        list));
      const mark = (i) => [...list.children].forEach((li, k) => { li.className = k < i ? "ok" : k === i ? "on" : ""; });
      mark(1);
      const { job } = await api.post(`/api/projects/${project.id}/plan`);
      const plan = await api.job(job, (p) => {
        if (/critic/i.test(p || "")) mark(3);
        else if (/planner/i.test(p || "")) mark(1);
      });
      ctx.set({ plan: plan.id, spec: null, run: null, runDone: false });
      go(`#/plan/${plan.id}`);
    } catch (e) {
      toast(e.message, "bad");
      startView(view, project?.id);
    }
  }

  const modeCard = h("div", { class: "card tight", style: { marginTop: "14px" } });
  const drawMode = () => {
    const s = settings.get();
    const modeLabel = settings.label(s);
    modeCard.replaceChildren(h("div", { class: "row between" },
      h("div", {}, h("div", { class: "label" }, "Model"),
        h("div", { class: "small" }, s.mode === "simulation"
          ? "Simulation: free, no key, extractive stand-in for every agent."
          : s.mode === "demo" ? `Demo key · ${cfg.demo.plans_left} plan(s) and ${cfg.demo.runs_left} run(s) left today`
            : `${modeLabel.text}${s.model ? " · " + s.model : ""}`)),
      button("Change", { size: "sm", icon: "key", onClick: async () => openSettings(await config(true)) })));
  };
  drawMode();
  const off = settings.onChange(drawMode);

  mount(view,
    h("section", { class: "hero" },
      h("div", {},
        h("h1", {}, "Plan, approve and run ", h("em", {}, "grounded"), " agent pipelines"),
        h("p", { class: "lede" }, "Describe what you want to find out. A planner agent designs the pipeline: which methods to use (late chunking, hybrid retrieval, a knowledge graph), which tools each agent may call, and whether to convene a stakeholder council. You edit and approve every part. Then agents run it with citations, guardrails and human gates."),
        h("div", { class: "card goal-box", style: { marginTop: "18px" } },
          h("label", { class: "label", for: "goal" }, "Your goal"),
          h("div", { style: { marginTop: "6px" } }, goal),
          h("div", { class: "section-title", style: { marginTop: "12px" } }, "Try an example"),
          h("div", { class: "examples" }, EXAMPLES.map((ex) => h("button", { class: "example", type: "button", onclick: async () => {
            goal.value = ex.goal;
            if (ex.sample && !(project?.sources || []).some((x) => x.kind === "sample")) await loadSample();
          } }, ex.label))),
        ),
        modeCard,
      ),
      h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h3", {}, icon("doc"), "Sources"), usage),
        drop, fileInput,
        h("div", { class: "row", style: { marginTop: "12px" } }, urlInput, button("Add link", { onClick: addUrl, icon: "link" })),
        h("div", { class: "tiny muted", style: { marginTop: "4px" } }, `Links are fetched during the run (up to ${L.max_pages_per_url} same-site pages each). Private and internal addresses are blocked.`),
        errorsBox,
        sourceList,
        h("div", { class: "row between", style: { marginTop: "12px" } },
          button("Load sample set", { size: "sm", icon: "file", onClick: loadSample, title: "Five short synthetic documents about a fictional city's e-scooter pilot" }),
          h("span", { class: "tiny muted" }, `Projects are deleted after ${L.project_ttl_hours} h`)),
        h("div", { class: "hr" }),
        planBtn,
      ),
    ),
    h("section", { class: "how" }, HOW.map(([t, d], i) => h("div", { class: "card" }, h("div", { class: "num" }, i + 1), h("h3", {}, t), h("p", {}, d)))),
    recent.length ? h("section", { class: "recent" }, h("div", { class: "section-title" }, "Your recent projects"),
      recent.slice(0, 6).map((p) => h("div", { class: "recent-item", role: "link", tabindex: "0", onclick: () => go(`#/project/${p.id}`) },
        icon("doc"), h("span", { class: "grow", style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, p.goal),
        h("span", { class: "tiny muted nowrap" }, fmt.ago(p.created))))) : null,
  );
  drawSources();

  if (project?.plans?.length) {
    const last = project.plans[project.plans.length - 1];
    planBtn.parentElement.insertBefore(h("div", { class: "note info", style: { marginBottom: "10px" } }, icon("info"),
      h("div", { class: "grow" }, `This project already has plan v${last.version}. `,
        h("a", { href: `#/plan/${last.id}` }, "Open it"), " or create a new one from the current goal and sources.")), planBtn);
  }
  goal.focus();
  return off;
}
