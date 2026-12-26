"""The council test of prereg/council_v1.md. Nothing here runs without data and a key.

    python eval/council/run.py data dockets.jsonl --cutoff 2026-06-30     check the data and split off 20 debugging dockets
    python eval/council/run.py ask  dockets.jsonl --arm D [--debug]       write objections. Run D before B, which gets D's token budget
    python eval/council/run.py match dockets.jsonl --arm D                rank, cut to 20 and match with the real claims
    python eval/council/run.py pairs                                      300 pairs for two people, without the matcher's answer
    python eval/council/run.py score                                      one look, one decision

dockets.jsonl has one JSON object per line: id, agency, date (YYYY-MM-DD), proposal (text), claims (list of real objections).
Work files go to eval/council/work/, which git ignores because it holds comment text.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field
from scipy import stats

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "eval")]
WORK, PREREG = HERE / "work", ROOT / "prereg" / "council_v1.md"
NEED, DEBUG, AGENCIES, TOP, GAIN = 120, 20, 10, 20, 1.0
SEATS = [("Affected residents", "what the rule changes in daily life, and for whom it is worst"),
         ("Small businesses", "cost, paperwork and time for firms without a legal department"),
         ("Industry association", "competition, technical feasibility, transition periods and precedent"),
         ("Environmental and health groups", "harm the rule leaves open, weak limits and missing monitoring"),
         ("State and local administration", "duties without money, overlap with other rules, enforcement")]


class Points(BaseModel):
    objections: list[str] = Field(description="Specific objections, one sentence each")


class Ranked(BaseModel):
    keep: list[int] = Field(description="Numbers of the distinct objections most likely to be raised by real commenters, best first")


class Matches(BaseModel):
    pairs: list[tuple[int, int]] = Field(description="[objection number, real claim number] where both make the same point")


def dockets(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Which dockets are for debugging follows from their ids, so nobody chooses."""
    rows = sorted(rows, key=lambda r: hashlib.sha256(r["id"].encode()).hexdigest())
    return rows[:DEBUG], rows[DEBUG:DEBUG + NEED]


def data_problems(rows: list[dict], cutoff: str) -> list[str]:
    late = [r for r in rows if r["date"] > cutoff]
    out = []
    if len(late) < NEED + DEBUG:
        out.append(f"{len(late)} dockets are later than {cutoff}. The test needs {NEED + DEBUG}.")
    if len({r["agency"] for r in late}) < AGENCIES:
        out.append(f"{len({r['agency'] for r in late})} agencies. The test needs {AGENCIES}.")
    if any(not r["claims"] for r in late):
        out.append("Some dockets hold no real claims.")
    return out


def ask(gw, arm: str, d: dict, budget: int = 0) -> list[str]:
    text = f"PROPOSED RULE\n{d['proposal'][:24000]}"
    out: list[str] = []
    if arm == "B":
        start = gw.tokens_in + gw.tokens_out
        while not out or gw.tokens_in + gw.tokens_out - start < budget:
            seen = "\n".join(f"- {o}" for o in out)
            out += gw.structured("objections", "You know how public consultations go. List the specific objections that real commenters will "
                                 "raise against this proposed rule. Be concrete. Do not repeat a point.",
                                 text + (f"\n\nALREADY LISTED\n{seen}" if out else ""), Points).objections or [""]
        return [o for o in out if o]
    seats = [(f"Reviewer {i}", "") for i in range(1, 6)] if arm == "C" else SEATS
    first = {name: gw.structured("position", f"You are a simulated critic: {name}.{' You look at ' + focus + '.' if focus else ''} Read the "
                                 "proposed rule and list the specific objections you would raise.", text, Points).objections
             for name, focus in seats}
    if arm == "E":
        for name, focus in seats:
            others = "\n".join(f"- {n}: {o}" for n, os in first.items() if n != name for o in os)
            first[name] = gw.structured("rebuttal", f"You are a simulated critic: {name}. You look at {focus}. You have read what the others "
                                        "said. Give your final list of objections.", f"{text}\n\nWHAT OTHERS SAID\n{others}\n\nYOUR FIRST LIST\n"
                                        + "\n".join(f"- {o}" for o in first[name]), Points).objections
    return [o for os in first.values() for o in os]


def shared_rank(gw, d: dict, points: list[str]) -> list[str]:
    points = sorted(dict.fromkeys(points), key=lambda o: hashlib.sha256((d["id"] + o).encode()).hexdigest())  # order says nothing about the arm
    keep = gw.structured("rank", f"Choose the {TOP} distinct objections that real commenters are most likely to raise. Merge duplicates by keeping "
                         "the more specific one.", f"PROPOSED RULE\n{d['proposal'][:8000]}\n\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(points)),
                         Ranked).keep
    return [points[i] for i in dict.fromkeys(keep) if 0 <= i < len(points)][:TOP]


def matched(gw, points: list[str], claims: list[str]) -> list[tuple[int, int]]:
    pairs = gw.structured("match", "Pair each objection with the real claim that makes the same point. Same topic is not enough: the reason "
                          "must be the same. Leave out anything without a true counterpart.",
                          "OBJECTIONS\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(points)) + "\n\nREAL CLAIMS\n"
                          + "\n".join(f"{i}. {c}" for i, c in enumerate(claims)), Matches).pairs
    return [(a, b) for a, b in pairs if 0 <= a < len(points) and 0 <= b < len(claims)]


def interval(x: list[float], y: list[float]) -> dict:
    d = np.array(x, float) - np.array(y, float)
    half = float(stats.t.ppf(0.975, len(d) - 1) * d.std(ddof=1) / np.sqrt(len(d)))
    return {"mean": round(float(d.mean()), 3), "lo": round(float(d.mean()) - half, 3), "hi": round(float(d.mean()) + half, 3), "n": len(d)}


def wins(i: dict) -> bool:
    return i["mean"] >= GAIN and i["lo"] > 0


def kappa(a: list[int], b: list[int]) -> float:
    from calibragate.stats import cohen_kappa
    return float(cohen_kappa(np.array(a), np.array(b)))


def valid(one: list[int], two: list[int], matcher: list[int]) -> dict:
    """The matcher is compared with the pairs on which both people agree."""
    agree = [(a, m) for a, b, m in zip(one, two, matcher, strict=True) if a == b]
    yes, no = [m for a, m in agree if a == 1], [m for a, m in agree if a == 0]
    out = {"pairs": len(one), "kappa": round(kappa(one, two), 3), "right_on_matches": round(sum(yes) / max(len(yes), 1), 3),
           "right_on_non_matches": round(sum(1 - m for m in no) / max(len(no), 1), 3)}
    out["valid"] = out["pairs"] >= 300 and out["kappa"] >= 0.6 and min(out["right_on_matches"], out["right_on_non_matches"]) >= 0.8
    return out


def decision(d_b: dict, d_c: dict, e_d: dict, ok: bool) -> list[str]:
    if not ok:
        return ["Void. The council stays off."]
    first = {(True, True): "D beats both. On by default for US regulatory topics only, elsewhere opt-in and labelled “untested here”.",
             (True, False): "D beats B only. Keep the reviewers, drop the role names.",
             (False, True): "D beats C only. Use one prompt that names the groups.",
             (False, False): "D beats neither. Remove the council, keep one button: “What might they object to?”"}[(wins(d_b), wins(d_c))]
    return [first] + ([] if wins(e_d) else ["E does not beat D by 1.0. Delete debate and Delphi."])


def load(name: str) -> dict:
    p = WORK / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(name: str, value) -> None:
    WORK.mkdir(exist_ok=True)
    (WORK / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_ask(a: argparse.Namespace) -> int:
    from run_pilot import demo_gateway
    debug, test = split(dockets(a.file))
    rows, have, spent = debug if a.debug else test, load(f"{a.arm}.json"), load("D.json")
    if a.arm == "B" and any(d["id"] not in spent for d in rows):
        raise SystemExit("Run arm D first. Arm B gets the tokens that D used.")
    print(f"Estimate: {len(rows)} dockets, about {len(rows) * {'B': 40, 'C': 40, 'D': 40, 'E': 90}[a.arm]:,} thousand tokens.")
    if not a.yes:
        raise SystemExit("Add --yes to run it.")

    def one(d: dict) -> None:
        gw = demo_gateway()
        pts = ask(gw, a.arm, d, spent.get(d["id"], {}).get("tokens", 0))
        have[d["id"]] = {"points": pts, "tokens": gw.tokens_in + gw.tokens_out, "model": gw.creds.model}
        save(f"{a.arm}.json", have)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [d for d in rows if d["id"] not in have]))
    return 0


def cmd_match(a: argparse.Namespace) -> int:
    from run_pilot import demo_gateway
    if not a.yes:
        raise SystemExit("This asks the model twice per docket. Add --yes to run it.")
    rows, have = {d["id"]: d for d in dockets(a.file)}, load(f"{a.arm}.json")

    def one(i: str) -> None:
        gw = demo_gateway()
        top = shared_rank(gw, rows[i], have[i]["points"])
        pairs = matched(gw, top, rows[i]["claims"])
        have[i].update(top=top, pairs=pairs, claims=rows[i]["claims"], score=len({b for _, b in pairs}))
        save(f"{a.arm}.json", have)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [i for i in have if "score" not in have[i]]))
    return 0


def cmd_pairs(a: argparse.Namespace) -> int:
    """Half of the pairs are matches of the matcher, half are near misses. Neither sheet says which."""
    rng, yes, no = random.SystemRandom(), [], []
    for arm in "BCDE":
        for i, r in load(f"{arm}.json").items():
            hit = {tuple(p) for p in r.get("pairs", [])}
            yes += [(i, r["top"][x], r["claims"][y], 1) for x, y in hit]
            no += [(i, t, c, 0) for x, t in enumerate(r.get("top", [])) for y, c in enumerate(r.get("claims", [])) if (x, y) not in hit]
    if min(len(yes), len(no)) < 150:
        raise SystemExit("Fewer than 150 matches or non-matches. Run ask and match first.")
    drawn = rng.sample(yes, 150) + rng.sample(no, 150)
    rng.shuffle(drawn)
    save("pairs_key.json", {f"p{n:03d}": {"docket": d[0], "matcher": d[3]} for n, d in enumerate(drawn, 1)})
    for who in "AB":
        with (WORK / f"pairs_{who}.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["pair", "objection", "real claim", "same point? (1 or 0)"])
            w.writerows([f"p{n:03d}", d[1], d[2], ""] for n, d in enumerate(drawn, 1))
    print(f"Give {WORK}/pairs_A.csv and pairs_B.csv to two people who do not talk about it.")
    return 0


def cmd_score(a: argparse.Namespace) -> int:
    if (WORK / "result.json").exists():
        raise SystemExit("There is a result already. The test allows one look.")
    key, said = load("pairs_key.json"), {}
    for who in "AB":
        with (WORK / f"pairs_{who}.csv").open(encoding="utf-8-sig", newline="") as fh:
            said[who] = {r["pair"]: int(r["same point? (1 or 0)"]) for r in csv.DictReader(fh)}
    check = valid([said["A"][k] for k in key], [said["B"][k] for k in key], [key[k]["matcher"] for k in key])
    arms = {arm: load(f"{arm}.json") for arm in "BCDE"}
    ids = sorted(set.intersection(*(set(x) for x in arms.values())))
    if len(ids) < NEED:
        raise SystemExit(f"{len(ids)} dockets have all four arms. The test needs {NEED}.")
    pick = lambda arm: [arms[arm][i]["score"] for i in ids]  # noqa: E731
    res = {"prereg_sha256": hashlib.sha256(PREREG.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), "validity": check,
           "D_minus_B": interval(pick("D"), pick("B")), "D_minus_C": interval(pick("D"), pick("C")), "E_minus_D": interval(pick("E"), pick("D"))}
    res["decision"] = decision(res["D_minus_B"], res["D_minus_C"], res["E_minus_D"], check["valid"])
    save("result.json", res)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


def cmd_data(a: argparse.Namespace) -> int:
    bad = data_problems(dockets(a.file), a.cutoff)
    print("\n".join(bad) or "The data fits the plan.")
    return 1 if bad else 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("data", cmd_data), ("ask", cmd_ask), ("match", cmd_match), ("pairs", cmd_pairs), ("score", cmd_score)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name in ("data", "ask", "match"):
            p.add_argument("file", help="dockets.jsonl")
        if name == "data":
            p.add_argument("--cutoff", required=True, help="training cutoff of the model, YYYY-MM-DD")
        if name in ("ask", "match"):
            p.add_argument("--arm", choices=list("BCDE"), required=True, help="which arm")
            p.add_argument("--yes", action="store_true", help="confirm the cost")
        if name == "ask":
            p.add_argument("--debug", action="store_true", help="use the 20 debugging dockets")
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
