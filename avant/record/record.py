"""Build and check a claim record (claim-record/0.1).

It is a working format and not a standard. Its terms are aligned with W3C PROV (sources are entities,
a check is an activity, the person who releases is an agent). `docs/claim-record.md` explains each field.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .seal import FORMAT, compute_seal, draw_order, seal_ok

SCHEMA_PATH = Path(__file__).with_name("claim-record-0.1.schema.json")
RESULTS = ("source_says_otherwise", "worth_a_look", "no_problem_found", "could_not_check", "not_checked")
ANSWERS = ("backed", "not_backed", "source_does_not_say", "cannot_open")
OUTCOMES = ("released", "released_with_reservations")
PARTS = ("summary", "recommendation", "number")

RESULT_TEXT = {
    "source_says_otherwise": "source says otherwise",
    "worth_a_look": "worth a look",
    "no_problem_found": "no problem found, by software only",
    "could_not_check": "could not check",
    "not_checked": "not checked",
}


def blank() -> dict[str, Any]:
    """An empty record with every field, for people who fill it in by hand."""
    return {
        "schema": FORMAT,
        "report": {"title": "", "version": 1, "date": "", "file": "", "sha256": "", "pages": None},
        "sources": [],
        "claims": [],
        "ai_use": {"statement": "none", "systems": []},
        "release": {"name": "", "role": "", "organisation": "", "date": "", "identity": "typed, not verified",
                    "outcome": "released", "read_full_report": False, "sections_read": [], "reservations": "",
                    "not_checked": []},
    }


def _text(v: Any) -> bool:
    return isinstance(v, str)


def problems(record: Any) -> list[str]:
    """Everything that is missing or wrong, in words a person can act on. Empty means the record is complete."""
    if not isinstance(record, dict):
        return ["This is not a claim record."]
    out: list[str] = []

    def need(where: str, obj: Any, fields: dict[str, tuple[type, ...]], filled: tuple[str, ...] = ()) -> bool:
        if not isinstance(obj, dict):
            out.append(f"{where} is missing.")
            return False
        for k, types in fields.items():
            if k not in obj:
                out.append(f"{where}: “{k}” is missing.")
            elif not isinstance(obj[k], types) or (isinstance(obj[k], bool) and bool not in types):
                out.append(f"{where}: “{k}” has the wrong type.")
            elif k in filled and not obj[k]:
                out.append(f"{where}: “{k}” is empty.")
        return True

    none = type(None)
    if record.get("schema") != FORMAT:
        out.append(f"The schema must be “{FORMAT}”.")
    need("report", record.get("report"), {"title": (str,), "version": (int,), "date": (str,), "sha256": (str,)},
         ("title", "date", "sha256"))
    sha = (record.get("report") or {}).get("sha256", "") if isinstance(record.get("report"), dict) else ""
    if sha and not re.fullmatch(r"[0-9a-f]{64}", str(sha)):
        out.append("report: “sha256” must be 64 lower-case hexadecimal characters.")
    ids: set[str] = set()
    sources = record.get("sources")
    if not isinstance(sources, list):
        out.append("sources is missing.")
        sources = []
    for i, s in enumerate(sources, 1):
        if need(f"source {i}", s, {"id": (str,), "title": (str,), "publisher": (str,), "date": (str,), "link": (str,),
                                   "opened": (str,), "supplied": (bool,)}, ("id", "title")):
            if s.get("id") in ids:
                out.append(f"source {i}: the id “{s['id']}” is used twice.")
            ids.add(str(s.get("id")))
    claims = record.get("claims")
    if not isinstance(claims, list) or not claims:
        out.append("claims: there is nothing to sample.")
        claims = []
    seen: set[str] = set()
    for i, c in enumerate(claims, 1):
        if not need(f"claim {i}", c, {"id": (str,), "where": (str,), "text": (str,), "is_fact": (bool,),
                                      "source": (str, none), "page": (int, str, none), "passage": (str, none),
                                      "result": (str,), "checked_by": (dict,), "kept_reason": (str, none)},
                    ("id", "text")):
            continue
        cid = str(c.get("id"))
        if cid in seen:
            out.append(f"claim {i}: the id “{cid}” is used twice.")
        seen.add(cid)
        if c.get("result") not in RESULTS:
            out.append(f"claim {cid}: “{c.get('result')}” is not one of the results.")
        if c.get("source") and c["source"] not in ids:
            out.append(f"claim {cid}: the source “{c['source']}” is not in the list of sources.")
        by = c.get("checked_by")
        if isinstance(by, dict) and (by.get("kind") not in ("person", "software", "nobody") or not _text(by.get("name"))):
            out.append(f"claim {cid}: “checked_by” needs a kind (person, software or nobody) and a name.")
        if c.get("result") == "source_says_otherwise" and not c.get("kept_reason"):
            out.append(f"claim {cid}: the source says otherwise and no reason is given for keeping it.")
    ai = record.get("ai_use")
    if need("ai_use", ai, {"statement": (str,), "systems": (list,)}, ("statement",)):
        for i, s in enumerate(ai.get("systems") or [], 1):
            need(f"ai_use system {i}", s, {"name": (str,), "version": (str,), "purpose": (str,)}, ("name", "purpose"))
    rel = record.get("release")
    if need("release", rel, {"name": (str,), "role": (str,), "organisation": (str,), "date": (str,), "identity": (str,),
                             "outcome": (str,), "read_full_report": (bool,), "sections_read": (list,),
                             "reservations": (str,), "not_checked": (list,)}, ("name", "date", "identity")):
        if rel.get("outcome") not in OUTCOMES:
            out.append("release: “outcome” must be released or released_with_reservations.")
        if rel.get("outcome") == "released_with_reservations" and not rel.get("reservations"):
            out.append("release: the reservations are not written down.")
    if "seal" in record and not out and not seal_ok(record):
        out.append("The seal does not match the record: something was changed after sealing.")
    return out


def verify_sample(record: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    """Recompute a returned draw from the reader's random number. The order cannot be forged without it."""
    issues: list[str] = []
    seal = record.get("seal") or compute_seal(record)
    if sample.get("seal") != seal:
        issues.append("The draw was made from another version of the record.")
    facts = [c["id"] for c in record["claims"] if c["is_fact"]]
    groups = {"all": facts, "everything": [c["id"] for c in record["claims"]],
              "key": [c["id"] for c in record["claims"] if c["is_fact"] and set(c.get("in") or []) & set(PARTS)]}
    checked = []
    for d in sample.get("draws") or []:
        pool = groups.get(d.get("from", "all"))
        ids, answers = d.get("ids") or [], d.get("answers") or []
        name = f"draw {d.get('draw')}"
        if d.get("chosen_by") == "reader":
            ok = all(i in {c["id"] for c in record["claims"]} for i in ids)
        elif pool is None:
            ok = False
        else:
            order = draw_order(seal, str(d.get("nonce", "")), pool)
            start = int(d.get("offset", 0))
            ok = order[start:start + len(ids)] == ids
        if not ok:
            issues.append(f"{name}: the claims do not follow from the random number.")
        if len(ids) != len(answers) or any(a not in ANSWERS for a in answers):
            issues.append(f"{name}: some claims have no valid answer.")
        checked.append({"draw": d.get("draw"), "from": d.get("from", "all"), "chosen_by": d.get("chosen_by", "random"),
                        "drawn": len(ids), "missed": sum(a != "backed" for a in answers), "order_ok": ok,
                        "misses": [{"id": i, "answer": a} for i, a in zip(ids, answers, strict=False) if a != "backed"]})
    if not checked:
        issues.append("The file contains no draw.")
    return {"ok": not issues, "issues": issues, "draws": checked, "total": len(facts)}


def load(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("The file is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("The file is not a claim record.")
    return data
