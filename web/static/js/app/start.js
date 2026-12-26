// The first screen: one question, two ways in, and what you were working on.
import { api, area, button, go, h, linkBtn, mount, title, when } from "./core.js";
import { runState } from "./lab.js";

const CHECK = { new: "Not checked yet", draft: "Not checked yet", checking: "Check is running", checked: "Checked", returned: "Returned", released: "Released" };

export async function start(view, cf) {
  title("");
  const [checks, builds] = await Promise.all([api.get("/checks"), api.get("/projects")]);
  const goal = area({ rows: 4, maxlength: 4000, id: "goal", placeholder: "For example: Do lower speed limits in cities reduce serious injuries, and what do they cost?" });
  const build = async () => { const p = await api.post("/projects", { goal: goal.value }); go(`#/build/project/${p.id}?find=1`); };
  const recent = [...builds.map((p) => ({ href: `#/build/project/${p.id}`, name: p.goal, state: p.run ? runState(p.run) : "Being planned", kind: "Report you are building", at: p.updated || p.created })),
    ...checks.map((c) => ({ href: `#/check/${c.id}`, name: c.title, state: CHECK[c.status], kind: c.recorded ? "Sample check" : "Check", at: c.updated }))].sort((a, b) => b.at - a.at).slice(0, 6);
  mount(view, h("div", { class: "page" }, h("h1", {}, "What do you want to do?"),
    h("div", { class: "doors" },
      h("section", { class: "paper door" }, h("h2", {}, h("label", { for: "goal" }, "Build a report")), h("p", { class: "soft" }, "Ask a question. Avant looks for sources, plans the research and writes a draft in which each statement points to its passage. You approve the sources, the plan and the result."), goal,
        h("div", { class: "row" }, button("Find sources and plan", { kind: "primary", onClick: build }), linkBtn("See a finished one", "#/build/run/recorded", "quiet"))),
      h("section", { class: "paper source door" }, h("h2", {}, "Check a report"), h("p", {}, "Bring a finished report and the documents it cites, whoever or whatever wrote it. Avant shows each sentence beside its source and marks what does not match. Your Word file comes back with comments and corrections."),
        h("div", { class: "row" }, linkBtn(cf.uploads === "sample" ? "Check a report" : "Choose your report", "#/checks/new", "primary"), linkBtn("Try the sample", "#/sample", "quiet")))),
    recent.length ? h("section", { class: "stack s2 after" }, h("h2", {}, "Go on where you stopped"), h("ul", { class: "register paper" }, recent.map((r) => h("li", {}, h("div", {}, h("a", { class: "name", href: r.href }, r.name.length > 120 ? `${r.name.slice(0, 120)}…` : r.name), h("p", { class: "soft" }, `${r.kind}, ${when(r.at)}`)), h("span", { class: "soft" }, r.state))))) : null,
    h("section", { class: "stack s2 after" }, h("h2", {}, "When the report has to become a decision"), h("ul", { class: "next-tools" }, [["#/decide/options", "Weigh options", "Each party weighs the criteria itself. Nobody is averaged away."], ["#/decide/vote", "Take a vote", "Fix the rule first, then collect named votes."], ["#/decide/envelope", "Seal your guess", "Write down the objections you expect, then compare with the real ones."], ["#/decide/positions", "Collect positions", "What organisations have really published, quoted and linked."], ["#/decide/challenge", "Invite challenges", "Let others question single sentences of a sealed report."]].map(([href, t, s]) => h("li", {}, h("a", { href }, t), h("span", { class: "soft" }, s)))))));
}
