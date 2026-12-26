"""Options scored by people (a rebuilt MAMCA).

Each criterion has a unit and a range from worst to best. Each actor enters swing weights (how much is going from worst to
best worth, with 100 for the most important) and a value or a range of values for every option, with a reason. A blank stays
blank and widens the result. Actors are never averaged. The result names the leader for each actor, how firm the lead is
and which weight would turn it.
"""

from __future__ import annotations

from typing import Any

import numpy as np

DRAWS = 10_000
FIRM, FAIR = 0.95, 0.80


def scaled(value: float, worst: float, best: float) -> float:
    return min(1.0, max(0.0, (value - worst) / (best - worst)))


def problems(doc: dict[str, Any]) -> list[str]:
    out = []
    if len(doc["options"]) < 2:
        out.append("Add at least two options.")
    if not doc["criteria"]:
        out.append("Add at least one criterion.")
    for c in doc["criteria"]:
        if c.get("worst") is None or c.get("best") is None or c["worst"] == c["best"]:
            out.append(f"“{c['name']}” has no range. Without a range a weight means nothing.")
    if not doc["actors"]:
        out.append("Add at least one actor.")
    return out


def table(doc: dict[str, Any], entry: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """(weights, low, high) with values between 0 and 1, and the blanks in words."""
    raw = np.array([float(entry["weights"].get(c["id"]) or 0) for c in doc["criteria"]])
    low, high = np.zeros((len(doc["options"]), len(raw))), np.ones((len(doc["options"]), len(raw)))
    blanks = []
    for i, o in enumerate(doc["options"]):
        for j, c in enumerate(doc["criteria"]):
            cell = (entry["cells"] or {}).get(f"{o['id']}|{c['id']}") or {}
            if cell.get("low") is None:
                blanks.append(f"{o['name']}: {c['name']}")
                continue
            a = scaled(float(cell["low"]), c["worst"], c["best"])
            b = scaled(float(cell["high"] if cell.get("high") is not None else cell["low"]), c["worst"], c["best"])
            low[i, j], high[i, j] = min(a, b), max(a, b)
    return (raw / raw.sum() if raw.sum() else raw), low, high, blanks


def switching(weights: np.ndarray, lead: np.ndarray, rival: np.ndarray) -> list[dict[str, Any]]:
    """For each criterion, the weight at which the rival draws level while the other weights keep their proportions."""
    d, out = lead - rival, []
    for i, w in enumerate(weights):
        if w >= 1:
            continue
        rest = float((np.delete(weights, i) * np.delete(d, i)).sum() / (1 - w))
        if abs(rest - d[i]) < 1e-12:
            continue
        t = rest / (rest - d[i])
        if 0 <= t <= 1:
            out.append({"index": i, "from": round(float(w), 4), "to": round(float(t), 4), "gap": round(abs(float(t - w)), 4)})
    return sorted(out, key=lambda x: x["gap"])


def firmness(weights: np.ndarray, low: np.ndarray, high: np.ndarray, seed: int = 7) -> np.ndarray:
    """How often each option comes first when weights and values move around what the person entered (SMAA).

    Each weight varies by up to a quarter of itself, each value within its range or by up to 0.05."""
    rng = np.random.default_rng(seed)
    w = weights * rng.uniform(0.75, 1.25, (DRAWS, len(weights)))
    w /= w.sum(axis=1, keepdims=True)
    pad = np.where(high - low < 0.1, 0.05, 0.0)
    v = np.clip(rng.uniform(0, 1, (DRAWS, *low.shape)) * (high + pad - (low - pad)) + (low - pad), 0, 1)
    first = np.einsum("nij,nj->ni", v, w).argmax(axis=1)
    return np.bincount(first, minlength=low.shape[0]) / DRAWS


def result(doc: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
    entry = doc["entries"].get(actor["id"])
    base = {"actor": actor["id"], "name": actor["name"], "entered_by": (entry or {}).get("by", "")}
    if not entry or not entry.get("done"):
        return {**base, "state": "invited, no answer yet"}
    weights, low, high, blanks = table(doc, entry)
    if not weights.sum():
        return {**base, "state": "no weights entered"}
    lo, hi = low @ weights, high @ weights
    mid = (lo + hi) / 2
    order = np.argsort(-mid, kind="stable")
    share = firmness(weights, low, high)
    a, b = int(order[0]), int(order[1])
    turn = switching(weights, (low + high)[a] / 2, (low + high)[b] / 2)
    firm = "firm" if share[a] >= FIRM else "fairly firm" if share[a] >= FAIR else "weak"
    ranks = {int(o): r + 1 for r, o in enumerate(order)}
    what = "No change of a single weight turns the lead."
    if turn:
        c = doc["criteria"][turn[0]["index"]]
        up = "rising" if turn[0]["to"] > turn[0]["from"] else "falling"
        what = f"The weight on “{c['name']}” {up} from {turn[0]['from']:.2f} to {turn[0]['to']:.2f}"
    return {**base, "state": "entered", "firm": firm, "first_share": round(float(share[a]), 3), "leader": doc["options"][a]["name"],
            "runner_up": doc["options"][b]["name"], "what_turns_it": what, "blanks": blanks,
            "options": [{"id": o["id"], "name": o["name"], "rank": ranks[i], "low": round(float(lo[i]), 3), "high": round(float(hi[i]), 3),
                         "mid": round(float(mid[i]), 3), "first": round(float(share[i]), 3)} for i, o in enumerate(doc["options"])],
            "weights": [round(float(w), 3) for w in weights],
            "switching": [{**t, "criterion": doc["criteria"][t["index"]]["name"]} for t in turn]}


def results(doc: dict[str, Any]) -> dict[str, Any]:
    stop = problems(doc)
    if stop:
        return {"problems": stop, "actors": [], "line": ""}
    rows = [result(doc, a) for a in doc["actors"]]
    done = [r for r in rows if r["state"] == "entered"]
    leaders = {r["leader"] for r in done}
    if not done:
        line = "Nobody has entered scores yet."
    elif len(leaders) == 1:
        line = f"{next(iter(leaders))} leads for " + ("everyone who answered." if len(done) > 1 else "the only actor who answered.")
    else:
        weak = [r for r in done if r["firm"] == "weak"]
        line = "No option suits everyone who answered."
        if weak:
            line += f" The lead for {weak[0]['name']} is weak: {weak[0]['what_turns_it'][0].lower()}{weak[0]['what_turns_it'][1:]} turns it."
    return {"problems": [], "actors": rows, "entered": len(done), "invited": len(rows), "line": line}
