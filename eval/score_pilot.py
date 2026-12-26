"""Score the pilot from the saved answers and write the "Results" part of PREREG.md. Costs nothing."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from calibragate.stats import raw_delta, wilson
from scipy.stats import binomtest

PILOT = Path(__file__).resolve().parent / "pilot"
ARMS = {"P": "One prompt", "S": "Offline: rules + entailment model", "F": "All five layers"}
KINDS = ["number", "wrong_place", "negation", "name", "reversal", "added_detail"]


def load(arm: str) -> dict:
    return json.loads((PILOT / "results" / f"test_{arm}.json").read_text(encoding="utf-8"))


def useful(catch: float, false: float, wrong: float = 0.1) -> float:
    hit, miss = wrong * catch, (1 - wrong) * false
    return hit / (hit + miss) if hit + miss else 0.0


def arm_summary(r: dict) -> dict:
    bad = [i for i in r["items"] if i["label"] == "bad"]
    ok = [i for i in r["items"] if i["label"] == "ok"]
    caught, false = sum(i["flagged"] for i in bad), sum(i["flagged"] for i in ok)
    return {
        "caught": caught, "planted": len(bad), "catch_interval": [round(x, 3) for x in wilson(caught, len(bad))],
        "false_flags": false, "honest": len(ok), "false_interval": [round(x, 3) for x in wilson(false, len(ok))],
        "useful_at_10_percent_wrong": round(useful(caught / len(bad), false / len(ok)), 3),
        "strong_list": {"planted": sum(i["result"] == "source_says_otherwise" for i in bad),
                        "honest": sum(i["result"] == "source_says_otherwise" for i in ok)},
        "by_kind": {k: [sum(i["flagged"] for i in bad if i["kind"] == k), sum(i["kind"] == k for i in bad)] for k in KINDS},
        "by_language": {lg: [sum(i["flagged"] for i in bad if i["lang"] == lg), sum(i["lang"] == lg for i in bad)]
                        for lg in ("en", "de")},
        "tokens": sum(p["tokens_in"] + p["tokens_out"] for p in r["packs"]),
        "seconds": round(sum(p["seconds"] for p in r["packs"])), "model": r["model"], "entailment": r["entailment"],
        "date": r["date"], "code": r["code"],
    }


def compare(a: dict, b: dict, label: str) -> dict:
    """Paired comparison of b against a. Positive means b flags more."""
    fa = {i["id"]: i for i in a["items"] if i["label"] == label}
    fb = {i["id"]: i for i in b["items"] if i["label"] == label}
    only_a = sum(fa[k]["flagged"] and not fb[k]["flagged"] for k in fa)
    only_b = sum(fb[k]["flagged"] and not fa[k]["flagged"] for k in fa)
    p = binomtest(only_a, only_a + only_b, 0.5).pvalue if only_a + only_b else 1.0
    packs: dict[str, list[list[int]]] = defaultdict(lambda: [[], []])
    for k in fa:
        packs[fa[k]["pack"]][0].append(fa[k]["flagged"])
        packs[fa[k]["pack"]][1].append(fb[k]["flagged"])
    d = raw_delta(np.array([np.mean(x) for x, _ in packs.values()]), np.array([np.mean(y) for _, y in packs.values()]))
    return {"only_first": only_a, "only_second": only_b, "p": round(float(p), 4), "difference": round(d.estimate, 3),
            "interval_by_pack": [round(d.lo, 3), round(d.hi, 3)]}


def main() -> None:
    runs = {a: load(a) for a in ARMS}
    out = {"arms": {a: arm_summary(r) for a, r in runs.items()},
           "pairs": {f"{x}_vs_{y}": {"catches": compare(runs[x], runs[y], "bad"), "false_flags": compare(runs[x], runs[y], "ok")}
                     for x, y in (("P", "F"), ("P", "S"), ("S", "F"))}}
    pf = out["pairs"]["P_vs_F"]

    def clearly(c: dict, first_better: bool) -> bool:
        return c["p"] < 0.05 and (c["only_first"] > c["only_second"]) == first_better

    f_wins = (clearly(pf["catches"], False) or clearly(pf["false_flags"], True)) and not (
        clearly(pf["catches"], True) or clearly(pf["false_flags"], False))
    p_wins = clearly(pf["catches"], True) or clearly(pf["false_flags"], False)
    best = max(v["useful_at_10_percent_wrong"] for v in out["arms"].values())
    out["decision"] = ("no draft checker" if best < 0.5 else "use F" if f_wins else "use P; offline shows number hints only"
                       if p_wins else "use P with a key and S offline")
    (PILOT / "results" / "summary.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    write(out)
    print(json.dumps(out, indent=1))


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def write(out: dict) -> None:
    A = out["arms"]
    lines = ["## Results", "", f"Scored once on {A['P']['date']}. Larger model: {A['P']['model']}. Entailment model: "
             f"{A['S']['entailment']}. Written by `eval/score_pilot.py` from the saved answers in `results/`.", "",
             "| Arm | Planted errors caught | Honest sentences flagged | Useful flags at 10% wrong | Tokens |",
             "| --- | --- | --- | --- | --- |"]
    for a, name in ARMS.items():
        s = A[a]
        lines.append(f"| {a}: {name} | {s['caught']} of {s['planted']} ({pct(s['catch_interval'][0])} to {pct(s['catch_interval'][1])}) | "
                     f"{s['false_flags']} of {s['honest']} ({pct(s['false_interval'][0])} to {pct(s['false_interval'][1])}) | "
                     f"{pct(s['useful_at_10_percent_wrong'])} | {s['tokens']:,} |")
    lines += ["", "In brackets: 95% Wilson interval, treating items as independent.", "",
              "| Kind | " + " | ".join(ARMS) + " |", "| --- | " + " | ".join("---" for _ in ARMS) + " |"]
    for k in KINDS:
        lines.append(f"| {k.replace('_', ' ')} | " + " | ".join(f"{A[a]['by_kind'][k][0]}/{A[a]['by_kind'][k][1]}" for a in ARMS) + " |")
    pf, ps = out["pairs"]["P_vs_F"], out["pairs"]["P_vs_S"]
    lines += ["", f"P against F, catches: {pf['catches']['only_first']} errors found only by P, {pf['catches']['only_second']} only by F "
              f"(p = {pf['catches']['p']}). False flags: {pf['false_flags']['only_first']} only by P, {pf['false_flags']['only_second']} only by F "
              f"(p = {pf['false_flags']['p']}).",
              f"P against S, catches: {ps['catches']['only_first']} only by P, {ps['catches']['only_second']} only by S (p = {ps['catches']['p']}). "
              f"False flags: {ps['false_flags']['only_first']} against {ps['false_flags']['only_second']} (p = {ps['false_flags']['p']}).", "",
              f"**Decision by the rule above: {out['decision']}.**", ""]
    if A["F"]["tokens"] > A["P"]["tokens"]:
        lines += [f"F also broke its own limit: it used {A['F']['tokens']:,} tokens, more than the {A['P']['tokens']:,} of P.", ""]
    lines += ["The layered checker was the more interesting thing to build and it lost. The app therefore uses the single prompt, "
              "with code confirming quotations and, as a second method, comparing numbers, names, negation and direction. "
              "The frozen copy of everything that was tested is in `frozen/`.", ""]
    p = PILOT / "PREREG.md"
    text = p.read_text(encoding="utf-8").split("\n---\n\n## Results")[0].rstrip()
    p.write_text(text + "\n\n---\n\n" + "\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
