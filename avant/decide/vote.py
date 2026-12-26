"""A panel vote. The owner fixes the rule before anyone votes. Names and counts are shown, never percentages."""

from __future__ import annotations

from math import ceil
from typing import Any

RULES = {"one": "One person decides", "majority": "Simple majority", "two_thirds": "Two thirds", "unanimity": "Unanimity"}
ANSWERS = {"yes": "Yes", "changes": "Yes, with changes", "no": "No", "abstain": "No vote"}
QUORUM = 0.75


def needed(rule: str, votes: int) -> int:
    return {"one": 1, "majority": votes // 2 + 1, "two_thirds": ceil(votes * 2 / 3), "unanimity": votes}[rule]


def tally(doc: dict[str, Any]) -> dict[str, Any]:
    seats, votes, rule = doc["seats"], doc["votes"], doc["rule"]
    names: dict[str, list[str]] = {k: [] for k in ANSWERS}
    for s in seats:
        v = votes.get(s["id"])
        if v:
            names[v["answer"]].append(s["name"])
    answered = sum(len(v) for v in names.values())
    quorum = ceil(len(seats) * QUORUM)
    cast = answered - len(names["abstain"])
    out = {"names": names, "counts": {k: len(v) for k, v in names.items()}, "answered": answered, "invited": len(seats),
           "quorum": quorum, "missing": [s["name"] for s in seats if s["id"] not in votes], "rule": RULES.get(rule, ""),
           "note": f"{len(seats)} people cannot show what a wider group thinks." if seats else ""}
    if not rule or not seats:
        return {**out, "decided": None, "line": "Choose the rule and the seats first."}
    if answered < quorum:
        return {**out, "decided": None, "line": f"{answered} of {len(seats)} have answered. {quorum} are needed."}
    if not cast:
        return {**out, "decided": None, "line": "Nobody cast a vote."}
    need = needed(rule, cast)
    out["needed"] = need
    yes, changes, no = (len(names[k]) for k in ("yes", "changes", "no"))
    text = f"{yes} yes, {changes} yes with changes, {no} no. {need} needed."
    if yes >= need:
        return {**out, "decided": "yes", "line": f"Accepted. {text}"}
    if no >= need:
        return {**out, "decided": "no", "line": f"Rejected. {text}"}
    return {**out, "decided": "open", "line": f"Not decided. {text}" + (" The changes asked for come next." if changes else "")}
