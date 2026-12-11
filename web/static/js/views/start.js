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
  ["Describe", "Write the goal in plain words. Add files, links, or the sample set."],
  ["Plan", "The planner proposes steps, methods, tools and a council. A policy engine and a critic check it."],
  ["Shape & approve", "Swap methods, tune parameters, revoke tools, edit roles. Nothing runs until you approve."],
  ["Run with gates", "Prewritten functions and templated agents run. You vet the evidence and release the report."],
  ["Inspect & export", "Cited report, evidence, knowledge graph, council, scenarios and the full trace."],
];

const FEATURES = [
  ["spark", "Planner agent", "Reads your goal and sources, then proposes the whole pipeline: steps, methods, tool permissions, model effort, and a council if one helps. Every choice carries its reason.", ["structured output", "schema-checked"]],
  ["edit", "Plan studio", "An interactive pipeline graph. Click a step to swap its method, tune parameters, grant or revoke tools, or ask the planner to revise in plain words. Every save is a new version.", ["versioned", "editable"]],
  ["shield", "Policy engine & critic", "Fixed rules repair unsafe or wasteful plans on every save. A critic agent reviews coverage, cost and risk before you approve.", ["deterministic", "LLM review"]],
  ["upload", "Ingestion & crawling", "Upload PDF, DOCX, HTML, Markdown, CSV or JSON, or give links. Same-site crawling with private and internal addresses blocked.", ["pypdf", "BeautifulSoup"]],
  ["doc", "Chunking, four ways", "Fixed windows, sentence-aware, semantic breakpoints, or late chunking, where each chunk is embedded with its whole document as context.", ["late chunking", "semantic"]],
  ["eye", "Hybrid retrieval", "Keyword (BM25) and dense vector search fused with Reciprocal Rank Fusion. Evidence gets stable source ids that every agent must cite.", ["BM25", "RRF", "embeddings"]],
  ["graph", "Knowledge graph", "Term and entity co-occurrence graph with Louvain communities, PageRank, bridge terms and LLM-typed relations. Explore it interactively.", ["NetworkX", "Louvain", "PageRank"]],
  ["users", "Stakeholder council", "Agents argue as industry, research, policy or civil society. Four protocols: independent positions with a chair, structured debate, Delphi rounds, or MAMCA scoring.", ["Delphi", "MAMCA", "debate"]],
  ["flag", "Foresight & scenarios", "Themes, drivers and a 2×2 scenario grid on the two drivers with the highest importance × uncertainty, plus a wildcard.", ["drivers", "2×2 grid"]],
  ["lock", "Guardrails", "Sources are fenced and screened for prompt injection, a locked guardrail block rides on every prompt, secrets are redacted, and calls, tokens and time are capped.", ["injection quarantine", "budgets"]],
  ["check", "Citations & verification", "Every claim cites a source. Each sentence is checked against its passages; unsupported claims are struck, with an optional LLM judge.", ["sentence-level", "LLM judge"]],
  ["gate", "Human gates & full trace", "You approve the evidence and release the report. Every prompt, response, tool call and guardrail event is logged and downloadable.", ["human-in-the-loop", "audit trail"]],
];

const PRINCIPLES = [
  ["Plan before you spend", "Agents start only after you have seen and approved the full plan: methods, tools, budgets and roles. Changing your mind costs nothing."],
  ["Every claim has a source", "Agents can cite only passages in the evidence pack. Claims without support are flagged or removed before you read them."],
  ["A person holds the keys", "Two human gates sit inside every run. Your API keys stay in your browser tab and are never stored on the server."],
];

const STACK = ["Python 3.12", "FastAPI", "Pydantic", "SQLite (WAL)", "Anthropic Claude", "OpenAI-compatible APIs", "NetworkX", "Louvain", "PageRank",
  "BM25", "Reciprocal Rank Fusion", "Late chunking", "Cytoscape.js", "Vanilla ES modules", "Docker", "pytest"];

// Hero illustration: a plan sheet with lanes, a gate and an approval stamp. Static markup written here, no user data.
const HERO_ART = `<svg class="hero-art" viewBox="0 0 520 430" role="img" aria-label="Illustration of a planned agent pipeline with a human approval gate">
  <defs><pattern id="g" width="20" height="20" patternUnits="userSpaceOnUse"><path d="M20 0H0V20" fill="none" stroke="#E2DBCD" stroke-width="1"/></pattern></defs>
  <rect x="8" y="8" width="504" height="414" rx="18" fill="#FFFDF8" stroke="#D3CBBC"/>
  <rect x="9" y="52" width="502" height="369" fill="url(#g)"/>
  <path d="M9 52H511" stroke="#D3CBBC"/>
  <circle cx="32" cy="30" r="5" fill="#E0572B"/><circle cx="48" cy="30" r="5" fill="#D08A1E"/><circle cx="64" cy="30" r="5" fill="#0F766E"/>
  <text x="88" y="35" font-family="IBM Plex Mono, monospace" font-size="12" fill="#66726D">plan v3 · 11 steps · council: delphi</text>
  <g font-family="IBM Plex Mono, monospace" font-size="10" fill="#66726D" letter-spacing="1.5">
    <text x="30" y="90">DATA</text><text x="30" y="170">RETRIEVE</text><text x="30" y="235">GATE</text><text x="30" y="313">ANALYSE</text><text x="30" y="388">REPORT</text>
  </g>
  <g fill="none" stroke-width="2.2" stroke-linecap="round">
    <path class="flow" d="M196 100C196 130 236 130 236 150" stroke="#C8431A"/>
    <path class="flow" d="M300 100C300 130 260 130 260 150" stroke="#C8431A"/>
    <path class="flow" d="M248 182V214" stroke="#C8431A"/>
    <path class="flow" d="M226 246C200 270 170 270 170 292" stroke="#0F766E"/>
    <path class="flow" d="M270 246C300 270 340 270 340 292" stroke="#0F766E"/>
    <path class="flow" d="M170 326C170 350 230 352 240 368" stroke="#D08A1E"/>
    <path class="flow" d="M340 326C340 350 270 352 258 368" stroke="#D08A1E"/>
  </g>
  <g font-family="IBM Plex Sans, sans-serif" font-size="12.5" font-weight="600" fill="#16201D">
    <rect x="140" y="70" width="112" height="32" rx="9" fill="#FFFDF8" stroke="#2F6F8F" stroke-width="2"/><text x="158" y="91">Ingest files</text>
    <rect x="262" y="70" width="112" height="32" rx="9" fill="#FFFDF8" stroke="#2F6F8F" stroke-width="2"/><text x="281" y="91">Crawl links</text>
    <rect x="176" y="150" width="144" height="32" rx="9" fill="#FFFDF8" stroke="#0F766E" stroke-width="2"/><text x="192" y="171">Late chunk + RRF</text>
    <rect x="174" y="214" width="148" height="34" rx="9" fill="#FBF1DC" stroke="#D08A1E" stroke-width="3" stroke-dasharray="1 0"/><text x="190" y="236">◆ Evidence gate</text>
    <rect x="104" y="292" width="132" height="34" rx="9" fill="#FFFDF8" stroke="#5B8C3A" stroke-width="2"/><text x="120" y="314">Knowledge graph</text>
    <rect x="274" y="292" width="132" height="34" rx="9" fill="#FFFDF8" stroke="#8E3B6A" stroke-width="2"/><text x="292" y="314">Delphi council</text>
    <rect x="182" y="368" width="134" height="32" rx="9" fill="#16201D"/><text x="197" y="389" fill="#F4F1EA">Cited report [S4]</text>
  </g>
  <g transform="translate(424 214) rotate(-9)"><g class="stamp">
    <rect x="-58" y="-24" width="116" height="48" rx="8" fill="none" stroke="#C8431A" stroke-width="2.5"/>
    <text x="0" y="-3" text-anchor="middle" font-family="IBM Plex Mono, monospace" font-size="12" font-weight="600" fill="#C8431A" letter-spacing="2">APPROVED</text>
    <text x="0" y="13" text-anchor="middle" font-family="IBM Plex Mono, monospace" font-size="9.5" fill="#C8431A" letter-spacing="1.5">BY A HUMAN</text>
  </g></g>
</svg>`;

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

  const composer = h("section", { class: "composer", id: "start" },
    h("div", { class: "sec-head" }, h("span", { class: "kicker" }, project ? "Your project" : "01 — Start"),
      h("h2", {}, project ? "Goal and sources" : "Describe what you want to find out")),
    h("div", { class: "composer-grid" },
      h("div", {},
        h("div", { class: "card goal-box" },
          h("label", { class: "label", for: "goal" }, "Your goal"),
          h("div", { style: { marginTop: "6px" } }, goal),
          h("div", { class: "section-title", style: { marginTop: "14px" } }, "Or start from an example"),
          h("div", { class: "examples" }, EXAMPLES.map((ex) => h("button", { class: "example", type: "button", onclick: () => useExample(ex) }, ex.label))),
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
  );

  async function useExample(ex) {
    goal.value = ex.goal;
    if (ex.sample && !(project?.sources || []).some((x) => x.kind === "sample")) await loadSample();
  }

  const recentBlock = recent.length ? h("section", { class: "recent" }, h("div", { class: "section-title" }, "Your recent projects"),
    recent.slice(0, 6).map((p) => h("div", { class: "recent-item", role: "link", tabindex: "0", onclick: () => go(`#/project/${p.id}`) },
      icon("doc"), h("span", { class: "grow", style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, p.goal),
      h("span", { class: "tiny muted nowrap" }, fmt.ago(p.created))))) : null;

  if (project) {
    mount(view, composer, recentBlock);
  } else {
    const toStart = () => document.getElementById("start")?.scrollIntoView({ behavior: "smooth", block: "start" });
    mount(view,
      h("section", { class: "landing-hero" },
        h("div", { class: "hero-copy" },
          h("div", { class: "eyebrow" }, h("span", { class: "pulse" }), "Agentic research workbench · open source"),
          h("h1", {}, "Agent pipelines you plan, approve and ", h("em", {}, "audit"), "."),
          h("p", { class: "lede" }, "Avant turns a research question into a working multi-agent pipeline. A planner designs it, you shape and approve it, and agents run it over your own documents and links, with a citation on every claim, guardrails on every prompt and a person at every gate."),
          h("div", { class: "cta-row" },
            button("Start a project", { kind: "primary", size: "lg", icon: "spark", onClick: () => { toStart(); setTimeout(() => goal.focus(), 400); } }),
            button("Try the sample: no key needed", { size: "lg", icon: "play", onClick: async () => { await useExample(EXAMPLES[0]); toStart(); } })),
          h("ul", { class: "trust" },
            h("li", {}, icon("check", 14), "Free simulation mode"),
            h("li", {}, icon("key", 14), "Bring your own key, kept in your browser"),
            h("li", {}, icon("doc", 14), "MIT licensed")),
        ),
        h("div", { class: "hero-visual", html: HERO_ART }),
      ),
      h("section", { class: "facts" },
        [["16", "prewritten pipeline functions"], ["4", "chunking methods"], ["4", "council protocols"], ["2", "human gates in every run"], ["3", "model backends: Claude, OpenAI-compatible, simulation"]]
          .map(([n, t]) => h("div", { class: "fact" }, h("b", {}, n), h("span", {}, t)))),
      composer,
      h("section", { class: "block" },
        h("div", { class: "sec-head" }, h("span", { class: "kicker" }, "02 — Inside"), h("h2", {}, "Everything a careful analyst would do, run by agents you supervise")),
        h("div", { class: "features" }, FEATURES.map(([ic, t, d, tags], i) => h("article", { class: "feature", style: { "--i": i } },
          h("div", { class: "f-icon" }, icon(ic, 18)), h("h3", {}, t), h("p", {}, d),
          h("div", { class: "f-tags" }, tags.map((x) => h("span", {}, x))))))),
      h("section", { class: "block" },
        h("div", { class: "sec-head" }, h("span", { class: "kicker" }, "03 — Flow"), h("h2", {}, "From a sentence to a cited report in five moves")),
        h("ol", { class: "flowline" }, HOW.map(([t, d], i) => h("li", {}, h("span", { class: "num" }, String(i + 1).padStart(2, "0")), h("h3", {}, t), h("p", {}, d))))),
      h("section", { class: "block principles" },
        h("div", { class: "sec-head" }, h("span", { class: "kicker" }, "04 — Principles"), h("h2", {}, "Built on three rules")),
        h("div", { class: "principle-grid" }, PRINCIPLES.map(([t, d], i) => h("div", { class: "principle" },
          h("span", { class: "roman" }, ["I", "II", "III"][i]), h("h3", {}, t), h("p", {}, d))))),
      h("section", { class: "block" },
        h("div", { class: "sec-head" }, h("span", { class: "kicker" }, "05 — Under the hood"), h("h2", {}, "Plain, inspectable engineering")),
        h("p", { class: "muted", style: { maxWidth: "760px" } }, "No agent framework hides the control flow. The orchestrator compiles your approved plan into prewritten Python functions and prompt templates, and every model call goes through one gateway that enforces budgets, redaction and structured output. It runs on Anthropic Claude, any OpenAI-compatible endpoint, or a free deterministic simulation."),
        h("div", { class: "stack" }, STACK.map((x) => h("span", {}, x)))),
      recentBlock,
      h("footer", { class: "site-foot" },
        h("div", { class: "row" }, h("img", { src: "/static/img/logo.svg", width: 22, height: 22, alt: "" }), h("b", { class: "serif" }, "Avant AI Platform")),
        h("span", {}, "Designed and built by Akshat Kothari · MIT licence"),
        h("a", { href: document.getElementById("repoLink")?.href || "#", target: "_blank", rel: "noopener" }, "Source on GitHub")),
    );
  }
  drawSources();

  if (project?.plans?.length) {
    const last = project.plans[project.plans.length - 1];
    planBtn.parentElement.insertBefore(h("div", { class: "note info", style: { marginBottom: "10px" } }, icon("info"),
      h("div", { class: "grow" }, `This project already has plan v${last.version}. `,
        h("a", { href: `#/plan/${last.id}` }, "Open it"), " or create a new one from the current goal and sources.")), planBtn);
  }
  if (project) goal.focus();
  return off;
}
