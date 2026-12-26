"""Building a report: question and sources, plan, instructions, run, stops for a person, files."""

from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ValidationError

from ..agents import planner as planner_mod
from ..agents.prompts import GUARDRAIL_BLOCK, TEMPLATES
from ..data import discover
from ..data.ingest import IngestError, parse_file
from ..guard.citations import bare
from ..guard.policy import PolicyError, enforce
from ..guard.safety import UnsafeURL, check_url, screen_goal
from ..llm import Creds, Gateway, LLMError
from ..runtime.compiler import apply_prompt_edits, compile_plan
from ..schemas import Plan, QuerySet, Screening
from .deps import Deps

EXAMPLES = Path(__file__).resolve().parent.parent.parent / "examples"
RECORDED = EXAMPLES / "recorded_run.json"
REVIEW = EXAMPLES / "recorded_run_review.json"     # its mistakes, found by reading it against the sources


class GoalIn(BaseModel):
    goal: str


class UrlsIn(BaseModel):
    urls: list[str]


class FindIn(BaseModel):
    query: str = ""            # empty: the model derives searches from the question


class FoundIn(BaseModel):
    items: list[dict[str, Any]]


class FeedbackIn(BaseModel):
    feedback: str


class GateIn(BaseModel):
    approve: bool
    name: str = ""
    role: str = ""
    read: str = ""
    comment: str = ""
    exclude: list[str] = []


class SpecEditsIn(BaseModel):
    edits: list[dict[str, str]]


def routes(d: Deps) -> APIRouter:
    api = APIRouter(prefix="/api", tags=["lab"])
    store, runs, limits, settings = d.store, d.runs, d.limits, d.settings

    def view(pid: str, request: Request) -> dict[str, Any]:
        p = d.project(pid, request)
        return {**{k: p[k] for k in ("id", "goal", "created")}, "sources": store.sources(pid), "plans": store.plans_of(pid),
                "runs": store.runs_of(pid)}

    def plan_of(plan_id: str, request: Request) -> dict[str, Any]:
        p = store.plan(plan_id)
        if not p:
            raise HTTPException(404, "Plan not found.")
        d.project(p["project_id"], request)
        return p

    def spec_of(spec_id: str, request: Request) -> dict[str, Any]:
        s = store.spec(spec_id)
        if not s:
            raise HTTPException(404, "Spec not found.")
        d.project(s["project_id"], request)
        return s

    def own_uploads_allowed() -> None:
        if settings.uploads == "sample":
            raise HTTPException(403, "This public site only works with the sample documents. Install Avant to use your own.")

    def finalize(plan: Plan, pid: str, creds: Creds, gw: Gateway, jid: str) -> dict[str, Any]:
        plan.project_id = pid
        plan = enforce(plan, limits)
        store.job_progress(jid, "A second pass looks for gaps in the plan")
        plan.critic = planner_mod.critique(gw, plan)
        plan.planner = creds.label()
        return store.save_plan(plan.model_dump())

    # -------------------------------------------------------------- projects
    @api.post("/projects")
    def create_project(body: GoalIn, request: Request):
        reason = screen_goal(body.goal)
        if reason:
            raise HTTPException(400, reason)
        return view(store.create_project(d.who(request), body.goal.strip()), request)

    @api.get("/projects")
    def my_projects(request: Request):
        out = []
        for p in store.projects_of(d.who(request)):
            last = next(iter(store.runs_of(p["id"])), None)
            out.append({**{k: p[k] for k in ("id", "goal", "created")}, "run": last["status"] if last else "", "updated": (last or p)["created"]})
        return out

    @api.get("/projects/{pid}")
    def get_project(pid: str, request: Request):
        return view(pid, request)

    @api.put("/projects/{pid}")
    def update_project(pid: str, body: GoalIn, request: Request):
        d.project(pid, request)
        reason = screen_goal(body.goal)
        if reason:
            raise HTTPException(400, reason)
        store.update_goal(pid, body.goal.strip())
        return view(pid, request)

    @api.delete("/projects/{pid}")
    def delete_project(pid: str, request: Request):
        d.project(pid, request)
        if any(runs.live(r["id"]) for r in store.runs_of(pid)):
            raise HTTPException(409, "A run of this project is still working. Cancel it first.")
        remove_project(d, pid)
        return {"ok": True}

    @api.post("/projects/{pid}/files")
    async def upload(pid: str, request: Request, files: list[UploadFile] = File(...)):
        d.project(pid, request)
        own_uploads_allowed()
        existing = [s for s in store.sources(pid) if s["kind"] in ("file", "sample")]
        if len(existing) + len(files) > limits.max_files:
            raise HTTPException(400, f"At most {limits.max_files} files per project.")
        total = sum(s["meta"].get("bytes", 0) for s in existing)
        errors = []
        for f in files:
            data = await f.read(int(limits.max_file_mb * 1024 * 1024) + 1)
            name = Path(f.filename or "file").name[:120]
            if len(data) > limits.max_file_mb * 1024 * 1024:
                errors.append(f"{name}: larger than {limits.max_file_mb:g} MB.")
                continue
            if total + len(data) > limits.max_total_mb * 1024 * 1024:
                errors.append(f"{name}: total upload limit of {limits.max_total_mb:g} MB reached.")
                continue
            try:
                text = parse_file(name, data)
            except IngestError as exc:
                errors.append(f"{name}: {exc}")
                continue
            if len(text) < 100:
                errors.append(f"{name}: no readable text.")
                continue
            total += len(data)
            sid = store.add_source(pid, "file", name, "ready", len(text), {"bytes": len(data), "title": name})
            (d.folder("projects", pid) / f"{sid}.txt").write_text(text, encoding="utf-8")
        return {**view(pid, request), "errors": errors}

    @api.post("/projects/{pid}/urls")
    def add_urls(pid: str, body: UrlsIn, request: Request):
        d.project(pid, request)
        own_uploads_allowed()
        have = [s for s in store.sources(pid) if s["kind"] == "url"]
        errors = []
        for url in (u.strip() for u in body.urls):
            if not url:
                continue
            if len(have) >= limits.max_urls:
                errors.append(f"At most {limits.max_urls} links per project.")
                break
            try:
                check_url(url, settings.allow_private_urls)
            except UnsafeURL as exc:
                errors.append(f"{url}: {exc}")
                continue
            store.add_source(pid, "url", url, "queued", 0, {"note": "Fetched when the run starts"})
            have.append({"name": url})
        return {**view(pid, request), "errors": errors}

    @api.post("/projects/{pid}/sample")
    def load_sample(pid: str, request: Request):
        d.project(pid, request)
        names = {s["name"] for s in store.sources(pid)}
        for path in sorted(EXAMPLES.glob("0*.md")):
            if path.name in names:
                continue
            text = path.read_text(encoding="utf-8")
            title = text.splitlines()[0].lstrip("# ").strip()
            sid = store.add_source(pid, "sample", path.name, "ready", len(text), {"bytes": len(text), "title": title})
            (d.folder("projects", pid) / f"{sid}.txt").write_text(text, encoding="utf-8")
        return view(pid, request)

    @api.post("/projects/{pid}/find")
    def find_sources(pid: str, body: FindIn, request: Request):
        """Search open indexes. Nothing is added before a person has picked it."""
        goal, own = d.project(pid, request)["goal"], " ".join(body.query.split())[:200]
        creds = d.creds(request, "search")

        def work(jid: str):
            queries = [own]
            if not own:
                store.job_progress(jid, "Turning the question into searches")
                t = TEMPLATES["queries"]
                queries = d.gateway(creds, pid).structured(
                    "queries", f"You turn a research question into searches for bibliographic indexes such as OpenAlex.\n\n{GUARDRAIL_BLOCK}",
                    f"{t['instructions']} Each search has 3 to 6 plain English keywords. Leave out invented place names.\n\n"
                    f"Research question: {goal}\nWrite 4 search queries.", QuerySet, model_class="fast", context={"question": goal, "n": 4}).queries[:4]
            store.job_progress(jid, "Searching OpenAlex, Europe PMC, arXiv and the World Bank")
            found = discover.find(queries, own or goal)
            if found["results"] and creds.provider != "simulation":
                store.job_progress(jid, f"Reading {len(found['results'])} abstracts against your question")
                found["results"] = _screen(d.gateway(creds, pid), goal, found["results"])
            return found

        return {"job": d.job("find", work)}

    @api.post("/projects/{pid}/found")
    def add_found(pid: str, body: FoundIn, request: Request):
        """Fetch the picked documents. Where no open copy can be read, the abstract is stored and labelled as an abstract."""
        d.project(pid, request)
        have = store.sources(pid)
        room = limits.max_files - sum(1 for s in have if s["kind"] in ("file", "sample"))
        names = {s["name"] for s in have}
        items = []
        for x in body.items[:24]:
            f = {k: str(x.get(k) or "")[:20000 if k == "abstract" else 500] for k in ("title", "publisher", "url", "file", "doi", "abstract", "index")}
            if len(f["title"]) > 7 and f["title"][:120] not in names:
                items.append({**f, "year": x.get("year") if isinstance(x.get("year"), int) else None, "retracted": bool(x.get("retracted"))})
        if not items:
            raise HTTPException(400, "Pick at least one new source.")
        if len(items) > room:
            raise HTTPException(400, f"There is room for {room} more source(s). The limit is {limits.max_files}.")

        def work(jid: str):
            store.job_progress(jid, f"Fetching {len(items)} document(s)")
            errors = []
            with ThreadPoolExecutor(6) as pool:
                got = list(pool.map(lambda f: discover.collect(f, settings.allow_private_urls), items))
            for f, (text, part, read) in zip(items, got, strict=True):
                if not text:
                    errors.append(f"{f['title']}: no open copy and no abstract. Open its page, download it and add the file.")
                    continue
                text = text[:200_000]
                meta = {k: f[k] for k in ("title", "publisher", "url", "doi", "year", "retracted")}
                sid = store.add_source(pid, "file", f["title"][:120], "ready", len(text),
                                       {**meta, "bytes": len(text), "part": part, "file": read, "index": discover.INDEXES.get(f["index"], "")})
                (d.folder("projects", pid) / f"{sid}.txt").write_text(text, encoding="utf-8")
            return {"errors": errors}

        return {"job": d.job("fetch", work)}

    @api.delete("/projects/{pid}/sources/{sid}")
    def delete_source(pid: str, sid: str, request: Request):
        d.project(pid, request)
        if any(s["id"] == sid for s in store.sources(pid)):
            store.delete_source(pid, sid)
            (d.folder("projects", pid) / f"{sid}.txt").unlink(missing_ok=True)
        return view(pid, request)

    # ----------------------------------------------------------------- plans
    @api.post("/projects/{pid}/plan")
    def make_plan(pid: str, request: Request):
        p = d.project(pid, request)
        creds = d.creds(request, "plan")
        sources = store.sources(pid)

        def work(jid: str):
            gw = d.gateway(creds, pid)
            store.job_progress(jid, "Writing the plan")
            draft = planner_mod.draft_plan(gw, p["goal"], sources, limits)
            return finalize(planner_mod.expand(draft, p["goal"], creds.embed_provider if creds.embed_key else ""), pid, creds, gw, jid)

        return {"job": d.job("plan", work)}

    @api.get("/plans/{plan_id}")
    def get_plan(plan_id: str, request: Request):
        return plan_of(plan_id, request)

    @api.put("/plans/{plan_id}")
    def edit_plan(plan_id: str, body: dict[str, Any], request: Request):
        old = plan_of(plan_id, request)
        try:
            plan = Plan.model_validate({**body, "project_id": old["project_id"], "status": "draft"})
            plan.planner = old.get("planner", "")
            plan.critic = Plan.model_validate(old).critic
            plan = enforce(plan, limits)
        except ValidationError as exc:
            raise HTTPException(422, f"The plan is not valid: {exc.errors()[0]['msg']}") from exc
        except PolicyError as exc:
            raise HTTPException(422, str(exc)) from exc
        plan.project_id = old["project_id"]
        return store.save_plan(plan.model_dump())

    @api.post("/plans/{plan_id}/revise")
    def revise(plan_id: str, body: FeedbackIn, request: Request):
        old = Plan.model_validate(plan_of(plan_id, request))
        if len(body.feedback.strip()) < 3:
            raise HTTPException(400, "Say what should change.")
        project = d.project(old.project_id, request)
        creds = d.creds(request, "plan")
        sources = store.sources(old.project_id)

        def work(jid: str):
            gw = d.gateway(creds, old.project_id)
            store.job_progress(jid, "Revising the plan")
            draft = planner_mod.draft_plan(gw, project["goal"], sources, limits, old, body.feedback[:2000])
            plan = planner_mod.expand(draft, project["goal"], creds.embed_provider if creds.embed_key else "", old)
            keep = {s.kind: s for s in old.steps}
            for s in plan.steps:  # keep the user's manual edits unless the planner changed that step's method
                o = keep.get(s.kind)
                if o and o.method == s.method:
                    s.params, s.tools, s.gate, s.model_class = o.params, o.tools, o.gate, o.model_class
            return finalize(plan, old.project_id, creds, gw, jid)

        return {"job": d.job("revise", work)}

    @api.post("/plans/{plan_id}/critique")
    def recritique(plan_id: str, request: Request):
        plan = Plan.model_validate(plan_of(plan_id, request))
        creds = d.creds(request, "plan")

        def work(jid: str):
            plan.critic = planner_mod.critique(d.gateway(creds, plan.project_id), plan)
            return store.save_plan(plan.model_dump())

        return {"job": d.job("critique", work)}

    @api.post("/plans/{plan_id}/approve")
    def approve(plan_id: str, request: Request):
        raw = plan_of(plan_id, request)
        try:
            plan = enforce(Plan.model_validate(raw), limits)
        except PolicyError as exc:
            raise HTTPException(422, str(exc)) from exc
        errors = [n for n in plan.policy if n.level == "error"]
        if errors:
            raise HTTPException(422, errors[0].message)
        plan.id = plan_id
        store.set_plan_status(plan_id, "approved")
        provider = request.headers.get("x-avant-provider", "simulation")
        return store.save_spec(compile_plan(plan, "Simulation (no model)" if provider == "simulation" else provider))

    # ------------------------------------------------------------------ specs
    @api.get("/specs/{spec_id}")
    def get_spec(spec_id: str, request: Request):
        return spec_of(spec_id, request)

    @api.put("/specs/{spec_id}")
    def edit_spec(spec_id: str, body: SpecEditsIn, request: Request):
        """Stores a new spec. The old one stays as it was, because runs point at it."""
        return store.save_spec(apply_prompt_edits(spec_of(spec_id, request), body.edits))

    @api.post("/specs/{spec_id}/run")
    def start_run(spec_id: str, request: Request):
        spec = spec_of(spec_id, request)
        sources = store.sources(spec["project_id"])
        if not sources:
            raise HTTPException(400, "Add at least one file or link, or load the sample documents, before running.")
        creds = d.creds(request, "run")
        try:
            return {"run": runs.start(spec, creds, sources)}
        except LLMError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------------- runs
    # One run with a real model, stored with the mistakes it made. Everybody may read it, nobody can change it.
    @api.get("/runs/recorded")
    def recorded_run(after: int = 0):
        rec = _recorded()
        run = rec["run"]
        return {**run, "about": rec["about"], "review": rec["review"], "live": False, "events": [e for e in run["events"] if e["seq"] > after]}

    @api.get("/runs/recorded/outputs")
    def recorded_outputs():
        return _recorded()["outputs"]

    @api.get("/runs/recorded/calls/{cid}")
    def recorded_call(cid: str):
        call = _recorded()["calls"].get(cid)
        if not call:
            raise HTTPException(404, "Call not found.")
        return call

    @api.get("/runs/{rid}")
    def get_run(rid: str, request: Request, after: int = 0):
        r, role = d.run(rid, request, ("reviewer",))
        state = r["state"]
        outputs = state.pop("outputs", {})
        state["outputs_ready"] = sorted(outputs)
        spec = store.spec(r["spec_id"]) or {}
        return {"id": rid, "status": r["status"], "role": role, "spec_id": r["spec_id"], "project_id": r["project_id"],
                "plan_id": spec.get("plan_id", "") if role == "owner" else "", "live": runs.live(rid), "title": spec.get("title", ""),
                "questions": spec.get("questions", []), "created": r.get("created"),
                "steps": [{k: s.get(k) for k in ("id", "kind", "title", "gate", "category", "depends_on", "method_label", "agent")}
                          for s in spec.get("steps", [])],
                "state": state, "events": store.events(rid, after), "calls": store.calls(rid) if role == "owner" else []}

    @api.get("/runs/{rid}/outputs")
    def outputs(rid: str, request: Request):
        """Before release the report is a draft for whoever decides at the gate. After a rejection it stays closed."""
        r, _ = d.run(rid, request, ("reviewer",))
        out = r["state"].get("outputs", {})
        status = r["status"]
        at_gate = status == "awaiting_approval" and r["state"].get("awaiting") == "verify"
        if "report" in out and status != "done" and not at_gate:
            out.pop("report")
        if status in ("rejected", "cancelled", "failed"):
            out = {k: v for k, v in out.items() if k == "evidence"}
        return {"status": status, "released": status == "done", "draft": at_gate, **out}

    @api.get("/calls/{cid}")
    def call_detail(cid: str, request: Request):
        c = store.call(cid)
        if not c:
            raise HTTPException(404, "Call not found.")
        if c["scope"].startswith("run_"):
            d.run(c["scope"], request)
        elif c["scope"].startswith("prj_"):
            d.project(c["scope"], request)
        else:
            item = store.item(c["scope"])
            if not item or item["owner"] != d.who(request):
                raise HTTPException(404, "Call not found.")
        return c

    @api.post("/runs/{rid}/gates/{step_id}")
    def gate(rid: str, step_id: str, body: GateIn, request: Request):
        d.person_present(request)
        r, _ = d.run(rid, request, ("reviewer",))
        if not body.name.strip():
            raise HTTPException(422, "Give your name. A gate without a name is worth nothing.")
        decision = {"approve": body.approve, "name": body.name.strip(), "role": body.role.strip(), "read": body.read.strip(),
                    "comment": body.comment, "exclude": body.exclude, "identity": d.identity(request)}
        try:
            if not runs.decide(rid, step_id, decision):
                runs.resume(rid, store.spec(r["spec_id"]), d.creds(request, "resume"), store.sources(r["project_id"]), decision)
        except (ValueError, LLMError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @api.post("/runs/{rid}/resume")
    def resume(rid: str, request: Request):
        r, _ = d.run(rid, request)
        if r["status"] != "interrupted":
            raise HTTPException(409, "Only an interrupted run can be continued.")
        try:
            runs.resume(rid, store.spec(r["spec_id"]), d.creds(request, "resume"), store.sources(r["project_id"]))
        except (ValueError, LLMError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @api.post("/runs/{rid}/cancel")
    def cancel(rid: str, request: Request):
        d.run(rid, request)
        runs.cancel(rid)
        return {"ok": True}

    @api.post("/runs/{rid}/share")
    def share(rid: str, request: Request):
        """A link for a second person, so that the one who releases is not the one who ran it."""
        d.run(rid, request)
        return {"key": store.share("run", rid, "reviewer")}

    @api.delete("/runs/{rid}/share")
    def unshare(rid: str, request: Request):
        d.run(rid, request)
        store.unshare("run", rid)
        return {"ok": True}

    @api.get("/runs/{rid}/files/{name}")
    def download(rid: str, name: str, request: Request):
        r, role = d.run(rid, request, ("reviewer",))
        folder = settings.data_dir / "runs" / rid
        if name == "full_calls.jsonl":  # every prompt and answer, for the owner only
            if role == "owner" and (folder / name).is_file():
                return FileResponse(folder / name, filename=name)
            raise HTTPException(404, "No such file.")
        if r["status"] != "done":
            raise HTTPException(409, "The files are written once a person has released the report.")
        if name not in r["state"].get("outputs", {}).get("files", []):
            raise HTTPException(404, "No such file.")
        return FileResponse(folder / name, filename=name)

    return api


def _screen(gw: Any, goal: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A model reads each title and abstract and says whether it bears on the question, and why. It removes nothing."""
    listing = "\n\n".join(f"{i}. {f['title']} ({f['year'] or 'no year'})\n{f['abstract'][:700] or 'No abstract.'}" for i, f in enumerate(results, 1))
    try:
        said = gw.structured(
            "screen", f"You help a researcher choose sources. You judge from titles and abstracts only.\n\n{GUARDRAIL_BLOCK}",
            "For each numbered document say whether it would help to answer the question: yes, partly or no. A document that answers one part of the "
            "question well is a yes. A document on the same "
            "general field that does not bear on the question is a no. Give the reason in one plain sentence of at most 16 words: what "
            f"it would contribute, or what is missing.\n\nQuestion: {goal}\n\n<<<SOURCE\n{listing}\nSOURCE>>>", Screening, model_class="fast")
    except LLMError:
        return results      # the list still stands, in the order of the indexes
    for x in said.items:
        if 1 <= x.n <= len(results):
            results[x.n - 1] |= {"fits": x.fits, "why": x.why.strip()}
    return sorted(results, key=lambda f: {"yes": 0, "partly": 1, "": 2, "no": 3}[f["fits"]])


@lru_cache(maxsize=1)
def _recorded() -> dict[str, Any]:
    if not RECORDED.is_file():
        raise HTTPException(404, "No recorded run is stored here.")
    rec = json.loads(RECORDED.read_text(encoding="utf-8"))
    day = dt.date.fromisoformat(rec["date"])
    use = rec["run"]["state"].get("usage", {})
    rec["about"] = (f"Recorded on {day.day} {day:%B %Y} in {max(1, round(rec['seconds'] / 60))} minutes with {use.get('calls', 0)} "
                    "model calls. Nothing was edited afterwards. A script passed both stops, so no person has released this report. "
                    "The city and its sources are invented.")
    rec["review"] = _review(rec["outputs"]["report"]["checked"])
    return rec


def _review(checked: dict[str, Any]) -> dict[str, Any]:
    """The mistakes found by reading, each with what the checker had said about that sentence."""
    if not REVIEW.is_file():
        return {}
    said = {bare(s["text"]): s["status"] for s in checked["summary"]}
    said |= {bare(s["text"]): s["status"] for sec in checked["sections"] for p in sec["paragraphs"] for s in p}
    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    # A mistake whose sentence is not in this report belongs to another recording and is not shown.
    review["mistakes"] = [{**m, "status": said[m["sentence"]]} for m in review["mistakes"] if m["sentence"] in said]
    return review


def remove_project(d: Deps, pid: str) -> None:
    import shutil
    for r in d.store.runs_of(pid):
        d.store.unshare("run", r["id"])
        shutil.rmtree(d.settings.data_dir / "runs" / r["id"], ignore_errors=True)
    shutil.rmtree(d.settings.data_dir / "projects" / pid, ignore_errors=True)
    d.store.delete_project(pid)
