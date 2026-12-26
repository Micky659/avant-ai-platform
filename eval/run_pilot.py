"""Run one arm of the head-to-head test and save every answer.

    python eval/run_pilot.py --arm S --split test

Arms: P one prompt with the whole draft and all sources; S rules and entailment model, offline;
F all five layers. All arms use the frozen copy of the checker in eval/pilot/frozen. The items of a pack are shown as one draft. Paid arms print an estimate first and
need --yes. The key comes from the environment or .env and is never printed or stored.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "eval" / "pilot")]

from frozen.check.blocks import read  # noqa: E402
from frozen.check.engine import LOOK, OTHERWISE, Checker, Options  # noqa: E402
from frozen.check.meaning import Meaning  # noqa: E402

from avant.config import load_settings  # noqa: E402
from avant.llm.gateway import Creds, Gateway  # noqa: E402

PILOT = ROOT / "eval" / "pilot"
MODES = {"P": "prompt", "S": "offline", "F": "layers"}
CHECKER_FILES = ["ask", "blocks", "compare", "engine", "find", "meaning", "quantities", "split", "words"]


def packs(split: str) -> list[dict]:
    out = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((PILOT / "packs").glob("*.json"))]
    return [p for p in out if p["split"] == split]


def code_hash() -> str:
    h = hashlib.sha256()
    for n in CHECKER_FILES:
        h.update((PILOT / "frozen" / "check" / f"{n}.py").read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def demo_gateway() -> Gateway:
    d = load_settings().demo
    if not d.enabled:
        raise SystemExit("No model key found (DEMO_LLM_* in the environment or .env).")
    return Gateway(Creds(d.provider, d.api_key, d.model, d.base_url), max_calls=200)


def rows(items: list[dict]) -> list[dict]:
    return [{"id": it["id"], "n": i, "text": it["text"], "where": "", "section": "", "page": None, "block": 0,
             "start": 0, "end": 0, "alone": True} for i, it in enumerate(items, 1)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arm", choices=MODES, required=True, help="P, S or F")
    ap.add_argument("--split", choices=["practice", "test"], default="practice", help="which items to run")
    ap.add_argument("--yes", action="store_true", help="confirm the cost of a paid arm")
    ap.add_argument("--scores", default=str(PILOT / "meaning_scores.json"), help="cache of the entailment scores")
    a = ap.parse_args()
    chosen = packs(a.split)
    chars = sum((PILOT / "sources" / p["source"]["file"]).stat().st_size for p in chosen)
    if a.arm != "S":
        n_in = chars // 3 + 700 * len(chosen)
        print(f"Estimate for arm P: about {n_in:,} input tokens and {900 * len(chosen):,} output tokens. Arm F uses less.")
        if not a.yes:
            raise SystemExit("Add --yes to run it.")
    gw = demo_gateway() if a.arm != "S" else None
    meaning = Meaning(cache=Path(a.scores)) if a.arm != "P" else None
    out = {"arm": a.arm, "split": a.split, "code": code_hash(), "date": dt.date.today().isoformat(),
           "model": gw.creds.model if gw else None, "entailment": meaning.label if meaning else None, "items": [],
           "packs": []}
    for p in chosen:
        t0 = time.time()
        used = (gw.tokens_in, gw.tokens_out) if gw else (0, 0)
        doc = read(p["source"]["file"], (PILOT / "sources" / p["source"]["file"]).read_bytes())
        # The limit of eight is switched off: a pack has nine wrong sentences in fifteen, a real draft does not.
        ck = Checker([("s1", doc)], meaning, gw, options=Options(mode=MODES[a.arm], max_look=None))
        for it, f in zip(p["items"], ck.rows(rows(p["items"]), p["lang"]), strict=True):
            out["items"].append({"id": it["id"], "pack": p["id"], "lang": p["lang"], "label": it["label"], "kind": it["kind"],
                                 "result": f.result, "flagged": f.result in (OTHERWISE, LOOK), "methods": f.methods,
                                 "headline": f.headline, "support": f.support, "score": round(f.score, 3)})
        now = (gw.tokens_in, gw.tokens_out) if gw else (0, 0)
        out["packs"].append({"id": p["id"], "seconds": round(time.time() - t0, 1), "tokens_in": now[0] - used[0],
                             "tokens_out": now[1] - used[1], "quotes_missing": ck.tally.quotes_missing,
                             "asked": ck.tally.asked, "unanswered": len(ck.tally.unanswered)})
        print(p["id"], out["packs"][-1], flush=True)
    if meaning:
        meaning.save()
    target = PILOT / "results" / f"{a.split}_{a.arm}.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    bad = [i for i in out["items"] if i["label"] == "bad"]
    ok = [i for i in out["items"] if i["label"] == "ok"]
    print(f"{a.arm} {a.split}: caught {sum(i['flagged'] for i in bad)} of {len(bad)}, "
          f"false flags {sum(i['flagged'] for i in ok)} of {len(ok)}. Saved {target.name}.")


if __name__ == "__main__":
    main()
