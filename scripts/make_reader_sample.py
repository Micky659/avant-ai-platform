"""Make the sample delivery inside the reader page: the invented options paper, corrected in part, sealed, with its sources.

    python scripts/make_reader_sample.py

Uses the recorded check, so no model is called. Some mistakes stay in on purpose, so that a draw can find them.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "web" / "reader" / "src" / "sample.zip"
WHY = "The survey team told us that the printed table has the two age groups the wrong way round."


def main() -> None:
    os.environ["AVANT_DATA_DIR"] = tempfile.mkdtemp(prefix="avant-reader-")
    from fastapi.testclient import TestClient

    from avant.app import create_app
    from avant.config import load_settings

    with TestClient(create_app(load_settings()), headers={"sec-fetch-site": "same-origin"}) as c:
        def ok(r):
            if r.status_code != 200:
                raise SystemExit(f"{r.request.url.path}: {r.text}")
            return r

        check = ok(c.post("/api/checks/sample")).json()
        url = f"/api/checks/{check['id']}"
        says = [f for f in check["findings"] if f["is_fact"] and f["result"] == "source_says_otherwise"]
        for f in says:
            body = {"what": "fix"} if f.get("fix") else {"what": "keep", "reason": WHY}
            ok(c.patch(f"{url}/findings/{f['id']}", json=body))
        now = ok(c.post(f"{url}/apply")).json()
        if now["todo"]:
            ok(c.post(f"{url}/run", json={}))
        now = ok(c.get(url)).json()
        ok(c.post(f"{url}/release", json={"outcome": "released", "name": "M. Berger", "role": "project lead",
                                          "organisation": "Example Advisers", "read_full_report": True,
                                          "file_sha256": now["report"]["sha256"]}))
        OUT.write_bytes(ok(c.get(f"{url}/files/delivery")).content)
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
