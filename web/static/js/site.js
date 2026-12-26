import { tie } from "./tie.js";

const menu = document.querySelector(".menu"), nav = document.getElementById("nav");
menu?.addEventListener("click", () => {
  const open = menu.getAttribute("aria-expanded") !== "true";
  menu.setAttribute("aria-expanded", String(open));
  nav.classList.toggle("open", open);
});
nav?.addEventListener("click", () => { nav.classList.remove("open"); menu?.setAttribute("aria-expanded", "false"); });

/* The question travels to the app in this tab's storage, never in an address. */
const ask = document.getElementById("ask");
ask?.addEventListener("submit", (e) => { e.preventDefault(); sessionStorage.setItem("avant.goal", ask.querySelector("textarea").value); location.href = "/app#/build/new"; });

const bench = document.getElementById("bench");
if (bench) {
  const report = document.getElementById("reportSheet"), sources = document.getElementById("sourceSheet");
  const picked = () => bench.querySelector(".s.on");
  const panel = () => sources.querySelector("article:not([hidden])");
  const line = tie(bench, {
    from: picked, to: () => panel()?.querySelector("mark") || panel()?.querySelector(".hl-soft"), clipA: () => report, clipB: panel,
    kind: () => (picked()?.classList.contains("look") ? "look" : "otherwise"),
  });
  bench.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-pick]")) { e.preventDefault(); e.target.click(); }
  });
  bench.addEventListener("click", (e) => {
    const s = e.target.closest("[data-pick]");
    if (!s) return;
    for (const x of bench.querySelectorAll("[data-pick]")) {
      x.classList.toggle("on", x === s);
      x.setAttribute("aria-pressed", String(x === s));
    }
    for (const a of sources.children) a.hidden = a.dataset.for !== s.dataset.pick;
    line.draw(true);
    if (!matchMedia("(min-width: 900px)").matches) sources.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  document.fonts.ready.then(() => requestAnimationFrame(() => line.draw(true)));
}
