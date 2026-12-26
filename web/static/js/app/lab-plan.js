// The plan of a pipeline: a route you can change step by step, and the finished instructions before the run.
import { api, area, button, confirmBox, dialog, fail, field, go, h, input, linkBtn, menu, mount, needModel, nice, note, num, path, plural, select, settings, tick, title, toast } from "./core.js";
import { route, routeKey } from "./lab-map.js";
import { rowsEditor } from "./decide.js";

const EFFORT = [["fast", "Low, for simple extraction"], ["balanced", "Medium"], ["deep", "High, slower and more expensive"]];
const copyOf = (x) => structuredClone(x);
const save_file = (name, data) => { const a = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })), download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); };
const slider = (label, value, { min, max, step = 1, help }, onInput) => { const out = h("output", { class: "num" }, num(value)); return h("label", { class: "slide" }, h("span", {}, h("b", {}, label), out), h("input", { type: "range", min, max, step, value, oninput: (e) => { const v = Number(e.target.value); out.textContent = num(v); onInput(v); } }), help ? h("small", {}, help) : null); };

/* What the planner understood. A long answer shows its first sentence and folds the rest. */
const reading = (t) => { const first = (t || "").match(/^.{30,260}?[.!?](?=\s)/)?.[0]; return !t ? null : t.length < 280 || !first ? h("p", { class: "lead" }, t) : [h("p", { class: "lead" }, first), h("details", { class: "reading" }, h("summary", {}, "How the planner read your question"), h("p", {}, t.slice(first.length).trim()))]; };

export async function plan(view, cf, id) {
  const cat = cf.catalog, L = cf.limits;
  let plan = await api.get(`/plans/${id}`), project = await api.get(`/projects/${plan.project_id}`), draft = copyOf(plan), picked = draft.steps.find((s) => s.gate)?.id || draft.steps[0]?.id, tab = "steps", dead = false;
  const strip = ({ id: _a, version, policy, critic, estimates, status, ...rest }) => JSON.stringify(rest), changed = () => strip(draft) !== strip(plan);
  const bar = h("div", { class: "savebar", hidden: true }, h("p", {}, "You changed the plan."), h("div", { class: "row tight" }, button("Discard", { onClick: () => { draft = copyOf(plan); draw(); } }), button("Save", { kind: "primary", onClick: () => save() })));
  const touch = () => { bar.hidden = !changed(); };
  const take = (next) => { plan = next; draft = copyOf(next); if (!draft.steps.some((s) => s.id === picked)) picked = draft.steps[0]?.id; history.replaceState(null, "", `#/build/plan/${plan.id}`); draw(); };
  async function save(quiet) {
    const next = await api.put(`/plans/${plan.id}`, draft), fixed = next.policy.filter((n) => n.fixed).length;
    project = await api.get(`/projects/${plan.project_id}`);
    take(next);
    if (!quiet) toast(fixed ? `Saved as version ${plan.version}. The rules changed ${plural(fixed, "thing")}, listed under Review.` : `Saved as version ${plan.version}.`);
  }
  const settle = async () => { if (changed()) await save(true); };
  async function approve(run = true) {
    await settle();
    const bad = plan.policy.find((n) => n.level === "error");
    if (bad) { tab = "review"; draw(); throw Object.assign(new Error(bad.message), { status: 422 }); }
    const s = await api.post(`/plans/${plan.id}/approve`);
    if (!run) return go(`#/build/spec/${s.id}`);
    go(`#/build/run/${(await api.post(`/specs/${s.id}/run`)).run}`);
  }
  function revise() {
    const t = area({ rows: 4, placeholder: "For example: leave out the scenarios and search each document for costs." }), says = h("p", { class: "soft", role: "status" });
    const d = dialog("Ask the planner for a change", h("div", { class: "stack" }, field("What should change?", t), needModel(cf), says), [button("Revise the plan", { kind: "primary", onClick: async () => { await settle(); const { job } = await api.post(`/plans/${plan.id}/revise`, { feedback: t.value }); const next = await api.job(job, (m) => { says.textContent = m; }); project = await api.get(`/projects/${plan.project_id}`); d.close(); take(next); toast(`The planner wrote version ${next.version}.`); } })]);
  }

  const parts = {
    steps() {
      const s = draft.steps.find((x) => x.id === picked);
      return h("div", { class: "planner" }, h("div", { class: "paper" }, routeKey(), route(draft.steps, { picked, onPick: (sid) => { picked = sid; draw(); if (matchMedia("(max-width: 960px)").matches) document.getElementById("step")?.scrollIntoView({ block: "start" }); } })), h("div", { class: "paper pad stack", id: "step" }, s ? step(s) : null));
    },
    questions() {
      const list = h("div", { class: "stack s2" }), keep = () => { draft.questions = rows.filter((t) => t.trim()); touch(); }, rows = [...draft.questions];
      const lines = () => mount(list, rows.map((t, i) => h("div", { class: "qrow" }, area({ rows: Math.min(4, Math.ceil((t.length || 1) / 52)), "aria-label": `Question ${i + 1}`, oninput: (e) => { rows[i] = e.target.value; keep(); } }, t),
        button("", { kind: "quiet small", ic: "x", "aria-label": `Remove question ${i + 1}`, onClick: () => { rows.splice(i, 1); keep(); lines(); } }))), rows.length < L.max_questions ? h("div", {}, button("Add a question", { kind: "small", ic: "plus", onClick: () => { rows.push(""); lines(); list.querySelectorAll("textarea")[rows.length - 1].focus(); } })) : null);
      lines();
      return h("div", { class: "two" }, h("section", { class: "paper pad stack" }, h("h2", {}, "Questions"), h("p", { class: "soft" }, `The search runs for each question, and the report has one section for each. At most ${L.max_questions}.`), list, field("Who reads the report?", area({ rows: 2, oninput: (e) => { draft.audience = e.target.value; touch(); } }, draft.audience))),
        h("section", { class: "paper pad stack" }, h("h2", {}, "Parts"), Object.entries(cat.modules).map(([k, m]) => h("div", { class: "part" }, tick(h("b", {}, m.label), k === "evidence" || !!draft.modules[k], async (on) => { draft.modules[k] = on; if (k === "scenarios" && on) draft.modules.knowledge_graph = true; if (k === "knowledge_graph" && !on) draft.modules.scenarios = false; if (k === "council") draft.council.enabled = on; try { await save(true); } catch (e) { fail(e); draw(); } }, { disabled: !!m.locked }), h("p", { class: "soft" }, m.description), draft.module_reasons?.[k] ? h("p", { class: "help" }, `The planner: ${draft.module_reasons[k]}`) : null)), h("p", { class: "help" }, "A graph, simulated critics and scenarios are side results. They are off unless you turn them on, and what the critics say stays out of the report.")));
    },
    council() {
      const c = draft.council, opts = rowsEditor(c.options.map((text) => ({ text })), [{ k: "text", label: "Option" }], "Add an option");
      const take2 = () => { c.options = opts.rows().map((r) => r.text || "").filter((t) => t.trim()).slice(0, L.max_council_options); touch(); };
      opts.box.addEventListener("input", take2); opts.box.addEventListener("click", take2);
      return h("div", { class: "stack" }, note("warn", "These critics are simulated. Nobody is consulted, and they have not been shown to beat one plain prompt. Use them to prepare for real people, not to replace them."),
        h("div", { class: "two" }, h("section", { class: "paper pad stack" }, field("The proposal they read", area({ rows: 3, oninput: (e) => { c.motion = e.target.value; touch(); } }, c.motion)), h("div", { class: "stack s2" }, h("p", { class: "label" }, "Options"), opts.box)),
          h("section", { class: "paper pad stack" }, h("fieldset", { class: "stack s2" }, h("legend", { class: "label" }, "How they work"), Object.entries(cat.protocols).map(([k, p]) => h("label", { class: "choice" }, h("input", { type: "radio", name: "protocol", checked: c.protocol === k, onchange: () => { c.protocol = k; c.rounds = p.rounds; touch(); draw(); } }), h("span", {}, h("b", {}, p.label), h("span", { class: "help" }, p.description))))), cat.protocols[c.protocol]?.rounds > 1 ? slider("Rounds", c.rounds, { min: 2, max: L.max_council_rounds }, (v) => { c.rounds = v; touch(); }) : null, field("Note for the last pass", area({ rows: 2, oninput: (e) => { c.chair_brief = e.target.value; touch(); } }, c.chair_brief)))),
        h("section", { class: "stack" }, h("div", { class: "row", style: { justifyContent: "space-between" } }, h("h2", {}, `Roles: ${c.roles.length}`), c.roles.length < L.max_council_roles ? menu("Add a role", [...cat.roles.filter((r) => !c.roles.some((x) => x.name === r.name)), { name: "Your own role", perspective: "", interests: [] }].map((r) => ({ label: r.name, onClick: () => { c.roles.push({ id: `r${Date.now() % 100000}`, ...copyOf(r), tools: ["search_corpus"], model_class: "balanced" }); draw(); } }))) : null),
          h("div", { class: "two" }, c.roles.map((r, i) => h("div", { class: "paper made-up pad stack" }, field("Role", input({ value: r.name, oninput: (e) => { r.name = e.target.value; touch(); } })), field("Point of view", area({ rows: 2, oninput: (e) => { r.perspective = e.target.value; touch(); } }, r.perspective)), field("Cares about", input({ value: r.interests.join(", "), oninput: (e) => { r.interests = e.target.value.split(",").map((t) => t.trim()).filter(Boolean); touch(); } }), "Separate with commas. It steers what this role looks up."),
            h("fieldset", {}, h("legend", { class: "label" }, "May use"), ["search_corpus", "read_source", "kg_neighbors"].map((t) => tick(cat.tools[t].label, r.tools.includes(t), (on) => { r.tools = on ? [...new Set([...r.tools, t])] : r.tools.filter((x) => x !== t); touch(); }, { disabled: t === "kg_neighbors" && !draft.modules.knowledge_graph }))), c.roles.length > 2 ? h("div", {}, button("Remove this role", { kind: "small quiet", onClick: () => { c.roles.splice(i, 1); draw(); } })) : null)))));
    },
    limits() {
      const g = draft.guardrails, sw = (key, label, help) => h("div", { class: "part" }, tick(h("b", {}, label), g[key], (on) => { g[key] = on; touch(); if (key.endsWith("gate")) draw(); }), h("p", { class: "soft" }, help));
      return h("div", { class: "two" }, h("section", { class: "paper pad stack" }, h("h2", {}, "People"), sw("evidence_gate", "Stop after the search", "You read the passages and take out what does not belong. After that the pack is closed: nothing can join it."), sw("release_gate", "Stop before the report is released", "You read the checked report. Your name goes on it."), !g.evidence_gate || !g.release_gate ? note("warn", "A report without one of these steps says so on its first page.") : null,
        h("fieldset", { class: "stack s2" }, h("legend", { class: "label" }, "Sentences that a source contradicts, or that cite a passage nobody approved"), [["strict", "Take them out"], ["flag", "Keep and mark them"], ["off", "Do not check citations"]].map(([k, l]) => h("label", { class: "choice" }, h("input", { type: "radio", name: "cite", checked: g.citation_policy === k, onchange: () => { g.citation_policy = k; touch(); } }), h("b", {}, l))))),
      h("section", { class: "paper pad stack" }, h("h2", {}, "Limits on calls and time"), slider("Model calls", g.max_llm_calls, { min: 10, max: L.max_llm_calls_per_run, help: `The run stops here. The plan needs about ${plan.estimates.llm_calls}.` }, (v) => { g.max_llm_calls = v; touch(); }), slider("Minutes", g.max_minutes, { min: 3, max: L.max_run_minutes, help: "Time spent waiting for a person does not count." }, (v) => { g.max_minutes = v; touch(); }), slider("Tokens", g.max_tokens, { min: 20000, max: L.max_tokens_per_run || 600000, step: 10000 }, (v) => { g.max_tokens = v; touch(); }),
        h("h2", {}, "Sources that try to give orders"), sw("injection_shield", "Take out passages that read like instructions", "Flags some common injection phrases. It will miss others."), sw("tool_whitelist_enforced", "Allow only the ticked tools", "A model that asks for another tool gets a refusal, and the log shows it.")));
    },
    review() {
      const c = plan.critic;
      return h("div", { class: "two" }, h("section", { class: "paper made-up pad stack" }, h("h2", {}, "A second model pass on this plan"), c ? [h("p", { class: "label" }, c.verdict === "approve" ? "It found no gap." : "It suggests a change."), h("p", {}, c.summary), c.issues.length ? h("ul", { class: "plainlist" }, c.issues.map((i) => h("li", {}, i))) : null, c.suggestions.length ? [h("h3", {}, "Suggestions"), h("ul", { class: "plainlist" }, c.suggestions.map((i) => h("li", {}, i)))] : null] : h("p", {}, "This version has not been read yet."), h("div", {}, button("Read it again", { onClick: async () => { await settle(); const { job } = await api.post(`/plans/${plan.id}/critique`); take(await api.job(job)); } }))),
        h("section", { class: "paper pad stack" }, h("h2", {}, "Fixed rules"), h("p", { class: "soft" }, "Code checks every version: known steps and tools only, values within limits, required steps present, at least one stop for a person."), plan.policy.length ? h("ul", { class: "plainlist" }, plan.policy.map((n) => h("li", {}, n.message, n.level === "error" ? h("b", {}, " This has to change before you can approve.") : null))) : h("p", {}, "Nothing had to be changed.")));
    },
  };

  function step(s) {
    const k = cat.steps[s.kind], locked = (s.kind === "verify" && draft.guardrails.release_gate) || (s.kind === "retrieve" && draft.guardrails.evidence_gate);
    return [h("div", {}, h("h2", {}, s.title), h("p", {}, s.description || k.description), s.rationale ? h("p", { class: "soft", style: { marginTop: "8px" } }, `Why it is here: ${s.rationale}`) : null),
      k.methods ? h("fieldset", { class: "stack s2" }, h("legend", { class: "label" }, "Method"), Object.entries(k.methods).map(([m, info]) => h("label", { class: "choice" }, h("input", { type: "radio", name: `m-${s.id}`, checked: s.method === m, onchange: () => { s.method = m; touch(); } }), h("span", {}, h("b", {}, info.label), h("span", { class: "help" }, info.description, info.ref ? [" ", h("a", { href: `/methods#${info.ref}`, target: "_blank" }, "Where it comes from")] : null))))) : null,
      k.params?.length ? h("div", { class: "stack" }, k.params.map((p) => (p.type === "enum" ? field(p.label, select(p.options.map((o) => [o, nice(o)]), s.params[p.name] ?? p.default, (v) => { s.params[p.name] = v; touch(); }), p.help) : slider(p.label, s.params[p.name] ?? p.default, { min: p.min, max: p.max, step: p.type === "float" ? 0.01 : 1, help: p.help }, (v) => { s.params[p.name] = v; touch(); })))) : null,
      k.tools?.length ? h("fieldset", { class: "stack s2" }, h("legend", { class: "label" }, "Tools it may use"), k.tools.map((t) => h("div", { class: "part" }, tick(h("b", {}, cat.tools[t].label), s.tools.includes(t), (on) => { s.tools = on ? [...new Set([...s.tools, t])] : s.tools.filter((x) => x !== t); touch(); }), h("p", { class: "soft" }, cat.tools[t].description)))) : null,
      k.agent ? field("Effort of the model", select(EFFORT, s.model_class, (v) => { s.model_class = v; touch(); })) : null,
      h("div", { class: "part" }, tick(h("b", {}, "Stop here and wait for a person"), s.gate, (on) => { s.gate = on; touch(); draw(); }, { disabled: locked }), locked ? h("p", { class: "soft" }, "Set under “People and limits”.") : null)];
  }

  function draw() {
    if (dead) return;
    title(draft.title);
    const gates = draft.steps.filter((s) => s.gate).length, tabs = [["steps", "Steps"], ["questions", "Questions and parts"], ...(draft.modules.council ? [["council", "Simulated critics"]] : []), ["limits", "People and limits"], ["review", "Review"]];
    if (!tabs.some(([t]) => t === tab)) tab = "steps";
    mount(view, h("div", { class: "page wide" }, path("plan", { ask: `#/build/project/${plan.project_id}`, build: project.runs[0] ? `#/build/run/${project.runs[0].id}` : null }), h("div", { class: "head" }, h("div", {}, h("h1", {}, draft.title), reading(draft.interpretation), h("p", { class: "soft", style: { marginTop: "8px" } }, `${plural(draft.steps.length, "step")}, about ${plural(plan.estimates.llm_calls, "model call")} and ${plural(Math.max(1, Math.round(plan.estimates.minutes)), "minute")}. It stops for you ${gates === 1 ? "once" : gates === 2 ? "twice" : `${gates} times`}.`)),
      h("div", { class: "row" }, project.plans.length > 1 ? select(project.plans.map((v) => [v.id, `Version ${v.version}${v.status === "approved" ? ", approved" : ""}`]), plan.id, async (v) => { if (changed() && !(await confirmBox("Leave your changes?", "They are not saved.", "Leave them"))) return draw(); go(`#/build/plan/${v}`); }, { "aria-label": "Version", style: { width: "auto" } }) : null, button("Ask for a change", { onClick: () => { revise(); } }), button("Approve and start", { kind: "primary", ic: "play", onClick: () => approve() }), menu("More", [{ label: "Read every instruction first", help: "Approves the plan and shows what each model will be told, before anything runs.", onClick: () => approve(false) }, { label: "Question and sources", href: `#/build/project/${plan.project_id}` }, { label: "Download as JSON", onClick: () => save_file(`plan_v${plan.version}.json`, draft) }]))),
    h("div", { class: "tabs inpage", role: "group", "aria-label": "Parts of the plan" }, tabs.map(([t, l]) => h("button", { type: "button", "aria-current": t === tab ? "page" : null, onclick: () => { tab = t; draw(); } }, l))), parts[tab](), bar));
    touch();
  }
  draw();
  return () => { dead = true; };
}

export async function spec(view, cf, id) {
  let s = await api.get(`/specs/${id}`);
  const edits = new Map(), cat = cf.catalog, bar = h("div", { class: "savebar", hidden: true }, h("p", {}, "You changed an instruction."), button("Save", { kind: "primary", onClick: () => save() }));
  async function save() { if (!edits.size) return; s = await api.put(`/specs/${s.id}`, { edits: [...edits.values()] }); edits.clear(); bar.hidden = true; history.replaceState(null, "", `#/build/spec/${s.id}`); toast("Saved as a new set of instructions."); }
  const start = async () => { await save(); const { run } = await api.post(`/specs/${s.id}/run`); go(`#/build/run/${run}`); };
  title("Ready to run");
  const model = s.steps.filter((x) => Object.keys(x.prompts || {}).length), code = s.steps.filter((x) => !Object.keys(x.prompts || {}).length);
  mount(view, h("div", { class: "page" }, path("plan", { ask: `#/build/project/${s.project_id}` }), h("div", { class: "head" }, h("div", {}, h("h1", {}, "Ready to run"), h("p", { class: "lead" }, `${s.title}. Version ${s.plan_version} is approved. Below you see every instruction a model will get. You can still change them.`)), h("div", { class: "row" }, linkBtn("Back to the plan", `#/build/plan/${s.plan_id}`), button("Start the run", { kind: "primary", ic: "play", onClick: start }))),
    h("div", { class: "stack s3" }, settings.hasModel() ? null : note("plain", "No model is chosen. The run then copies sentences from the sources to show how a pipeline works. It writes nothing of its own. ", h("button", { type: "button", class: "linklike", onclick: () => document.dispatchEvent(new Event("avant:open-settings")) }, "Choose a model")),
      h("dl", { class: "facts paper pad" }, [["At most", `${s.budget.max_llm_calls} model calls, ${s.budget.max_minutes} minutes, ${Intl.NumberFormat("en").format(s.budget.max_tokens)} tokens`], ["Stops for a person", s.steps.filter((x) => x.gate).map((x) => x.title).join(", ") || "Never"], ["Parts", Object.entries(s.modules).filter(([, v]) => v).map(([k]) => cat.modules[k].label).join(", ")], ["Tools", [...new Set(s.steps.flatMap((x) => x.tool_bindings.map((t) => t.label)))].join(", ")]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))),
      h("section", { class: "stack" }, h("h2", {}, "What the models are told"), h("div", { class: "paper folds" }, model.map((x, i) => h("details", { open: i === 0 }, h("summary", {}, x.title), h("div", { class: "stack" }, Object.entries(x.prompts).map(([key, p]) => h("div", { class: "stack s2" }, h("p", {}, h("b", {}, p.role), ` ${p.system}`), field("Instructions", area({ rows: 5, oninput: (e) => { edits.set(`${x.id}/${key}`, { step: x.id, prompt: key, instructions: e.target.value }); bar.hidden = false; } }, p.instructions)), h("details", {}, h("summary", {}, "Fixed rules added to every request"), h("p", { class: "soft", style: { whiteSpace: "pre-wrap" } }, p.guardrails))))))))),
      h("section", { class: "stack" }, h("h2", {}, "What code does"), h("ul", { class: "register paper" }, code.map((x) => h("li", { class: "plain" }, h("div", {}, h("b", {}, x.title), h("p", { class: "soft" }, x.description)), h("code", { class: "soft" }, x.function.replace("avant.", "")))))),
      h("div", {}, button("Download everything as JSON", { onClick: () => save_file("run_spec.json", s) }))), bar));
}
