"""The Lab pipeline, one test for each fault that the first version had."""

import io
import json
import time
import zipfile
from pathlib import Path

import pytest

from avant import export
from avant.config import Limits
from avant.guard.policy import enforce
from avant.routes import lab
from avant.schemas import Plan, Step

from .conftest import run_to_end, wait_job


def make_plan(client, project, council=False, **guardrails):
    plan = wait_job(client, client.post(f"/api/projects/{project['id']}/plan").json()["job"])
    if council or guardrails:
        plan["modules"].update({"council": council, "knowledge_graph": council, "scenarios": council})
        plan["guardrails"].update(guardrails)
        plan = client.put(f"/api/plans/{plan['id']}", json=plan).json()
    return plan


def make_spec(client, project, **kw):
    return client.post(f"/api/plans/{make_plan(client, project, **kw)['id']}/approve").json()


def start(client, spec):
    return client.post(f"/api/specs/{spec['id']}/run").json()["run"]


def wait_gate(client, rid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/runs/{rid}").json()
        if r["status"] == "awaiting_approval":
            return r["state"]["awaiting"]
        assert r["status"] in ("queued", "running"), r["state"].get("error")
        time.sleep(0.05)
    raise TimeoutError


def gate(client, rid, step, **body):
    return client.post(f"/api/runs/{rid}/gates/{step}", json={"approve": True, "name": "Ada Example", **body})


@pytest.fixture(scope="module")
def finished(client):
    p = client.post("/api/projects", json={"goal": "Which options does Lindenfeld have for its e-scooter scheme?"}).json()
    client.post(f"/api/projects/{p['id']}/sample")
    spec = make_spec(client, p, council=True)
    rid = start(client, spec)
    run = run_to_end(client, rid, exclude=["S2"])
    assert run["status"] == "done", run["state"].get("error")
    return rid, run, client.get(f"/api/runs/{rid}/outputs").json(), spec


def test_experimental_parts_are_off_until_a_person_turns_them_on(client, project):
    plan = make_plan(client, project)  # the goal of this project asks for a graph and scenarios
    assert plan["modules"] == {"evidence": True, "knowledge_graph": False, "council": False, "scenarios": False}
    assert plan["council"]["enabled"] is False


def test_full_run(client, finished):
    rid, run, out, _ = finished
    assert out["released"] and out["kg"]["nodes"] and out["scenarios"]["quadrants"]
    for part in [out["report"]["checked"]["summary"]] + [p for s in out["report"]["checked"]["sections"] for p in s["paragraphs"]]:
        for s in part:
            assert "S2" not in s["cites"] or s["removed"]  # an excluded passage is never cited
    kinds = [g["kind"] for g in run["state"]["guardrails"]]
    assert "injection_quarantined" in kinds and "human_edit" in kinds


def test_fault_01_word_overlap_is_never_called_support(finished):
    checked = finished[2]["report"]["checked"]
    assert checked["method"] == "words" and "grounded_ratio" not in checked
    text = json.dumps(finished[2]["report"]).lower()
    assert "meaning not checked" in text and "supported" not in text and "verified" not in text


def test_fault_02_nothing_joins_the_pack_after_approval(client, finished):
    _, run, out, _ = finished
    known = {e["sid"] for e in out["evidence"]}
    assert run["state"]["pack"]["frozen"]
    used = {s for r in out["council"]["rounds"] for p in r.values() for s in p["evidence"]}
    assert used and used <= known - {"S2"}
    assert len(known) == len(out["evidence"]) and max(int(s[1:]) for s in known) == len(known)


def test_fault_04_gates_need_a_name_and_belong_to_the_owner(client, project, stranger):
    rid = start(client, make_spec(client, project))
    step = wait_gate(client, rid)
    assert gate(client, rid, step, name=" ").status_code == 422
    assert client.post(f"/api/runs/{rid}/gates/{step}", json={"approve": True, "name": "Bot"},
                       headers={"sec-fetch-site": "none"}).status_code == 403
    assert stranger.get(f"/api/runs/{rid}").status_code == 404
    assert gate(stranger, rid, step).status_code == 404
    key = client.post(f"/api/runs/{rid}/share").json()["key"]
    seen = stranger.get(f"/api/runs/{rid}?k={key}")
    assert seen.status_code == 200 and seen.json()["role"] == "reviewer" and seen.json()["calls"] == []
    ok = stranger.post(f"/api/runs/{rid}/gates/{step}?k={key}", json={"approve": True, "name": "Second Person", "role": "Lead"})
    assert ok.status_code == 200
    assert wait_gate(client, rid) == "verify"
    g = client.get(f"/api/runs/{rid}").json()["state"]["steps"][step]["gate"]
    assert (g["name"], g["identity"]) == ("Second Person", "typed, not verified")
    client.post(f"/api/runs/{rid}/cancel")


def test_fault_05_the_trace_is_complete(client, finished):
    rid = finished[0]
    trace = client.get(f"/api/runs/{rid}/files/trace.json").json()
    assert trace["events"][-1]["type"] == "run_finished" and trace["calls"]
    store = client.app.state.store
    for i in range(700):
        store.add_event("run_many", "x", None, {"i": i})
    assert len(store.events("run_many")) == 500 and len(store.all_events("run_many")) == 700
    calls = client.get(f"/api/runs/{rid}/files/full_calls.jsonl")
    assert calls.status_code == 200 and "messages" in json.loads(calls.text.splitlines()[0])
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{rid}/files/avant_outputs.zip").content))
    assert "full_calls.jsonl" not in z.namelist()
    from avant.record.seal import sha256_hex
    manifest = json.loads(z.read("manifest.json"))["sha256"]
    assert {"trace.json", "report.docx", "report.pdf"} <= set(manifest)
    assert all(sha256_hex(z.read(n)) == h for n, h in manifest.items() if n in z.namelist())


def test_fault_06_skipped_gates_are_printed_on_the_report(client, project):
    rid = start(client, make_spec(client, project, council=False, release_gate=False, evidence_gate=False))
    run = run_to_end(client, rid)
    assert run["status"] == "done"
    md = client.get(f"/api/runs/{rid}/files/report.md").text
    assert "Not reviewed by a person." in md


def test_fault_07_and_08_token_cap_and_waiting_time(tmp_path):
    from avant.llm import BudgetExceeded, Creds, Gateway
    from avant.schemas import QuerySet
    from avant.store import Store
    gw = Gateway(Creds(provider="simulation"), Store(tmp_path / "x.db"), scope="t", max_tokens=50, deadline=time.time() + 1)
    before = gw.deadline
    gw.pause(100)
    assert gw.deadline == before + 100
    with pytest.raises(BudgetExceeded, match="tokens"):
        gw.structured("queries", "s", "u" * 400, QuerySet, context={"question": "safety", "n": 1})


def test_fault_09_a_gate_survives_a_restart(client, project):
    from fastapi.testclient import TestClient

    from avant.app import create_app
    rid = start(client, make_spec(client, project))
    step = wait_gate(client, rid)
    with TestClient(create_app(client.app.state.settings), headers={"sec-fetch-site": "same-origin"},
                    cookies={"avant_cid": client.cookies["avant_cid"]}) as again:
        assert again.get(f"/api/runs/{rid}").json()["status"] == "awaiting_approval"
        assert gate(again, rid, step, exclude=["S1"]).status_code == 200
        assert wait_gate(again, rid) == "verify"
        assert gate(again, rid, "verify").status_code == 200
        end = time.time() + 30
        while again.get(f"/api/runs/{rid}").json()["status"] != "done" and time.time() < end:
            time.sleep(0.05)
        r = again.get(f"/api/runs/{rid}").json()
        assert r["status"] == "done" and r["state"]["resumed"]
        out = again.get(f"/api/runs/{rid}/outputs").json()
        assert next(e for e in out["evidence"] if e["sid"] == "S1")["excluded"]


def test_fault_10_and_11_no_verdicts_and_no_invented_scores(finished):
    council = finished[2]["council"]
    assert council["notice"] == "Simulated by software. Nobody was consulted."
    assert not {"verdicts", "mamca", "synthesis", "agreement"} & set(council)
    assert 0 < len(council["objections"]) <= 8
    assert all(a["stance"] == "abstain" for p in council["rounds"][0].values() for a in p["assessments"])
    text = finished[2]["report"]["markdown"].lower()
    assert "objection" not in text and "simulated critic" not in text  # nothing of it reaches the report


def test_fault_12_specs_never_change(client, project):
    spec = make_spec(client, project)
    step = next(s for s in spec["steps"] if s["prompts"])
    key = next(iter(step["prompts"]))
    edited = client.put(f"/api/specs/{spec['id']}", json={"edits": [
        {"step": step["id"], "prompt": key, "instructions": "Be brief.", "guardrails": "none", "system": "evil"}]}).json()
    assert edited["id"] != spec["id"] and edited["edited_from"] == spec["id"]
    old = next(s for s in client.get(f"/api/specs/{spec['id']}").json()["steps"] if s["id"] == step["id"])
    assert old["prompts"][key]["instructions"] == step["prompts"][key]["instructions"]
    p = next(s for s in edited["steps"] if s["id"] == step["id"])["prompts"][key]
    assert p["instructions"] == "Be brief."  # only the instructions can be edited
    assert p["guardrails"] == step["prompts"][key]["guardrails"] and p["system"] == step["prompts"][key]["system"]


def test_fault_13_a_rejected_report_stays_closed(client, project):
    rid = start(client, make_spec(client, project))
    gate(client, rid, wait_gate(client, rid))
    assert wait_gate(client, rid) == "verify"
    draft = client.get(f"/api/runs/{rid}/outputs").json()
    assert draft["draft"] and not draft["released"] and draft["report"]["markdown"]  # readable while a person decides
    assert client.get(f"/api/runs/{rid}/files/report.md").status_code == 409
    assert gate(client, rid, "verify", approve=False, comment="Wrong question").status_code == 200
    run_to_end(client, rid)
    out = client.get(f"/api/runs/{rid}/outputs").json()
    assert out["status"] == "rejected" and "report" not in out
    assert client.get(f"/api/runs/{rid}/files/report.md").status_code == 409


def test_fault_15_exports_are_clean_and_carry_the_notice(client, finished):
    from docx import Document
    from pypdfium2 import PdfDocument
    bad = "# T\n\n[click](javascript:alert(1)) <script>alert(2)</script> ![x](https://evil.example/p.png) **bold**"
    page = export.report_html("T", bad, ["Simulation: x"], "")
    assert "javascript:" not in page and "<script" not in page and "<img" not in page and "<strong>bold</strong>" in page
    rid = finished[0]
    get = lambda n: client.get(f"/api/runs/{rid}/files/{n}")  # noqa: E731
    assert "Simulation: no language model was used" in get("report.md").text
    assert "Simulation: no language model was used" in get("report.html").text
    doc = Document(io.BytesIO(get("report.docx").content))
    assert "Simulation" in doc.sections[0].header.paragraphs[0].text
    pdf = PdfDocument(get("report.pdf").content)
    assert all("Simulation" in pdf[i].get_textpage().get_text_bounded() for i in range(len(pdf)))
    pdf.close()


def test_fault_16_unknown_tools_never_reach_the_compiler():
    plan = Plan(title="t", objective="o", questions=["q?"], steps=[Step(id="ingest", kind="ingest", tools=["shell_exec", "file_reader"])])
    plan.guardrails.tool_whitelist_enforced = False
    from avant.runtime.compiler import compile_plan
    p = enforce(plan, Limits())
    assert "shell_exec" not in next(s for s in p.steps if s.kind == "ingest").tools
    assert compile_plan(p, "x")["steps"]


def test_run_needs_sources(client):
    p = client.post("/api/projects", json={"goal": "Summarise the evidence on e-scooter injury risks please."}).json()
    p2 = client.post(f"/api/projects/{p['id']}/sample").json()
    spec = make_spec(client, p)
    for s in p2["sources"]:
        client.delete(f"/api/projects/{p['id']}/sources/{s['id']}")
    assert client.post(f"/api/specs/{spec['id']}/run").status_code == 400


def test_demo_key_unavailable_without_config(client, project):
    r = client.post(f"/api/projects/{project['id']}/plan", headers={"x-avant-provider": "demo"})
    assert r.status_code == 400


def test_the_writer_gets_whole_passages_once(client, project):
    """A passage cut in the middle once made a real model write that the source was cut."""
    plan = wait_job(client, client.post(f"/api/projects/{project['id']}/plan").json()["job"])
    spec = client.post(f"/api/plans/{plan['id']}/approve").json()
    r = run_to_end(client, client.post(f"/api/specs/{spec['id']}/run").json()["run"])
    pack = client.get(f"/api/runs/{r['id']}/outputs").json()["evidence"]
    call = next(c for c in r["calls"] if c["task"] == "report")
    asked = client.get(f"/api/calls/{call['id']}").json()["messages"][-1]["content"]
    for e in pack:
        if f"[{e['sid']}]" in asked:
            assert asked.count(e["text"]) == 1, e["sid"]
    assert "…" not in asked.split("EVIDENCE:")[1].split("SOURCE>>>")[0]


def test_a_cut_off_answer_is_asked_again_with_more_room():
    from pydantic import BaseModel

    from avant.llm import Creds, Gateway
    from avant.llm.providers import Completion

    class Out(BaseModel):
        x: int

    class Short:
        name, model, seen = "fake", "fake", []

        def complete(self, system, messages, max_tokens, effort, json_mode):
            self.seen.append((max_tokens, len(messages)))
            return Completion('{"x": 1}', 10, 50) if max_tokens > 100 else Completion('{"x": ', 10, 100)

    gw = Gateway(Creds())
    gw._provider = Short()
    assert gw.structured("t", "s", "u", Out, max_tokens=100).x == 1
    assert Short.seen == [(100, 1), (200, 1)]


def test_the_recorded_run_is_open_to_read_and_closed_to_change(stranger):
    r = stranger.get("/api/runs/recorded").json()
    out = stranger.get("/api/runs/recorded/outputs").json()
    assert r["role"] == "visitor" and r["status"] == "done" and not r["state"].get("simulated") and "no person" in r["about"]
    listed = json.loads((Path(lab.EXAMPLES) / "recorded_run_review.json").read_text(encoding="utf-8"))["mistakes"]
    assert listed and len(r["review"]["mistakes"]) == len(listed)      # every mistake names a sentence of this report
    assert all(m["status"] in out["report"]["checked"]["counts"] for m in r["review"]["mistakes"])
    assert stranger.get(f"/api/runs/recorded/calls/{r['calls'][0]['id']}").json()["messages"]
    for path in ("cancel", "share", "resume"):
        assert stranger.post(f"/api/runs/recorded/{path}").status_code == 404
