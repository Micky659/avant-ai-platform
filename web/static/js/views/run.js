// Live run: step timeline, human gates, budget meters, guardrail log and every model call.
import { h, mount, icon, toast, button, fmt, loading, modal, withCitations } from "../ui.js";
import { api, config } from "../api.js";
import { ctx, go } from "../app.js";
import { drawPipeline } from "./pipeline.js";

const STATUS_TEXT = {
  queued: "Queued", running: "Running", awaiting_approval: "Waiting for your approval", done: "Completed",
  failed: "Failed", rejected: "Stopped at a gate", cancelled: "Cancelled", interrupted: "Interrupted (server restarted)",
};
const STEP_ICON = { done: "✓", running: "", awaiting_approval: "⏸", failed: "!", rejected: "✕", pending: "" };

export async function runView(view, runId) {
  mount(view, loading("Connecting to the run…"));
  const cfg = await config();
  const cat = cfg.catalog;
  let run = await api.get(`/api/runs/${runId}`);
  const spec = await api.get(`/api/specs/${run.spec_id}`);
  ctx.set({ project: run.project_id, spec: spec.id, plan: spec.plan_id, run: runId, runDone: run.status === "done" });
  let events = run.events;
  let lastSeq = events.length ? events[events.length - 1].seq : 0;
  let timer = null;
  let gateOpenFor = null;
  let graph = null;

  const banner = h("div", {});
  const timeline = h("div", { class: "timeline" });
  const meters = h("div", {});
  const guardBox = h("div", { class: "log" });
  const logBox = h("div", { class: "log" });
  const callsBox = h("div", {});
  const graphBox = h("div", { style: { height: "230px" } });

  const cancelBtn = button("Cancel run", { kind: "danger", size: "sm", icon: "stop", onClick: async () => {
    if (!confirm("Cancel this run? Steps already finished stay in the trace.")) return;
    await api.post(`/api/runs/${runId}/cancel`).catch((e) => toast(e.message, "bad"));
  } });

  function drawBanner() {
    const st = run.status;
    const err = run.state.error;
    const t0 = events.find((e) => e.type === "run_started")?.ts;
    const t1 = run.state.finished || Date.now() / 1000;
    mount(banner, h("div", { class: `status-banner ${st}` },
      st === "running" ? h("span", { class: "spin", style: { width: "16px", height: "16px", border: "2px solid currentColor", borderRightColor: "transparent", borderRadius: "50%", animation: "spin .8s linear infinite" } }) : icon(st === "done" ? "check" : st === "awaiting_approval" ? "gate" : "alert"),
      h("div", { class: "grow" }, STATUS_TEXT[st] || st,
        err ? h("div", { class: "small", style: { fontWeight: 400 } }, `${err.step ? err.step + ": " : ""}${err.message}`) : null),
      h("span", { class: "small", style: { fontWeight: 500 } }, run.state.model || ""),
      t0 ? h("span", { class: "chip outline" }, icon("clock", 12), fmt.secs(t1 - t0)) : null,
      ["running", "awaiting_approval", "queued"].includes(st) ? cancelBtn : null,
      st === "done" ? button("Open results", { kind: "ok", icon: "eye", onClick: () => go(`#/results/${runId}`) }) : null,
      ["failed", "rejected", "cancelled", "interrupted"].includes(st) ? h("a", { class: "btn sm", href: `#/plan/${spec.plan_id}` }, "Edit plan") : null));
  }

  function summaryView(summary) {
    if (!summary) return null;
    const entries = Object.entries(summary).filter(([k]) => k !== "gate_hint");
    const val = (v) => {
      if (Array.isArray(v)) return h("div", { class: "tag-list" }, v.slice(0, 12).map((x) => h("span", { class: "chip" }, typeof x === "object" ? JSON.stringify(x) : String(x))));
      if (v && typeof v === "object") return h("div", {}, Object.entries(v).slice(0, 8).map(([k, x]) => h("div", { class: "small" }, h("b", {}, k.length > 70 ? k.slice(0, 70) + "…" : k), ": ",
        Array.isArray(x) ? x.join(" · ") : typeof x === "object" ? Object.entries(x).map(([a, b]) => `${a}: ${b}`).join(" · ") : String(x))));
      if (typeof v === "number" && v > 0 && v < 1 && String(v).includes(".")) return fmt.pct(v);
      return String(v);
    };
    return h("dl", { class: "kv" }, entries.map(([k, v]) => [h("dt", {}, fmt.label(k)), h("dd", {}, val(v))]));
  }

  async function gateCard(step) {
    const kind = step.kind;
    const outputs = await api.get(`/api/runs/${runId}/outputs`);
    const comment = h("input", { class: "input", placeholder: "Optional note for the trace" });
    const exclude = new Set((outputs.evidence || []).filter((e) => e.excluded).map((e) => e.sid));
    let body;
    if (kind === "retrieve") {
      const evidence = outputs.evidence || [];
      const counter = h("span", { class: "chip accent" });
      const updateCount = () => { counter.textContent = `${evidence.length - exclude.size} of ${evidence.length} kept`; };
      updateCount();
      body = [
        h("p", { class: "small" }, "These passages are the evidence pack. Agents only see what you keep, and every claim must cite one of them. Untick anything off-topic or unreliable."),
        h("div", { class: "row between" }, counter, h("div", { class: "row" },
          button("Keep all", { size: "sm", onClick: () => { exclude.clear(); redraw(); } }))),
        h("div", { class: "ev-list" }),
      ];
      const list = body[2];
      const redraw = () => {
        updateCount();
        list.replaceChildren(...evidence.map((e) => {
          const cb = h("input", { type: "checkbox", checked: !exclude.has(e.sid), "aria-label": `Keep ${e.sid}`, style: { accentColor: "var(--accent)", marginTop: "3px" },
            onchange: (ev) => { ev.target.checked ? exclude.delete(e.sid) : exclude.add(e.sid); redraw(); } });
          return h("label", { class: `ev-item ${exclude.has(e.sid) ? "excluded" : ""}` }, cb,
            h("div", {}, h("div", { class: "row", style: { gap: "8px", marginBottom: "3px" } }, h("span", { class: "sid" }, e.sid), h("b", { class: "small" }, e.doc_title),
              e.questions.map((q) => h("span", { class: "chip" }, `Q${q + 1}`))),
            h("div", { class: "ev-text" }, e.text.length > 420 ? e.text.slice(0, 420) + "…" : e.text)));
        }));
      };
      redraw();
    } else if (kind === "verify") {
      const r = outputs.report;
      const cnt = r.checked.counts;
      const evBy = Object.fromEntries((outputs.evidence || []).map((e) => [e.sid, e]));
      body = [
        h("p", { class: "small" }, "The citation verifier checked every sentence. Approve to release the report and downloads, or reject to stop."),
        h("div", { class: "row wrap" },
          h("span", { class: "chip ok" }, `${cnt.supported} supported`), h("span", { class: "chip warn" }, `${cnt.weak} weak`),
          h("span", { class: "chip" }, `${cnt.uncited} uncited`), h("span", { class: "chip bad" }, `${cnt.removed} removed`),
          h("span", { class: "chip accent" }, `grounded ${fmt.pct(r.checked.grounded_ratio)}`)),
        h("div", { class: "card flat", style: { marginTop: "10px", maxHeight: "320px", overflow: "auto" } },
          h("h3", {}, r.title),
          h("p", { class: "small", style: { marginTop: "6px" } }, r.checked.summary.filter((s) => !s.removed).flatMap((s) => [withCitations(s.text, evBy), " "]))),
      ];
    } else {
      body = [h("p", { class: "small" }, "You placed a gate after this step. Check its summary above, then continue or stop.")];
    }
    const approve = button(kind === "verify" ? "Approve & release" : "Approve & continue", { kind: "ok", icon: "check", onClick: () => decide(true) });
    const reject = button("Reject & stop", { kind: "danger", icon: "x", onClick: () => decide(false) });
    async function decide(ok) {
      approve.busy(true, "Sending…");
      try {
        await api.post(`/api/runs/${runId}/gates/${step.id}`, { approve: ok, comment: comment.value, exclude: [...exclude] });
        gateOpenFor = null;
        poll(true);
      } catch (e) { toast(e.message, "bad"); approve.busy(false); }
    }
    return h("div", { class: "gate-card" },
      h("div", { class: "row", style: { marginBottom: "8px" } }, icon("gate", 20), h("h3", {}, `Human gate · ${step.title}`)),
      body, h("div", { class: "row", style: { marginTop: "12px" } }, comment, reject, approve));
  }

  async function drawTimeline() {
    const awaiting = run.state.awaiting;
    const items = [];
    for (const s of spec.steps) {
      const st = run.state.steps[s.id] || { status: "pending" };
      const color = cat.categories[s.category].color;
      const body = h("div", { class: "tl-body" },
        h("div", { class: "row between" },
          h("div", { class: "row", style: { gap: "8px" } }, h("span", { class: "cat-dot", style: { background: color } }), h("b", {}, s.title),
            s.method_label ? h("span", { class: "chip" }, s.method_label) : null),
          h("div", { class: "row", style: { gap: "6px" } },
            st.gate ? h("span", { class: `chip ${st.gate.approved ? "ok" : "bad"}` }, st.gate.approved ? "approved" : "rejected") : null,
            st.seconds !== undefined ? h("span", { class: "tiny muted" }, fmt.secs(st.seconds)) : null)),
        st.status === "running" ? h("div", { class: "small muted" }, cat.steps[s.kind].description) : null,
        st.error ? h("div", { class: "note error", style: { marginTop: "6px" } }, st.error) : null,
        summaryView(st.summary));
      const item = h("div", { class: `tl-item ${st.status}` }, h("div", { class: "tl-icon" }, STEP_ICON[st.status] ?? ""), h("div", {}, body));
      items.push(item);
      if (awaiting === s.id) {
        if (gateOpenFor !== s.id) gateOpenFor = s.id;
        const slot = h("div", {}, loading("Loading gate…"));
        body.append(slot);
        gateCard(s).then((card) => mount(slot, card)).catch((e) => mount(slot, h("div", { class: "note error" }, e.message)));
      }
    }
    mount(timeline, items);
  }

  function drawMeters() {
    const u = run.state.usage || {};
    const max = u.max_calls || spec.budget.max_llm_calls;
    const bar = (label, v, m, txt) => h("div", { class: "meter" }, h("div", { class: "row between small" }, h("b", {}, label), h("span", { class: "mono" }, txt)),
      h("div", { class: "bar" }, h("div", { style: { width: `${Math.min(100, (100 * v) / Math.max(1, m))}%` } })));
    const done = Object.values(run.state.steps).filter((s) => s.status === "done").length;
    mount(meters,
      bar("Steps", done, spec.steps.length, `${done}/${spec.steps.length}`),
      bar("Model calls", u.calls || 0, max, `${u.calls || 0}/${max}`),
      h("div", { class: "row between small" }, h("span", { class: "muted" }, "Tokens in / out"), h("span", { class: "mono" }, `${fmt.num(u.tokens_in)} / ${fmt.num(u.tokens_out)}`)),
      run.state.simulated ? h("div", { class: "note warning", style: { marginTop: "10px" } }, icon("info"), "Simulation mode: token counts are estimates; nothing is billed.") : null);
  }

  function drawLogs() {
    const g = run.state.guardrails || [];
    mount(guardBox, g.length ? g.slice().reverse().map((x) => h("div", { class: "guardrail" }, `${x.kind.replace(/_/g, " ")} · ${x.message}`)) : h("div", { class: "muted" }, "No guardrail events yet."));
    const shown = events.filter((e) => e.type !== "llm_call").slice(-80).reverse();
    mount(logBox, shown.map((e) => h("div", { class: e.type }, `${fmt.time(e.ts)}  ${e.step ? e.step + " · " : ""}${describe(e)}`)));
    const calls = run.calls || [];
    mount(callsBox, calls.length ? h("table", { class: "calls-table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Task"), h("th", {}, "Tokens"), h("th", {}, "ms"), h("th", {}, ""))),
      h("tbody", {}, calls.slice().reverse().slice(0, 60).map((c) => h("tr", { class: "click", onclick: () => showCall(c.id) },
        h("td", {}, c.task), h("td", { class: "mono" }, `${c.tokens_in}/${c.tokens_out}`), h("td", { class: "mono" }, c.ms),
        h("td", {}, c.ok ? icon("check", 13) : h("span", { style: { color: "var(--bad)" } }, icon("x", 13)))))))
      : h("div", { class: "muted small" }, "No model calls yet."));
  }

  function describe(e) {
    const d = e.data || {};
    switch (e.type) {
      case "run_started": return `run started (${d.model})`;
      case "step_started": return `started ${d.title}`;
      case "step_done": return "done";
      case "gate_opened": return "gate opened: waiting for you";
      case "gate_closed": return d.approved ? "gate approved" : "gate rejected";
      case "guardrail": return `guardrail: ${d.message}`;
      case "error": return `error: ${d.message}`;
      case "run_finished": return `run finished: ${d.status}`;
      default: return d.message || e.type;
    }
  }

  async function showCall(id) {
    const c = await api.get(`/api/calls/${id}`);
    modal({ title: `Model call · ${c.task}`, wide: true, body: h("div", {},
      h("div", { class: "row wrap", style: { marginBottom: "12px" } }, h("span", { class: "chip" }, c.provider), h("span", { class: "chip" }, c.model || "—"),
        h("span", { class: "chip outline" }, `${c.tokens_in} in / ${c.tokens_out} out`), h("span", { class: "chip outline" }, `${c.ms} ms`),
        c.attempt > 1 ? h("span", { class: "chip warn" }, `attempt ${c.attempt}`) : null, c.error ? h("span", { class: "chip bad" }, c.error) : null),
      c.messages.map((m) => h("div", { class: "prompt-box" }, h("div", { class: "ph" }, h("b", {}, m.role)), h("div", { class: "pb" }, h("pre", {}, m.content)))),
      h("div", { class: "prompt-box" }, h("div", { class: "ph" }, h("b", {}, "response")), h("div", { class: "pb" }, h("pre", {}, c.response || "—")))) });
  }

  let pollBusy = false;
  async function poll(force = false) {
    if (pollBusy && !force) return;
    pollBusy = true;
    try {
      const prevStatus = run.status;
      const prevAwait = run.state.awaiting;
      const prevSteps = JSON.stringify(run.state.steps);
      const next = await api.get(`/api/runs/${runId}?after=${lastSeq}`);
      if (next.events.length) {
        events = events.concat(next.events);
        lastSeq = next.events[next.events.length - 1].seq;
      }
      run = { ...next, events };
      drawBanner();
      drawMeters();
      drawLogs();
      const stepsChanged = JSON.stringify(run.state.steps) !== prevSteps;
      if (stepsChanged || prevStatus !== run.status || prevAwait !== run.state.awaiting || force) {
        if (run.state.awaiting !== gateOpenFor || run.state.awaiting === undefined || force) await drawTimeline();
        graph?.update(spec.steps, cat, run.state.steps);
      }
      if (run.status === "done" && prevStatus !== "done") {
        ctx.set({ runDone: true });
        toast("Run complete. Outputs released.", "ok");
      }
      if (!["running", "awaiting_approval", "queued"].includes(run.status)) { clearInterval(timer); timer = null; }
    } catch (e) {
      console.error(e);
    } finally { pollBusy = false; }
  }

  mount(view,
    h("div", { class: "plan-head" }, h("div", {}, h("div", { class: "row", style: { marginBottom: "6px" } }, h("span", { class: "chip" }, `Run ${runId}`)), h("h1", {}, spec.title))),
    banner,
    h("div", { class: "run-layout" },
      h("div", {}, h("div", { class: "card graph-card", style: { marginBottom: "16px" } }, graphBox), timeline),
      h("div", { class: "col", style: { position: "sticky", top: "74px" } },
        h("div", { class: "card" }, h("h3", {}, "Budget"), h("div", { class: "spacer" }), meters),
        h("div", { class: "card" }, h("h3", {}, icon("shield"), "Guardrail log"), h("div", { class: "spacer" }), guardBox),
        h("div", { class: "card" }, h("h3", {}, icon("spark"), "Model calls"), h("p", { class: "help" }, "Click a call to see the exact prompt and response."), callsBox),
        h("details", { class: "card" }, h("summary", { style: { cursor: "pointer", fontWeight: 650 } }, "Event log"), h("div", { class: "spacer" }), logBox))));
  drawBanner();
  drawMeters();
  drawLogs();
  await drawTimeline();
  requestAnimationFrame(() => { graph = drawPipeline(graphBox, spec.steps, cat, null, (id) => {
    const idx = spec.steps.findIndex((s) => s.id === id);
    timeline.children[idx]?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, run.state.steps); });
  if (["running", "awaiting_approval", "queued"].includes(run.status)) timer = setInterval(poll, 1000);
  return () => { clearInterval(timer); graph?.destroy(); };
}
