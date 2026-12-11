import io
import zipfile

import pytest

from .conftest import run_to_end, wait_job


def _spec(client, project, protocol=None, feedback=None):
    plan = wait_job(client, client.post(f"/api/projects/{project['id']}/plan").json()["job"])
    if protocol:
        plan["council"]["protocol"] = protocol
        plan["council"]["rounds"] = 2 if protocol in ("structured_debate", "delphi") else 1
        if protocol == "mamca":
            plan["council"]["criteria"] = ["Safety", "Cost", "Fairness"]
        plan = client.put(f"/api/plans/{plan['id']}", json=plan).json()
    return client.post(f"/api/plans/{plan['id']}/approve").json()


@pytest.mark.parametrize("protocol", ["independent_chair", "structured_debate", "delphi", "mamca"])
def test_full_run_every_protocol(client, project, protocol):
    spec = _spec(client, project, protocol)
    rid = client.post(f"/api/specs/{spec['id']}/run").json()["run"]
    run = run_to_end(client, rid, exclude=["S2"])
    assert run["status"] == "done", run["state"].get("error")
    out = client.get(f"/api/runs/{rid}/outputs").json()
    assert out["released"]
    checked = out["report"]["checked"]
    assert checked["grounded_ratio"] > 0.4
    # an excluded passage is never cited in the released report
    for part in [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]]:
        for s in part:
            if "S2" in s["cites"]:
                assert s["removed"]
    c = out["council"]
    assert set(c["verdicts"]) == set(c["options"])
    assert len(c["rounds"]) == (2 if protocol in ("structured_debate", "delphi") else 1) or protocol == "delphi"
    if protocol == "mamca":
        assert c["mamca"]["ranking"]
    assert out["kg"]["nodes"] and out["scenarios"]["quadrants"]
    # the injected instruction in the sample survey was quarantined
    kinds = [g["kind"] for g in run["state"]["guardrails"]]
    assert "injection_quarantined" in kinds and "human_edit" in kinds
    z = client.get(f"/api/runs/{rid}/files/agora_outputs.zip")
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert {"report.md", "evidence.json", "trace.json", "council.json"} <= set(names)


def test_rejected_gate_stops_and_withholds_outputs(client, project):
    spec = _spec(client, project)
    rid = client.post(f"/api/specs/{spec['id']}/run").json()["run"]
    run = run_to_end(client, rid, approve=False)
    assert run["status"] == "rejected"
    assert client.get(f"/api/runs/{rid}/files/report.md").status_code == 409


def test_prompt_edits_are_limited_to_instructions(client, project):
    spec = _spec(client, project)
    step = next(s for s in spec["steps"] if s["prompts"])
    key = next(iter(step["prompts"]))
    edited = client.put(f"/api/specs/{spec['id']}", json={"edits": [
        {"step": step["id"], "prompt": key, "instructions": "Be brief.", "guardrails": "none", "system": "evil"}]}).json()
    p = next(s for s in edited["steps"] if s["id"] == step["id"])["prompts"][key]
    assert p["instructions"] == "Be brief."
    assert p["guardrails"] == step["prompts"][key]["guardrails"] and p["system"] == step["prompts"][key]["system"]


def test_run_needs_sources(client):
    p = client.post("/api/projects", json={"goal": "Summarise the evidence on e-scooter injury risks please."}).json()
    p2 = client.post(f"/api/projects/{p['id']}/sample").json()
    plan = wait_job(client, client.post(f"/api/projects/{p['id']}/plan").json()["job"])
    spec = client.post(f"/api/plans/{plan['id']}/approve").json()
    for s in p2["sources"]:
        client.delete(f"/api/projects/{p['id']}/sources/{s['id']}")
    assert client.post(f"/api/specs/{spec['id']}/run").status_code == 400


def test_demo_key_unavailable_without_config(client, project):
    r = client.post(f"/api/projects/{project['id']}/plan", headers={"x-agora-provider": "demo"})
    assert r.status_code == 400
