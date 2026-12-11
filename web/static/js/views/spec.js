// Compiled run spec: what the orchestrator will execute. Agent instructions are editable;
// role prompts and the guardrail block are shown but locked.
import { h, mount, icon, toast, button, loading, download } from "../ui.js";
import { api, config } from "../api.js";
import { settings } from "../settings.js";
import { ctx, go } from "../app.js";

export async function specView(view, specId) {
  mount(view, loading("Loading compiled spec…"));
  const cfg = await config();
  const cat = cfg.catalog;
  let spec = await api.get(`/api/specs/${specId}`);
  ctx.set({ project: spec.project_id, plan: spec.plan_id, spec: spec.id });
  const edits = new Map();
  const editCount = h("span", { class: "dirty" });
  const noteEdit = () => { editCount.textContent = edits.size ? `● ${edits.size} prompt edit(s) not saved` : ""; };

  const saveBtn = button("Save prompt edits", { icon: "check", onClick: () => saveEdits() });
  async function saveEdits() {
    if (!edits.size) return toast("No edits to save.");
    saveBtn.busy(true, "Saving…");
    try {
      spec = await api.put(`/api/specs/${spec.id}`, { edits: [...edits.values()] });
      edits.clear();
      noteEdit();
      ctx.set({ spec: spec.id });
      history.replaceState(null, "", `#/spec/${spec.id}`);
      toast("Prompt edits saved into a new spec.", "ok");
    } catch (e) { toast(e.message, "bad"); } finally { saveBtn.busy(false); }
  }

  const runBtn = button("Run pipeline", { kind: "primary", size: "lg", icon: "play", onClick: async () => {
    if (edits.size) await saveEdits();
    runBtn.busy(true, "Starting…");
    try {
      const { run } = await api.post(`/api/specs/${spec.id}/run`);
      ctx.set({ run, runDone: false });
      go(`#/run/${run}`);
    } catch (e) { toast(e.message, "bad"); runBtn.busy(false); }
  } });

  const mode = settings.label();
  const steps = spec.steps.map((s, i) => {
    const sk = cat.steps[s.kind];
    const color = cat.categories[s.category].color;
    const prompts = Object.entries(s.prompts || {});
    return h("details", { class: "spec-step", open: i === spec.steps.findIndex((x) => Object.keys(x.prompts || {}).length) },
      h("summary", {},
        h("span", { class: "cat-dot", style: { background: color, width: "11px", height: "11px" } }),
        h("b", { class: "grow" }, `${i + 1}. ${s.title}`),
        s.method_label ? h("span", { class: "chip" }, s.method_label) : null,
        prompts.length ? h("span", { class: "chip accent" }, `${prompts.length} prompt${prompts.length > 1 ? "s" : ""}`) : null,
        s.calls_estimate ? h("span", { class: "chip outline" }, `~${s.calls_estimate} calls`) : null,
        s.gate ? h("span", { class: "chip warn" }, icon("gate", 12), "gate") : null,
        h("span", { class: "fn" }, s.function)),
      h("div", { class: "body" },
        h("p", { class: "small" }, s.description || sk.description),
        h("dl", { class: "kv" },
          h("dt", {}, "Function"), h("dd", { class: "mono" }, s.function),
          h("dt", {}, "Parameters"), h("dd", { class: "mono" }, Object.keys(s.params).length ? Object.entries(s.params).map(([k, v]) => `${k}=${v}`).join("  ") : "—"),
          h("dt", {}, "Tools bound"), h("dd", {}, s.tool_bindings.length ? s.tool_bindings.map((t) => h("span", { class: "chip", style: { marginRight: "4px" } }, t.label)) : "none"),
          h("dt", {}, "Effort"), h("dd", {}, s.model_class),
          h("dt", {}, "Runs after"), h("dd", {}, s.depends_on.join(", ") || "start")),
        prompts.length ? h("div", { style: { marginTop: "14px" } }, prompts.map(([key, p]) => {
          const ta = h("textarea", { class: "textarea", rows: 4, "aria-label": `Instructions for ${p.role}`,
            oninput: (e) => { edits.set(`${s.id}/${key}`, { step: s.id, prompt: key, instructions: e.target.value }); noteEdit(); } }, p.instructions);
          return h("div", { class: "prompt-box" },
            h("div", { class: "ph" }, h("b", {}, p.role), h("span", { class: "tiny muted mono" }, `template: ${p.template}`)),
            h("div", { class: "pb" },
              h("div", { class: "label" }, "Role (locked)"),
              h("pre", { class: "small", style: { color: "var(--ink-2)", margin: "4px 0 10px" } }, p.system),
              h("div", { class: "label" }, "Instructions (editable)"),
              ta,
              h("details", { style: { marginTop: "8px" } }, h("summary", { class: "tiny", style: { cursor: "pointer", color: "var(--warn)" } }, "Guardrail block appended to every prompt (locked)"),
                h("div", { class: "locked", style: { marginTop: "6px" } }, h("pre", {}, p.guardrails)))));
        })) : null));
  });

  const c = spec.council;
  mount(view,
    h("div", { class: "plan-head" },
      h("div", {},
        h("div", { class: "row wrap", style: { marginBottom: "6px" } }, h("span", { class: "chip ok" }, icon("check", 12), `Plan v${spec.plan_version} approved`),
          h("span", { class: "chip" }, "Compiled run spec")),
        h("h1", {}, spec.title),
        h("p", { class: "interp" }, "The orchestrator bound every step to a prewritten function, rendered each agent's prompt from its template, attached the guardrail block and fixed the budget. Review or edit agent instructions, then run.")),
      h("div", { class: "stats" },
        h("div", { class: "stat" }, h("div", { class: "v" }, spec.steps.length), h("div", { class: "k" }, "steps")),
        h("div", { class: "stat" }, h("div", { class: "v" }, `${spec.budget.max_llm_calls}`), h("div", { class: "k" }, "call budget")),
        h("div", { class: "stat" }, h("div", { class: "v" }, `${spec.budget.max_minutes}`), h("div", { class: "k" }, "minute limit")))),
    h("div", { class: "run-layout" },
      h("div", {}, steps),
      h("div", { class: "col", style: { position: "sticky", top: "74px" } },
        h("div", { class: "card" }, h("h3", {}, "Ready to run"), h("div", { class: "spacer" }),
          h("dl", { class: "kv" },
            h("dt", {}, "Model"), h("dd", {}, mode.text),
            h("dt", {}, "Questions"), h("dd", {}, spec.questions.length),
            h("dt", {}, "Modules"), h("dd", {}, Object.entries(spec.modules).filter(([, v]) => v).map(([k]) => k.replace("_", " ")).join(", ")),
            c.enabled ? [h("dt", {}, "Council"), h("dd", {}, `${c.protocol_info?.label} · ${c.roles.length} roles · ${c.options.length} options`)] : null,
            h("dt", {}, "Citations"), h("dd", {}, spec.guardrails.citation_policy),
            h("dt", {}, "Gates"), h("dd", {}, spec.steps.filter((s) => s.gate).map((s) => s.title).join(", "))),
          settings.get().mode === "simulation" ? h("div", { class: "note warning", style: { marginTop: "12px" } }, icon("info"),
            "Simulation mode: agents are replaced by a deterministic, extractive stand-in. Switch to the demo key or your own key for real model output.") : null,
          h("div", { class: "spacer" }),
          editCount, h("div", { class: "row wrap", style: { marginTop: "8px" } }, saveBtn,
            button("Download spec", { size: "sm", icon: "download", onClick: () => download("run_spec.json", JSON.stringify(spec, null, 2)) })),
          h("div", { class: "hr" }),
          runBtn,
          h("div", { style: { marginTop: "10px" } }, h("a", { href: `#/plan/${spec.plan_id}`, class: "small" }, "← Back to the plan"))))));
}
