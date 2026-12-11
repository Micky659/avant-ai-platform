// Results: the checked report with live citations, evidence, knowledge graph, council, scenarios,
// quality metrics and downloads.
import { h, mount, icon, fmt, loading, tabs, withCitations, citeChip, showPopover, hidePopover, button } from "../ui.js";
import { api, config } from "../api.js";
import { ctx } from "../app.js";

const COMMUNITY_COLORS = ["#C8431A", "#0F766E", "#D08A1E", "#2F6F8F", "#8E3B6A", "#5B8C3A", "#C2607E", "#3E8E9E", "#8C6D3F", "#5E6B66"];
const STATUS_INFO = {
  supported: ["#1E7A5A", "Supported by the cited passages"],
  weak: ["#B7791F", "Weakly supported"],
  uncited: ["#A3ADA8", "A claim without a citation"],
  context: ["#D3CBBC", "Context sentence"],
  unsupported: ["#B42318", "Not supported by its citations"],
  invalid_ref: ["#B42318", "Cites a source outside the evidence pack"],
};

export async function resultsView(view, runId) {
  mount(view, loading("Loading results…"));
  const cfg = await config();
  const [run, out] = await Promise.all([api.get(`/api/runs/${runId}`), api.get(`/api/runs/${runId}/outputs`)]);
  const spec = await api.get(`/api/specs/${run.spec_id}`);
  ctx.set({ project: run.project_id, plan: spec.plan_id, spec: spec.id, run: runId, runDone: run.status === "done" });
  if (!out.report) {
    return mount(view, h("div", { class: "empty" }, h("h3", {}, "No report yet"), h("p", {}, `This run is ${run.status}.`), h("a", { class: "btn", href: `#/run/${runId}` }, "Back to the run")));
  }
  const evidence = out.evidence || [];
  const evBy = Object.fromEntries(evidence.map((e) => [e.sid, e]));
  let tab = "report";
  let kgGraph = null;
  const root = h("div", {});

  // ----------------------------------------------------------------- report
  function reportTab() {
    const r = out.report;
    const c = r.checked;
    let flags = false;
    let removed = false;
    const sentence = (s) => h("span", { class: `sent ${s.status}${s.removed ? " removed" : ""}`, title: `${STATUS_INFO[s.status]?.[1] || s.status}${s.support !== null && s.support !== undefined ? ` · support ${s.support}` : ""}${s.judge ? ` · judge: ${s.judge}` : ""}` },
      withCitations(s.text, evBy), " ");
    const doc = h("article", { class: "report" },
      h("h1", {}, r.title),
      h("div", { class: "exec" }, h("div", { class: "section-title" }, "Executive summary"), h("p", {}, c.summary.map(sentence))),
      c.sections.map((sec) => [h("h2", {}, sec.heading), sec.paragraphs.map((p) => h("p", {}, p.map(sentence)))]),
      r.limitations?.length ? [h("h2", {}, "Limitations"), h("ul", {}, r.limitations.map((l) => h("li", {}, l)))] : null,
      spec.council.enabled ? h("p", { class: "small muted" }, "Council positions are simulations informed by the sources, not statements of real organisations.") : null);
    const legend = h("div", { class: "report-legend" },
      h("label", { class: "check", style: { padding: 0 } }, h("input", { type: "checkbox", onchange: (e) => { flags = e.target.checked; doc.classList.toggle("show-flags", flags); } }), "Highlight verification"),
      h("label", { class: "check", style: { padding: 0 } }, h("input", { type: "checkbox", onchange: (e) => { removed = e.target.checked; doc.classList.toggle("show-removed", removed); } }), `Show removed (${c.counts.removed})`),
      h("span", {}, h("i", { style: { background: "#CDEBD9" } }), "supported"), h("span", {}, h("i", { style: { background: "#F5DFA8" } }), "weak"),
      h("span", {}, h("i", { style: { background: "#E4DED2" } }), "uncited claim"), h("span", {}, h("i", { style: { background: "#F4C9BF" } }), "removed"));
    return h("div", { class: "results-layout" },
      h("div", { class: "card", style: { padding: "26px 30px" } }, legend, h("div", { class: "hr" }), doc),
      h("div", { class: "col", style: { position: "sticky", top: "74px" } }, qualityCard(), sourcesCard(c.sources_cited)));
  }

  function qualityCard() {
    const c = out.report.checked;
    const n = c.counts;
    const total = Math.max(1, n.supported + n.weak + n.uncited + n.unsupported + n.invalid_ref);
    const ratio = c.grounded_ratio;
    const R = 46;
    const C = 2 * Math.PI * R;
    const svg = `<svg width="120" height="120" viewBox="0 0 120 120"><circle cx="60" cy="60" r="${R}" fill="none" stroke="#E4DED2" stroke-width="11"/><circle cx="60" cy="60" r="${R}" fill="none" stroke="${ratio >= .7 ? "#1E7A5A" : ratio >= .45 ? "#B7791F" : "#B42318"}" stroke-width="11" stroke-linecap="round" stroke-dasharray="${C * ratio} ${C}" transform="rotate(-90 60 60)"/></svg>`;
    return h("div", { class: "card" }, h("h3", {}, icon("shield"), "Grounding"),
      h("div", { class: "gauge", style: { margin: "10px 0" } }, h("div", { html: svg }), h("div", { class: "num" }, fmt.pct(ratio))),
      h("p", { class: "small muted", style: { textAlign: "center" } }, "of factual sentences are supported by the passages they cite"),
      h("div", { class: "stack-bar", style: { margin: "10px 0" } },
        [["supported", "#2E9A6F"], ["weak", "#D08A1E"], ["uncited", "#D3CBBC"], ["unsupported", "#D2452F"], ["invalid_ref", "#7A1F14"]].map(([k, col]) =>
          h("div", { style: { width: `${(100 * n[k]) / total}%`, background: col }, title: `${k}: ${n[k]}` }))),
      h("dl", { class: "kv" },
        h("dt", {}, "Supported"), h("dd", {}, n.supported), h("dt", {}, "Weak"), h("dd", {}, n.weak),
        h("dt", {}, "Uncited claims"), h("dd", {}, n.uncited), h("dt", {}, "Removed"), h("dd", {}, n.removed),
        n.judged ? [h("dt", {}, "LLM-judged"), h("dd", {}, n.judged)] : null,
        h("dt", {}, "Policy"), h("dd", {}, c.policy)));
  }

  function sourcesCard(cited) {
    return h("div", { class: "card" }, h("h3", {}, icon("doc"), `Cited sources (${cited.length})`), h("div", { class: "spacer" }),
      h("div", { class: "col", style: { gap: "6px", maxHeight: "380px", overflow: "auto" } }, cited.map((sid) => {
        const e = evBy[sid];
        return h("div", { class: "row", style: { alignItems: "flex-start", gap: "8px" } }, citeChip(sid, evBy),
          h("div", { class: "small" }, e?.doc_title || "", e?.url ? h("div", {}, h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer", class: "tiny" }, new URL(e.url).hostname)) : null));
      })));
  }

  // --------------------------------------------------------------- evidence
  function evidenceTab() {
    const q = h("input", { class: "input", placeholder: "Filter passages…", style: { maxWidth: "320px" } });
    const list = h("div", { class: "col", style: { gap: "8px" } });
    const draw = () => {
      const term = q.value.toLowerCase();
      list.replaceChildren(...evidence.filter((e) => !term || e.text.toLowerCase().includes(term) || e.doc_title.toLowerCase().includes(term)).map((e) =>
        h("div", { class: `ev-item ${e.excluded ? "excluded" : ""}`, style: { gridTemplateColumns: "60px 1fr" } }, h("div", {}, h("span", { class: "sid" }, e.sid)),
          h("div", {}, h("div", { class: "row wrap", style: { gap: "6px", marginBottom: "4px" } }, h("b", { class: "small" }, e.doc_title),
            e.questions.map((i) => h("span", { class: "chip", title: spec.questions[i] }, `Q${i + 1}`)),
            h("span", { class: "chip outline" }, e.origin), e.excluded ? h("span", { class: "chip bad" }, "excluded by reviewer") : null,
            e.url ? h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer", class: "tiny" }, "open source") : null),
          h("div", { class: "ev-text" }, e.text)))));
    };
    q.addEventListener("input", draw);
    draw();
    return h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, `Evidence pack (${evidence.length} passages)`), q),
      h("p", { class: "help", style: { marginBottom: "12px" } }, "Every passage any agent retrieved, with the question it answers and which agent found it (retrieval, a council role's own search, or a theme analyst)."), list);
  }

  // ---------------------------------------------------------------------- KG
  function kgTab() {
    const kg = out.kg;
    const box = h("div", { id: "kgGraph" });
    const side = h("div", { class: "col" });
    const detail = h("div", { class: "card" }, h("p", { class: "muted small" }, "Click a node to see its neighbours and the passages behind each link."));
    const themes = (kg.themes || []).map((t) => h("div", { class: "theme-card", style: { borderLeftColor: COMMUNITY_COLORS[t.community % COMMUNITY_COLORS.length] } },
      h("div", { class: "row between" }, h("b", {}, t.label), h("span", { class: "chip" }, `${t.size} terms`)),
      h("p", { class: "small", style: { margin: "6px 0" } }, withCitations(t.summary, evBy)),
      h("div", { class: "tag-list" }, t.terms.slice(0, 6).map((x) => h("span", { class: "chip outline" }, x)))));
    side.append(detail,
      h("div", { class: "card" }, h("h3", {}, "Themes (communities)"), h("div", { class: "spacer" }), themes.length ? themes : h("p", { class: "muted small" }, "No themes were labelled.")),
      kg.bridges?.length ? h("div", { class: "card" }, h("h3", {}, "Bridges"), h("p", { class: "help" }, "Concepts that connect otherwise separate themes (high betweenness)."),
        h("div", { class: "tag-list", style: { marginTop: "8px" } }, kg.bridges.slice(0, 10).map((b) => h("span", { class: "chip accent" }, b.label)))) : null,
      kg.holes?.length ? h("div", { class: "card" }, h("h3", {}, "Structural holes"), h("p", { class: "help" }, "Theme pairs that the evidence rarely links; the scenario wildcard draws on the largest gap."),
        kg.holes.slice(0, 4).map((x) => h("div", { class: "small", style: { marginTop: "6px" } }, `Community ${x.a} ↔ ${x.b} · gap ${x.gap}`))) : null);
    requestAnimationFrame(() => {
      if (!window.cytoscape) return mount(box, h("div", { class: "empty" }, "Graph library unavailable. See knowledge_graph.json in Downloads."));
      const maxPr = Math.max(...kg.nodes.map((n) => n.pagerank), 0.0001);
      const bridgeKeys = new Set((kg.bridges || []).map((b) => b.key));
      const degree = {};
      kg.edges.forEach((e) => { degree[e.source] = (degree[e.source] || 0) + 1; degree[e.target] = (degree[e.target] || 0) + 1; });
      kgGraph = window.cytoscape({
        container: box,
        elements: [
          ...kg.nodes.map((n) => ({ data: { id: n.id, label: n.label, size: 18 + 42 * Math.sqrt(n.pagerank / maxPr), color: COMMUNITY_COLORS[(n.community ?? 0) % COMMUNITY_COLORS.length], bridge: bridgeKeys.has(n.id) ? 1 : 0 } })),
          ...kg.edges.map((e, i) => ({ data: { id: `e${i}`, source: e.source, target: e.target, w: Math.min(6, 1 + e.weight / 2), typed: e.relations?.length ? 1 : 0, label: e.relations?.[0]?.type || "" } })),
        ],
        style: [
          { selector: "node", style: { width: "data(size)", height: "data(size)", "background-color": "data(color)", label: "data(label)", "font-size": 11, "text-valign": "bottom", "text-margin-y": 4, color: "#16201D", "text-outline-color": "#FFFDF8", "text-outline-width": 2, "font-family": "Inter, Segoe UI, sans-serif" } },
          { selector: "node[bridge = 1]", style: { "border-width": 3, "border-color": "#16201D" } },
          { selector: "edge", style: { width: "data(w)", "line-color": "#D3CBBC", "curve-style": "haystack", opacity: 0.8 } },
          { selector: "edge[typed = 1]", style: { "line-color": "#E39A7E", label: "data(label)", "font-size": 9, color: "#C8431A", "curve-style": "bezier" } },
          { selector: ".dim", style: { opacity: 0.15 } },
          { selector: "node:selected", style: { "border-width": 4, "border-color": "#C8431A" } },
        ],
        layout: { name: "cose", animate: false, nodeRepulsion: 9000, idealEdgeLength: 90, padding: 20, randomize: false },
        wheelSensitivity: 0.25,
      });
      kgGraph.on("tap", "node", (ev) => {
        const n = ev.target;
        kgGraph.elements().addClass("dim");
        n.closedNeighborhood().removeClass("dim");
        const node = kg.nodes.find((x) => x.id === n.id());
        const edges = kg.edges.filter((e) => e.source === n.id() || e.target === n.id()).sort((a, b) => b.weight - a.weight).slice(0, 8);
        mount(detail, h("div", { class: "row between" }, h("h3", {}, node.label), h("span", { class: "chip" }, `PageRank ${node.pagerank.toFixed(3)}`)),
          h("div", { class: "tiny muted", style: { margin: "4px 0 10px" } }, `degree ${degree[node.id] || 0} · community ${node.community}${bridgeKeys.has(node.id) ? " · bridge" : ""}`),
          edges.map((e) => {
            const other = e.source === n.id() ? e.target : e.source;
            const lbl = kg.nodes.find((x) => x.id === other)?.label || other;
            return h("div", { class: "small", style: { padding: "5px 0", borderBottom: "1px solid var(--line)" } },
              h("b", {}, lbl), ` · weight ${e.weight}${e.pmi !== undefined ? ` · PMI ${(+e.pmi).toFixed(2)}` : ""} `,
              e.relations?.map((r) => h("span", { class: "chip accent" }, r.type)),
              h("div", {}, (e.evidence || []).filter((s) => /^S\d+$/.test(s)).slice(0, 4).map((s) => citeChip(s, evBy))));
          }));
      });
      kgGraph.on("tap", (ev) => { if (ev.target === kgGraph) kgGraph.elements().removeClass("dim"); });
    });
    return h("div", { class: "results-layout" },
      h("div", {}, box, h("p", { class: "help", style: { marginTop: "8px" } }, `${kg.nodes.length} entities · ${kg.edges.length} links (disparity-filter backbone of PMI-weighted co-occurrence) · node size = PageRank · colour = Louvain community · dark ring = bridge`)),
      side);
  }

  // ----------------------------------------------------------------- council
  function councilTab() {
    const c = out.council;
    const final = c.rounds[c.rounds.length - 1];
    const roles = Object.values(final);
    const cell = (p, option) => {
      const a = p.assessments.find((x) => x.option === option);
      const st = a?.stance || "abstain";
      const td = h("td", { class: `st-${st}` }, h("div", { class: "verdict" }, st));
      if (a) {
        td.append(h("div", { class: "tiny", style: { marginTop: "3px" } }, a.rationale.length > 110 ? a.rationale.slice(0, 110).replace(/\[S[\d, S]*\]?$/, "") + "…" : a.rationale.replace(/\[(S\d+(,\s*S\d+)*)\]/g, "")));
        td.addEventListener("mouseenter", () => showPopover(td, [h("b", {}, `${p.role} on “${option}”: ${st}`), h("p", { style: { marginTop: "6px" } }, a.rationale),
          a.conditions?.length ? h("div", {}, h("b", { class: "tiny" }, "Conditions: "), a.conditions.join("; ")) : null]));
        td.addEventListener("mouseleave", hidePopover);
      }
      return td;
    };
    const matrix = h("table", { class: "matrix" },
      h("thead", {}, h("tr", {}, h("th", {}, "Role"), c.options.map((o) => h("th", {}, o)))),
      h("tbody", {},
        roles.map((p) => h("tr", {}, h("td", { class: "role" }, p.role), c.options.map((o) => cell(p, o)))),
        h("tr", {}, h("td", { class: "role" }, "Verdict (computed)"), c.options.map((o) => {
          const v = c.verdicts[o];
          const cls = v.verdict.startsWith("endorsed") ? "st-support" : v.verdict === "rejected" ? "st-oppose" : "st-modify";
          return h("td", { class: cls, style: { cursor: "default" } }, h("div", { class: "verdict" }, v.verdict), h("div", { class: "tiny" }, `agreement ${fmt.pct(v.agreement)} · ${Object.entries(v.counts).map(([k, n]) => `${n} ${k}`).join(", ")}`));
        }))));
    const syn = c.synthesis;
    const conv = c.convergence || [];
    const convSvg = conv.length > 1 ? (() => {
      const W = 260, H = 70;
      const pts = conv.map((v, i) => `${10 + (i * (W - 20)) / (conv.length - 1)},${H - 10 - v * (H - 20)}`).join(" ");
      return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><polyline points="${pts}" fill="none" stroke="#C8431A" stroke-width="2.5"/>${conv.map((v, i) => `<circle cx="${10 + (i * (W - 20)) / (conv.length - 1)}" cy="${H - 10 - v * (H - 20)}" r="4" fill="#C8431A"/>`).join("")}</svg>`;
    })() : null;
    const mamca = c.mamca;
    return h("div", { class: "col" },
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, icon("users"), c.motion), h("span", { class: "chip accent" }, cfg.catalog.protocols[c.protocol]?.label)),
        h("div", { style: { overflowX: "auto" } }, matrix),
        h("p", { class: "help", style: { marginTop: "8px" } }, "Hover a cell for the role's full rationale and conditions. Verdicts are counted from stances in code: endorsed when at least two thirds support or accept with changes; rejected when opposition outweighs support.")),
      h("div", { class: "grid2" },
        h("div", { class: "card" }, h("h3", {}, "Chair synthesis"), h("div", { class: "spacer" }),
          h("p", {}, withCitations(syn.summary, evBy)),
          syn.agreements?.length ? [h("div", { class: "section-title", style: { marginTop: "10px" } }, "Agreement"), h("ul", {}, syn.agreements.map((x) => h("li", { class: "small" }, withCitations(x, evBy))))] : null,
          syn.disagreements?.length ? [h("div", { class: "section-title" }, "Dissent"), h("ul", {}, syn.disagreements.map((x) => h("li", { class: "small" }, withCitations(x, evBy))))] : null,
          syn.recommendations?.length ? [h("div", { class: "section-title" }, "Recommendations"), h("ul", {}, syn.recommendations.map((x) => h("li", { class: "small" }, withCitations(x, evBy))))] : null),
        h("div", { class: "col" },
          conv.length > 1 ? h("div", { class: "card" }, h("h3", {}, "Convergence by round"), h("div", { html: convSvg, style: { marginTop: "8px" } }), h("div", { class: "tiny muted" }, conv.map((v, i) => `R${i + 1}: ${fmt.pct(v)}`).join(" · "))) : null,
          c.stance_changes?.length ? h("div", { class: "card" }, h("h3", {}, `Stance changes (${c.stance_changes.length})`), c.stance_changes.map((s) => h("div", { class: "small", style: { padding: "6px 0", borderBottom: "1px solid var(--line)" } },
            h("b", {}, s.role), ` · round ${s.round} · ${s.option}: `, h("span", { class: `chip st-${s.from}` }, s.from), " → ", h("span", { class: `chip st-${s.to}` }, s.to),
            h("div", { class: "tiny muted" }, s.reason)))) : null,
          h("div", { class: "card" }, h("h3", {}, `Agent tool calls (${(c.tool_log || []).length})`), h("p", { class: "help" }, "Each role researched with its own permitted tools before taking a position."),
            h("div", { class: "log", style: { marginTop: "8px" } }, (c.tool_log || []).map((t) => h("div", {}, `${t.role} → ${t.action}${t.args ? " " + JSON.stringify(t.args) : ""}`)))))),
      mamca ? h("div", { class: "card" }, h("h3", {}, "MAMCA · weighted scores per actor"), h("div", { class: "spacer" }),
        h("table", { class: "matrix" }, h("thead", {}, h("tr", {}, h("th", {}, "Actor"), mamca.ranking.map((o) => h("th", {}, o)))),
          h("tbody", {}, Object.entries(mamca.weighted).map(([role, row]) => h("tr", {}, h("td", { class: "role" }, role), mamca.ranking.map((o) => h("td", { style: { background: `rgba(79,70,229,${(row[o] || 0) / 6})`, cursor: "default" } }, (row[o] ?? 0).toFixed(2))))),
            h("tr", {}, h("td", { class: "role" }, "Mean"), mamca.ranking.map((o) => h("td", { class: "st-support", style: { cursor: "default" } }, h("b", {}, mamca.overall[o].toFixed(2))))))),
        h("p", { class: "help", style: { marginTop: "8px" } }, `Criteria: ${mamca.criteria.join(", ")}. Each actor's weights are normalised to 100; scores are 1–5.`)) : null);
  }

  // --------------------------------------------------------------- scenarios
  function scenariosTab() {
    const s = out.scenarios;
    const [ax, ay] = s.axes;
    const q = s.quadrants;
    const card = (sc) => h("div", { class: "scen-card" },
      h("div", { class: "poles" }, sc.poles.join(" · ")), h("h3", {}, sc.name),
      h("p", { class: "small" }, withCitations(sc.narrative, evBy)),
      sc.signposts?.length ? h("div", {}, h("div", { class: "section-title", style: { marginTop: "8px" } }, "Signposts"), h("div", { class: "tag-list" }, sc.signposts.map((x) => h("span", { class: "chip outline" }, x)))) : null);
    return h("div", { class: "col" },
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, `Scenarios for ${s.horizon}`), h("span", { class: "tiny muted" }, "Axes = the two drivers with the highest importance × uncertainty, chosen in code")),
        h("div", { class: "scen-grid" },
          h("div", {}), h("div", { class: "scen-axis-x" }, `${ax.name}: ${ax.poles[0]}  ←→  ${ax.poles[1]}`),
          h("div", { class: "scen-axis-y" }, `${ay.name}: ${ay.poles[0]}  ←→  ${ay.poles[1]}`),
          card(q[0]), card(q[2] || q[1]),
          card(q[1]), card(q[3] || q[0]))),
      s.wildcard ? h("div", { class: "wildcard" }, h("div", { class: "tiny", style: { opacity: .8, textTransform: "uppercase", letterSpacing: ".06em" } }, `Wildcard · from a structural hole between ${s.wildcard.themes.join(" and ")}`),
        h("h3", { style: { margin: "6px 0" } }, s.wildcard.name), h("p", { class: "small" }, withCitations(s.wildcard.narrative, evBy))) : null,
      h("div", { class: "card" }, h("h3", {}, "Drivers"), h("div", { class: "spacer" }),
        h("table", { class: "calls-table" }, h("thead", {}, h("tr", {}, h("th", {}, "Driver"), h("th", {}, "Importance"), h("th", {}, "Uncertainty"), h("th", {}, "Poles"), h("th", {}, "Evidence"))),
          h("tbody", {}, s.drivers.map((d) => h("tr", {}, h("td", {}, h("b", {}, d.name), s.axes.some((a) => a.name === d.name) ? h("span", { class: "chip accent", style: { marginLeft: "6px" } }, "axis") : null),
            h("td", {}, "●".repeat(d.importance)), h("td", {}, "●".repeat(d.uncertainty)), h("td", { class: "small" }, d.poles.join(" ↔ ")),
            h("td", {}, d.evidence && evBy[d.evidence] ? citeChip(d.evidence, evBy) : "—")))))));
  }

  // ----------------------------------------------------------------- quality
  function qualityTab() {
    const g = run.state.guardrails || [];
    const steps = spec.steps.map((s) => ({ s, st: run.state.steps[s.id] || {} }));
    const u = run.state.usage || {};
    return h("div", { class: "grid2" },
      h("div", { class: "col" }, qualityCard(),
        h("div", { class: "card" }, h("h3", {}, "Run"), h("div", { class: "spacer" }),
          h("dl", { class: "kv" }, h("dt", {}, "Model"), h("dd", {}, run.state.model), h("dt", {}, "Model calls"), h("dd", {}, `${u.calls}/${u.max_calls}`),
            h("dt", {}, "Tokens"), h("dd", {}, `${fmt.num(u.tokens_in)} in · ${fmt.num(u.tokens_out)} out`),
            h("dt", {}, "Status"), h("dd", {}, run.status)),
          h("div", { class: "hr" }),
          steps.map(({ s, st }) => h("div", { class: "row between small", style: { padding: "3px 0" } }, h("span", {}, s.title),
            h("span", { class: "mono muted" }, st.seconds !== undefined ? fmt.secs(st.seconds) : st.status || "—"),
            st.gate ? h("span", { class: `chip ${st.gate.approved ? "ok" : "bad"}` }, st.gate.approved ? "approved" : "rejected") : null)))),
      h("div", { class: "card" }, h("h3", {}, icon("shield"), `Guardrail log (${g.length})`), h("p", { class: "help" }, "Everything the guardrails did during the run: quarantined injections, blocked tools or URLs, removed claims, reviewer edits, fallbacks."),
        h("div", { class: "col", style: { gap: "6px", marginTop: "10px" } }, g.length ? g.map((x) => h("div", { class: "note warning" }, h("span", { class: "chip warn" }, x.kind.replace(/_/g, " ")), h("div", { class: "small" }, x.message)))
          : h("div", { class: "note ok" }, icon("check"), "No guardrail interventions were needed."))));
  }

  function downloadsTab() {
    const files = out.files || [];
    const desc = {
      "report.md": "Checked report (Markdown) with sources", "report.html": "Checked report as a standalone web page", "evidence.json": "Evidence pack with source text",
      "knowledge_graph.json": "Entities, links, communities, bridges, themes", "council.json": "Positions per round, verdicts, synthesis, tool log",
      "scenarios.json": "Drivers, axes, scenarios, wildcard", "run_spec.json": "The compiled spec that ran (prompts, tools, budget)",
      "guardrail_log.json": "Guardrail interventions", "trace.json": "Every event and model call (prompts are in the app's call view)",
      "avant_outputs.zip": "Everything above in one archive",
    };
    if (!out.released) return h("div", { class: "card empty" }, h("h3", {}, "Not released"), h("p", {}, "Outputs are released after the run completes and you approve the release gate."));
    return h("div", { class: "card" }, h("h3", {}, icon("download"), "Downloads"), h("div", { class: "spacer" }),
      h("div", { class: "files" }, files.map((f) => h("a", { class: "file", href: `/api/runs/${runId}/files/${encodeURIComponent(f)}`, download: f },
        h("span", { class: "ext" }, f.split(".").pop()), h("div", {}, h("b", { class: "small" }, f), h("div", { class: "tiny muted" }, desc[f] || ""))))));
  }

  function draw() {
    kgGraph?.destroy();
    kgGraph = null;
    const views = { report: reportTab, evidence: evidenceTab, kg: kgTab, council: councilTab, scenarios: scenariosTab, quality: qualityTab, downloads: downloadsTab };
    const items = [
      { id: "report", label: "Report", icon: "doc" },
      { id: "evidence", label: "Evidence", icon: "file", count: evidence.length },
      out.kg ? { id: "kg", label: "Knowledge graph", icon: "graph" } : null,
      out.council?.synthesis ? { id: "council", label: "Council", icon: "users" } : null,
      out.scenarios ? { id: "scenarios", label: "Scenarios", icon: "spark" } : null,
      { id: "quality", label: "Quality & guardrails", icon: "shield", count: (run.state.guardrails || []).length },
      { id: "downloads", label: "Downloads", icon: "download" },
    ].filter(Boolean);
    mount(root, tabs(items, tab, (t) => { tab = t; draw(); }), views[tab]());
  }

  mount(view,
    h("div", { class: "plan-head" },
      h("div", {}, h("div", { class: "row wrap", style: { marginBottom: "6px" } },
        h("span", { class: `chip ${out.released ? "ok" : "warn"}` }, out.released ? "released" : "not released"),
        h("span", { class: "chip" }, run.state.model),
        run.state.simulated ? h("span", { class: "chip warn" }, "simulated output") : null),
      h("h1", {}, out.report.title)),
      h("div", { class: "row" }, h("a", { class: "btn", href: `#/run/${runId}` }, "Run trace"), h("a", { class: "btn", href: `#/plan/${spec.plan_id}` }, "Edit plan & rerun"),
        out.released ? h("a", { class: "btn primary", href: `/api/runs/${runId}/files/avant_outputs.zip` }, icon("download"), "Download all") : null)),
    root);
  draw();
  return () => kgGraph?.destroy();
}
