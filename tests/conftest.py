import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AVANT_DATA_DIR", tempfile.mkdtemp(prefix="avant-test-"))
os.environ["AVANT_REQUESTS_PER_MINUTE"] = "100000"
# Tests must not pick up a demo key from a local .env (real environment variables win over .env).
for _name in ("DEMO_LLM_PROVIDER", "DEMO_LLM_API_KEY", "DEMO_LLM_MODEL", "DEMO_LLM_BASE_URL"):
    os.environ[_name] = ""

from fastapi.testclient import TestClient  # noqa: E402

from avant.app import create_app  # noqa: E402
from avant.config import load_settings  # noqa: E402

GOAL = ("Should Lindenfeld make its shared e-scooter scheme permanent? Compare stakeholder views on the options: "
        "permanent licence; ban; extend the pilot. Map the themes in a knowledge graph and sketch scenarios for 2035.")


@pytest.fixture(scope="session")
def client():
    with TestClient(create_app(load_settings()), headers={"sec-fetch-site": "same-origin"}) as c:
        yield c


@pytest.fixture()
def stranger(client):
    """A second browser on the same server."""
    return TestClient(client.app, headers={"sec-fetch-site": "same-origin"})


def wait_job(client, jid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] != "running":
            assert j["status"] == "done", j.get("error")
            return j["result"]
        time.sleep(0.1)
    raise TimeoutError("job did not finish")


def run_to_end(client, rid, exclude=(), approve=True, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/runs/{rid}").json()
        if r["status"] == "awaiting_approval":
            step = r["state"]["awaiting"]
            res = client.post(f"/api/runs/{rid}/gates/{step}", json={
                "approve": approve, "exclude": list(exclude), "name": "Test Person", "role": "Reviewer"})
            assert res.status_code == 200, res.text
        elif r["status"] not in ("running", "queued"):
            return r
        time.sleep(0.1)
    raise TimeoutError("run did not finish")


@pytest.fixture()
def project(client):
    p = client.post("/api/projects", json={"goal": GOAL}).json()
    client.post(f"/api/projects/{p['id']}/sample")
    return p
