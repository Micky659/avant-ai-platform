"""Checks a generated report sentence by sentence and turns it into Markdown.

With a model, the sentences go through the same checker as an uploaded draft (`avant.check`). Without one, code
can only count shared words, and the result says exactly that: sharing words with a passage is not being backed by it.

Status per sentence:
  source_says_otherwise, worth_a_look, no_problem_found, could_not_check    from the checker
  shares_words, few_shared_words     without a model: word counting only
  invalid_ref    cites a passage that is not in the approved evidence pack (always removed)
  uncited        states something and cites nothing
  context        a framing sentence without a factual claim
"""

from __future__ import annotations

import re
from typing import Any

from ..check.blocks import Block, Document
from ..check.engine import OTHERWISE, Checker, Finding
from ..data.text import content_words, sentences

MARK = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
LEAD = re.compile(r"^\s*((?:\[S\d+(?:\s*[,;]\s*S\d+)*\]\s*)+)")
FLAGGED = ("worth_a_look", "could_not_check", "few_shared_words", "uncited")
STATUS_TEXT = {
    "source_says_otherwise": "source says otherwise", "worth_a_look": "worth a look",
    "no_problem_found": "no problem found by software", "could_not_check": "could not check",
    "shares_words": "shares words with its passage", "few_shared_words": "shares few words with its passage",
    "invalid_ref": "cites a passage that is not in the evidence pack", "uncited": "cites nothing", "context": "framing",
}


def _stems(text: str) -> set[str]:
    return {w[:6] for w in content_words(MARK.sub(" ", text))}


def cited_ids(sentence: str) -> list[str]:
    ids: list[str] = []
    for group in MARK.findall(sentence):
        ids.extend(x.strip() for x in re.split(r"[,;]", group))
    return ids


def bare(sentence: str) -> str:
    """The sentence without its citation markers."""
    return re.sub(r"\s+([.,;:])", r"\1", MARK.sub("", sentence)).strip()


def shared_words(sentence: str, sources: list[str]) -> float:
    """Share of the sentence's word stems that stand in one passage. It says nothing about meaning."""
    claim = _stems(sentence)
    if not claim:
        return 1.0
    return round(max((len(claim & _stems(src)) / len(claim) for src in sources), default=0.0), 3)


def split_claims(text: str) -> list[str]:
    """Sentences, with citation markers that follow a full stop ("claim. [S1]") moved back onto
    the claim they belong to."""
    out: list[str] = []
    for s in sentences(text):
        m = LEAD.match(s)
        if m and out:
            out[-1] = f"{out[-1]} {m.group(1).strip()}"
            s = s[m.end():].strip()
            if not s:
                continue
        out.append(s)
    return out


def _claim_like(sentence: str) -> bool:
    plain = MARK.sub("", sentence)
    return bool(re.search(r"\d", plain)) or len(content_words(plain)) >= 9


def _check_with_model(items: list[dict[str, Any]], pack: dict[str, dict[str, Any]], gw) -> tuple[dict[int, Finding], dict]:
    docs = [(sid, Document("txt", e["doc_title"], [Block(e["text"])])) for sid, e in pack.items()]
    ck = Checker(docs, gw, labels={sid: sid for sid in pack}, max_look=None, passages=False)
    rows = [{"id": f"c{i + 1:03d}", "n": i + 1, "text": bare(it["text"]), "where": "", "section": "",
             "page": None, "kind": "text", "block": 0, "start": 0, "end": 0} for i, it in enumerate(items)]
    from ..check.quantities import language
    found = ck.rows(rows, language(" ".join(r["text"] for r in rows)))
    return {f.n - 1: f for f in found}, {"calls": ck.tally.calls, "quotes_missing": ck.tally.quotes_missing}


def verify(draft: dict[str, Any], evidence: list[dict[str, Any]], policy: str = "strict", min_shared: float = 0.18,
           gw=None) -> dict[str, Any]:
    """`evidence` is the approved pack. `gw` is a model gateway, or None for word counting only."""
    pack = {e["sid"]: e for e in evidence}
    items: list[dict[str, Any]] = []

    def collect(text: str) -> list[dict[str, Any]]:
        part = [{"text": s, "cites": cited_ids(s), "note": "", "quote": ""} for s in split_claims(text)]
        items.extend(part)
        return part

    summary = collect(draft["executive_summary"])
    sections = [{"heading": sec["heading"], "paragraphs": [collect(p["text"]) for p in sec["paragraphs"]]}
                for sec in draft["sections"]]
    found: dict[int, Finding] = {}
    tally: dict[str, int] = {}
    if gw is not None and pack:
        found, tally = _check_with_model(items, pack, gw)
    for i, it in enumerate(items):
        f = found.get(i)
        if any(c not in pack for c in it["cites"]):
            it["status"] = "invalid_ref"
        elif f is not None and f.is_fact:
            it["status"] = f.result
            if f.result == "no_problem_found" and not it["cites"] and _claim_like(it["text"]):
                it["status"] = "uncited"
            it["note"] = f.headline
            it["quote"] = f.evidence[0]["sentence"] if f.evidence and f.result != "no_problem_found" else ""
        elif not it["cites"]:
            it["status"] = "uncited" if gw is None and _claim_like(it["text"]) else "context"
        elif f is not None:
            it["status"] = "context"
        else:
            share = shared_words(it["text"], [pack[c]["text"] for c in it["cites"]])
            it["status"] = "shares_words" if share >= min_shared else "few_shared_words"
        it["removed"] = it["status"] == "invalid_ref" or (policy == "strict" and it["status"] == OTHERWISE)
    counts = {k: sum(it["status"] == k for it in items) for k in STATUS_TEXT}
    counts["removed"] = sum(it["removed"] for it in items)
    used = sorted({c for it in items for c in it["cites"] if c in pack and not it["removed"]}, key=lambda x: int(x[1:]))
    return {"policy": policy, "method": "checker" if gw is not None else "words", "summary": summary, "sections": sections,
            "counts": counts, "sources_cited": used, "tally": tally}


def summary_line(checked: dict[str, Any]) -> str:
    c = checked["counts"]
    if checked["method"] == "words":
        return (f"Word counting only, meaning not checked: {c['shares_words']} sentences share words with their passage, "
                f"{c['few_shared_words']} share few, {c['uncited']} cite nothing, {c['removed']} removed.")
    return (f"Compared with the approved passages by software: {c['source_says_otherwise']} where the source says otherwise, "
            f"{c['worth_a_look']} worth a look, {c['no_problem_found']} with no problem found, {c['could_not_check']} not "
            f"checkable, {c['uncited']} cite nothing, {c['removed']} removed.")


def to_markdown(title: str, checked: dict[str, Any], limitations: list[str], evidence: list[dict[str, Any]],
                notices: list[str] | None = None) -> str:
    def render(items: list[dict[str, Any]]) -> str:
        return " ".join(s["text"] + (" ⚠" if s["status"] in FLAGGED else "") for s in items if not s["removed"])

    lines = [f"# {title}", ""]
    for n in notices or []:
        lines += [f"> **{n}**", ""]
    lines += ["## Executive summary", "", render(checked["summary"]), ""]
    for sec in checked["sections"]:
        lines += [f"## {sec['heading']}", ""]
        for p in sec["paragraphs"]:
            text = render(p)
            if text:
                lines += [text, ""]
    if limitations:
        lines += ["## Limitations", ""] + [f"- {x}" for x in limitations] + [""]
    used = set(checked["sources_cited"])
    lines += ["## Sources", ""]
    for e in evidence:
        if e["sid"] in used:
            where = f", {e['url']}" if e.get("url") else ""
            text = e["text"].strip()
            lines.append(f"- **[{e['sid']}]** {e['doc_title']}{where}: “{text[:220].strip()}{'…' if len(text) > 220 else ''}”")
    lines += ["", "---", f"*{summary_line(checked)} ⚠ marks sentences to check by hand.*"]
    return "\n".join(lines)
