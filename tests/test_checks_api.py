"""The whole way: upload, check, decide, correct, release, seal, send, draw, verify. A stub stands in for the model."""

import io
import json
import re
import zipfile
from types import SimpleNamespace

import pytest

from avant.check.ask import Backings, Doubts
from avant.check.find import source_id
from avant.record.record import problems
from avant.record.seal import draw_order, seal_ok, sha256_hex
from avant.routes.deps import Deps

from .conftest import wait_job

SOURCE = b"""# Pilot evaluation

Complaints fell by 63 percent once parking zones were in place. The pilot ran for 18 months.

The pass is still under negotiation with the operators.
"""
SENT = ["Complaints fell by {} percent once parking zones were in place.", "The pilot ran for 18 months.",
        "The pass has been signed with the operators."]
KEY = {"x-avant-provider": "openai", "x-avant-key": "test"}


def draft(number=36, extra=""):
    return f"# Paper\n\n## Summary\n\n{SENT[0].format(number)} {SENT[1]}\n\n## Advice\n\n{SENT[2]}{extra}\n".encode()


class Model:
    """Objects to wrong numbers and to the signed pass, and counts what it was asked."""

    asked: list[str] = []

    def structured(self, task, system, user, schema, *_, **kw):
        if task == "find_passages":
            return Backings(passages=[])
        rows = re.findall(r"^(c\d+): (.*)$", user, re.M)
        Model.asked.append(" | ".join(t for _, t in rows))
        out = []
        for cid, text in rows:
            if "36 percent" in text:
                out.append({"id": cid, "problem": "contradicted", "source": source_id(SOURCE), "quote": "Complaints fell by 63 percent",
                            "source_value": "63 percent", "draft_value": "36 percent"})
            if "signed" in text:
                out.append({"id": cid, "problem": "contradicted", "source": source_id(SOURCE),
                            "quote": "The pass is still under negotiation", "why": "it is still being negotiated"})
        return Doubts.model_validate({"doubtful": out})

    def usage(self):
        return {"calls": 1, "tokens_in": 10, "tokens_out": 5}


@pytest.fixture()
def model(monkeypatch):
    Model.asked = []
    monkeypatch.setattr(Deps, "gateway", lambda *a, **k: Model())


def make(client, data=None, name="paper.md"):
    c = client.post("/api/checks", files={"file": (name, data or draft(), "text/markdown")}).json()
    client.post(f"/api/checks/{c['id']}/sources", files=[("files", ("pilot.md", SOURCE, "text/markdown"))])
    return c["id"]


def run(client, cid, full=False):
    r = client.post(f"/api/checks/{cid}/run", json={"full": full}, headers=KEY)
    assert r.status_code == 200, r.text
    if r.json()["job"]:
        wait_job(client, r.json()["job"])
    return client.get(f"/api/checks/{cid}").json()


def by_text(c, part):
    return next(f for f in c["findings"] if part in f["text"])


def release(client, cid, **body):
    c = client.get(f"/api/checks/{cid}").json()
    return client.post(f"/api/checks/{cid}/release", json={"outcome": "released", "name": "Ada Example", "role": "Head of unit",
                                                           "read_full_report": True, "file_sha256": c["report"]["sha256"], **body})


def test_the_whole_way(client, model):
    cid = make(client)
    c = run(client, cid)
    assert c["status"] == "checked" and c["counts"]["source_says_otherwise"] == 1 and c["counts"]["worth_a_look"] == 1
    wrong = by_text(c, "36 percent")
    assert wrong["fix"] == {"from": "36", "to": "63"}

    # an open contradiction cannot be sealed, and no record exists yet
    r = release(client, cid)
    assert r.status_code == 409 and "neither a fix nor a reason" in r.json()["detail"]
    assert client.get(f"/api/checks/{cid}/files/record").status_code == 409

    # accept the correction, write it into the file, check only the changed sentence
    client.patch(f"/api/checks/{cid}/findings/{wrong['id']}", json={"what": "fix"})
    assert "not checked yet" in release(client, cid).json()["detail"]
    c = client.post(f"/api/checks/{cid}/apply").json()
    assert c["report"]["version"] == 2 and len(c["todo"]) == 1 and c["status"] == "draft"
    assert "changed since the last check" in release(client, cid).json()["detail"]
    Model.asked.clear()
    c = run(client, cid)
    assert Model.asked == ["Complaints fell by 63 percent once parking zones were in place."]
    assert c["counts"]["source_says_otherwise"] == 0 and by_text(c, "signed")["result"] == "worth_a_look"

    # a person gives name and role, and the record is sealed
    assert "name" in release(client, cid, name=" ").json()["detail"]
    r = release(client, cid)
    assert r.status_code == 200, r.text
    rec = client.get(f"/api/checks/{cid}/files/record").json()
    assert seal_ok(rec) and not problems(rec) and rec["seal"] == r.json()["seal"]
    assert rec["release"]["identity"] == "typed, not verified" and "36 percent" not in json.dumps(rec)

    # the delivery holds the sealed file, the record in two forms and the instructions, but no source without permission
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/checks/{cid}/files/delivery").content))
    assert set(z.namelist()) == {"paper.md", "claim-record.json", "claim-record.xlsx", "HOW_TO_CHECK.txt"}
    assert sha256_hex(z.read("paper.md")) == rec["report"]["sha256"] and b"63 percent" in z.read("paper.md")
    assert rec["seal"] in z.read("HOW_TO_CHECK.txt").decode()

    # a reader's result is recomputed from the random number, and a chosen sample is recognised
    facts = [x["id"] for x in rec["claims"] if x["is_fact"]]
    order = draw_order(rec["seal"], "ab" * 32, facts)
    good = {"seal": rec["seal"], "reader": "Reader", "draws": [{"draw": 1, "from": "all", "chosen_by": "random", "nonce": "ab" * 32,
                                                               "ids": order, "answers": ["backed", "not_backed", "backed"][:len(order)]}]}
    send = lambda x: client.post(f"/api/checks/{cid}/draws", files={"file": ("r.json", json.dumps(x).encode())})  # noqa: E731
    d = send(good).json()["draws"][-1]
    assert d["ok"] and d["draws"][0]["missed"] == 1 and d["misses"][0]["text"]
    summary = next(x["id"] for x in rec["claims"] if "summary" in x["in"])
    own = {"draw": 2, "from": "key", "chosen_by": "reader", "nonce": "", "offset": 0, "ids": [summary], "answers": ["not_backed"]}
    clean = {**good["draws"][0], "answers": ["backed"] * len(order)}
    d = send({**good, "draws": [clean, own], "notes": {summary: "Other year."}}).json()["draws"][-1]
    assert d["sentence"].startswith(f"All {len(order)} claims drawn, {len(order)} backed") and d["next"].startswith("Return")
    assert d["misses"][0]["note"] == "Other year."
    good["draws"][0]["ids"] = list(reversed(order))
    assert not send(good).json()["draws"][-1]["ok"]
    assert send({**good, "seal": "0" * 64}).status_code == 409


def test_a_correction_in_word_carries_its_reason(client):
    c = client.post("/api/checks/sample").json()
    cid, wrong = c["id"], by_text(c, "36 percent")
    client.patch(f"/api/checks/{cid}/findings/{wrong['id']}", json={"what": "fix"})
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/checks/{cid}/files/comments").content))
    xml, notes = (z.read(f"word/{x}.xml").decode() for x in ("document", "comments"))
    assert f"Corrected ({wrong['id']})" in notes and "The source says 63 percent, not 36 percent." in notes
    # the comment encloses the old and the new figure
    old, new = xml.index(">36</w:delText>"), xml.index(">63</w:t>")
    assert xml.rindex("commentRangeStart", 0, old) > xml.rfind("commentRangeEnd", 0, old) and new < xml.index("commentRangeEnd", old)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/checks/{cid}/files/clean").content))
    assert "word/comments.xml" not in z.namelist() and "<w:del " not in z.read("word/document.xml").decode()


def test_keeping_a_sentence_needs_a_reason_and_the_reader_sees_it(client, model):
    cid = make(client)
    f = by_text(run(client, cid), "36 percent")
    patch = lambda **b: client.patch(f"/api/checks/{cid}/findings/{f['id']}", json=b)  # noqa: E731
    assert patch(what="keep").status_code == 422
    assert patch(what="not_a_fact").status_code == 422  # a contradiction cannot be waved away as opinion
    assert patch(what="keep", reason="The evaluation has a typing error, see annex 2").status_code == 200
    assert release(client, cid).status_code == 200
    rec = client.get(f"/api/checks/{cid}/files/record").json()
    kept = next(x for x in rec["claims"] if x["id"] == f["id"])
    assert "annex 2" in kept["kept_reason"] and kept["result"] == "source_says_otherwise" and kept["difference"]


def test_release_with_reservations_and_return(client, model):
    cid = make(client, draft(63))
    run(client, cid)
    assert release(client, cid, outcome="released_with_reservations").status_code == 409
    assert release(client, cid, outcome="returned").status_code == 422
    back = release(client, cid, outcome="returned", reservations="Section 2 needs the 2026 figures").json()
    assert back["status"] == "returned" and back["returned"][0]["name"] == "Ada Example" and not back["releases"]
    ok = release(client, cid, outcome="released_with_reservations", reservations="The pass is not signed yet")
    assert ok.status_code == 200
    rec = client.get(f"/api/checks/{cid}/files/record").json()
    assert rec["release"]["outcome"] == "released_with_reservations"
    assert release(client, cid, file_sha256="0" * 64).status_code == 409


def test_nobody_else_sees_a_check_and_no_script_can_release(client, stranger, model):
    cid = make(client, draft(63))
    run(client, cid)
    assert stranger.get(f"/api/checks/{cid}").status_code == 404
    assert stranger.get("/api/checks").json() == []
    key = client.post(f"/api/checks/{cid}/share").json()["key"]
    assert stranger.get(f"/api/checks/{cid}?k={key}").json()["role"] == "reviewer"
    f = client.get(f"/api/checks/{cid}").json()["findings"][0]["id"]
    assert stranger.patch(f"/api/checks/{cid}/findings/{f}?k={key}", json={"what": "undo"}).status_code == 404
    assert stranger.delete(f"/api/checks/{cid}?k={key}").status_code == 404
    body = {"outcome": "released", "name": "Bo Second", "read_full_report": True,
            "file_sha256": client.get(f"/api/checks/{cid}").json()["report"]["sha256"]}
    assert stranger.post(f"/api/checks/{cid}/release?k={key}", json=body, headers={"sec-fetch-site": "none"}).status_code == 403
    assert stranger.post(f"/api/checks/{cid}/release?k={key}", json=body).status_code == 200
    client.delete(f"/api/checks/{cid}/share")
    assert stranger.get(f"/api/checks/{cid}?k={key}").status_code == 404


def test_legal_hold_blocks_deletion_and_expiry(client, model):
    cid = make(client)
    client.patch(f"/api/checks/{cid}", json={"hold": True})
    assert client.delete(f"/api/checks/{cid}").status_code == 409
    store = client.app.state.store
    store.execute("UPDATE items SET updated=1 WHERE id=?", (cid,))
    client.app.state.cleanup_once()
    assert client.get(f"/api/checks/{cid}").status_code == 200
    client.patch(f"/api/checks/{cid}", json={"hold": False})
    assert client.delete(f"/api/checks/{cid}").status_code == 200
    assert client.get(f"/api/checks/{cid}").status_code == 404
    assert not (client.app.state.settings.data_dir / "items" / cid).exists()


def test_own_wording_and_marks_by_the_author(client, model):
    cid = make(client, draft(63, " This paper describes the options in the next section."))
    c = run(client, cid)
    aside = by_text(c, "This paper describes")
    assert not aside["is_fact"]
    patch = lambda fid, **b: client.patch(f"/api/checks/{cid}/findings/{fid}", json=b)  # noqa: E731
    marked = by_text(patch(aside["id"], what="is_fact").json(), "This paper describes")
    assert marked["is_fact"] and marked["result"] == "could_not_check"
    c = run(client, cid, full=True)
    assert by_text(c, "This paper describes")["result"] == "no_problem_found"  # now it was compared
    pas = by_text(c, "signed")
    patch(pas["id"], what="reword", text="The pass is still being negotiated.")
    c = client.post(f"/api/checks/{cid}/apply").json()
    assert "The pass is still being negotiated." in client.get(f"/api/checks/{cid}/files/draft").text
    ran = by_text(run(client, cid), "18 months")
    assert not by_text(patch(ran["id"], what="not_a_fact").json(), "18 months")["is_fact"]
    assert by_text(patch(ran["id"], what="undo").json(), "18 months")["is_fact"]


def test_a_passage_chosen_by_the_author_must_exist(client, model):
    cid = make(client)
    f = by_text(run(client, cid), "18 months")["id"]
    put = lambda t: client.put(f"/api/checks/{cid}/findings/{f}/passage", json={"source": source_id(SOURCE), "text": t})  # noqa: E731
    assert put("The pilot ran for 24 months.").status_code == 422
    assert by_text(put("The pilot ran for 18 months.").json(), "18 months")["passage"]["found_by"] == "author"


def test_sources_missing_and_changed(client, model):
    cid = make(client, draft(63))
    run(client, cid)
    c = client.post(f"/api/checks/{cid}/sources/missing", json={"title": "Annual report 2025", "link": "https://example.org/r"}).json()
    assert not c["sources_changed"]  # nothing new to compare with, but the record names the gap
    assert release(client, cid).status_code == 200
    rec = client.get(f"/api/checks/{cid}/files/record").json()
    assert "Source not supplied: Annual report 2025" in rec["release"]["not_checked"]
    client.post(f"/api/checks/{cid}/sources", files=[("files", ("more.md", b"# More\n\nThe scheme had four operators in the first year.", "text/markdown"))])
    assert "Check again" in release(client, cid).json()["detail"]


def test_a_check_without_a_model_is_refused(client):
    cid = make(client)
    r = client.post(f"/api/checks/{cid}/run", json={})
    assert r.status_code == 400 and "needs a language model" in r.json()["detail"]


def test_errors_leave_the_old_result(client, monkeypatch, model):
    cid = make(client)
    run(client, cid)
    client.post(f"/api/checks/{cid}/draft", files={"file": ("paper.md", draft(40), "text/markdown")})

    def boom(*a, **k):
        raise ValueError("The model did not answer.")
    monkeypatch.setattr(Deps, "gateway", lambda *a, **k: SimpleNamespace(structured=boom, usage=lambda: {}))
    jid = client.post(f"/api/checks/{cid}/run", json={}, headers=KEY).json()["job"]
    with pytest.raises(AssertionError, match="did not answer"):
        wait_job(client, jid)
    c = client.get(f"/api/checks/{cid}").json()
    assert c["status"] == "draft" and "did not answer" in c["error"] and len(c["findings"]) == 2


def test_bad_files(client):
    post = lambda n, b: client.post("/api/checks", files={"file": (n, b)})  # noqa: E731
    assert post("x.exe", b"MZ" * 50).status_code == 422
    assert post("x.docx", b"not a zip").status_code == 422
    assert post("x.md", b"   ").status_code == 422


def test_public_site_takes_no_uploads(tmp_path):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from avant.app import create_app
    from avant.config import load_settings
    with TestClient(create_app(replace(load_settings(), data_dir=tmp_path, uploads="sample"))) as c:
        assert c.post("/api/checks", files={"file": ("a.md", b"One sentence is here now.")}).status_code == 403
        assert c.post("/api/checks/sample").status_code == 200


def test_pdf_source_page_image(client, model):
    from avant.export import report_pdf
    pdf = report_pdf("Pilot", "# Pilot\n\n" + SOURCE.decode().split("\n\n")[1], [], "")
    c = client.post("/api/checks", files={"file": ("p.md", draft(), "text/markdown")}).json()
    s = client.post(f"/api/checks/{c['id']}/sources", files=[("files", ("pilot.pdf", pdf, "application/pdf"))]).json()["sources"][0]
    base = f"/api/checks/{c['id']}/sources/{s['id']}/page/1"
    plain, marked = client.get(base), client.get(base, params={"find": "Complaints fell by 63 percent once parking zones"})
    assert plain.content[:4] == b"\x89PNG" and plain.content != marked.content
    assert client.get(base.replace("/1", "/9")).status_code == 404


def test_other_sites_cannot_post(client):
    r = client.post("/api/checks/sample", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
