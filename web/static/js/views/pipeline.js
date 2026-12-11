// Pipeline graph: steps laid out in phase lanes, coloured by category, gates outlined in amber.
// Shared by the plan studio and the run view (which also colours nodes by status).
import { h, mount } from "../ui.js";

export const PHASES = [
  ["Prepare", ["ingest", "clean", "chunk", "index"]],
  ["Retrieve", ["queries", "retrieve"]],
  ["Graph", ["kg_build", "kg_analyze", "themes"]],
  ["Council", ["council_positions", "council_rounds", "council_synthesis"]],
  ["Scenarios", ["scenarios"]],
  ["Report", ["report", "verify", "render"]],
];
const STATUS_COLOR = { done: "#1E7A5A", running: "#C8431A", awaiting_approval: "#D08A1E", failed: "#B42318", rejected: "#B42318" };

function layout(steps) {
  const used = PHASES.filter(([, kinds]) => steps.some((s) => kinds.includes(s.kind)));
  const pos = {};
  used.forEach(([, kinds], col) => {
    steps.filter((s) => kinds.includes(s.kind)).forEach((s, row) => { pos[s.id] = { x: col * 210, y: 70 + row * 112 }; });
  });
  return { used, pos };
}

function elements(steps, cat, statuses) {
  const { used, pos } = layout(steps);
  const els = used.map(([label], col) => ({ data: { id: `lane-${label}`, label: label.toUpperCase(), lane: 1 }, position: { x: col * 210, y: 0 }, selectable: false, grabbable: false }));
  for (const s of steps) {
    const spec = cat.steps[s.kind];
    const method = s.method && spec.methods?.[s.method]?.label;
    const st = statuses?.[s.id]?.status;
    els.push({
      data: { id: s.id, label: `${s.title}${method ? "\n" + method : ""}${s.gate ? "\n⏸ human gate" : ""}`,
        color: STATUS_COLOR[st] || cat.categories[spec.category].color, gate: s.gate ? 1 : 0, faded: statuses && (!st || st === "pending") ? 1 : 0 },
      position: pos[s.id],
    });
    for (const d of s.depends_on) els.push({ data: { id: `${d}->${s.id}`, source: d, target: s.id } });
  }
  return els;
}

const STYLE = [
  { selector: "node", style: {
    shape: "round-rectangle", width: 170, height: 72, "background-color": "#FFFDF8", "border-width": 2, "border-color": "data(color)",
    label: "data(label)", "text-wrap": "wrap", "text-max-width": 150, "font-size": 11.5, "font-weight": 600, color: "#16201D",
    "text-valign": "center", "text-halign": "center", "font-family": "Inter, Segoe UI, system-ui, sans-serif", "line-height": 1.3,
  } },
  { selector: "node[gate = 1]", style: { "border-width": 3, "border-color": "#D08A1E", "border-style": "double", "background-color": "#FBF1DC" } },
  { selector: "node[faded = 1]", style: { opacity: 0.55 } },
  { selector: "node[lane = 1]", style: {
    shape: "round-rectangle", width: 170, height: 26, "background-color": "#FBE9DF", "border-width": 0, color: "#C8431A", "font-size": 10.5,
    "font-weight": 700, events: "no", "text-valign": "center",
  } },
  { selector: "node:selected", style: { "overlay-color": "#C8431A", "overlay-opacity": 0.12, "overlay-padding": 6, "border-width": 3 } },
  { selector: "edge", style: {
    width: 2, "line-color": "#D3CBBC", "target-arrow-color": "#A3ADA8", "target-arrow-shape": "triangle", "curve-style": "bezier",
    "arrow-scale": 0.9,
  } },
];

export function drawPipeline(box, steps, cat, selected, onSelect, statuses) {
  if (!window.cytoscape) return fallback(box, steps, cat, selected, onSelect, statuses);
  const cy = window.cytoscape({
    container: box, elements: elements(steps, cat, statuses), style: STYLE, layout: { name: "preset", padding: 30 },
    userZoomingEnabled: false, minZoom: 0.3, maxZoom: 1.6, autoungrabify: true, boxSelectionEnabled: false,
  });
  if (selected) cy.getElementById(selected).select();
  cy.on("tap", "node", (e) => {
    if (e.target.data("lane")) return;
    cy.nodes().unselect();
    e.target.select();
    onSelect && onSelect(e.target.id());
  });
  const refit = () => { cy.resize(); cy.fit(undefined, 30); };
  refit();
  setTimeout(refit, 80);
  const ro = new ResizeObserver(refit);
  ro.observe(box);
  return {
    fit: (_, p) => cy.fit(undefined, p || 30),
    destroy: () => { ro.disconnect(); cy.destroy(); },
    update(newSteps, c, st) {
      const sel = cy.$("node:selected").id();
      cy.elements().remove();
      cy.add(elements(newSteps, c, st));
      if (sel) cy.getElementById(sel).select();
    },
  };
}

function fallback(box, steps, cat, selected, onSelect, statuses) {
  const draw = (st) => mount(box, h("div", { style: { display: "flex", gap: "14px", padding: "20px", overflowX: "auto" } },
    PHASES.filter(([, k]) => steps.some((s) => k.includes(s.kind))).map(([label, kinds]) => h("div", { style: { minWidth: "170px" } },
      h("div", { class: "section-title" }, label),
      steps.filter((s) => kinds.includes(s.kind)).map((s) => h("button", {
        class: "method-card", style: { width: "100%", marginBottom: "8px", borderColor: STATUS_COLOR[st?.[s.id]?.status] || cat.categories[cat.steps[s.kind].category].color,
          background: s.gate ? "#FBF1DC" : "#FFFDF8" },
        onclick: () => onSelect && onSelect(s.id),
      }, h("div", {}, h("div", { class: "t" }, s.title), s.gate ? h("div", { class: "d" }, "⏸ human gate") : null)))))));
  draw(statuses);
  return { fit() {}, destroy() {}, update: (ns, c, st) => { steps = ns; draw(st); } };
}
