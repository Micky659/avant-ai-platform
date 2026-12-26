"""Run the whole research pipeline once with a real model and store the run, so that visitors can read it without a key.

    python scripts/record_run.py          print the estimate
    python scripts/record_run.py --yes    run it (needs DEMO_LLM_* in the environment or .env)

Nothing is edited afterwards. No person sits at the two stops: this script passes them, and the record says so.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "examples" / "recorded_run.json"
GOAL = ("Should Lindenfeld make its shared e-scooter scheme permanent? Weigh the evidence on safety, climate, fairness and the "
        "economics of operators for three options: a permanent licence with stricter rules, a ban, a second pilot. "
        "Sketch scenarios for 2035.")


def main() -> None:
    print("Estimate: about 50 calls, 200,000 tokens in and 60,000 out. Hard limits: 90 calls, 600,000 tokens.")
    if "--yes" not in sys.argv:
        raise SystemExit("Add --yes to run it.")
    os.environ["AVANT_DATA_DIR"] = tempfile.mkdtemp(prefix="avant-record-")
    os.environ["AVANT_REQUESTS_PER_MINUTE"] = "100000"
    from fastapi.testclient import TestClient

    from avant.app import create_app
    from avant.config import load_settings

    settings = load_settings()
    if not settings.demo.enabled:
        raise SystemExit("No model key found (DEMO_LLM_* in the environment or .env).")
    begun = time.time()
    with TestClient(create_app(settings), headers={"sec-fetch-site": "same-origin", "x-avant-provider": "demo"}) as c:
        def call(method: str, path: str, **kw):
            r = c.request(method, f"/api{path}", **kw)
            if r.status_code != 200:
                raise SystemExit(f"{path}: {r.status_code} {r.text[:400]}")
            return r.json()

        pid = call("POST", "/projects", json={"goal": GOAL})["id"]
        call("POST", f"/projects/{pid}/sample")
        job = call("POST", f"/projects/{pid}/plan")["job"]
        while (j := call("GET", f"/jobs/{job}"))["status"] == "running":
            time.sleep(1)
        if j["status"] != "done":
            raise SystemExit(f"planning failed: {j.get('error')}")
        plan = j["result"]
        chosen = dict(plan["modules"])
        plan["modules"].update(knowledge_graph=True, council=True, scenarios=True)
        plan["council"]["enabled"] = True
        plan["guardrails"].update(max_llm_calls=90, max_tokens=600_000, max_minutes=30)
        plan = call("PUT", f"/plans/{plan['id']}", json=plan)
        spec = call("POST", f"/plans/{plan['id']}/approve")
        rid = call("POST", f"/specs/{spec['id']}/run")["run"]
        print(f"plan ready after {time.time() - begun:.0f} s, the planner had chosen {chosen}")
        while True:
            r = call("GET", f"/runs/{rid}")
            if r["status"] == "awaiting_approval":
                print("passing the stop:", r["state"]["awaiting"])
                call("POST", f"/runs/{rid}/gates/{r['state']['awaiting']}",
                     json={"approve": True, "name": "Recording script", "role": "not a person", "read": "Nothing"})
            elif r["status"] not in ("running", "queued"):
                break
            time.sleep(1)
        outputs = call("GET", f"/runs/{rid}/outputs")
        calls = {x["id"]: {**call("GET", f"/calls/{x['id']}"), "scope": "recorded"} for x in r["calls"]}
    run = {**r, "id": "recorded", "role": "visitor", "project_id": "", "plan_id": "", "spec_id": ""}
    data = {"date": dt.date.today().isoformat(), "seconds": round(time.time() - begun), "planner_chose": chosen,
            "run": run, "outputs": outputs, "calls": calls}
    text = json.dumps(data, ensure_ascii=False, indent=1).replace(rid, "recorded").replace(pid, "sample")
    if settings.demo.api_key in text or re.search(r"\bsk-[A-Za-z0-9]{12,}", text):
        raise SystemExit("A key is in the record. Nothing was written.")
    OUT.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"{r['status']} after {data['seconds']} s, usage {r['state'].get('usage')}, {OUT.name}: {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
