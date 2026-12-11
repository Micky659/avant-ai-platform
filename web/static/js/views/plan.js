// Plan studio: the planner's proposal as an editable, explained pipeline.
import { h, mount, icon, toast, button, fmt, loading, tabs, field, sw, download, modal } from "../ui.js";
import { api, config } from "../api.js";
import { ctx, go } from "../app.js";
import { drawPipeline } from "./pipeline.js";

const MODEL_CLASS = {
  fast: "Fast · low effort, for simple extraction",
  balanced: "Balanced · medium effort",
  deep: "Deep · high effort, for synthesis and writing",
};
const ROLE_COLORS = ["#C8431A", "#0F766E", "#D08A1E", "#2F6F8F", "#8E3B6A", "#5B8C3A"];
const LLM_STEPS = new Set(["queries", "themes", "council_positions", "council_rounds", "council_synthesis", "scenarios", "report"]);
const clone = (x) => JSON.parse(JSON.stringify(x));

export async function planView(view, planId) {
  mount(view, loading("Loading plan…"));
  const cfg = await config();
  const cat = cfg.catalog;
  const L = cfg.limits;
  let plan = await api.get(`/api/plans/${planId}`);
  let project = await api.get(`/api/projects/${plan.project_id}`);
  ctx.set({ project: plan.project_id, plan: plan.id });
  let draft = clone(plan);
  let selected = draft.steps.find((s) => s.gate)?.id || draft.steps[0]?.id;
  let tab = "pipeline";
  let dirty = false;
  let graph = null;

  const root = h("div", {});
  const dirtyLabel = h("span", { class: "dirty" });
  const markDirty = (redraw = false) => {
    dirty = JSON.stringify(stripMeta(draft)) !== JSON.stringify(stripMeta(plan));
    dirtyLabel.textContent = dirty ? "● Unsaved changes" : "";
    saveBtn.disabled = !dirty;
    discardBtn.hidden = !dirty;
    if (redraw) draw();
  };
  const stripMeta = (p) => { const { id, version, policy, critic, estimates, status, ...rest } = p; return rest; };

  // ------------------------------------------------------------- persistence
  async function save(quiet = false) {
    saveBtn.busy(true, "Checking…");
    try {
      const saved = await api.put(`/api/plans/${plan.id}`, draft);
      const fixes = saved.policy.filter((n) => n.fixed);
      plan = saved;
      draft = clone(saved);
      project = await api.get(`/api/projects/${plan.project_id}`);
      ctx.set({ plan: plan.id, spec: null, run: null, runDone: false });
      history.replaceState(null, "", `#/plan/${plan.id}`);
      if (!quiet) toast(fixes.length ? `Saved as v${plan.version}. The policy engine adjusted ${fixes.length} item(s); see Review.` : `Saved as v${plan.version}.`, "ok");
      if (!draft.steps.some((s) => s.id === selected)) selected = draft.steps[0]?.id;
      draw();
      return true;
    } catch (e) {
      toast(e.message, "bad");
      return false;
    } finally {
      saveBtn.busy(false);
      markDirty();
    }
  }

  const saveBtn = button("Save changes", { icon: "check", onClick: () => save() });
  const discardBtn = button("Discard", { kind: "ghost", onClick: () => { draft = clone(plan); markDirty(true); } });
  const feedback = h("input", { class: "input", placeholder: "Ask the planner to revise, e.g. “add a Delphi council with a citizens' panel” or “drop the scenarios”" });
  const reviseBtn = button("Revise with AI", { icon: "spark", onClick: revise });
  feedback.addEventListener("keydown", (e) => e.key === "Enter" && revise());
  const approveBtn = button("Approve & compile", { kind: "ok", icon: "check", onClick: approve });

  async function revise() {
    const text = feedback.value.trim();
    if (text.length < 3) return toast("Say what the planner should change.", "bad");
    if (dirty && !(await save(true))) return;
    reviseBtn.busy(true, "Revising…");
    try {
      const { job } = await api.post(`/api/plans/${plan.id}/revise`, { feedback: text });
      const p = await api.job(job);
      feedback.value = "";
      toast(`Planner produced v${p.version}.`, "ok");
      ctx.set({ plan: p.id });
      go(`#/plan/${p.id}`);
    } catch (e) { toast(e.message, "bad"); } finally { reviseBtn.busy(false); }
  }

  async function approve() {
    if (dirty && !(await save(true))) return;
    const errors = plan.policy.filter((n) => n.level === "error");
    if (errors.length) { tab = "review"; draw(); return toast(errors[0].message, "bad"); }
    approveBtn.busy(true, "Compiling…");
    try {
      const spec = await api.post(`/api/plans/${plan.id}/approve`);
      ctx.set({ spec: spec.id, run: null, runDone: false });
      go(`#/spec/${spec.id}`);
    } catch (e) { toast(e.message, "bad"); approveBtn.busy(false); }
  }

  // ------------------------------------------------------------------ header
  function header() {
    const gates = draft.steps.filter((s) => s.gate).length;
    const verdict = plan.critic?.verdict;
    const versions = project.plans || [];
    return h("div", { class: "plan-head" },
      h("div", {},
        h("div", { class: "row wrap", style: { marginBottom: "6px" } },
          h("span", { class: "chip accent" }, `Plan v${plan.version}`),
          versions.length > 1 ? h("select", { class: "select", style: { width: "auto", padding: "2px 8px", fontSize: "12px" },
            onchange: (e) => go(`#/plan/${e.target.value}`), "aria-label": "Plan version" },
          versions.map((v) => h("option", { value: v.id, selected: v.id === plan.id }, `v${v.version}${v.status === "approved" ? " · approved" : ""}`))) : null,
          h("span", { class: "chip" }, icon("spark", 12), plan.planner || "planner"),
          verdict ? h("span", { class: `chip ${verdict === "approve" ? "ok" : "warn"} click`, onclick: () => { tab = "review"; draw(); } },
            icon(verdict === "approve" ? "check" : "flag", 12), verdict === "approve" ? "Critic: looks good" : "Critic: revise suggested") : null,
          plan.status === "approved" ? h("span", { class: "chip ok" }, "approved") : null),
        h("h1", {}, draft.title),
        h("p", { class: "interp" }, draft.interpretation),
        h("div", { class: "tiny muted" }, "Goal: ", project.goal)),
      h("div", { class: "stats" },
        stat(draft.steps.length, "steps"),
        stat(`~${plan.estimates.llm_calls}`, "model calls"),
        stat(`~${Math.max(1, Math.round(plan.estimates.minutes))}`, "minutes"),
        stat(gates, "human gates")));
  }
  const stat = (v, k) => h("div", { class: "stat" }, h("div", { class: "v" }, v), h("div", { class: "k" }, k));

  // ---------------------------------------------------------------- pipeline
  function pipelineTab() {
    const graphBox = h("div", { id: "planGraph" });
    const inspector = h("div", { class: "card inspector" });
    const legend = h("div", { class: "legend" }, Object.entries(cat.categories).map(([k, c]) =>
      h("span", {}, h("i", { class: "cat-dot", style: { background: c.color } }), c.label)),
    h("span", {}, h("i", { class: "cat-dot", style: { background: "#FFFDF8", border: "2px solid #D08A1E" } }), "Human gate"));
    const box = h("div", { class: "studio" },
      h("div", { class: "card graph-card" },
        h("div", { class: "graph-toolbar" }, legend, button("Fit", { size: "sm", onClick: () => graph?.fit(undefined, 30) })),
        graphBox),
      inspector);
    requestAnimationFrame(() => {
      graph?.destroy();
      graph = drawPipeline(graphBox, draft.steps, cat, selected, (id) => { selected = id; drawInspector(inspector); });
      drawInspector(inspector);
    });
    return box;
  }

  function drawInspector(box) {
    const step = draft.steps.find((s) => s.id === selected);
    if (!step) return mount(box, h("div", { class: "empty" }, "Select a step in the graph."));
    const spec = cat.steps[step.kind];
    const catInfo = cat.categories[spec.category];
    const methods = spec.methods || {};
    const releaseLocked = step.kind === "verify" && draft.guardrails.release_gate;

    const paramControls = (spec.params || []).map((p) => {
      const val = step.params[p.name] ?? p.default;
      if (p.type === "enum") {
        return h("div", { class: "param" }, h("div", { class: "top" }, p.label),
          h("select", { class: "select", onchange: (e) => { step.params[p.name] = e.target.value; markDirty(); } },
            p.options.map((o) => h("option", { value: o, selected: o === val }, fmt.label(o)))),
          p.help ? h("div", { class: "help" }, p.help) : null);
      }
      const out = h("span", { class: "val" }, val);
      return h("div", { class: "param" }, h("div", { class: "top" }, p.label, out),
        h("input", { type: "range", min: p.min, max: p.max, step: p.type === "float" ? (p.max - p.min) / 100 : 1, value: val,
          "aria-label": p.label,
          oninput: (e) => {
            const v = p.type === "float" ? Math.round(parseFloat(e.target.value) * 100) / 100 : parseInt(e.target.value, 10);
            step.params[p.name] = v;
            out.textContent = v;
            markDirty();
          } }),
        p.help ? h("div", { class: "help" }, p.help) : null);
    });

    mount(box,
      h("div", { class: "row between" },
        h("span", { class: "chip", style: { background: catInfo.color + "1a", color: catInfo.color } }, h("i", { class: "cat-dot", style: { background: catInfo.color } }), catInfo.label),
        h("span", { class: "fn" }, spec.function)),
      h("h2", { style: { margin: "10px 0 6px" } }, step.title),
      spec.agent ? h("div", { class: "chip accent", style: { marginBottom: "6px" } }, icon("users", 12), `Agent: ${spec.agent}`) : null,
      h("p", { class: "small" }, step.description || spec.description),
      step.rationale ? h("div", { class: "why" }, h("b", {}, "Why the planner chose this"), step.rationale) : null,

      Object.keys(methods).length ? [h("div", { class: "section-title" }, "Method"),
        h("div", { class: "method-cards" }, Object.entries(methods).map(([k, m]) => h("label", { class: `method-card ${step.method === k ? "sel" : ""}` },
          h("input", { type: "radio", name: `m-${step.id}`, checked: step.method === k, onchange: () => { step.method = k; markDirty(); drawInspector(box); graph?.update(draft.steps, cat); } }),
          h("div", {}, h("div", { class: "t" }, m.label, k === spec.default_method ? h("span", { class: "chip", style: { marginLeft: "6px" } }, "default") : null),
            h("div", { class: "d" }, m.description))))),
        h("div", { class: "spacer" })] : null,

      paramControls.length ? [h("div", { class: "section-title" }, "Parameters"), paramControls] : null,

      (spec.tools || []).length ? [h("div", { class: "section-title", style: { marginTop: "6px" } }, "Tools this step may use"),
        (spec.tools || []).map((t) => {
          const info = cat.tools[t];
          return h("label", { class: "tool-row" },
            h("input", { type: "checkbox", checked: step.tools.includes(t), style: { marginTop: "3px", accentColor: "var(--accent)" },
              onchange: (e) => { step.tools = e.target.checked ? [...new Set([...step.tools, t])] : step.tools.filter((x) => x !== t); markDirty(); } }),
            h("div", {}, h("div", { class: "row", style: { gap: "6px" } }, h("b", {}, info.label), h("span", { class: `risk ${info.risk}` }, info.risk)),
              h("div", { class: "help" }, info.description)));
        }),
        h("div", { class: "help", style: { margin: "6px 0 12px" } }, "The engine refuses any tool call not ticked here.")] : null,

      LLM_STEPS.has(step.kind) || (step.kind === "kg_build" && step.method !== "cooccurrence") || (step.kind === "verify" && step.method === "lexical_llm")
        ? field("Model effort", h("select", { class: "select", onchange: (e) => { step.model_class = e.target.value; markDirty(); } },
          Object.entries(MODEL_CLASS).map(([k, l]) => h("option", { value: k, selected: step.model_class === k }, l))),
        "Same model, different reasoning effort. Deep costs more and is slower.") : null,

      h("div", { class: "hr" }),
      h("div", { class: "row between" },
        sw("Human approval gate after this step", step.gate, (v) => { step.gate = v; markDirty(); graph?.update(draft.steps, cat); }, releaseLocked),
        icon("gate")),
      releaseLocked ? h("div", { class: "help" }, "Locked on by the release-gate guardrail: outputs are released only after you read the checked report.") : null,
      step.depends_on.length ? h("div", { class: "help", style: { marginTop: "10px" } }, "Runs after: ",
        step.depends_on.map((d) => draft.steps.find((s) => s.id === d)?.title || d).join(", ")) : null,
    );
  }

  // ----------------------------------------------------- questions & modules
  function scopeTab() {
    const qBox = h("div", {});
    const drawQ = () => {
      qBox.replaceChildren(...draft.questions.map((q, i) => h("div", { class: "question-row" },
        h("span", { class: "qn" }, i + 1),
        h("textarea", { class: "textarea", rows: 2, style: { minHeight: "44px" }, oninput: (e) => { draft.questions[i] = e.target.value; markDirty(); } }, q),
        h("button", { class: "btn ghost sm", "aria-label": "Remove question", disabled: draft.questions.length <= 1,
          onclick: () => { draft.questions.splice(i, 1); markDirty(); drawQ(); } }, icon("trash", 14)))),
      button("Add question", { size: "sm", icon: "plus", disabled: draft.questions.length >= L.max_questions,
        onClick: () => { draft.questions.push(""); markDirty(); drawQ(); } }));
    };
    drawQ();
    const modules = Object.entries(cat.modules).map(([k, m]) => {
      const on = k === "evidence" || !!draft.modules[k];
      return h("div", { class: `module-card ${on ? "on" : ""}` },
        h("div", { class: "grow" },
          h("div", { class: "row between" }, h("h3", {}, m.label),
            sw("", on, (v) => {
              draft.modules[k] = v;
              if (k === "scenarios" && v) draft.modules.knowledge_graph = true;
              if (k === "knowledge_graph" && !v) draft.modules.scenarios = false;
              if (k === "council" && v) {
                draft.council.enabled = true;
                if (!draft.council.roles.length) draft.council.roles = cat.roles.slice(0, 4).map((r, i) => ({ id: `r${i + 1}`, ...r, tools: ["search_corpus"], model_class: "balanced" }));
                if (!draft.council.options.length) draft.council.options = ["Proceed as proposed", "Proceed with conditions", "Do not proceed"];
                if (!draft.council.motion) draft.council.motion = draft.title;
              }
              if (k === "council" && !v) draft.council.enabled = false;
              markDirty(true);
            }, !!m.locked)),
          h("p", { class: "small muted", style: { marginTop: "4px" } }, m.description),
          draft.module_reasons?.[k] ? h("div", { class: "why", style: { margin: "8px 0 0" } }, h("b", {}, "Planner's reason"), draft.module_reasons[k]) : null,
          k === "scenarios" ? h("div", { class: "help" }, "Needs the knowledge graph (themes become drivers).") : null));
    });
    const decisions = Object.entries(draft.decisions || {}).map(([k, d]) => h("div", { class: "decision" },
      h("div", { class: "section-title" }, fmt.label(k)),
      h("div", { class: "choice" }, d.choice),
      h("p", { class: "small", style: { marginTop: "4px" } }, d.why),
      d.alternatives?.length ? h("div", { class: "tag-list" }, h("span", { class: "tiny muted" }, "Considered:"), d.alternatives.map((a) => h("span", { class: "chip outline" }, a))) : null));
    return h("div", { class: "grid2" },
      h("div", { class: "col" },
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Research questions"), h("span", { class: "tiny muted" }, `${draft.questions.length}/${L.max_questions}`)),
          h("p", { class: "help", style: { marginBottom: "10px" } }, "Evidence is retrieved per question and the report gets one section per question."), qBox),
        h("div", { class: "card" }, h("h3", {}, "Audience & deliverables"), h("div", { class: "spacer" }),
          field("Audience", h("input", { class: "input", value: draft.audience, oninput: (e) => { draft.audience = e.target.value; markDirty(); } }), "The report's tone and depth follow this."),
          h("div", { class: "tag-list" }, draft.deliverables.map((d) => h("span", { class: "chip accent" }, d))))),
      h("div", { class: "col" },
        h("div", { class: "card" }, h("h3", {}, "Modules"), h("div", { class: "spacer" }), h("div", { class: "col" }, modules)),
        decisions.length ? h("div", { class: "card" }, h("h3", {}, "Method decisions"), h("p", { class: "help" }, "What the planner chose, why, and what it considered instead. Change methods per step in the Pipeline tab."), h("div", { class: "col", style: { marginTop: "10px" } }, decisions)) : null));
  }

  // ------------------------------------------------------------------ council
  function listEditor(items, max, placeholder, onChange) {
    const box = h("div", { class: "list-edit" });
    const drawL = () => box.replaceChildren(...items.map((v, i) => h("div", { class: "row" },
      h("input", { class: "input", value: v, placeholder, oninput: (e) => { items[i] = e.target.value; onChange(); } }),
      h("button", { class: "btn ghost sm", "aria-label": "Remove", onclick: () => { items.splice(i, 1); onChange(); drawL(); } }, icon("trash", 14)))),
    button("Add", { size: "sm", icon: "plus", disabled: items.length >= max, onClick: () => { items.push(""); onChange(); drawL(); } }));
    drawL();
    return box;
  }

  function councilTab() {
    const c = draft.council;
    if (!draft.modules.council) {
      return h("div", { class: "card empty" }, icon("users", 34), h("h3", {}, "No council in this plan"),
        h("p", {}, "A council simulates how stakeholder groups would judge options, each with its own evidence. Verdicts are counted in code."),
        button("Add a stakeholder council", { kind: "primary", onClick: () => {
          draft.modules.council = true;
          c.enabled = true;
          if (!c.roles.length) c.roles = cat.roles.slice(0, 4).map((r, i) => ({ id: `r${i + 1}`, ...r, tools: ["search_corpus"], model_class: "balanced" }));
          if (!c.options.length) c.options = ["Proceed as proposed", "Proceed with conditions", "Do not proceed"];
          c.motion = c.motion || draft.title;
          markDirty(true);
        } }));
    }
    const protocols = h("div", { class: "protocol-cards" }, Object.entries(cat.protocols).map(([k, p]) => h("div", {
      class: `protocol ${c.protocol === k ? "sel" : ""}`, role: "radio", tabindex: "0", "aria-checked": String(c.protocol === k),
      onclick: () => { c.protocol = k; c.rounds = p.rounds; if (k === "mamca" && !c.criteria.length) c.criteria = ["Effectiveness", "Cost", "Fairness", "Feasibility"]; markDirty(true); },
    }, h("div", { class: "row between" }, h("b", {}, p.label), c.protocol === k ? icon("check") : null),
    h("div", { class: "small muted", style: { marginTop: "4px" } }, p.description),
    h("div", { class: "stages" }, p.stages.flatMap((s, i) => (i ? [h("i", {}, "→"), h("span", {}, s)] : [h("span", {}, s)]))),
    h("div", { class: "tiny", style: { marginTop: "6px", color: "var(--accent)" } }, "Use when: ", p.when))));

    const roles = h("div", { class: "role-grid" }, c.roles.map((r, i) => h("div", { class: "role-card" },
      h("button", { class: "btn ghost sm x", "aria-label": `Remove ${r.name}`, disabled: c.roles.length <= 2,
        onclick: () => { c.roles.splice(i, 1); markDirty(true); } }, icon("trash", 14)),
      h("div", { class: "row", style: { marginBottom: "10px" } },
        h("div", { class: "avatar", style: { background: ROLE_COLORS[i % ROLE_COLORS.length] } }, (r.name || "?").slice(0, 2).toUpperCase()),
        h("input", { class: "input", value: r.name, "aria-label": "Role name", style: { fontWeight: 650 }, oninput: (e) => { r.name = e.target.value; markDirty(); } })),
      field("Perspective", h("textarea", { class: "textarea", rows: 2, style: { minHeight: "50px" }, oninput: (e) => { r.perspective = e.target.value; markDirty(); } }, r.perspective)),
      field("Interests", h("input", { class: "input", value: r.interests.join(", "), oninput: (e) => { r.interests = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); markDirty(); } }), "Comma-separated; they steer what the role searches for."),
      h("div", { class: "label" }, "Tools"),
      h("div", { class: "row wrap", style: { gap: "10px", margin: "4px 0 10px" } }, ["search_corpus", "read_source", "kg_neighbors"].map((t) =>
        h("label", { class: "check", style: { padding: 0 }, title: cat.tools[t].description },
          h("input", { type: "checkbox", checked: r.tools.includes(t), disabled: t === "kg_neighbors" && !draft.modules.knowledge_graph,
            onchange: (e) => { r.tools = e.target.checked ? [...new Set([...r.tools, t])] : r.tools.filter((x) => x !== t); markDirty(); } }),
          h("span", { class: "small" }, cat.tools[t].label)))),
      h("select", { class: "select", "aria-label": "Model effort", onchange: (e) => { r.model_class = e.target.value; markDirty(); } },
        Object.entries(MODEL_CLASS).map(([k, l]) => h("option", { value: k, selected: r.model_class === k }, l))))));

    const addRole = h("select", { class: "select", style: { width: "auto" }, disabled: c.roles.length >= L.max_council_roles,
      onchange: (e) => {
        const base = e.target.value === "custom" ? { name: "New role", perspective: "", interests: [] } : cat.roles.find((r) => r.name === e.target.value);
        c.roles.push({ id: `r${Date.now() % 100000}`, ...clone(base), tools: ["search_corpus"], model_class: "balanced" });
        markDirty(true);
      } }, h("option", { value: "" }, "+ Add role…"),
    cat.roles.filter((r) => !c.roles.some((x) => x.name === r.name)).map((r) => h("option", { value: r.name }, r.name)),
    h("option", { value: "custom" }, "Custom role"));

    const protocolInfo = cat.protocols[c.protocol];
    return h("div", { class: "col" },
      c.why ? h("div", { class: "why card flat" }, h("b", {}, "Why a council"), c.why) : null,
      h("div", { class: "card" }, h("h3", {}, "Protocol"), h("p", { class: "help", style: { margin: "4px 0 12px" } }, "How the council deliberates. In every protocol the per-option verdict is computed in code from the roles' stances, so the chair can't invent consensus."),
        protocols,
        protocolInfo.rounds > 1 ? h("div", { class: "param", style: { marginTop: "14px", maxWidth: "360px" } },
          h("div", { class: "top" }, "Rounds", h("span", { class: "val" }, c.rounds)),
          h("input", { type: "range", min: 2, max: L.max_council_rounds, value: c.rounds, oninput: (e) => { c.rounds = +e.target.value; e.target.previousSibling.lastChild.textContent = c.rounds; markDirty(); } })) : null),
      h("div", { class: "grid2" },
        h("div", { class: "card" }, h("h3", {}, "Motion & options"), h("div", { class: "spacer" }),
          field("Motion", h("textarea", { class: "textarea", rows: 2, oninput: (e) => { c.motion = e.target.value; markDirty(); } }, c.motion)),
          h("div", { class: "label" }, `Options (${c.options.length}/${L.max_council_options})`),
          listEditor(c.options, L.max_council_options, "An option the council assesses", () => markDirty()),
          c.protocol === "mamca" ? [h("div", { class: "spacer" }), h("div", { class: "label" }, "Criteria"), listEditor(c.criteria, 6, "Criterion", () => markDirty())] : null),
        h("div", { class: "card" }, h("h3", {}, "Chair"), h("div", { class: "spacer" }),
          field("Chair brief", h("textarea", { class: "textarea", rows: 4, oninput: (e) => { c.chair_brief = e.target.value; markDirty(); } }, c.chair_brief), "Added to the chair's instructions. The chair narrates the computed verdicts; it does not vote."),
          h("div", { class: "note info" }, icon("shield"), "Council members are simulations informed by your sources, not statements of real organisations. The report says so."))),
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, icon("users"), `Roles (${c.roles.length}/${L.max_council_roles})`), addRole), roles));
  }

  // --------------------------------------------------------------- guardrails
  function guardTab() {
    const g = draft.guardrails;
    const policies = {
      strict: "Unsupported sentences and references to unknown sources are removed before release.",
      flag: "Nothing is removed; unsupported sentences are flagged in the report.",
      off: "No citation checks (not recommended).",
    };
    const range = (label, key, min, max, step, help, fmtv = (v) => v) => {
      const out = h("span", { class: "val" }, fmtv(g[key]));
      return h("div", { class: "param" }, h("div", { class: "top" }, label, out),
        h("input", { type: "range", min, max, step, value: g[key], oninput: (e) => { g[key] = step < 1 ? parseFloat(e.target.value) : parseInt(e.target.value, 10); out.textContent = fmtv(g[key]); markDirty(); } }),
        h("div", { class: "help" }, help));
    };
    return h("div", { class: "grid2" },
      h("div", { class: "card" }, h("h3", {}, icon("doc"), "Citations"), h("div", { class: "spacer" }),
        h("div", { class: "method-cards" }, Object.entries(policies).map(([k, d]) => h("label", { class: `method-card ${g.citation_policy === k ? "sel" : ""}` },
          h("input", { type: "radio", name: "cp", checked: g.citation_policy === k, onchange: () => { g.citation_policy = k; markDirty(true); } }),
          h("div", {}, h("div", { class: "t" }, fmt.label(k)), h("div", { class: "d" }, d))))),
        h("div", { class: "spacer" }),
        range("Minimum support", "min_support", 0.05, 0.5, 0.01, "Share of a sentence's content words that must appear in the passages it cites. Below half of this, a sentence is unsupported; in between, weak.", (v) => v.toFixed(2))),
      h("div", { class: "col" },
        h("div", { class: "card" }, h("h3", {}, icon("shield"), "Safety"), h("div", { class: "spacer" }),
          sw("Prompt-injection shield", g.injection_shield, (v) => { g.injection_shield = v; markDirty(); }),
          h("p", { class: "help", style: { margin: "4px 0 12px" } }, "Passages that look like instructions to an AI are quarantined during cleaning. All source text is fenced as data in every prompt either way."),
          sw("Enforce tool whitelist", g.tool_whitelist_enforced, (v) => { g.tool_whitelist_enforced = v; markDirty(); }),
          h("p", { class: "help", style: { margin: "4px 0 12px" } }, "Agents can only call the tools ticked for their step or role; other calls are refused and logged."),
          sw("Release gate", g.release_gate, (v) => { g.release_gate = v; markDirty(true); }),
          h("p", { class: "help", style: { marginTop: "4px" } }, "Outputs can be downloaded only after you approve the checked report.")),
        h("div", { class: "card" }, h("h3", {}, icon("clock"), "Budget"), h("div", { class: "spacer" }),
          range("Max model calls", "max_llm_calls", 10, L.max_llm_calls_per_run, 1, `The run stops cleanly at this many calls. Estimated need: ~${plan.estimates.llm_calls}.`),
          range("Max minutes", "max_minutes", 3, L.max_run_minutes, 1, "Wall-clock limit for the run."))));
  }

  // ------------------------------------------------------------------- review
  function reviewTab() {
    const c = plan.critic;
    const rerun = button("Re-run critic", { size: "sm", icon: "refresh", onClick: async () => {
      if (dirty && !(await save(true))) return;
      rerun.busy(true, "Reviewing…");
      try {
        const { job } = await api.post(`/api/plans/${plan.id}/critique`);
        plan = await api.job(job);
        draft = clone(plan);
        ctx.set({ plan: plan.id });
        history.replaceState(null, "", `#/plan/${plan.id}`);
        draw();
      } catch (e) { toast(e.message, "bad"); rerun.busy(false); }
    } });
    return h("div", { class: "grid2" },
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, icon("eye"), "Critic agent"), rerun),
        c ? [h("div", { class: `verdict-banner ${c.verdict}` }, icon(c.verdict === "approve" ? "check" : "flag", 22),
          h("div", {}, h("b", {}, c.verdict === "approve" ? "Ready to approve" : "Revision suggested"), h("div", { class: "small" }, c.summary))),
        c.issues.length ? [h("div", { class: "section-title", style: { marginTop: "14px" } }, "Issues"), c.issues.map((i) => h("div", { class: "note warning", style: { marginBottom: "6px" } }, icon("alert"), i))] : null,
        c.suggestions.length ? [h("div", { class: "section-title", style: { marginTop: "14px" } }, "Suggestions"), c.suggestions.map((i) => h("div", { class: "note info", style: { marginBottom: "6px" } }, icon("info"), i))] : null]
          : h("p", { class: "muted" }, "No critic review for this version yet.")),
      h("div", { class: "card" }, h("h3", {}, icon("shield"), "Policy engine"),
        h("p", { class: "help", style: { margin: "4px 0 12px" } }, "Deterministic checks run on every save: allowed steps and tools only, required steps present, parameters within limits, dependencies valid, at least one human gate."),
        plan.policy.length ? plan.policy.map((n) => h("div", { class: `note ${n.level}`, style: { marginBottom: "6px" } },
          icon(n.level === "error" ? "alert" : "info"), h("div", { class: "grow" }, n.message), n.fixed ? h("span", { class: "chip ok" }, "auto-fixed") : null))
          : h("div", { class: "note ok" }, icon("check"), "All checks passed without changes.")));
  }

  function jsonTab() {
    const text = JSON.stringify(draft, null, 2);
    return h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Plan as JSON"),
      button("Download", { size: "sm", icon: "download", onClick: () => download(`plan_v${plan.version}.json`, text) })),
    h("pre", { class: "json-view" }, text));
  }

  // ------------------------------------------------------------------- render
  function draw() {
    const council = draft.modules.council;
    const views = { pipeline: pipelineTab, scope: scopeTab, council: councilTab, guard: guardTab, review: reviewTab, json: jsonTab };
    mount(root,
      header(),
      tabs([
        { id: "pipeline", label: "Pipeline", icon: "graph", count: draft.steps.length },
        { id: "scope", label: "Questions & modules", icon: "doc", count: draft.questions.length },
        { id: "council", label: "Council", icon: "users", count: council ? draft.council.roles.length : 0 },
        { id: "guard", label: "Guardrails", icon: "shield" },
        { id: "review", label: "Critic & policy", icon: "eye", count: plan.policy.length },
        { id: "json", label: "JSON", icon: "file" },
      ], tab, (t) => { tab = t; draw(); }),
      views[tab]());
  }

  mount(view, root,
    h("div", { class: "plan-actions" }, h("div", { class: "inner" },
      dirtyLabel, saveBtn, discardBtn,
      h("div", { class: "grow row", style: { justifyContent: "center" } }, feedback, reviseBtn),
      approveBtn)));
  draw();
  markDirty();
  return () => graph?.destroy();
}
