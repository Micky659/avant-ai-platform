"""The public pages: front page, accuracy, terms and record format. Plain HTML, filled from the files that hold the facts, so a
figure on the site cannot drift from the result it reports."""

from __future__ import annotations

import datetime as dt
import itertools
import json
import re
from functools import lru_cache
from html import escape
from pathlib import Path

import markdown

from . import __version__
from .catalog import STEP_KINDS
from .check import blocks as blk
from .config import repo_url
from .methods import GROUPS, KEYS, code_link

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "web" / "pages"
PLANTED = ROOT / "eval" / "planted" / "results.json"
PILOT = ROOT / "eval" / "pilot" / "results" / "summary.json"
KINDS = {
    "number": ("A wrong figure", "36 percent where the source says 63"),
    "wrong_place": ("A real figure in the wrong place", "31 percent is in the source, for another question"),
    "negation": ("A missing or added “not”", "“has” for “has no”"),
    "name": ("The wrong name", "another organisation, place or year"),
    "reversal": ("The direction turned round", "“most positive” for “most negative”"),
    "added_detail": ("A detail nobody wrote", "a reason or a share the source does not give"),
}
CLASS = {"source_says_otherwise": "otherwise", "worth_a_look": "look", "no_problem_found": "clear", "could_not_check": "unknown",
         "not_checked": "aside"}
SHAPES = {
    "otherwise": '<circle cx="10" cy="10" r="8.500" fill="currentColor"/><path d="M6 8h8M6 12h8M12.500 5l-5 10" stroke="#fff" stroke-width="1.600" fill="none" stroke-linecap="round"/>',
    "look": '<path d="M10 1.500 18.500 10 10 18.500 1.500 10Z" fill="currentColor"/><path d="M7.800 8.200a2.200 2.200 0 1 1 3.300 1.900c-.7.4-1.100.8-1.100 1.600" stroke="#fff" stroke-width="1.600" fill="none" stroke-linecap="round"/><circle cx="10" cy="14" r="1" fill="#fff"/>',
    "clear": '<circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="2"/>',
    "unknown": '<circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 2.800"/>',
    "aside": '<path d="M4 10h12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
}


def shape(kind: str, size: int = 18) -> str:
    return f'<svg viewBox="0 0 20 20" width="{size}" height="{size}" aria-hidden="true">{SHAPES[kind]}</svg>'


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _day(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def _sheet(findings: dict[str, dict], paper: blk.Document, wanted: tuple[int, ...], first: str, live: set[str]) -> str:
    out = []
    for i in wanted:
        b = paper.blocks[i]
        if b.kind == "heading":
            out.append(f"<h3>{escape(b.text)}</h3>")
            continue
        row, at = [], 0
        for f in sorted((f for f in findings.values() if f["block"] == i), key=lambda f: f["start"]):
            row.append(escape(b.text[at:f["start"]]))
            text = escape(b.text[f["start"]:f["end"]])
            if f["id"] in live:
                on = " on" if f["id"] == first else ""
                row.append(f'<span class="s {CLASS[f["result"]]}{on}" role="button" tabindex="0" data-pick="{f["id"]}" '
                           f'aria-pressed="{str(f["id"] == first).lower()}">{text}</span>')
            else:
                row.append(text)
            at = f["end"]
        row.append(escape(b.text[at:]))
        out.append(f"<p>{''.join(row)}</p>")
    return "".join(out)


def _passage(e: dict) -> str:
    """The passage with its sentence in soft yellow and the words that decide it in full yellow."""
    text, start, end = e["text"], e["at"], e["at"] + len(e["sentence"])
    marks = [m for m in e["marks"] if start <= m[0] and m[1] <= end]
    out, at = [escape(text[:start]), '<span class="hl-soft">'], start
    for a, b in marks:
        out += [escape(text[at:a]), f"<mark>{escape(text[a:b])}</mark>"]
        at = b
    return "".join([*out, escape(text[at:end]), "</span>", escape(text[end:])])


@lru_cache(maxsize=1)
def _hero() -> dict[str, str]:
    from .routes.checks import RECORDED, SAMPLE_SOURCES, model_name, sample_bytes
    rec = _load(RECORDED)
    paper = blk.read("options_paper.docx", sample_bytes("options_paper.docx"))
    names = {}
    from .check.find import source_id
    for name, publisher in SAMPLE_SOURCES:
        data = sample_bytes(name)
        names[source_id(data)] = (blk.read(name, data).title or name, publisher)
    findings = {f["id"]: f for f in rec["findings"]}
    first, live = "c005", {"c005", "c007", "c012", "c017"}
    panels = []
    for fid in sorted(live):
        f = findings[fid]
        e = f["evidence"][0]
        title, publisher = names[e["source"]]
        kind = CLASS[f["result"]]
        change = ""
        if f.get("fix"):
            change = f'<p class="change">In your Word file <del>{escape(f["fix"]["from"])}</del> <ins>{escape(f["fix"]["to"])}</ins></p>'
        headline = f["headline"].split(" stands in another place")[0]
        if headline != f["headline"]:
            headline += " belongs to another question."
        panels.append(f'<article class="paper source" data-for="{fid}"{"" if fid == first else " hidden"}>'
                      f'<p class="st {kind}">{shape(kind)}<span>{escape(headline)}</span></p>'
                      f'<h3>{escape(title)}</h3><p class="from">{escape(publisher)}, section “{escape(e["section"])}”</p>'
                      f'<p class="doc passage">{_passage(e)}</p>{change}</article>')
    count = {k: sum(f["is_fact"] and f["result"] == k for f in rec["findings"]) for k in CLASS}
    return {"sheet": _sheet(findings, paper, (2, 3, 4, 5, 6, 7), first, live), "panels": "".join(panels), "model": escape(model_name(rec["model"])),
            "date": _day(rec["date"]), "facts": str(sum(f["is_fact"] for f in rec["findings"])), "otherwise": str(count["source_says_otherwise"]),
            "look": str(count["worth_a_look"]), "clear": str(count["no_problem_found"]), "unknown": str(count["could_not_check"])}


@lru_cache(maxsize=1)
def _accuracy() -> dict[str, str]:
    r = _load(PLANTED)
    rows, chart = [], []
    for kind, (name, example) in KINDS.items():
        caught, of = r["by_kind"][kind]
        rows.append(f"<tr><th scope='row'>{name}<span>{example}</span></th><td>{caught} of {of}</td><td>{of - caught}</td></tr>")
        dots = "".join(f'<rect x="{n % 25 * 13}" y="{n // 25 * 13}" width="10" height="10" rx="1.500" '
                       f'class="{"hit" if n < caught else "miss"}"/>' for n in range(of))
        chart.append(f'<li><p><b>{name}</b><span>{example}</span></p><svg viewBox="0 0 323 24" role="img" '
                     f'aria-label="{caught} of {of} found">{dots}</svg><p class="count">{caught} of {of}</p></li>')
    results = {"could_not_check": "could not check", "no_problem_found": "no problem found"}
    missed = "".join(f"<tr><td class='doc'>{escape(m['text'])}</td><td>{escape(m['truth'])}</td><td>{results.get(m['result'], m['result'])}</td></tr>"
                     for m in r["missed"])
    arms = _load(PILOT)["arms"]
    names = {"P": "One plain prompt over the whole draft", "S": "Search, then one question per sentence", "F": "Search with a small offline model"}
    pilot = "".join(f"<tr><th scope='row'>{names[k]}</th><td>{arms[k]['caught']} of {arms[k]['planted']}</td>"
                    f"<td>{arms[k]['false_flags']} of {arms[k]['honest']}</td></tr>" for k in ("P", "S", "F") if k in arms)
    in_list = sum(m["result"] == "no_problem_found" for m in r["missed"])
    return {"caught": str(r["caught"]), "planted": str(r["planted"]), "missed_n": str(r["planted"] - r["caught"]), "honest": str(r["honest"]),
            "false": "None" if not r["false_alarms"] else str(r["false_alarms"]), "rows": "".join(rows), "chart": "".join(chart),
            "missed": missed, "pilot": pilot, "hidden_misses": "None" if not in_list else str(in_list), "checker": escape(r["checker"]),
            "check_model": escape(r["model"]), "check_date": _day(r["answers_recorded"]), "check_version": escape(r["version"]),
            "strong": f"{r['source_says_otherwise']['fair']} of {r['source_says_otherwise']['flags']}",
            "de": " of ".join(map(str, r["by_language"]["de"])), "en": " of ".join(map(str, r["by_language"]["en"]))}


def _steps() -> str:
    rows = []
    for kind, s in STEP_KINDS.items():
        optional = kind in ("kg_build", "kg_analyze", "themes", "council_positions", "council_rounds", "council_synthesis", "scenarios")
        gate = kind in ("retrieve", "verify")
        rows.append(f'<li class="{"optional" if optional else ""}{" gate" if gate else ""}"><b>{escape(s["title"])}</b>'
                    f'{"<span>you review here</span>" if gate else "<span>off until you add it</span>" if optional else ""}</li>')
    return "".join(rows)


@lru_cache(maxsize=1)
def _trace() -> dict[str, str]:
    """One sentence of the recorded run and everything that led to it, read from the run itself."""
    rec = _load(ROOT / "examples" / "recorded_run.json")
    run, out = rec["run"], rec["outputs"]
    checked = out["report"]["checked"]
    s = next(s for sec in checked["sections"] for p in sec["paragraphs"] for s in p if "fell by 63 percent" in s["text"])
    e = next(e for e in out["evidence"] if e["sid"] == s["cites"][0])
    q = run["questions"][e["questions"][0]]
    quote = re.search(r"[^.]*63 percent[^.]*\.", e["text"])
    if not quote:
        raise ValueError("The passage behind the example on the front page has changed.")
    words = next(x["summary"]["queries"][q] for x in run["state"]["steps"].values() if q in x.get("summary", {}).get("queries", {}))
    asked = next(c for c in rec["calls"].values() if c["task"] == "report")
    usage = run["state"]["usage"]
    return {"t_question": escape(q), "t_words": "".join(f"<li>{escape(w)}</li>" for w in words), "t_title": escape(e["doc_title"]),
            "t_quote": escape(quote[0].strip()).replace("63 percent", "<mark>63 percent</mark>"), "t_text": escape(re.sub(r"\s*\[S[^\]]*\]", "", s["text"])),
            "t_model": escape(str(asked.get("model") or "a model")), "t_mistakes": str(len(_load(ROOT / "examples" / "recorded_run_review.json")["mistakes"])),
            "t_calls": str(usage["calls"]), "t_minutes": str(round(rec["seconds"] / 60)),
            "t_date": _day(rec["date"]), "t_passages": str(len(out["evidence"])), "n_methods": str(len(KEYS))}


def _fill(text: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m[1], m[0]), text)


def _page(name: str, title: str, about: str, main: str, current: str = "", field: bool = False) -> str:
    layout = (PAGES / "layout.html").read_text(encoding="utf-8")
    values = {"title": escape(title), "about": escape(about), "main": main, "repo": escape(repo_url()), "version": __version__,
              "body": f"page-{name}" + (" has-field" if field else ""),
              **{f"at_{k}": ' aria-current="page"' if k == current else "" for k in ("accuracy", "methods", "record", "terms")}}
    return _fill(layout, values)


def home() -> str:
    values = {**_hero(), **_accuracy(), **_trace(), "steps": _steps(), "repo": escape(repo_url()),
              **{f"icon_{k}": shape(k) for k in SHAPES}}
    main = _fill((PAGES / "home.html").read_text(encoding="utf-8"), values)
    return _page("home", "Avant AI Platform: research reports you can defend",
                 "Build a research report from sources you approve, or check one that somebody else wrote. Each sentence stands beside "
                 "the passage it rests on, a person signs it off, and the reader can test it.", main, field=True)


def accuracy() -> str:
    main = _fill((PAGES / "accuracy.html").read_text(encoding="utf-8"), {**_accuracy(), "repo": escape(repo_url())})
    return _page("accuracy", "How often Avant is wrong", "Results on 300 planted errors and 120 honest sentences, by kind of error.", main, "accuracy")


def methods() -> str:
    groups = []
    for title, about, items in GROUPS:
        rows = "".join(f'<div id="{k}"><dt>{escape(name)}</dt><dd><p>{escape(what)}</p><p class="where">Used in: {escape(where)}.</p>'
                       f'<p class="paper-ref"><a href="{escape(link)}">{escape(paper)}</a></p></dd></div>' for k, (name, what, where, paper, link) in items.items())
        groups.append(f'<section><h2>{escape(title)}</h2><p>{escape(about)} <a href="{escape(code_link(title))}">Read the code</a></p>'
                      f'<dl class="methods">{rows}</dl></section>')
    main = _fill((PAGES / "methods.html").read_text(encoding="utf-8"), {"groups": "".join(groups), "n_methods": str(len(KEYS))})
    return _page("methods", "Methods and where they come from", "Every method Avant uses to build and check reports, in plain words, with the paper behind it.",
                 main, "methods")


def _document(name: str, file: str, title: str, about: str) -> str:
    text = (ROOT / "docs" / file).read_text(encoding="utf-8")
    html = markdown.markdown(text, extensions=["tables", "toc"], extension_configs={"toc": {"toc_depth": "2-2"}})
    html = html.replace('href="../', f'href="{escape(repo_url())}/blob/master/')
    count = itertools.count(1)
    html = re.sub("<table>", lambda _: f'<div class="scroll-x" tabindex="0" role="region" aria-label="Table {next(count)}"><table>', html)
    html = html.replace("</table>", "</table></div>")
    return _page(name, title, about, f'<article class="reading">{html}</article>', name)


def record() -> str:
    return _document("record", "claim-record.md", "The claim record", "One file that says where each sentence of a report comes from and who or what checked it.")


def terms() -> str:
    return _document("terms", "terms.md", "Terms and limits", "What Avant does not do, what a check can miss, and what happens to your documents.")
