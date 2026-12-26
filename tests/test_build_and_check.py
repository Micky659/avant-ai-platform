"""From a question to a checked report: finding sources, repairing the draft, handing it to the checker, watching the sources."""

import io
import re
from types import SimpleNamespace

import pytest

from avant.app import assets_version
from avant.check.blocks import read
from avant.check.engine import hints
from avant.data import discover
from avant.data.discover import Found
from avant.routes import checks as checks_mod
from avant.runtime import steps

from .conftest import GOAL, run_to_end, wait_job

LONG = "Helmet use among e-scooter riders fell from 40 percent to 12 percent within two years of the launch. " * 40


def paper(title, index="openalex", **more):
    return Found(title, 2024, "Journal of Road Safety", "paper", "https://example.org/a", "https://example.org/a.pdf", "10.1234/abc",
                 "Shared e-scooter injuries and helmet use in a mid-sized city, measured over two years in one hospital.", index, **more)


@pytest.fixture()
def indexes(monkeypatch):
    def down(q, n):
        raise ValueError("no answer")
    monkeypatch.setattr(discover, "SEARCH", {
        "openalex": lambda q, n: [paper("Shared e-scooter injuries and helmet use"),
                                  Found("Medieval monastery gardens", 1999, "", "paper", "", "", "", "", "openalex")],
        "europepmc": lambda q, n: [paper("Shared E-Scooter Injuries and Helmet Use.", "europepmc", retracted=True)],
        "arxiv": down, "worldbank": lambda q, n: []})


def test_found_sources_are_merged_filtered_and_retractions_survive(indexes):
    got = discover.find(["e-scooter helmet injuries"], "Do helmets prevent e-scooter injuries?")
    assert [f["title"] for f in got["results"]] == ["Shared e-scooter injuries and helmet use"]
    assert got["results"][0]["retracted"] is True
    assert got["silent"] == ["arXiv"]          # an index that did not answer is named


def test_only_picked_sources_are_added_and_abstracts_are_labelled(client, indexes, monkeypatch):
    pid = client.post("/api/projects", json={"goal": GOAL}).json()["id"]
    got = wait_job(client, client.post(f"/api/projects/{pid}/find", json={}).json()["job"])
    assert got["results"] and client.get(f"/api/projects/{pid}").json()["sources"] == []
    monkeypatch.setattr(discover, "download", lambda *a: (_ for _ in ()).throw(ValueError("closed")))
    item = {**got["results"][0], "abstract": LONG[:900]}
    wait_job(client, client.post(f"/api/projects/{pid}/found", json={"items": [item]}).json()["job"])
    [s] = client.get(f"/api/projects/{pid}").json()["sources"]
    assert s["meta"]["part"] == "abstract only" and s["meta"]["url"] == "https://example.org/a"
    assert client.post(f"/api/projects/{pid}/found", json={"items": [item]}).status_code == 400     # already there


def test_a_landing_page_does_not_count_as_the_paper(monkeypatch):
    monkeypatch.setattr(discover, "download", lambda url, *a: ("p.txt", ("Please accept cookies. " * 300).encode()))
    text, part, _ = discover.collect({"title": "Shared e-scooter injuries and helmet use", "url": "https://x.org", "abstract": LONG[:400]})
    assert part == "abstract only" and "cookies" not in text


def test_the_recorded_report_becomes_a_check_with_numbered_sources(client):
    c = client.post("/api/checks/from-run/recorded").json()
    assert c["report"]["kind"] == "docx" and c["report"]["sentences"] > 40 and c["origin"]["run"] == "recorded"
    labels = {s["label"] for s in c["sources"]}
    text = " ".join(b["text"] for b in client.get(f"/api/checks/{c['id']}/document").json()["blocks"])
    assert labels and labels == {str(n + 1) for n in range(len(labels))}
    assert set(re.findall(r"\[(\d+)", text)) <= labels and not re.search(r"\[S\d", text) and "⚠" not in text
    assert c["ai_systems"][0]["name"] == "deepseek-flash"


def test_a_built_report_can_be_handed_over_only_by_its_owner(client, stranger):
    pid = client.post("/api/projects", json={"goal": GOAL}).json()["id"]
    client.post(f"/api/projects/{pid}/sample")
    plan = wait_job(client, client.post(f"/api/projects/{pid}/plan").json()["job"])
    spec = client.post(f"/api/plans/{plan['id']}/approve").json()
    rid = client.post(f"/api/specs/{spec['id']}/run").json()["run"]
    assert client.post(f"/api/checks/from-run/{rid}").status_code in (409, 200)
    assert run_to_end(client, rid)["status"] == "done"
    assert stranger.post(f"/api/checks/from-run/{rid}").status_code == 404
    c = client.post(f"/api/checks/from-run/{rid}").json()
    assert c["status"] == "draft" and c["sources"] and c["origin"] == {"run": rid, "project": pid}


def test_repair_rewords_or_drops_and_every_change_is_checked_again(monkeypatch):
    draft = {"title": "T", "executive_summary": "Complaints fell by 36 percent [S1]. The mayor resigned [S1].",
             "sections": [{"heading": "H", "paragraphs": [{"text": "All is well [S1]."}]}], "limitations": []}
    pack = [{"sid": "S1", "chunk_id": "a", "doc_title": "D", "text": "Complaints fell by 63 percent.", "excluded": False}]
    seen = []

    def verify(d, *a):
        seen.append(d["executive_summary"])
        st = lambda t: "source_says_otherwise" if "36" in t or "mayor" in t else "no_problem_found"  # noqa: E731
        parts = [x.strip() + "." for x in d["executive_summary"].split(".") if x.strip()]
        return {"summary": [{"text": t, "status": st(t), "cites": ["S1"], "note": "n", "removed": st(t) != "no_problem_found"} for t in parts],
                "sections": [], "counts": {"removed": 0, "uncited": 0}}
    monkeypatch.setattr(steps.citations, "verify", verify)
    monkeypatch.setattr(steps.citations, "summary_line", lambda c: "")
    monkeypatch.setattr(steps, "put_report", lambda ctx: None)
    answer = SimpleNamespace(repairs=[SimpleNamespace(n=1, text="Complaints fell by 63 percent [S1]."), SimpleNamespace(n=2, text=""),
                                      SimpleNamespace(n=9, text="Invented.")])
    ctx = SimpleNamespace(guardrails={"citation_policy": "strict", "min_shared": 0.2}, creds=SimpleNamespace(simulated=False), report_draft=draft,
                          gw=SimpleNamespace(structured=lambda *a, **k: answer), active_evidence=lambda: pack, log=lambda *a: None,
                          guard=lambda *a: None, prompt=lambda s, k: ("", ""), render_evidence=lambda x: "", search_pack=lambda *a, **k: [])
    out = steps.verify(ctx, {"id": "verify", "method": "checker", "params": {"repair_rounds": 2}, "prompts": {"repair": {}}})
    assert len(seen) == 2 and seen[-1] == "Complaints fell by 63 percent [S1]."
    assert out["repaired"] == 2 and [r["result"] for r in ctx.checked["repairs"]] == ["no_problem_found", "dropped"]


def test_the_watch_finds_passages_that_disappeared_and_retracted_papers(client, monkeypatch):
    c = client.post("/api/checks/sample").json()
    sid = next(s["id"] for s in c["sources"] if any(e["source"] == s["id"] for f in c["findings"] for e in f["evidence"]))
    other = next(s["id"] for s in c["sources"] if s["id"] != sid)
    client.patch(f"/api/checks/{c['id']}/sources/{sid}", json={"link": "https://city.example/report"})
    client.patch(f"/api/checks/{c['id']}/sources/{other}", json={"link": "https://doi.org/10.1234/gone"})

    raw = client.get(f"/api/checks/{c['id']}/sources/{sid}/text").json()["blocks"]
    used = {e["sentence"] for f in c["findings"] for e in f["evidence"] if e["source"] == sid}
    kept = "\n\n".join(b["text"] for b in raw if not any(u in b["text"] for u in list(used)[:2]))
    pages = {"https://city.example/report": kept.encode()}

    def fake(url, *a):
        if "doi" in url:
            raise ValueError("offline")
        return "report.md", pages[url]
    monkeypatch.setattr(checks_mod, "download", fake)
    monkeypatch.setattr(checks_mod.discover, "retracted", lambda dois: {d: True for d in dois})
    wait_job(client, client.post(f"/api/checks/{c['id']}/watch").json()["job"])
    rows = {r["id"]: r for r in client.get(f"/api/checks/{c['id']}").json()["watch"]["sources"]}
    assert rows[sid]["state"] == "gone" and rows[sid]["claims"]
    assert rows[other]["state"] == "unreachable" and rows[other]["retracted"] is True
    # A landing page or a login page is no proof that a passage has gone.
    pages["https://city.example/report"] = b"# Sign in\n\nPlease sign in to read this report. It is available to subscribers of the library only."
    wait_job(client, client.post(f"/api/checks/{c['id']}/watch").json()["job"])
    rows = {r["id"]: r for r in client.get(f"/api/checks/{c['id']}").json()["watch"]["sources"]}
    assert rows[sid]["state"] == "other"


def test_a_related_form_of_a_name_and_a_page_footer_are_no_wrong_name():
    src = ("# Lower speed limits\n\nIn Victoria, Newstead and others reported on results five months after the new speed limit began.\n\n"
           "Statistically significant estimated crash reductions in 50 km/h zones, relative to 60 km/h zones, were found in the following: "
           "Journal of the Eastern Asia Society, Vol.\n")
    claim = "A Victorian analysis five months after introduction found statistically significant estimated crash reductions in 50 km/h zones relative to 60 km/h zones."
    found = hints([("s1", read("source.md", src.encode()))], read("paper.md", f"# Paper\n\n{claim}\n".encode()))
    assert not [f for f in found if f["kind"] == "name"], found


def test_no_browser_can_mix_two_versions_of_the_site(client):
    """Version 1 and 2 both had an app.css. Browsers kept the old one and showed the new pages without any style."""
    v = assets_version()
    for page in ("/", "/app", "/accuracy", "/methods"):
        html = client.get(page).text
        assert f"/static/v-{v}/css/base.css" in html and not re.search(r'(href|src)="/static/(?!v-)', html), page
    r = client.get(f"/static/v-{v}/js/app/main.js")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    old = client.get("/static/v-000000000000/css/base.css")
    assert old.status_code == 200 and old.headers["cache-control"] == "no-cache"
    assert io.BytesIO(old.content).read(1)


def test_every_method_named_in_the_catalogue_has_a_paper_on_the_methods_page(client):
    from avant import catalog, methods

    def refs(x):
        if isinstance(x, dict):
            yield from ([x["ref"]] if isinstance(x.get("ref"), str) else [])
            for v in x.values():
                yield from refs(v)
        elif isinstance(x, list | tuple):
            for v in x:
                yield from refs(v)
    named = {r for v in vars(catalog).values() for r in refs(v)}
    assert named and named <= set(methods.KEYS)
    page = client.get("/methods").text
    assert all(f'id="{k}"' in page for k in named)


def test_screening_sorts_the_found_sources_and_gives_way_when_the_model_fails():
    from avant.llm.gateway import LLMError
    from avant.routes.lab import _screen
    from avant.schemas import Screening

    rows = [{"title": t, "year": 2020, "abstract": "", "fits": "", "why": ""} for t in ("Basel III and banks", "Speed limits and injuries")]
    said = Screening(items=[{"n": 1, "fits": "no", "why": "About banks."}, {"n": 2, "fits": "yes", "why": "Counts injuries."}, {"n": 9, "fits": "yes", "why": "x"}])
    got = _screen(SimpleNamespace(structured=lambda *a, **k: said), GOAL, [dict(r) for r in rows])
    assert [r["title"] for r in got] == ["Speed limits and injuries", "Basel III and banks"]

    def broken(*a, **k):
        raise LLMError("no answer")
    assert _screen(SimpleNamespace(structured=broken), GOAL, rows) == rows


def test_a_bare_axis_is_no_evidence_and_a_table_row_with_words_is():
    assert not steps._is_prose("3569 -20 -15 -10 -5 0 5 10 20 30 40 50 60 70 80 Speed (km/h)")
    assert steps._is_prose("Casualties fell by 8 percent overall and fatalities by 18 percent.")
