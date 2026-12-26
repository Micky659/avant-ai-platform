// Two drawings for the Lab: the route of a pipeline and the knowledge graph. Both are plain SVG and come out the same every time.
import { h, mount, svg } from "./core.js";

/* The steps from top to bottom. The first track leads to the report. A second track holds side results that never enter it. */
const ROW = 50, X = [20, 46];
export function route(steps, { picked, states, onPick }) {
  const at = Object.fromEntries(steps.map((s, i) => [s.id, i])), main = new Set();
  const climb = (id) => { if (main.has(id) || at[id] === undefined) return; main.add(id); (steps[at[id]].depends_on || []).forEach(climb); };
  climb(steps.at(-1)?.id);
  const x = (s) => X[main.has(s.id) ? 0 : 1], y = (s) => at[s.id] * ROW + ROW / 2, state = (s) => (states ? states[s.id]?.status || "pending" : "plan");
  const draw = svg("svg", { width: 64, height: steps.length * ROW, class: "rails", "aria-hidden": "true" });
  for (const s of steps) for (const id of s.depends_on || []) {
    const d = steps[at[id]];
    if (!d) continue;
    const [x1, y1, x2, y2] = [x(d), y(d), x(s), y(s)];
    draw.append(svg("path", { class: `rail ${["done", "running", "awaiting_approval"].includes(state(s)) || !states ? "on" : ""}`, d: x1 === x2 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}C${x1} ${y1 + ROW * 0.6} ${x2} ${y2 - ROW * 0.6} ${x2} ${y2}` }));
  }
  for (const s of steps) {
    draw.append(s.agent ? svg("rect", { x: x(s) - 7, y: y(s) - 7, width: 14, height: 14, rx: 2, class: `stop model ${state(s)}` }) : svg("circle", { cx: x(s), cy: y(s), r: 7, class: `stop ${state(s)}` }));
    if (s.gate) draw.append(svg("path", { class: "barrier", d: `M${x(s) - 11} ${y(s) + ROW / 2}h22` }));
  }
  return h("div", { class: "route" }, draw, h("ol", {}, steps.map((s) => h("li", {}, h("button", { type: "button", "aria-current": s.id === picked ? "true" : null, onclick: () => onPick(s.id) }, h("span", {}, s.title), s.gate ? h("small", {}, states?.[s.id]?.gate ? (states[s.id].gate.approved ? "Approved" : "Returned") : "Stops for you") : null)))));
}
export const routeKey = () => h("p", { class: "route-key" }, h("span", {}, svg("svg", { width: 16, height: 16, "aria-hidden": "true" }, svg("circle", { cx: 8, cy: 8, r: 6, class: "stop plan" })), "Code"), h("span", {}, svg("svg", { width: 16, height: 16, "aria-hidden": "true" }, svg("rect", { x: 2, y: 2, width: 12, height: 12, rx: 2, class: "stop model plan" })), "A model"), h("span", {}, svg("svg", { width: 22, height: 16, "aria-hidden": "true" }, svg("path", { d: "M1 8h20", class: "barrier" })), "Waits for a person"));

/* Terms pull towards the terms they share passages with and push all others away. No randomness. */
function place(nodes, edges, W, H) {
  const groups = [...new Set(nodes.map((n) => n.community))], P = new Map();
  nodes.forEach((n, i) => { const g = (groups.indexOf(n.community) / groups.length) * Math.PI * 2, t = i * 2.39996, r = 14 * Math.sqrt(i + 1); P.set(n.id, { x: Math.cos(g) * 210 + Math.cos(t) * r, y: Math.sin(g) * 150 + Math.sin(t) * r, g }); });
  const all = [...P.values()], links = edges.map((e) => [P.get(e.source), P.get(e.target), e.weight]).filter(([a, b]) => a && b), k = 74;
  for (let step = 0; step < 420; step++) {
    const heat = 22 * (1 - step / 420) + 0.4;
    for (const p of all) { p.dx = -p.x * 0.012 + (Math.cos(p.g) * 170 - p.x) * 0.02; p.dy = -p.y * 0.016 + (Math.sin(p.g) * 120 - p.y) * 0.02; }
    for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) {
      const a = all[i], b = all[j], dx = a.x - b.x || 0.1, dy = (a.y - b.y || 0.1) * 1.5, d2 = dx * dx + dy * dy, f = (k * k) / d2;
      a.dx += dx * f * 0.09; b.dx -= dx * f * 0.09; a.dy += dy * f * 0.09; b.dy -= dy * f * 0.09;
    }
    for (const [a, b, w] of links) { const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, f = ((d - k) / d) * Math.min(0.14, 0.05 + w * 0.012); a.dx += dx * f; b.dx -= dx * f; a.dy += dy * f; b.dy -= dy * f; }
    for (const p of all) { const d = Math.hypot(p.dx, p.dy) || 1, m = Math.min(d, heat); p.x += (p.dx / d) * m; p.y += (p.dy / d) * m; }
  }
  const [x0, x1] = [Math.min(...all.map((p) => p.x)), Math.max(...all.map((p) => p.x))], [y0, y1] = [Math.min(...all.map((p) => p.y)), Math.max(...all.map((p) => p.y))];
  for (const p of all) { p.x = 70 + ((p.x - x0) / (x1 - x0 || 1)) * (W - 140); p.y = 34 + ((p.y - y0) / (y1 - y0 || 1)) * (H - 76); }
  return P;
}
/* `show({ node })` or `show({ community })` lifts a part out; everything else steps back. */
export function graph(kg, onPick) {
  const W = 860, H = 580, P = place(kg.nodes, kg.edges, W, H), top = Math.max(...kg.nodes.map((n) => n.pagerank), 1e-6), box = h("div", { class: "graph" });
  const named = new Set([...kg.nodes].sort((a, b) => b.pagerank - a.pagerank).slice(0, 14).map((n) => n.id));
  function show({ node, community } = {}) {
    const near = new Set(node ? [node, ...kg.edges.filter((e) => e.source === node || e.target === node).flatMap((e) => [e.source, e.target])] : community !== undefined ? kg.nodes.filter((n) => n.community === community).map((n) => n.id) : []);
    const live = near.size > 0, lines = kg.edges.map((e) => { const a = P.get(e.source), b = P.get(e.target), on = node ? e.source === node || e.target === node : near.has(e.source) && near.has(e.target); return a && b ? svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: live ? (on ? "on" : "off") : "", "stroke-width": Math.min(6, 1 + e.weight / 2) }) : null; });
    const dots = kg.nodes.map((n) => { const p = P.get(n.id), r = 6 + 15 * Math.sqrt(n.pagerank / top), on = near.has(n.id), g = svg("g", { class: `dot ${live ? (on ? "on" : "off") : ""} ${n.id === node ? "me" : ""}`, transform: `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})` }, svg("title", {}, n.label), svg("circle", { r: r.toFixed(1) }), (live ? on : named.has(n.id)) ? svg("text", { y: (r + 14).toFixed(1), "text-anchor": "middle" }, n.label) : null); g.addEventListener("click", () => onPick(n.id)); return g; });
    mount(box, svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Graph of ${kg.nodes.length} terms and ${kg.edges.length} links. The list beside it holds the same terms.` }, lines, dots));
  }
  show();
  return { box, show };
}
