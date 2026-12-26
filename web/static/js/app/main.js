// Shell and router. Addresses: #/start, #/build/..., #/checks, #/check/{id}/{tab}, #/decide/{kind}/{id}, #/drill. Old #/lab addresses still work. A share link adds ?k=.
import { ApiError, api, button, config, fail, go, h, linkBtn, loading, mount, setShareKey, title } from "./core.js";
import { modelLabel, openSettings, signIn } from "./settings.js";

const view = document.getElementById("view"), rail = document.getElementById("rail"), menu = document.getElementById("menuBtn");
const NAV = [
  ["", [["#/start", "Start"], ["#/build", "Build a report"], ["#/checks", "Check a report"]]],
  ["Decisions", [["#/decide/options", "Options"], ["#/decide/vote", "Votes"], ["#/decide/envelope", "Sealed envelopes"], ["#/decide/positions", "Published positions"], ["#/decide/challenge", "Challenge rounds"]]],
  ["Learn", [["#/build/run/recorded", "A finished pipeline"], ["#/drill", "Practice file"], ["/methods", "Methods"]]],
];
let leave = null, ticket = 0;

async function drawRail(guest = false) {
  const here = location.hash.split("?")[0].replace("#/lab", "#/build").replace("#/check/", "#/checks/").replace(/^#\/sample/, "#/checks");
  const cf = await config().catch(() => null);
  mount(rail, h("a", { class: "brand", href: "/" }, h("img", { src: new URL("../../img/logo.svg", import.meta.url).href, width: 30, height: 30, alt: "" }), h("span", {}, "Avant ", h("i", {}, "AI Platform"))),
    guest ? h("p", { class: "guest" }, "You opened a personal link. It shows this one item.") : NAV.map(([title, items]) => h("div", { class: "group" }, title ? h("h2", {}, title) : null, h("ul", {}, items.map(([href, label]) =>
      h("li", {}, h("a", { href, "aria-current": here === href || (here.startsWith(`${href}/`) && here !== "#/build/run/recorded") ? "page" : null }, label)))))),
    h("div", { class: "foot" }, guest ? null : h("button", { type: "button", class: "model", onclick: () => openSettings().catch(fail) }, h("span", {}, "Settings"), h("b", {}, modelLabel(cf))),
      h("a", { href: "/reader" }, "Reader page"), h("a", { href: "/accuracy" }, "How often it is wrong"), h("a", { href: "/terms" }, "Terms and limits")));
}
menu.addEventListener("click", () => { const open = !rail.classList.contains("open"); rail.classList.toggle("open", open); menu.setAttribute("aria-expanded", String(open)); });
rail.addEventListener("click", (e) => { if (e.target.closest("a")) { rail.classList.remove("open"); menu.setAttribute("aria-expanded", "false"); } });

async function route() {
  const mine = ++ticket;
  const [path, query] = location.hash.slice(1).split("?");
  const p = path.split("/").filter(Boolean), key = new URLSearchParams(query || "").get("k") || "";
  setShareKey(key);
  leave?.();
  leave = null;
  drawRail(!!key);
  title("");
  view.className = "";
  mount(view, loading("Loading"));
  try {
    const cf = await config();
    if (cf.accounts === "required" && !key && !(await api.get("/account")).account) {
      return mount(view, h("div", { class: "page narrow" }, h("h1", {}, "Sign in"), h("p", { class: "lead" }, "This server keeps the work of each person apart."), signIn()));
    }
    const out = await open(p, cf, new URLSearchParams(query || ""));
    if (mine !== ticket) return out?.();
    leave = out || null;
  } catch (e) {
    if (mine !== ticket) return;
    const lost = e instanceof ApiError && e.status === 404;
    if (!lost) console.error(e);
    mount(view, h("div", { class: "page narrow" }, h("h1", {}, lost ? "Nothing here" : "This page did not load"), h("p", { class: "lead" }, e.message),
      h("div", { class: "row" }, linkBtn("Go to the start", "#/start", "primary"), button("Try again", { onClick: () => { route(); } }))));
  }
  view.focus({ preventScroll: true });
  scrollTo(0, 0);
}

async function open([first, a, b], cf, query) {
  if (!first) return go("#/start");
  if (first === "start") return (await import("./start.js")).start(view, cf);
  if (first === "sample") {
    const c = await api.post("/checks/sample");
    history.replaceState(null, "", `#/check/${c.id}`);
    return route();
  }
  if (first === "checks" || first === "check") {
    const m = await import("./check.js");
    if (first === "checks") return a === "new" ? m.fresh(view, cf) : m.list(view, cf);
    return m.workspace(view, cf, a, b || "", query);
  }
  if (first === "decide") { const m = await import("./decide.js"); return b ? m.item(view, cf, a, b) : m.list(view, cf, a || "options"); }
  if (first === "drill") return (await import("./drill.js")).drill(view, cf);
  if (first === "build" || first === "lab") return (await import("./lab.js")).lab(view, cf, a, b, query);
  throw new ApiError(404, "This address does not lead anywhere.");
}

addEventListener("hashchange", route);
document.addEventListener("avant:settings", () => drawRail());
document.addEventListener("avant:open-settings", () => openSettings().catch(fail));
document.addEventListener("avant:reload", route);
route();
