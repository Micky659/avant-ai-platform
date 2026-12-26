"""Options, votes, the Sealed Envelope, published positions, the challenge round and the drill."""

import io
import json
import zipfile

import numpy as np
import pytest

from avant.check.word import read_comments
from avant.decide import envelope, options, positions, vote
from avant.routes.deps import Deps

from .conftest import wait_job

KEY = {"x-avant-provider": "openai", "x-avant-key": "test"}


def test_switching_value_is_where_the_two_options_draw_level():
    w, lead, rival = np.array([0.5, 0.3, 0.2]), np.array([0.9, 0.2, 0.5]), np.array([0.4, 0.8, 0.5])
    for t in options.switching(w, lead, rival):
        i, new = t["index"], w * (1 - t["to"]) / (1 - w[t["index"]])
        new[i] = t["to"]
        assert abs(new @ lead - new @ rival) < 1e-3 and abs(new.sum() - 1) < 1e-3


def scheme():
    return {"options": [{"id": "o1", "name": "Licence"}, {"id": "o2", "name": "Ban"}],
            "criteria": [{"id": "k1", "name": "Cost", "unit": "EUR m", "worst": 2.0, "best": 1.0},
                         {"id": "k2", "name": "Injuries", "unit": "per year", "worst": 300, "best": 0}],
            "actors": [{"id": "a1", "name": "City"}, {"id": "a2", "name": "Hospital"}],
            "entries": {"a1": {"weights": {"k1": 100, "k2": 50}, "done": True, "by": "Ada", "cells": {
                "o1|k1": {"low": 1.2, "high": 1.2, "reason": "r"}, "o2|k1": {"low": 1.8, "high": 1.8, "reason": "r"},
                "o1|k2": {"low": 200, "high": 250, "reason": "r"}}}}}


def test_actors_are_never_averaged_and_blanks_widen():
    r = options.results(scheme())
    city, hospital = r["actors"]
    assert hospital["state"] == "invited, no answer yet" and r["entered"] == 1 and "average" not in json.dumps(r)
    assert city["leader"] == "Licence" and city["blanks"] == ["Ban: Injuries"]
    ban = next(o for o in city["options"] if o["name"] == "Ban")
    assert abs(ban["high"] - ban["low"] - 1 / 3) < 0.002  # the full weight of the blank criterion
    assert options.scaled(1.0, 2.0, 1.0) == 1 and options.scaled(2.0, 2.0, 1.0) == 0
    assert options.results(scheme()) == options.results(scheme())  # same input, same numbers


def test_a_criterion_without_a_range_is_refused():
    s = scheme()
    s["criteria"][0]["best"] = None
    assert "no range" in options.results(s)["problems"][0]


@pytest.mark.parametrize("rule,answers,decided", [
    ("two_thirds", "yes yes yes yes no", "yes"), ("two_thirds", "yes yes yes no no", "open"), ("majority", "yes yes yes no no", "yes"),
    ("unanimity", "yes yes yes yes changes", "open"), ("majority", "no no no yes yes", "no"), ("one", "yes abstain abstain abstain abstain", "yes"),
    ("majority", "yes yes yes - -", None),
])
def test_votes(rule, answers, decided):
    doc = {"rule": rule, "seats": [{"id": f"s{i}", "name": f"P{i}"} for i in range(5)],
           "votes": {f"s{i}": {"answer": a} for i, a in enumerate(answers.split()) if a != "-"}}
    t = vote.tally(doc)
    assert t["decided"] == decided and "%" not in t["line"] and t["note"] == "5 people cannot show what a wider group thinks."


def test_options_through_a_guest_link(client, stranger):
    i = client.post("/api/decide/options", json={"title": "Scooter options"}).json()["id"]
    s = scheme()
    got = client.put(f"/api/decide/options/{i}", json={"options": s["options"], "criteria": s["criteria"], "actors": s["actors"]}).json()
    a, (o1, _), (k1, _) = got["actors"][1]["id"], [o["id"] for o in got["options"]], [c["id"] for c in got["criteria"]]
    key = client.post(f"/api/decide/options/{i}/invite/{a}").json()["key"]
    url = f"/api/decide/options/{i}"
    seen = stranger.get(url, params={"k": key}).json()
    assert [x["name"] for x in seen["actors"]] == ["Hospital"] and "results" not in seen
    body = {"weights": {k1: 100}, "cells": {f"{o1}|{k1}": {"low": 1.4}}, "done": True, "by": "Dr Example"}
    assert stranger.put(f"{url}/entries/{a}?k={key}", json=body).status_code == 422  # no reason
    body["cells"][f"{o1}|{k1}"]["reason"] = "Offer from the operator"
    assert stranger.put(f"{url}/entries/{a}?k={key}", json=body).status_code == 200
    assert stranger.put(f"{url}/entries/{got['actors'][0]['id']}?k={key}", json=body).status_code == 404
    assert client.get(url).json()["results"]["entered"] == 1
    s["criteria"] = [{**c, "worst": 9} for c in got["criteria"]]
    assert client.put(url, json={"criteria": s["criteria"]}).status_code == 409  # the range is fixed once weights exist


def test_vote_rule_is_fixed_and_early_votes_are_hidden(client, stranger):
    i = client.post("/api/decide/vote", json={"title": "Adopt option A"}).json()["id"]
    url = f"/api/decide/vote/{i}"
    seats = client.put(url, json={"seats": [{"name": n} for n in ("Ada", "Bo", "Cy", "Di")]}).json()["seats"]
    assert client.post(f"{url}/votes", json={"seat": seats[0]["id"], "answer": "yes"}).status_code == 409  # no rule yet
    client.put(url, json={"rule": "majority"})
    client.post(f"{url}/votes", json={"seat": seats[0]["id"], "answer": "yes"})
    assert client.put(url, json={"rule": "unanimity"}).status_code == 409
    key = client.post(f"{url}/invite/{seats[1]['id']}").json()["key"]
    seen = stranger.get(url, params={"k": key}).json()
    assert seen["votes"] == {} and "names" not in seen["tally"]
    assert stranger.post(f"{url}/votes?k={key}", json={"answer": "changes"}).status_code == 422
    assert stranger.post(f"{url}/votes?k={key}", json={"answer": "changes", "reason": "Add a review after a year"}).status_code == 200
    out = client.post(f"{url}/votes", json={"seat": seats[2]["id"], "answer": "yes"}).json()["tally"]
    assert out["decided"] == "yes" and out["counts"] == {"yes": 2, "changes": 1, "no": 0, "abstain": 0}


def word_with_comments():
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    note = lambda i, who, text: f'<w:comment w:id="{i}" w:author="{who}"><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:comment>'  # noqa: E731
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<w:document {w}><w:body><w:p><w:commentRangeStart w:id="1"/><w:r><w:t>The scheme pays for '
                                        'itself.</w:t></w:r><w:commentRangeEnd w:id="1"/></w:p></w:body></w:document>')
        z.writestr("word/comments.xml", f'<w:comments {w}>{note(1, "Bo", "Who pays for the parking staff?")}'
                                        f'{note(2, "Avant check (software)", "WORTH A LOOK")}</w:comments>')
    return buf.getvalue()


def test_comments_are_read_from_word_without_avants_own():
    assert read_comments(word_with_comments()) == [
        {"author": "Bo", "text": "Who pays for the parking staff?", "about": "The scheme pays for itself."}]


def test_envelope(client, model_for_envelope):
    i = client.post("/api/decide/envelope", json={"title": "Paper"}).json()["id"]
    url = f"/api/decide/envelope/{i}"
    claims = [{"text": t} for t in ("The scheme pays for itself.", "Injuries stay stable.", "The survey is sound.")]
    client.put(url, json={"claims": claims[:2]})
    assert client.post(f"{url}/seal", json={}, headers=KEY).status_code == 409  # three claims at least
    client.put(url, json={"claims": claims})
    wait_job(client, client.post(f"{url}/seal", json={}, headers=KEY).json()["job"])
    e = client.get(url).json()
    assert e["seal"] and e["predictions"] == 22 and "parking staff" not in json.dumps(e)  # sealed, for the owner too
    assert client.post(f"{url}/open").status_code == 409
    e = client.post(f"{url}/word", files={"file": ("c.docx", word_with_comments())}).json()
    client.post(f"{url}/comments", json={"author": "Cy", "text": "Tourists were not asked at all."})
    e = client.post(f"{url}/open").json()
    assert e["seal_holds"] and all("arm" not in p for p in e["predictions"])  # mixed and without labels
    pay, tourists = e["comments"]
    hit = next(p["id"] for p in e["predictions"] if "parking staff" in p["text"])
    assert hit in e["suggest"][pay["id"]]
    patch = lambda c, **b: client.patch(f"{url}/comments/{c['id']}", json=b)  # noqa: E731
    assert patch(pay, answer="rebutted", reason="In the budget").status_code == 422  # no name
    patch(pay, answer="accepted", by="Ada", match=[hit])
    r = patch(tourists, answer="open", reason="No data", by="Ada", match=[]).json()["report"]
    assert [c["text"] for c in r["missed"]] == ["Tourists were not asked at all."] and len(r["foreseen"]) == 1
    assert r["arms"]["avant"]["foreseen"] == 1 and r["arms"]["checklist"]["foreseen"] == 0 and "%" not in json.dumps(r)
    doc = client.app.state.store.item(i)["doc"]
    doc["predictions"][0]["text"] = "changed later"
    assert not envelope.seal_holds(doc)


@pytest.fixture()
def model_for_envelope(monkeypatch):
    class Stub:
        def structured(self, task, system, user, schema, *_, context=None, **kw):
            text = "The paper hides who pays for the parking staff." if context["arm"] == "avant" else "It is expensive."
            return envelope.Predictions.model_validate({"objections": [{"text": text}]})
    monkeypatch.setattr(Deps, "gateway", lambda *a, **k: Stub())


def test_on_record_or_silent(client, monkeypatch):
    class Stub:
        def structured(self, *a, **k):
            return positions.Statements.model_validate({"statements": [
                {"quote": "We oppose a ban on shared scooters.", "about": "Ban", "stance": "against"},
                {"quote": "We love every option equally and always.", "about": "Ban", "stance": "for"}]})

        def usage(self):
            return {}
    monkeypatch.setattr(Deps, "gateway", lambda *a, **k: Stub())
    i = client.post("/api/decide/positions", json={"title": "Who said what"}).json()["id"]
    url = f"/api/decide/positions/{i}"
    p = client.put(url, json={"question": "Ban scooters?", "options": [{"name": "Ban"}], "actors": [{"name": "Chamber"}, {"name": "Seniors"}]}).json()
    chamber, seniors = (a["id"] for a in p["actors"])
    client.post(f"{url}/files/{chamber}", files={"file": ("statement.md", b"# Statement\n\nWe oppose a ban on shared scooters. It hurts trade.")})
    wait_job(client, client.post(f"{url}/find", json={"who": chamber}, headers=KEY).json()["job"])
    out = client.post(f"{url}/find", json={"who": seniors}, headers=KEY).json()
    assert [s["quote"] for s in out["found"][chamber]["statements"]] == ["We oppose a ban on shared scooters."]  # the invented one is gone
    assert out["found"][seniors]["statements"] == [] and out["silent"] == "Nothing found. Ask them."


def test_challenge_round(client, stranger):
    i = client.post("/api/decide/challenge", json={"title": "Round"}).json()["id"]
    url = f"/api/decide/challenge/{i}"
    c = client.put(url, json={"claims": [{"text": "Injuries stay stable."}], "seats": [{"name": "Bo"}], "closes": "2099-01-01"}).json()
    key = client.post(f"{url}/invite/{c['seats'][0]['id']}").json()["key"]
    assert stranger.get(url).status_code == 404  # invited people only
    body = {"claim": c["claims"][0]["id"], "text": "The hospital counts more", "link": "https://example.org/x"}
    got = stranger.post(f"{url}/comments?k={key}", json=body).json()["comments"][0]
    assert got["author"] == "Bo"
    assert client.post(f"{url}/close").status_code == 409
    client.patch(f"{url}/comments/{got['id']}", json={"answer": "accepted", "by": "Ada"})
    assert len(client.post(f"{url}/close").json()["closed"]["seal"]) == 64
    client.put(url, json={"closes": "2020-01-01"})
    assert stranger.post(f"{url}/comments?k={key}", json=body).status_code == 409


def test_drill(client):
    d = client.get("/api/drill").json()
    assert len(d["items"]) >= 10 and all(set(x) == {"id", "text", "passage", "source"} for x in d["items"])  # no answers given away
    r = client.post("/api/drill", json={"answers": {x["id"]: "backed" for x in d["items"]}}).json()
    assert r["caught"] == 0 and r["planted"] >= 4 and r["wrong_alarms"] == 0


@pytest.mark.parametrize("kind", ["options", "vote", "envelope", "positions", "challenge"])
def test_examples_are_marked_and_hold_what_they_say(client, kind):
    got = client.post(f"/api/decide/{kind}/example").json()
    assert got["example"] and got["role"] == "owner"
    if kind == "options":
        leaders = {a["name"]: a.get("leader") for a in got["results"]["actors"]}
        assert len({x for x in leaders.values() if x}) > 1 and leaders["Merchants in the old town"] is None
    if kind == "envelope":
        assert got["seal_holds"] and len(got["report"]["missed"]) == 2 and len(got["report"]["foreseen"]) == 2
    if kind == "positions":  # every quotation in the example stands in the document it is attributed to
        for s in got["sources"]:
            text = " ".join(b["text"] for b in client.get(f"/api/decide/positions/{got['id']}/sources/{s['id']}/text").json()["blocks"])
            assert all(q["quote"] in text for q in got["found"][s["who"]]["statements"])
