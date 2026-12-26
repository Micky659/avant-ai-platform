"""What every route needs: who is asking, which model key to use, and whether they may see the thing they ask for."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from pydantic import ValidationError

from ..config import Settings
from ..guard.policy import PolicyError
from ..guard.safety import UnsafeURL, check_url, redact
from ..llm import Creds, Gateway, LLMError
from ..runtime.engine import RunManager
from ..store import Store

PROVIDERS = ("simulation", "anthropic", "openai", "openrouter", "groq", "together", "custom")


class Deps:
    def __init__(self, settings: Settings):
        self.settings, self.limits = settings, settings.limits
        self.store = Store(settings.data_dir / "avant.db")
        self.runs = RunManager(self.store, settings)

    # ------------------------------------------------------------------- people
    @staticmethod
    def who(request: Request) -> str:
        """The owner of new work: the account if signed in, otherwise this browser."""
        return request.state.owner

    @staticmethod
    def identity(request: Request) -> str:
        acc = getattr(request.state, "account", None)
        return f"signed in as {acc['email']}; the name itself was not checked" if acc else "typed, not verified"

    @staticmethod
    def person_present(request: Request) -> None:
        """Approvals come from a page that a person opened. Scripts and assistants can prepare one, not give it.
        A browser sets this header itself and a page cannot fake it. It stops accidents, not a determined forger."""
        if request.headers.get("sec-fetch-site") != "same-origin":
            raise HTTPException(403, "Open the page in a browser to approve. Avant does not take approvals from scripts or assistants.")

    @staticmethod
    def share_key(request: Request) -> str:
        return request.headers.get("x-avant-share", "") or request.query_params.get("k", "")

    def item(self, iid: str, request: Request, kind: str, allow: tuple[str, ...] = ()) -> tuple[dict[str, Any], str]:
        """The item and the caller's role: 'owner', or the role of the link they hold. Others learn nothing, not even that it exists."""
        row = self.store.item(iid)
        if row and row["kind"] == kind:
            if row["owner"] == self.who(request):
                return row, "owner"
            role = self.store.share_role(self.share_key(request), kind, iid)
            if role and role.partition(":")[0] in allow:
                return row, role
        raise HTTPException(404, "Not found. It may have been deleted, or it belongs to someone else.")

    def project(self, pid: str, request: Request) -> dict[str, Any]:
        p = self.store.project(pid)
        if not p or p["client"] != self.who(request):
            raise HTTPException(404, "Project not found. It may have expired, or it belongs to someone else.")
        return p

    def run(self, rid: str, request: Request, allow: tuple[str, ...] = ()) -> tuple[dict[str, Any], str]:
        r = self.store.run(rid)
        if r:
            p = self.store.project(r["project_id"])
            if p and p["client"] == self.who(request):
                return r, "owner"
            role = self.store.share_role(self.share_key(request), "run", rid)
            if role and role in allow:
                return r, role
        raise HTTPException(404, "Run not found. It may have expired, or it belongs to someone else.")

    # -------------------------------------------------------------------- files
    def folder(self, kind: str, iid: str) -> Path:
        d = self.settings.data_dir / kind / iid
        d.mkdir(parents=True, exist_ok=True)
        return d

    # --------------------------------------------------------------------- keys
    def creds(self, request: Request, purpose: str) -> Creds:
        h, settings, store = request.headers, self.settings, self.store
        provider = (h.get("x-avant-provider") or "simulation").lower()
        embed_provider = (h.get("x-avant-embed-provider") or "").lower()
        embed_key = h.get("x-avant-embed-key", "")
        if provider == "demo":
            d = settings.demo
            if not d.enabled:
                raise HTTPException(400, "This server has no trial key. Add your own key in Settings.")
            caps = {"plan": d.plans_per_client, "run": d.runs_per_client, "check": d.checks_per_client, "search": 3 * d.plans_per_client}
            if purpose in caps:
                today, cap = date.today().isoformat(), caps[purpose]
                people = (self.who(request), "ip:" + request.state.ip)
                if any(store.quota_used(w, purpose, today) >= cap for w in people):
                    raise HTTPException(402, f"The free trial allows {cap} {purpose}{'' if cap == 1 else 'es' if purpose == 'search' else 's'} a day for each "
                                             "visitor. Add your own key in Settings to go on.")
                total = {"run": d.runs_per_day, "check": d.checks_per_day}.get(purpose)
                if total is not None and store.quota_used("global", purpose, today) >= total:
                    raise HTTPException(402, "Today's free trials are used up. Add your own key in Settings, or come back tomorrow.")
                for w in (*people, "global"):
                    store.quota_add(w, purpose, today)
            return Creds(provider=d.provider, api_key=d.api_key, model=d.model, base_url=d.base_url,
                         embed_provider=embed_provider, embed_key=embed_key, via_demo=True)
        if provider not in PROVIDERS:
            raise HTTPException(400, "Unknown provider.")
        base = h.get("x-avant-base-url", "").strip()
        if provider == "custom":
            try:
                check_url(base, settings.allow_private_urls)
            except UnsafeURL as exc:
                raise HTTPException(400, f"Base URL rejected: {exc}") from exc
        if provider == "openai" and not embed_provider:
            embed_provider, embed_key = "openai", h.get("x-avant-key", "")
        return Creds(provider=provider, api_key=h.get("x-avant-key", ""), model=h.get("x-avant-model", ""), base_url=base,
                     embed_provider=embed_provider, embed_key=embed_key, allow_private=settings.allow_private_urls)

    def gateway(self, creds: Creds, scope: str, max_calls: int = 12, minutes: int = 10) -> Gateway:
        return Gateway(creds, self.store, scope=scope, max_calls=max_calls, max_tokens=self.limits.max_tokens_per_run,
                       deadline=time.time() + 60 * minutes)

    # --------------------------------------------------------------------- jobs
    def job(self, kind: str, fn: Callable[[str], Any], failed: Callable[[str], None] | None = None) -> str:
        store, jid = self.store, self.store.create_job(kind)

        def work() -> None:
            try:
                store.finish_job(jid, fn(jid))
                return
            except (LLMError, PolicyError, ValidationError, ValueError) as exc:
                message = redact(str(exc))[:800]
            except Exception as exc:  # never leak a traceback with a key in it
                message = f"Unexpected error: {type(exc).__name__}"
            if failed:
                failed(message)
            store.finish_job(jid, error=message)

        threading.Thread(target=work, daemon=True).start()
        return jid


def visitor_id(cookie: str | None) -> str:
    return cookie if cookie and len(cookie) == 32 and all(c in "0123456789abcdef" for c in cookie) else secrets.token_hex(16)


def ip_hash(ip: str) -> str:
    return hashlib.sha256(ip.encode()).hexdigest()[:24]
