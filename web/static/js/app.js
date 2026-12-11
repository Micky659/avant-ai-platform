// Router, workflow stepper and shared context.
import { h, mount, toast } from "./ui.js";
import { config } from "./api.js";
import { settings, openSettings } from "./settings.js";
import { startView } from "./views/start.js";
import { planView } from "./views/plan.js";
import { specView } from "./views/spec.js";
import { runView } from "./views/run.js";
import { resultsView } from "./views/results.js";

const CTX_KEY = "avant.ctx";
export const ctx = {
  ...JSON.parse(sessionStorage.getItem(CTX_KEY) || "{}"),
  set(patch) {
    Object.assign(this, patch);
    const { set, ...plain } = this;
    sessionStorage.setItem(CTX_KEY, JSON.stringify(plain));
    drawStepper();
  },
};

const STEPS = [
  { id: "describe", label: "Describe", href: () => (ctx.project ? `#/project/${ctx.project}` : "#/") },
  { id: "plan", label: "Plan", href: () => ctx.plan && `#/plan/${ctx.plan}` },
  { id: "compile", label: "Compile", href: () => ctx.spec && `#/spec/${ctx.spec}` },
  { id: "run", label: "Run", href: () => ctx.run && `#/run/${ctx.run}` },
  { id: "results", label: "Results", href: () => ctx.run && ctx.runDone && `#/results/${ctx.run}` },
];
let current = "describe";

function drawStepper() {
  const idx = STEPS.findIndex((s) => s.id === current);
  mount(document.getElementById("stepper"), STEPS.map((s, i) => {
    const href = s.href();
    return h("a", { href: href || "#", class: `${i === idx ? "active" : ""} ${i < idx ? "done" : ""} ${href ? "" : "disabled"}`,
      "aria-current": i === idx ? "step" : null }, h("span", { class: "n" }, i < idx ? "✓" : i + 1), h("span", { class: "l" }, s.label));
  }));
}

function drawMode() {
  const btn = document.getElementById("modeBtn");
  const l = settings.label();
  btn.className = `mode-pill ${l.cls}`;
  mount(btn, h("span", { class: "dot" }), l.text);
}

let cleanup = null;
async function route() {
  if (cleanup) { cleanup(); cleanup = null; }
  const view = document.getElementById("view");
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const [name, id] = parts;
  const routes = {
    "": ["describe", () => startView(view, null)],
    project: ["describe", () => startView(view, id)],
    plan: ["plan", () => planView(view, id)],
    spec: ["compile", () => specView(view, id)],
    run: ["run", () => runView(view, id)],
    results: ["results", () => resultsView(view, id)],
  };
  const [step, fn] = routes[name] || routes[""];
  current = step;
  drawStepper();
  window.scrollTo(0, 0);
  try {
    cleanup = (await fn()) || null;
  } catch (e) {
    console.error(e);
    mount(view, h("div", { class: "empty" }, h("h3", {}, "Something went wrong"), h("p", {}, e.message || String(e)),
      h("a", { class: "btn", href: "#/" }, "Start over")));
  }
}

export function go(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

window.addEventListener("hashchange", route);
document.getElementById("modeBtn").addEventListener("click", async () => openSettings(await config(true).catch(() => null)));
settings.onChange(drawMode);
drawMode();
route();
config().then((c) => {
  document.getElementById("repoLink").href = c.repo_url;
  if (!sessionStorage.getItem("avant.welcomed") && c.demo.enabled) {
    sessionStorage.setItem("avant.welcomed", "1");
    toast("Tip: you can try one real run with the demo key, or use your own key, under the mode button at the top.");
  }
}).catch(() => {});
