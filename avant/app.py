"""The web application: middleware, settings and static pages. The routes live in avant/routes.

Keys arrive per request in headers and live only in memory for the duration of a job or a run. They are never
written to the database, the trace or the logs.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import date
from functools import lru_cache
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, pages
from .catalog import public_catalog
from .config import SETTINGS, Settings, repo_url
from .routes import access, checks, decide, lab
from .routes.deps import Deps, ip_hash, visitor_id

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OPEN_WITHOUT_ACCOUNT = ("/api/config", "/api/health", "/api/account")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# The reader's page is one self-contained file. It may not contact anyone, not even this server.
READER_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; "
              "object-src blob:; frame-src blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@lru_cache(maxsize=1)
def assets_version() -> str:
    """One fingerprint over every script and style sheet. It is part of their address, so a browser can never combine a new page
    with a file it kept from an older version."""
    h = hashlib.sha256()
    for f in sorted((WEB / "static").rglob("*")):
        if f.is_file():
            h.update(f.relative_to(WEB).as_posix().encode() + f.read_bytes())
    return h.hexdigest()[:12]


def stamped(html: str) -> str:
    return re.sub(r'(href|src)="/static/', rf'\1="/static/v-{assets_version()}/', html)


def create_app(settings: Settings = SETTINGS) -> FastAPI:
    d = Deps(settings)
    store, runs, limits = d.store, d.runs, d.limits
    app = FastAPI(title="Avant", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.store, app.state.runs, app.state.settings = store, runs, settings
    hits: dict[str, deque] = defaultdict(deque)

    # A run that was working when the server stopped can be continued. One that waits at a gate keeps waiting.
    for r in store.all("SELECT id FROM runs WHERE status IN ('queued','running')"):
        store.execute("UPDATE runs SET status='interrupted' WHERE id=?", (r["id"],))
    checks.recover(d)

    def client_ip(request: Request) -> str:
        if settings.trust_proxy and request.headers.get("x-forwarded-for"):
            return request.headers["x-forwarded-for"].split(",")[-1].strip()  # the last entry is the one our proxy added
        return request.client.host if request.client else "unknown"

    @app.middleware("http")
    async def guard_mw(request: Request, call_next):
        # /static/v-<fingerprint>/js/main.js is /static/js/main.js. Imports inside the scripts are relative and keep the fingerprint.
        stamp = re.match(r"/static/v-([0-9a-f]{12})/", request.url.path)
        if stamp:
            request.scope["path"] = "/static/" + request.url.path[stamp.end():]
            request.scope["raw_path"] = request.scope["path"].encode()
        path, ip = request.scope["path"], client_ip(request)
        api = path.startswith("/api/")
        if api:
            window, now = hits[ip], time.time()
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= settings.requests_per_minute:
                return JSONResponse({"detail": "Too many requests. Wait a minute."}, status_code=429)
            window.append(now)
            if len(hits) > 20_000:
                hits.clear()
        origin = request.headers.get("origin")
        if api and request.method not in ("GET", "HEAD", "OPTIONS") and origin and urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Requests from other sites are not accepted."}, status_code=403)
        cookie = request.cookies.get("avant_cid")
        request.state.cid = visitor_id(cookie)
        request.state.ip = ip_hash(ip)
        request.state.secure = request.url.scheme == "https" or (settings.trust_proxy and
                                                                request.headers.get("x-forwarded-proto") == "https")
        request.state.account = access.account_for(store, request.cookies.get(access.SESSION)) if settings.accounts != "off" else None
        request.state.owner = "u:" + request.state.account["id"] if request.state.account else "v:" + request.state.cid
        if api and settings.accounts == "required" and not request.state.account and not path.startswith(OPEN_WITHOUT_ACCOUNT) \
                and not Deps.share_key(request):
            return JSONResponse({"detail": "Sign in first."}, status_code=401)
        response: Response = await call_next(request)
        if cookie != request.state.cid:
            response.set_cookie("avant_cid", request.state.cid, max_age=86400 * 365, httponly=True, samesite="lax",
                                secure=request.state.secure)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.state.secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if path.startswith("/api/docs"):
            return response
        response.headers["Content-Security-Policy"] = READER_CSP if path == "/reader" else CSP
        if api:
            response.headers["Cache-Control"] = "no-store"
        elif path.startswith("/static/"):
            current = stamp and stamp[1] == assets_version()
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if current else "no-cache"
        return response

    # ------------------------------------------------------------------ meta
    @app.get("/api/config")
    def config(request: Request):
        demo, today, who = settings.demo, date.today().isoformat(), request.state.owner

        def left(kind: str, cap: int) -> int:
            return max(0, cap - store.quota_used(who, kind, today))

        return {
            "version": __version__, "repo_url": repo_url(),
            "uploads": settings.uploads, "accounts": settings.accounts,
            "demo": {"enabled": demo.enabled, "provider": demo.provider, "model": demo.model,
                     "plans_left": left("plan", demo.plans_per_client), "runs_left": left("run", demo.runs_per_client),
                     "checks_left": left("check", demo.checks_per_client)},
            "keep_hours": limits.project_ttl_hours, "limits": limits.__dict__, "catalog": public_catalog(),
        }

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        j = store.job(jid)
        if not j:
            raise HTTPException(404, "Job not found.")
        return j

    for part in (access, checks, decide, lab):
        app.include_router(part.routes(d))

    # ------------------------------------------------------------- web pages
    def show(page: Callable[[], str]) -> Callable[[Request], HTMLResponse]:
        def view(request: Request) -> HTMLResponse:
            # The picture shown with a shared link needs a full address.
            text = page().replace('content="/static/', f'content="{escape(str(request.base_url), quote=True)}static/', 1)
            return HTMLResponse(stamped(text), headers={"Cache-Control": "no-cache"})
        return view

    for path, page in (("/", pages.home), ("/accuracy", pages.accuracy), ("/methods", pages.methods), ("/record", pages.record), ("/terms", pages.terms)):
        app.add_api_route(path, show(page), response_class=HTMLResponse, include_in_schema=False)

    @app.get("/app", response_class=HTMLResponse, include_in_schema=False)
    def application():
        return HTMLResponse(stamped((WEB / "app.html").read_text(encoding="utf-8")), headers={"Cache-Control": "no-cache"})

    @app.get("/reader", include_in_schema=False)
    def reader():
        return FileResponse(WEB / "reader" / "avant-reader.html", media_type="text/html")

    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

    # ---------------------------------------------------------------- cleanup
    def cleanup_once() -> None:
        store.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        store.execute("DELETE FROM jobs WHERE created<?", (time.time() - 86400,))
        if not limits.project_ttl_hours:  # 0 keeps everything until a person deletes it
            return
        cutoff = time.time() - limits.project_ttl_hours * 3600
        for pid in store.expired_projects(cutoff):
            if not any(runs.live(r["id"]) for r in store.runs_of(pid)):
                lab.remove_project(d, pid)
        for iid in store.expired_items(cutoff):
            store.delete_item(iid)
            shutil.rmtree(settings.data_dir / "items" / iid, ignore_errors=True)

    def cleanup_loop() -> None:
        while True:
            cleanup_once()
            time.sleep(3600)

    app.state.cleanup_once = cleanup_once
    threading.Thread(target=cleanup_loop, daemon=True, name="cleanup").start()
    return app


app = create_app()
