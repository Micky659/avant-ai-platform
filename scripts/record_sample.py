"""Run the sample check with a real model and store the result, so that the site can show it without a key.

    python scripts/record_sample.py --yes

Records the first check, the check of the corrected sentences and the whole-paper review. Nothing is edited by hand.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from avant.check import whole  # noqa: E402
from avant.check.engine import counts  # noqa: E402
from avant.config import load_settings  # noqa: E402
from avant.llm import Creds, Gateway  # noqa: E402
from avant.routes import checks  # noqa: E402


def main() -> None:
    settings = load_settings()
    demo = settings.demo
    if not demo.enabled:
        raise SystemExit("No model key found (DEMO_LLM_* in the environment or .env).")
    print("Estimate: 5 calls, about 25,000 input and 20,000 output tokens.")
    if "--yes" not in sys.argv:
        raise SystemExit("Add --yes to run it.")
    creds = Creds(demo.provider, demo.api_key, demo.model, demo.base_url)
    gw = Gateway(creds, max_calls=12)
    folder = Path(tempfile.mkdtemp(prefix="avant-sample-"))
    doc = checks.new_doc("")
    checks.load_sample(folder, doc, settings.limits, recorded=False)
    first = {"report_sha256": doc["report"]["sha256"], "source_ids": sorted(s["id"] for s in doc["sources"]), "at": time.time(),
             "date": dt.date.today().isoformat()}
    doc.update(checks.run_check(folder, doc, gw, creds.label()))
    print("first check:", counts(doc["findings"]), gw.usage())
    docs = [(s["id"], checks._titled(checks.parsed(folder / s["stored"]), s["title"])) for s in doc["sources"]]
    review = whole.review(gw, doc["findings"], docs, checks.parsed(folder / doc["report"]["stored"]))
    out = {**first, **{k: doc[k] for k in ("findings", "model", "fingerprint")},
           "whole": {**review, "model": creds.label(), "at": time.time()}}
    out = json.loads(json.dumps(out))
    for f in doc["findings"]:
        if f.get("fix"):
            f["decision"] = {"what": "fixed", "at": time.time()}
    checks.set_draft(folder, doc, "options_paper.docx", checks.annotated(folder, doc, clean=True), settings.limits)
    changed = set(doc["todo"])
    doc.update(checks.run_check(folder, doc, gw, creds.label()))
    out["after_fixes"] = [f for f in doc["findings"] if f["id"] in changed]
    out["usage"] = gw.usage()
    print("after the corrections:", [(f["text"][:70], f["result"]) for f in out["after_fixes"]])
    checks.RECORDED.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("total:", gw.usage(), "->", checks.RECORDED)


if __name__ == "__main__":
    main()
