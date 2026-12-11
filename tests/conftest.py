import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AGORA_DATA_DIR", tempfile.mkdtemp(prefix="agora-test-"))

from fastapi.testclient import TestClient  # noqa: E402

from agora.app import create_app  # noqa: E402
from agora.config import load_settings  # noqa: E402

GOAL = ("Should Lindenfeld make its shared e-scooter scheme permanent? Compare stakeholder views on the options: "
        "permanent licence; ban; extend the pilot. Map the themes in a knowledge graph and sketch scenarios for 2035.")


@pytest.fixture(scope="session")
def client():
    with TestClient(create_app(load_settings())) as c:
        yield c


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
            res = client.post(f"/api/runs/{rid}/gates/{step}", json={"approve": approve, "exclude": list(exclude)})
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
