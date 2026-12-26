import time

import pytest

from avant.config import Limits
from avant.guard.policy import PolicyError, enforce
from avant.llm import BudgetExceeded, Creds, Gateway
from avant.llm.gateway import extract_json
from avant.schemas import CouncilRole, Plan, QuerySet, Step
from avant.store import Store

from .conftest import wait_job


def _plan(**kw):
    return Plan(title="t", objective="o", questions=["q?"], **kw)


def test_policy_adds_required_steps_and_drops_unknown():
    p = enforce(_plan(steps=[Step(id="x", kind="hack_the_planet"), Step(id="r", kind="report")]), Limits())
    kinds = [s.kind for s in p.steps]
    assert "hack_the_planet" not in kinds
    for k in ("ingest", "clean", "chunk", "index", "retrieve", "report", "verify", "render"):
        assert k in kinds
    assert kinds.index("retrieve") < kinds.index("report") < kinds.index("verify")
    assert any(n.fixed for n in p.policy)


def test_policy_clamps_params_tools_and_forces_release_gate():
    p = enforce(_plan(steps=[Step(id="c", kind="chunk", method="nonsense", params={"size": 99999}),
                             Step(id="g", kind="ingest", tools=["file_reader", "shell_exec"])]), Limits())
    chunk = next(s for s in p.steps if s.kind == "chunk")
    assert chunk.method in ("fixed", "sentence", "semantic", "late") and chunk.params["size"] <= 400
    ingest = next(s for s in p.steps if s.kind == "ingest")
    assert "shell_exec" not in ingest.tools
    assert next(s for s in p.steps if s.kind == "verify").gate


def test_scenarios_switch_on_the_graph():
    p = enforce(_plan(modules={"scenarios": True}), Limits())
    assert p.modules["knowledge_graph"]
    assert {"kg_build", "kg_analyze", "themes", "scenarios"} <= {s.kind for s in p.steps}


def test_council_needs_two_roles():
    plan = _plan(modules={"council": True})
    plan.council.enabled = True
    plan.council.options = ["a", "b"]
    plan.council.roles = [CouncilRole(id="r1", name="Only one")]
    with pytest.raises(PolicyError):
        enforce(plan, Limits())


def test_extract_json_tolerates_fences_and_preamble():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go: {"b": [1, 2]} hope it helps') == {"b": [1, 2]}


def test_gateway_budget(tmp_path):
    gw = Gateway(Creds(provider="simulation"), Store(tmp_path / "db.sqlite"), scope="t", max_calls=2, deadline=time.time() + 60)
    for _ in range(2):
        gw.structured("queries", "s", "u", QuerySet, context={"question": "e-scooter safety", "n": 2})
    with pytest.raises(BudgetExceeded):
        gw.structured("queries", "s", "u", QuerySet, context={"question": "x", "n": 1})


def test_creds_never_expose_keys():
    c = Creds(provider="anthropic", api_key="sk-ant-secret", model="claude-opus-5-5")
    assert "secret" not in str(c.redacted()) and "secret" not in c.label()


def test_plan_api_flow(client, project):
    plan = wait_job(client, client.post(f"/api/projects/{project['id']}/plan").json()["job"])
    assert plan["council"]["roles"] and plan["council"]["options"]  # prepared, but switched off
    assert plan["critic"]["summary"] and plan["estimates"]["llm_calls"] > 0
    assert sum(s["gate"] for s in plan["steps"]) == 2
    # edit: change chunking, invalid param is clamped, version increments
    chunk = next(s for s in plan["steps"] if s["kind"] == "chunk")
    chunk["method"], chunk["params"]["size"] = "late", 5
    saved = client.put(f"/api/plans/{plan['id']}", json=plan).json()
    assert saved["version"] == plan["version"] + 1
    c2 = next(s for s in saved["steps"] if s["kind"] == "chunk")
    assert c2["method"] == "late" and c2["params"]["size"] >= 60
    # revise keeps the manual edit
    rev = wait_job(client, client.post(f"/api/plans/{saved['id']}/revise", json={"feedback": "use a delphi council"}).json()["job"])
    assert rev["council"]["protocol"] == "delphi" and not rev["modules"]["council"]
    assert next(s for s in rev["steps"] if s["kind"] == "chunk")["method"] == "late"
    spec = client.post(f"/api/plans/{rev['id']}/approve").json()
    assert all("function" in s for s in spec["steps"])
    prompts = [p for s in spec["steps"] for p in s["prompts"].values()]
    assert prompts and all("NON-NEGOTIABLE" in p["guardrails"].upper() or p["guardrails"] for p in prompts)


def test_bad_goal_and_limits(client):
    assert client.post("/api/projects", json={"goal": "hi"}).status_code == 400
    p = client.post("/api/projects", json={"goal": "Summarise the evidence on e-scooter injury risks please."}).json()
    r = client.post(f"/api/projects/{p['id']}/urls", json={"urls": ["http://127.0.0.1:22/", "http://169.254.169.254/"]}).json()
    assert len(r["errors"]) == 2 and not r["sources"]
    files = [("files", (f"f{i}.txt", b"x" * 200, "text/plain")) for i in range(Limits().max_files + 1)]
    assert client.post(f"/api/projects/{p['id']}/files", files=files).status_code == 400
    bad = client.post(f"/api/projects/{p['id']}/files", files=[("files", ("evil.exe", b"MZ" * 100, "application/octet-stream"))]).json()
    assert bad["errors"]
