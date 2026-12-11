"""HTTP API and static web app.

Keys arrive per request in headers and live only in memory for the duration of a planning job or a
run; they are never written to the database, the trace or the logs.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import threading
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from . import __version__
from .agents import planner as planner_mod
from .catalog import public_catalog
from .config import SETTINGS, Settings
from .data.ingest import IngestError, parse_file
from .guard.policy import PolicyError, enforce
from .guard.safety import UnsafeURL, check_url, redact, screen_goal
from .llm import Creds, Gateway, LLMError
from .runtime.compiler import apply_prompt_edits, compile_plan
from .runtime.engine import RunManager
from .schemas import Plan
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
EXAMPLES = ROOT / "examples"


class GoalIn(BaseModel):
    goal: str


class UrlsIn(BaseModel):
    urls: list[str]


class FeedbackIn(BaseModel):
    feedback: str


class GateIn(BaseModel):
    approve: bool
    comment: str = ""
    exclude: list[str] = []


class SpecEditsIn(BaseModel):
    edits: list[dict[str, str]]


def create_app(settings: Settings = SETTINGS) -> FastAPI:
    store = Store(settings.data_dir / "avant.db")
    runs = RunManager(store, settings)
    app = FastAPI(title="Avant AI Platform", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.store, app.state.runs, app.state.settings = store, runs, settings
    hits: dict[str, deque] = defaultdict(deque)
    limits = settings.limits

    for r in store.all("SELECT id, state FROM runs WHERE status IN ('queued','running','awaiting_approval')"):
        store.execute("UPDATE runs SET status='interrupted' WHERE id=?", (r["id"],))

    # ------------------------------------------------------------- middleware
    def client_ip(request: Request) -> str:
        if settings.trust_proxy and request.headers.get("x-forwarded-for"):
            return request.headers["x-forwarded-for"].split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    @app.middleware("http")
    async def guard_mw(request: Request, call_next):
        ip = client_ip(request)
        if request.url.path.startswith("/api/"):
            window = hits[ip]
            now = time.time()
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) > 240:
                return JSONResponse({"detail": "Too many requests; slow down."}, status_code=429)
            window.append(now)
        cid = request.cookies.get("avant_cid")
        request.state.cid = cid if cid and len(cid) == 32 else secrets.token_hex(16)
        request.state.ip = hashlib.sha256(ip.encode()).hexdigest()[:24]
        response: Response = await call_next(request)
        if not cid:
            response.set_cookie("avant_cid", request.state.cid, max_age=86400 * 30, httponly=True, samesite="lax")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline' "
            "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'")
        return response

    # --------------------------------------------------------------- helpers
    def creds_from(request: Request, purpose: str) -> Creds:
        h = request.headers
        provider = (h.get("x-avant-provider") or "simulation").lower()
        embed_provider = (h.get("x-avant-embed-provider") or "").lower()
        embed_key = h.get("x-avant-embed-key", "")
        if provider == "demo":
            d = settings.demo
            if not d.enabled:
                raise HTTPException(400, "The demo key is not configured on this server. Use your own key or "
                                         "simulation mode.")
            today = date.today().isoformat()
            kind, cap = ("plan", d.plans_per_client) if purpose == "plan" else ("run", d.runs_per_client)
            for who in (request.state.cid, "ip:" + request.state.ip):
                if store.quota_used(who, kind, today) >= cap:
                    raise HTTPException(402, f"The free demo allows {cap} {kind}(s) per visitor per day. Add your "
                                             "own API key in Settings, or continue in simulation mode.")
            if kind == "run" and store.quota_used("global", "run", today) >= d.runs_per_day:
                raise HTTPException(402, "Today's demo runs are used up. Add your own key or use simulation mode.")
            for who in (request.state.cid, "ip:" + request.state.ip):
                store.quota_add(who, kind, today)
            if kind == "run":
                store.quota_add("global", "run", today)
            return Creds(provider=d.provider, api_key=d.api_key, model=d.model, base_url=d.base_url,
                         embed_provider=embed_provider, embed_key=embed_key, via_demo=True)
        if provider not in ("simulation", "anthropic", "openai", "openrouter", "groq", "together", "custom"):
            raise HTTPException(400, "Unknown provider.")
        base = h.get("x-avant-base-url", "").strip()
        if provider == "custom":
            try:
                check_url(base, settings.allow_private_urls)
            except UnsafeURL as exc:
                raise HTTPException(400, f"Base URL rejected: {exc}") from exc
        if provider == "openai" and not embed_provider:
            embed_provider, embed_key = "openai", h.get("x-avant-key", "")
        return Creds(provider=provider, api_key=h.get("x-avant-key", ""), model=h.get("x-avant-model", ""),
                     base_url=base, embed_provider=embed_provider, embed_key=embed_key)

    def project_or_404(pid: str) -> dict[str, Any]:
        p = store.project(pid)
        if not p:
            raise HTTPException(404, "Project not found (projects expire after "
                                     f"{limits.project_ttl_hours} hours).")
        return p

    def project_dir(pid: str) -> Path:
        d = settings.data_dir / "projects" / pid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def plan_or_404(plan_id: str) -> dict[str, Any]:
        p = store.plan(plan_id)
        if not p:
            raise HTTPException(404, "Plan not found.")
        return p

    def project_view(pid: str) -> dict[str, Any]:
        p = project_or_404(pid)
        return {**p, "sources": store.sources(pid), "plans": store.plans_of(pid), "runs": store.runs_of(pid)}

    def run_job(kind: str, fn) -> str:
        jid = store.create_job(kind)

        def work():
            try:
                store.finish_job(jid, fn(jid))
            except (LLMError, PolicyError, ValidationError, ValueError) as exc:
                store.finish_job(jid, error=redact(str(exc))[:800])
            except Exception as exc:  # never leak a traceback with a key in it
                store.finish_job(jid, error=f"Unexpected error: {type(exc).__name__}")

        threading.Thread(target=work, daemon=True).start()
        return jid

    def plan_gateway(creds: Creds, pid: str) -> Gateway:
        return Gateway(creds, store, scope=pid, max_calls=12, deadline=time.time() + 600)

    def finalize_plan(plan: Plan, pid: str, creds: Creds, gw: Gateway | None, with_critic: bool,
                      jid: str | None = None) -> dict[str, Any]:
        plan.project_id = pid
        plan = enforce(plan, limits)
        if with_critic and gw is not None:
            if jid:
                store.job_progress(jid, "Critic is reviewing the plan")
            plan.critic = planner_mod.critique(gw, plan)
        plan.planner = creds.label()
        return store.save_plan(plan.model_dump())

    # ------------------------------------------------------------------ meta
    @app.get("/api/config")
    def config(request: Request):
        d = settings.demo
        today = date.today().isoformat()
        return {
            "version": __version__,
            "repo_url": os.getenv("AVANT_REPO_URL", "https://github.com/"),
            "demo": {"enabled": d.enabled, "provider": d.provider, "model": d.model,
                     "plans_left": max(0, d.plans_per_client - store.quota_used(request.state.cid, "plan", today)),
                     "runs_left": max(0, d.runs_per_client - store.quota_used(request.state.cid, "run", today))},
            "limits": limits.__dict__,
            "catalog": public_catalog(),
        }

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    # -------------------------------------------------------------- projects
    @app.post("/api/projects")
    def create_project(body: GoalIn, request: Request):
        reason = screen_goal(body.goal)
        if reason:
            raise HTTPException(400, reason)
        pid = store.create_project(request.state.cid, body.goal.strip())
        return project_view(pid)

    @app.get("/api/projects")
    def my_projects(request: Request):
        return store.projects_of(request.state.cid)

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        return project_view(pid)

    @app.put("/api/projects/{pid}")
    def update_project(pid: str, body: GoalIn):
        project_or_404(pid)
        reason = screen_goal(body.goal)
        if reason:
            raise HTTPException(400, reason)
        store.update_goal(pid, body.goal.strip())
        return project_view(pid)

    @app.post("/api/projects/{pid}/files")
    async def upload(pid: str, files: list[UploadFile] = File(...)):
        project_or_404(pid)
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
            (project_dir(pid) / f"{sid}.txt").write_text(text, encoding="utf-8")
        return {**project_view(pid), "errors": errors}

    @app.post("/api/projects/{pid}/urls")
    def add_urls(pid: str, body: UrlsIn):
        project_or_404(pid)
        have = [s for s in store.sources(pid) if s["kind"] == "url"]
        errors = []
        for url in body.urls:
            url = url.strip()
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
            store.add_source(pid, "url", url, "queued", 0, {"note": "Fetched by the ingest step during the run"})
            have.append({"name": url})
        return {**project_view(pid), "errors": errors}

    @app.post("/api/projects/{pid}/sample")
    def load_sample(pid: str):
        project_or_404(pid)
        names = {s["name"] for s in store.sources(pid)}
        for path in sorted(EXAMPLES.glob("*.md")):
            if path.name in names:
                continue
            text = path.read_text(encoding="utf-8")
            title = text.splitlines()[0].lstrip("# ").strip()
            sid = store.add_source(pid, "sample", path.name, "ready", len(text), {"bytes": len(text), "title": title})
            (project_dir(pid) / f"{sid}.txt").write_text(text, encoding="utf-8")
        return project_view(pid)

    @app.delete("/api/projects/{pid}/sources/{sid}")
    def delete_source(pid: str, sid: str):
        project_or_404(pid)
        store.delete_source(pid, sid)
        (project_dir(pid) / f"{sid}.txt").unlink(missing_ok=True)
        return project_view(pid)

    # ----------------------------------------------------------------- plans
    @app.post("/api/projects/{pid}/plan")
    def make_plan(pid: str, request: Request):
        p = project_or_404(pid)
        creds = creds_from(request, "plan")
        sources = store.sources(pid)

        def work(jid: str):
            gw = plan_gateway(creds, pid)
            store.job_progress(jid, "Planner is designing the pipeline")
            draft = planner_mod.draft_plan(gw, p["goal"], sources, limits)
            plan = planner_mod.expand(draft, p["goal"], creds.embed_provider if creds.embed_key else "")
            return finalize_plan(plan, pid, creds, gw, True, jid)

        return {"job": run_job("plan", work)}

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        j = store.job(jid)
        if not j:
            raise HTTPException(404, "Job not found.")
        return j

    @app.get("/api/plans/{plan_id}")
    def get_plan(plan_id: str):
        return plan_or_404(plan_id)

    @app.put("/api/plans/{plan_id}")
    def edit_plan(plan_id: str, body: dict[str, Any]):
        old = plan_or_404(plan_id)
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

    @app.post("/api/plans/{plan_id}/revise")
    def revise(plan_id: str, body: FeedbackIn, request: Request):
        old = Plan.model_validate(plan_or_404(plan_id))
        if len(body.feedback.strip()) < 3:
            raise HTTPException(400, "Say what should change.")
        project = project_or_404(old.project_id)
        creds = creds_from(request, "plan")
        sources = store.sources(old.project_id)

        def work(jid: str):
            gw = plan_gateway(creds, old.project_id)
            store.job_progress(jid, "Planner is revising the plan")
            draft = planner_mod.draft_plan(gw, project["goal"], sources, limits, old, body.feedback[:2000])
            plan = planner_mod.expand(draft, project["goal"], creds.embed_provider if creds.embed_key else "",
                                      old.guardrails)
            keep = {s.kind: s for s in old.steps}
            for s in plan.steps:  # keep the user's manual edits unless the planner changed that step's method
                o = keep.get(s.kind)
                if o and o.method == s.method:
                    s.params, s.tools, s.gate, s.model_class = o.params, o.tools, o.gate, o.model_class
            return finalize_plan(plan, old.project_id, creds, gw, True, jid)

        return {"job": run_job("revise", work)}

    @app.post("/api/plans/{plan_id}/critique")
    def recritique(plan_id: str, request: Request):
        plan = Plan.model_validate(plan_or_404(plan_id))
        creds = creds_from(request, "plan")

        def work(jid: str):
            gw = plan_gateway(creds, plan.project_id)
            plan.critic = planner_mod.critique(gw, plan)
            return store.save_plan(plan.model_dump())

        return {"job": run_job("critique", work)}

    @app.post("/api/plans/{plan_id}/approve")
    def approve(plan_id: str, request: Request):
        raw = plan_or_404(plan_id)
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
        spec = compile_plan(plan, "Simulation (no model)" if provider == "simulation" else provider)
        return store.save_spec(spec)

    # ------------------------------------------------------------------ specs
    @app.get("/api/specs/{spec_id}")
    def get_spec(spec_id: str):
        s = store.spec(spec_id)
        if not s:
            raise HTTPException(404, "Spec not found.")
        return s

    @app.put("/api/specs/{spec_id}")
    def edit_spec(spec_id: str, body: SpecEditsIn):
        s = get_spec(spec_id)
        return store.save_spec(apply_prompt_edits(s, body.edits))

    @app.post("/api/specs/{spec_id}/run")
    def start_run(spec_id: str, request: Request):
        spec = get_spec(spec_id)
        sources = store.sources(spec["project_id"])
        if not sources:
            raise HTTPException(400, "Add at least one file or link (or load the sample set) before running.")
        creds = creds_from(request, "run")
        try:
            rid = runs.start(spec, creds, sources)
        except LLMError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"run": rid}

    # ------------------------------------------------------------------- runs
    def run_or_404(rid: str) -> dict[str, Any]:
        r = store.run(rid)
        if not r:
            raise HTTPException(404, "Run not found.")
        return r

    @app.get("/api/runs/{rid}")
    def get_run(rid: str, after: int = 0):
        r = run_or_404(rid)
        state = r["state"]
        outputs = state.pop("outputs", {})
        state["outputs_ready"] = sorted(outputs)
        return {"id": rid, "status": r["status"], "spec_id": r["spec_id"], "project_id": r["project_id"],
                "state": state, "events": store.events(rid, after), "calls": store.calls(rid)}

    @app.get("/api/runs/{rid}/outputs")
    def outputs(rid: str):
        r = run_or_404(rid)
        out = r["state"].get("outputs", {})
        released = r["status"] == "done"
        if not released and "report" in out:
            out["report"]["released"] = False
        return {"status": r["status"], "released": released, **out}

    @app.get("/api/calls/{cid}")
    def call_detail(cid: str):
        c = store.call(cid)
        if not c:
            raise HTTPException(404, "Call not found.")
        return c

    @app.post("/api/runs/{rid}/gates/{step_id}")
    def gate(rid: str, step_id: str, body: GateIn):
        run_or_404(rid)
        try:
            runs.decide(rid, step_id, body.approve, body.comment, {"exclude": body.exclude})
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/runs/{rid}/cancel")
    def cancel(rid: str):
        run_or_404(rid)
        runs.cancel(rid)
        return {"ok": True}

    @app.get("/api/runs/{rid}/files/{name}")
    def download(rid: str, name: str):
        r = run_or_404(rid)
        if r["status"] != "done":
            raise HTTPException(409, "Outputs are released after the run completes and the release gate is approved.")
        files = r["state"].get("outputs", {}).get("files", [])
        if name not in files:
            raise HTTPException(404, "No such output.")
        path = settings.data_dir / "runs" / rid / name
        return FileResponse(path, filename=name)

    # ------------------------------------------------------------- web pages
    @app.get("/", response_class=HTMLResponse)
    def index():
        return HTMLResponse((WEB / "index.html").read_text(encoding="utf-8"))

    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

    # ---------------------------------------------------------------- cleanup
    def cleanup_loop():
        while True:
            cutoff = time.time() - limits.project_ttl_hours * 3600
            for pid in store.expired_projects(cutoff):
                for r in store.runs_of(pid):
                    shutil.rmtree(settings.data_dir / "runs" / r["id"], ignore_errors=True)
                shutil.rmtree(settings.data_dir / "projects" / pid, ignore_errors=True)
                store.delete_project(pid)
            time.sleep(3600)

    threading.Thread(target=cleanup_loop, daemon=True, name="cleanup").start()
    return app


app = create_app()
