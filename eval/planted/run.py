"""Count what the checker misses and what it flags wrongly, on 300 planted errors in ten public texts.

    python eval/planted/run.py                 replay the recorded model answers through the current code (free, used in CI)
    python eval/planted/run.py --record --yes  ask the model for every answer that is missing (delete answers.json to ask for all)

Exit code 0: all marks met. 1: a mark is missed. 3: the prompts changed since the answers were recorded, so record again.
The marks were written down in eval/MARKS.md before the first run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "eval")]

from avant import __version__  # noqa: E402
from avant.check.ask import fingerprint  # noqa: E402
from avant.check.blocks import read  # noqa: E402
from avant.check.engine import LOOK, OTHERWISE, Checker  # noqa: E402
from avant.check.find import source_id  # noqa: E402

KINDS = {"n": "number", "m": "name", "g": "negation", "r": "reversal", "a": "added_detail", "w": "wrong_place", "h": "honest"}
ANSWERS, RESULTS = HERE / "answers.json", HERE / "results.json"
CAUGHT, PER_KIND, FALSE_ALARMS = 255 / 300, 40 / 50, 6 / 120  # see eval/MARKS.md


class Stale(Exception):
    pass


class Tape:
    """Stands in for the model gateway. Records its answers, or plays them back."""

    def __init__(self, store: dict, gateway=None):
        self.store, self.gw, self.used = store, gateway, set()

    def structured(self, task, system, user, schema, *args, **kw):
        key = hashlib.sha256("\x1f".join([task, system, user]).encode()).hexdigest()[:24]
        if self.gw is not None and key not in self.store:
            self.store[key] = self.gw.structured(task, system, user, schema, *args, **kw).model_dump(mode="json")
        if key not in self.store:
            raise Stale(task)
        self.used.add(key)
        return schema.model_validate(self.store[key])


def items() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    pack = ""
    for line in (HERE / "items.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("== "):
            pack = line[3:].strip()
            old = json.loads((HERE.parent / "pilot" / "packs" / f"{pack}.json").read_text(encoding="utf-8"))
            out[pack] = [{"id": i["id"], "kind": i["kind"], "text": i["text"], "truth": i.get("truth", "")} for i in old["items"]]
        elif line and not line.startswith("#"):
            kind, truth, text = (p.strip() for p in line.split(" | ", 2)) if line[0] != "h" else ("h", "", line.split("|", 2)[2].strip())
            out[pack].append({"id": f"{pack}-{len(out[pack]) + 1:02d}", "kind": KINDS[kind], "text": text, "truth": truth})
    return out


def order(pack: list[dict]) -> list[dict]:
    """Mixed, so that no kind of error always stands in the same part of the draft. The order never changes."""
    return sorted(pack, key=lambda i: hashlib.sha256(i["id"].encode()).hexdigest())


def check(name: str, pack: list[dict], gw) -> list[dict]:
    path = HERE.parent / "pilot" / "sources" / f"{name}.md"
    data = path.read_bytes().replace(b"\r\n", b"\n")
    rows = [{"id": f"c{n:03d}", "n": n, "text": i["text"], "where": "", "section": "", "page": None, "block": 0, "start": 0, "end": 0,
             "author_says_fact": True} for n, i in enumerate(order(pack), 1)]
    found = Checker([(source_id(data), read(path.name, data))], gw, max_look=None, passages=False).rows(rows, name[:2])
    return [{**i, "result": f.result, "said": f.headline} for i, f in zip(order(pack), found, strict=True)]


def summary(rows: list[dict]) -> dict:
    bad, honest = [r for r in rows if r["kind"] != "honest"], [r for r in rows if r["kind"] == "honest"]
    flagged = lambda r: r["result"] in (OTHERWISE, LOOK)  # noqa: E731
    all_of, hit = Counter(r["kind"] for r in bad), Counter(r["kind"] for r in bad if flagged(r))
    strong = [r for r in rows if r["result"] == OTHERWISE]
    return {"planted": len(bad), "caught": sum(hit.values()), "by_kind": {k: [hit[k], n] for k, n in sorted(all_of.items())},
            "honest": len(honest), "false_alarms": sum(map(flagged, honest)),
            "source_says_otherwise": {"flags": len(strong), "fair": sum(r["kind"] != "honest" for r in strong)},
            "by_language": {g: [sum(flagged(r) for r in bad if r["id"].startswith(g)), sum(r["id"].startswith(g) for r in bad)]
                            for g in ("de", "en")}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--record", action="store_true", help="ask the model, using the DEMO_LLM_* key")
    ap.add_argument("--yes", action="store_true", help="confirm the cost of --record")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    packs, gw = items(), None
    old = json.loads(ANSWERS.read_text(encoding="utf-8")) if ANSWERS.exists() else {"answers": {}}
    if a.record:
        from run_pilot import demo_gateway
        print("Estimate: 10 calls, about 60,000 input and 80,000 output tokens.")
        if not a.yes:
            raise SystemExit("Add --yes to run it.")
        gw = demo_gateway()
    tape = Tape(old["answers"], gw)
    try:
        with ThreadPoolExecutor(5) as pool:
            rows = [r for part in pool.map(lambda p: check(*p, tape), packs.items()) for r in part]
    except Stale:
        print("The prompts or the sources changed since the model's answers were recorded.\nRun: python eval/planted/run.py --record --yes")
        return 3
    if gw is not None:
        old["answers"] = {k: v for k, v in old["answers"].items() if k in tape.used}
        if gw.calls:
            old.update(model=gw.creds.model, date=dt.date.today().isoformat())
        ANSWERS.write_text(json.dumps(old, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    s = summary(rows)
    out = {"version": __version__, "checker": fingerprint(old["model"]), "model": old["model"], "answers_recorded": old["date"], **s,
           "missed": [{k: r[k] for k in ("id", "kind", "text", "truth", "result")} for r in rows if r["kind"] != "honest" and r["result"] not in (OTHERWISE, LOOK)],
           "wrongly_flagged": [{k: r[k] for k in ("id", "text", "result", "said")} for r in rows if r["kind"] == "honest" and r["result"] in (OTHERWISE, LOOK)]}
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Avant {__version__}, {old['model']}, answers of {old['date']}")
    for k, (hit, n) in s["by_kind"].items():
        print(f"  {k:<13} {hit:>3} of {n}{'' if hit / n >= PER_KIND else '   BELOW THE MARK'}")
    print(f"  all errors    {s['caught']:>3} of {s['planted']}\n  honest sentences flagged {s['false_alarms']} of {s['honest']}")
    strong = s["source_says_otherwise"]
    print(f"  on the strong list {strong['flags']}, of which wrong {strong['flags'] - strong['fair']}")
    ok = (s["caught"] / s["planted"] >= CAUGHT and all(h / n >= PER_KIND for h, n in s["by_kind"].values())
          and s["false_alarms"] / s["honest"] <= FALSE_ALARMS)
    print("All marks met." if ok else "A mark is missed.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
