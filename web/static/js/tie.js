// The line between a sentence and its passage. Shared by the front page and the check view.
const NS = "http://www.w3.org/2000/svg";
const el = (n, c) => { const e = document.createElementNS(NS, n); if (c) e.setAttribute("class", c); return e; };

/* `from` and `to` return elements (or null) inside `box`. `clipA` is the sheet around the sentence, `clipB` the sheet around the
   passage. The line stops in the margin of the second sheet, level with the passage, so it never crosses the text. */
export function tie(box, { from, to, clipA, clipB, kind }) {
  const svg = el("svg", "tie");
  svg.setAttribute("aria-hidden", "true");
  const halo = el("path", "halo"), thread = el("path", "thread"), a = el("circle"), b = el("circle");
  a.setAttribute("r", "4"); b.setAttribute("r", "4");
  svg.append(halo, thread, a, b);
  box.append(svg);

  const within = (y, clip, base) => {
    if (!clip) return y;
    const r = clip.getBoundingClientRect();
    return Math.min(Math.max(y, r.top - base.top + 10), r.bottom - base.top - 10);
  };
  function draw(animate = false) {
    const f = from(), t = to();
    const show = f && t && matchMedia("(min-width: 900px)").matches;
    svg.style.display = show ? "" : "none";
    if (!show) return;
    svg.setAttribute("class", `tie ${kind()}`);
    const base = box.getBoundingClientRect();
    const fr = [...f.getClientRects()], tr = [...t.getClientRects()];
    if (!fr.length || !tr.length) { svg.style.display = "none"; return; }
    const right = fr.reduce((m, r) => (r.right > m.right ? r : m), fr[0]);   // leave from the line that reaches furthest
    const x1 = right.right - base.left + 7, y1 = within(right.top + right.height / 2 - base.top, clipA?.(), base);
    const edge = clipB?.()?.getBoundingClientRect().left ?? tr[0].left;
    const x2 = Math.min(edge + 13, tr[0].left - 6) - base.left, y2 = within(tr[0].top + tr[0].height / 2 - base.top, clipB?.(), base);
    const bend = Math.max(44, (x2 - x1) * 0.45);
    const d = `M${x1} ${y1} C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
    halo.setAttribute("d", d); thread.setAttribute("d", d);
    a.setAttribute("cx", x1); a.setAttribute("cy", y1); b.setAttribute("cx", x2); b.setAttribute("cy", y2);
    thread.classList.remove("draw");
    thread.style.strokeDasharray = "";
    if (animate) {
      const len = thread.getTotalLength();
      thread.style.setProperty("--len", len);
      thread.style.strokeDasharray = len;
      void thread.getBoundingClientRect();
      thread.classList.add("draw");
    }
  }
  let frame = 0;
  const later = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => draw()); };
  addEventListener("resize", later);
  box.addEventListener("scroll", later, true);
  const ro = new ResizeObserver(later);
  ro.observe(box);
  document.fonts?.ready.then(later);
  return { draw, stop() { removeEventListener("resize", later); box.removeEventListener("scroll", later, true); ro.disconnect(); svg.remove(); } };
}
