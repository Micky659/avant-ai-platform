"""Turn a finished check and a person's release into a sealed claim record.

Nothing here decides anything. The hard stops are listed by `blockers`, and the record is only built when none is left.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..check import NAME
from .record import problems
from .seal import FORMAT, sealed

OPEN = ("source_says_otherwise", "worth_a_look")
SECTIONS_MAX = 40
ALWAYS_UNCHECKED = ["Whether the sources themselves are right", "Whether the recommendation is wise"]


def today() -> str:
    return dt.date.today().isoformat()


def state(check: dict[str, Any]) -> dict[str, Any]:
    """What the release screen shows: what is open, what was not checked, what changed since the check."""
    rows = [f for f in check["findings"] if f["is_fact"]]
    says = [f for f in rows if f["result"] == "source_says_otherwise"]
    kept = [f for f in says if (f.get("decision") or {}).get("what") == "kept"]
    return {
        "facts": len(rows), "sentences": len(check["findings"]), "sources": len(check["sources"]),
        "contradictions_open": [f["id"] for f in says if not (f.get("decision") or {}).get("what")],
        "contradictions_kept": [f["id"] for f in kept],
        "look_open": [f["id"] for f in rows if f["result"] == "worth_a_look" and not (f.get("decision") or {}).get("what")],
        "fixed_unchecked": [f["id"] for f in rows if (f.get("decision") or {}).get("what") == "fixed"],
        "not_checked": [f["id"] for f in rows if f["result"] == "could_not_check"],
        "no_passage": [f["id"] for f in rows if not (f.get("passage") or {}).get("text")],
        "sources_missing": [s["title"] for s in check["sources"] if not s["supplied"]],
        "sections": sections(check),
        "notes": check.get("notes", []),
    }


def sections(check: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for f in check["findings"]:
        name = f["section"] or "Opening text"
        if name not in out:
            out.append(name)
    return out[:SECTIONS_MAX]


def blockers(check: dict[str, Any], release: dict[str, Any], file_sha256: str) -> list[str]:
    """The hard stops of the release gate. A person cannot click past them."""
    s = state(check)
    out = []
    if not str(release.get("name", "")).strip():
        out.append("A person has to give their name.")
    if release.get("outcome") == "released_with_reservations" and not str(release.get("reservations", "")).strip():
        out.append("Write down the reservations.")
    if not release.get("read_full_report") and not release.get("sections_read"):
        out.append("Say what you read: the full report, or which sections.")
    if s["contradictions_open"]:
        n = len(s["contradictions_open"])
        out.append(f"{n} sentence{'s' if n > 1 else ''} where the source says otherwise {'have' if n > 1 else 'has'} neither a fix "
                   "nor a reason.")
    if s["fixed_unchecked"]:
        n = len(s["fixed_unchecked"])
        out.append(f"{n} correction{'s' if n > 1 else ''} not checked yet. Upload the corrected file, so that the sealed file "
                   "is the one that was checked.")
    if file_sha256 != check["report"]["sha256"]:
        out.append("The file differs from the one that was checked. Check the new version first.")
    if check.get("simulated") or any(src.get("simulated") for src in check["sources"]):
        out.append("Part of this check rests on simulated input. It cannot be released.")
    return out


def _claim(f: dict[str, Any], by: str) -> dict[str, Any]:
    p = f.get("passage") or {}
    kept = f.get("decision") or {}
    fact = f["is_fact"]
    row = {
        "id": f["id"], "where": f["where"], "text": f["text"], "is_fact": fact,
        "source": p.get("source") if fact else None, "page": p.get("page") if fact else None,
        "passage": p.get("text") if fact else None,
        "result": f["result"], "checked_by": {"kind": "software", "name": by} if fact else {"kind": "nobody", "name": ""},
        "kept_reason": (kept.get("reason") or None) if kept.get("what") == "kept" else None,
        "in": list(f["flags"]) if fact else [],
    }
    if not fact:
        row["why_not_fact"] = f["why_not_fact"] or "marked by the author"
    if f["result"] == "source_says_otherwise":
        row["difference"] = f["headline"]
    return row


def build(check: dict[str, Any], release: dict[str, Any]) -> dict[str, Any]:
    """The sealed record. Raises ValueError with the list of problems if it is incomplete."""
    by = f"{NAME}, {check['model']}" if check.get("model") else NAME
    s = state(check)
    not_checked = list(ALWAYS_UNCHECKED)
    if s["not_checked"]:
        n = len(s["not_checked"])
        not_checked.append(f"{n} claim{'s' if n > 1 else ''} without a passage in the sources supplied")
    not_checked += [f"Source not supplied: {t}" for t in s["sources_missing"]] + list(check.get("notes", []))
    systems = [{"name": NAME, "version": check.get("fingerprint", ""),
                "purpose": "Compared sentences with sources" + (f" using {check['model']}" if check.get("model") else "")}]
    systems += [x for x in check.get("ai_systems", []) if x.get("name")]
    rep = check["report"]
    outcome = release.get("outcome", "released")
    record = {
        "schema": FORMAT,
        "report": {"title": rep["title"], "version": int(rep["version"]), "date": today(), "file": rep["file"],
                   "sha256": rep["sha256"], "pages": rep.get("pages")},
        "sources": [{"id": x["id"], "title": x["title"], "publisher": x.get("publisher", ""), "date": x.get("date", ""),
                     "link": x.get("link", ""), "opened": x.get("opened", ""), "supplied": bool(x["supplied"]),
                     "sha256": x.get("sha256", "")} for x in check["sources"]],
        "claims": [_claim(f, by) for f in check["findings"]],
        "ai_use": {"statement": check.get("ai_statement") or "AI compared the sentences of this report with its sources. "
                   "The author decided every change.", "systems": systems},
        "release": {"name": release["name"].strip()[:120], "role": str(release.get("role", "")).strip()[:120],
                    "organisation": str(release.get("organisation", "")).strip()[:120], "date": today(),
                    "identity": release.get("identity") or "typed, not verified", "outcome": outcome,
                    "read_full_report": bool(release.get("read_full_report")),
                    "sections_read": [] if release.get("read_full_report") else list(release.get("sections_read", [])),
                    "reservations": str(release.get("reservations", "")).strip()[:4000], "not_checked": not_checked,
                    "opened": list(release.get("opened", []))},
    }
    bad = problems(record)
    if bad:
        raise ValueError(" ".join(bad[:5]))
    return sealed(record)


HOW_TO_CHECK = """HOW TO TEST THIS REPORT

You received a report, a claim record and, if the author could share them, the sources.
The seal of the record is:

  {seal}

1. Get the test page from its publisher, not from the author of this report:
   {page}
   Its fingerprint (SHA-256) is published beside it.
2. Open the page and choose the report and claim-record.json. It works offline. Nothing is uploaded.
3. The page checks that the report is the version that was sealed. Then your browser makes a random number and
   draws 10 sentences that the author could not predict.
4. For each one, compare the sentence with its passage. Then pick 3 yourself.
5. Send the result file back to the author.

A clean draw shows that the sources probably back these sentences. It does not show that the sources are right
or that the recommendation is wise.
"""
