"""Output-side guardrail: every sentence of a report is checked against the passages it cites.

Status per sentence:
  supported    cited sources exist and share enough content with the claim
  weak         cited, but little overlap (sent to the LLM judge when enabled)
  unsupported  cited sources do not back the claim (removed under the strict policy)
  invalid_ref  cites a source id that is not in the evidence pack (always removed)
  uncited      a factual-looking sentence without a citation (flagged)
  context      a framing sentence that makes no factual claim
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ..data.text import content_words, sentences

MARK = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")


def _stems(text: str) -> set[str]:
    return {w[:6] for w in content_words(MARK.sub(" ", text))}


def cited_ids(sentence: str) -> list[str]:
    ids: list[str] = []
    for group in MARK.findall(sentence):
        ids.extend(x.strip() for x in re.split(r"[,;]", group))
    return ids


def support(sentence: str, sources: list[str]) -> float:
    claim = _stems(sentence)
    if not claim:
        return 1.0
    best = 0.0
    for src in sources:
        best = max(best, len(claim & _stems(src)) / len(claim))
    return round(best, 3)


LEAD = re.compile(r"^\s*((?:\[S\d+(?:\s*[,;]\s*S\d+)*\]\s*)+)")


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


def verify(draft: dict[str, Any], evidence: list[dict[str, Any]], policy: str = "strict", min_support: float = 0.18,
           judge: Callable[[str, list[str]], bool] | None = None, judge_limit: int = 0) -> dict[str, Any]:
    pack = {e["sid"]: e for e in evidence}
    counts = {k: 0 for k in ("supported", "weak", "unsupported", "invalid_ref", "uncited", "context", "removed",
                             "judged")}
    judged = 0

    def check(text: str) -> list[dict[str, Any]]:
        nonlocal judged
        out = []
        for s in split_claims(text):
            ids = cited_ids(s)
            item: dict[str, Any] = {"text": s, "cites": ids, "support": None}
            if not ids:
                item["status"] = "uncited" if _claim_like(s) else "context"
            elif any(i not in pack for i in ids):
                item["status"] = "invalid_ref"
            else:
                sc = support(s, [pack[i]["text"] for i in ids])
                item["support"] = sc
                if sc >= min_support:
                    item["status"] = "supported"
                elif sc >= min_support / 2:
                    item["status"] = "weak"
                else:
                    item["status"] = "unsupported"
                if item["status"] in ("weak", "unsupported") and judge and judged < judge_limit:
                    judged += 1
                    counts["judged"] += 1
                    ok = judge(MARK.sub("", s), [pack[i]["text"] for i in ids])
                    item["judge"] = "supported" if ok else "unsupported"
                    item["status"] = "supported" if ok else "unsupported"
            counts[item["status"]] += 1
            remove = item["status"] == "invalid_ref" or (policy == "strict" and item["status"] == "unsupported")
            item["removed"] = remove and policy != "off"
            if item["removed"]:
                counts["removed"] += 1
            out.append(item)
        return out

    summary = check(draft["executive_summary"])
    sections = []
    for sec in draft["sections"]:
        sections.append({"heading": sec["heading"],
                         "paragraphs": [check(p["text"]) for p in sec["paragraphs"]]})
    factual = counts["supported"] + counts["weak"] + counts["unsupported"] + counts["invalid_ref"] + counts["uncited"]
    used = sorted({i for s in summary for i in s["cites"]} |
                  {i for sec in sections for p in sec["paragraphs"] for s in p for i in s["cites"]},
                  key=lambda x: int(x[1:]))
    return {
        "policy": policy,
        "min_support": min_support,
        "summary": summary,
        "sections": sections,
        "counts": counts,
        "grounded_ratio": round(counts["supported"] / factual, 3) if factual else 1.0,
        "sources_cited": [i for i in used if i in pack],
    }


def to_markdown(title: str, checked: dict[str, Any], limitations: list[str], evidence: list[dict[str, Any]],
                show_flags: bool = True) -> str:
    def render(items: list[dict[str, Any]]) -> str:
        parts = []
        for s in items:
            if s["removed"]:
                continue
            flag = ""
            if show_flags and s["status"] in ("weak", "uncited"):
                flag = " ⚠"
            parts.append(s["text"] + flag)
        return " ".join(parts)

    lines = [f"# {title}", "", "## Executive summary", "", render(checked["summary"]), ""]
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
            where = f" — {e['url']}" if e.get("url") else ""
            lines.append(f"- **[{e['sid']}]** {e['doc_title']}{where}: “{e['text'][:220].strip()}…”")
    c = checked["counts"]
    lines += ["", "---", f"*Citation check ({checked['policy']}): {c['supported']} supported, {c['weak']} weak, "
              f"{c['uncited']} uncited, {c['removed']} removed. ⚠ marks claims to verify by hand.*"]
    return "\n".join(lines)
