"""Two people judge the checker's flags on real reports without knowing what the checker said.

    python eval/blind/judge.py make findings/*.json --out judging --flags 150 --clear 100
    python eval/blind/judge.py score judging

`make` reads files written by `avant check REPORT --sources ... --json FILE`. It writes two sheets with the same rows in different
orders, one per judge, and a key that neither judge opens. `score` reads the filled sheets back and compares them with eval/MARKS.md.

Answers: backed, not_backed, does_not_say, cannot_tell. A flag is fair if both judges, or the one who could tell, did not answer "backed".
Rows where the judges disagree are listed and counted against the checker until someone settles them in the column "settled".
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import secrets
import sys
from pathlib import Path

import numpy as np
from calibragate.redact import Redactor
from calibragate.stats import cohen_kappa, inclusion_probabilities

OTHERWISE, LOOK, CLEAR = "source_says_otherwise", "worth_a_look", "no_problem_found"
ANSWERS = ("backed", "not_backed", "does_not_say", "cannot_tell")
COLUMNS = ["row", "sentence", "source", "place", "passage", "answer", "note", "settled"]


def rows_of(paths: list[str]) -> list[dict]:
    clean, out = Redactor(), []
    for p in sorted({q for pat in paths for q in glob.glob(pat)}):
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        for f in d["findings"]:
            if not f["is_fact"] or f["result"] not in (OTHERWISE, LOOK, CLEAR):
                continue
            e = (f.get("evidence") or [f.get("passage") or {}])[0]
            out.append({"report": d["report"], "id": f["id"], "result": f["result"], "sentence": clean.text(f["text"]),
                        "source": d["sources"].get(e.get("source", ""), e.get("source", "")),
                        "place": f"page {e['page']}" if e.get("page") else e.get("section", ""),
                        "passage": clean.text(e.get("text", ""))})
    return out


def make(a: argparse.Namespace) -> int:
    rows, rng = rows_of(a.files), np.random.default_rng(secrets.randbits(64))
    flagged, clear = [r for r in rows if r["result"] != CLEAR], [r for r in rows if r["result"] == CLEAR]
    reports = {r["report"] for r in rows}
    if len(reports) < 10:
        print(f"Note: {len(reports)} report(s). The marks ask for at least 10.", file=sys.stderr)
    drawn = []
    for group, budget in ((flagged, a.flags), (clear, a.clear)):
        if not group:
            continue
        # flags are drawn evenly; a report's own length does not decide how often it is looked at
        pi = inclusion_probabilities(np.array([0.0 if r["result"] != CLEAR else 1.0 for r in group]), min(budget, len(group)))
        take = rng.choice(len(group), size=min(budget, len(group)), replace=False, p=pi / pi.sum())
        drawn += [{**group[i], "pi": float(pi[i])} for i in take]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    key = {}
    for n, r in enumerate(drawn, 1):
        r["row"] = f"r{n:03d}"
        key[r["row"]] = {k: r[k] for k in ("report", "id", "result", "pi")}
    for judge in ("A", "B"):
        with (out / f"judge_{judge}.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows([drawn[i] for i in rng.permutation(len(drawn))])
    (out / "key_do_not_open.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"{len(drawn)} rows from {len(reports)} report(s) in {out}/judge_A.csv and judge_B.csv. Answers: {', '.join(ANSWERS)}.")
    return 0


def read(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = {r["row"]: r for r in csv.DictReader(fh)}
    bad = [k for k, r in rows.items() if r["answer"].strip() and r["answer"].strip() not in ANSWERS]
    if bad:
        raise SystemExit(f"{path.name}: unknown answer in {', '.join(bad[:5])}. Use {', '.join(ANSWERS)}.")
    return rows


def settle(a: str, b: str, settled: str) -> str | None:
    """backed or not, or None if open. "cannot_tell" gives way to the other judge."""
    if settled:
        return "backed" if settled == "backed" else "bad"
    said = {("backed" if x == "backed" else "bad") for x in (a, b) if x and x != "cannot_tell"}
    return said.pop() if len(said) == 1 else None


def score_rows(key: dict, one: dict, two: dict) -> dict:
    out = {k: {"judged": 0, "bad": 0, "open": 0} for k in (OTHERWISE, LOOK, CLEAR)}
    ya, yb = [], []
    for row, k in key.items():
        a, b = one[row]["answer"].strip(), two[row]["answer"].strip()
        if not a or not b:
            continue
        if "cannot_tell" not in (a, b):
            ya.append(a == "backed")
            yb.append(b == "backed")
        s = settle(a, b, (one[row].get("settled") or two[row].get("settled") or "").strip())
        out[k["result"]]["judged"] += 1
        out[k["result"]]["bad" if s == "bad" else "open" if s is None else "judged_ok"] = \
            out[k["result"]].get("bad" if s == "bad" else "open" if s is None else "judged_ok", 0) + 1
    return {**out, "kappa": round(cohen_kappa(np.array(ya, int), np.array(yb, int)), 3) if ya else None,
            "reports": len({k["report"] for k in key.values()})}


def score(a: argparse.Namespace) -> int:
    folder = Path(a.folder)
    key = json.loads((folder / "key_do_not_open.json").read_text(encoding="utf-8"))
    s = score_rows(key, read(folder / "judge_A.csv"), read(folder / "judge_B.csv"))
    red, look, clear = s[OTHERWISE], s[LOOK], s[CLEAR]
    done = [("“Source says otherwise” flags fair", red["bad"], red["judged"], red["judged"] >= 150 and red["bad"] / red["judged"] >= 122 / 150),
            ("“Worth a look” flags useful", look["bad"], look["judged"], bool(look["judged"]) and look["bad"] * 2 >= look["judged"]),
            ("Really bad in “no problem found”", clear["bad"] + clear["open"], clear["judged"],
             clear["judged"] >= 100 and (clear["bad"] + clear["open"]) / clear["judged"] <= 4 / 100)]
    print(f"{s['reports']} reports. Agreement between the judges (kappa): {s['kappa']}")
    for name, k, n, ok in done:
        print(f"  {name:<36} {k:>3} of {n:<4} {'mark met' if ok else 'mark not met'}")
    print(f"  still open between the judges: {red['open'] + look['open'] + clear['open']}")
    (folder / "result.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
    return 0 if all(d[3] for d in done) and s["reports"] >= 10 else 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("make", help="draw rows and write the two sheets")
    p.add_argument("files", nargs="+", help="finding files, patterns allowed")
    p.add_argument("--out", default="judging", help="folder for the sheets")
    p.add_argument("--flags", type=int, default=150, help="how many flags to judge")
    p.add_argument("--clear", type=int, default=100, help="how many sentences without a flag to judge")
    p.set_defaults(fn=make)
    p = sub.add_parser("score", help="compare the filled sheets with the marks")
    p.add_argument("folder", help="the folder from make")
    p.set_defaults(fn=score)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
