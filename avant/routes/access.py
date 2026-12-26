"""Accounts. Off by default. With accounts, a release says which account signed it, and work follows the person
instead of the browser. An account proves control of a password, not who someone is, and the record says so."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ..store import Store, new_id
from .deps import Deps

SESSION = "avant_session"
SESSION_DAYS = 14
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT).hex()}"


def password_ok(password: str, stored: str) -> bool:
    salt, _, _ = stored.partition("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), stored)


def token_hash(token: str) -> str:
    """Only the hash is stored, so a copy of the database opens no session."""
    return hashlib.sha256(token.encode()).hexdigest()


def account_for(store: Store, token: str | None) -> dict | None:
    if not token:
        return None
    return store.one("SELECT a.id, a.email, a.name FROM sessions s JOIN accounts a ON a.id=s.account WHERE s.token=? AND s.expires>?",
                     (token_hash(token), time.time()))


class Login(BaseModel):
    email: str
    password: str


class Register(Login):
    name: str


def routes(d: Deps) -> APIRouter:
    api = APIRouter(prefix="/api/account", tags=["account"])
    store = d.store
    tries: dict[str, deque] = defaultdict(deque)
    decoy = hash_password(secrets.token_hex(8))

    def enabled() -> None:
        if d.settings.accounts == "off":
            raise HTTPException(404, "This server has no accounts.")

    def slow_down(key: str) -> None:
        q, now = tries[key], time.time()
        while q and now - q[0] > 600:
            q.popleft()
        if len(q) >= 10:
            raise HTTPException(429, "Too many attempts. Wait ten minutes.")
        q.append(now)

    def open_session(acc: dict, request: Request, response: Response) -> dict:
        token = secrets.token_urlsafe(32)
        store.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), acc["id"], time.time() + 86400 * SESSION_DAYS))
        response.set_cookie(SESSION, token, max_age=86400 * SESSION_DAYS, httponly=True, samesite="lax",
                            secure=request.state.secure)
        old, new = "v:" + request.state.cid, "u:" + acc["id"]  # work done in this browser moves into the account
        store.execute("UPDATE items SET owner=? WHERE owner=?", (new, old))
        store.execute("UPDATE projects SET client=? WHERE client=?", (new, old))
        return {"email": acc["email"], "name": acc["name"]}

    @api.get("")
    def me(request: Request):
        acc = request.state.account
        return {"mode": d.settings.accounts, "account": {"email": acc["email"], "name": acc["name"]} if acc else None}

    @api.post("/register")
    def register(body: Register, request: Request, response: Response):
        enabled()
        slow_down("r:" + request.state.ip)
        email = body.email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 200:
            raise HTTPException(422, "Enter a valid email address.")
        if len(body.password) < 10 or len(body.password) > 200:
            raise HTTPException(422, "Use a password of at least 10 characters.")
        if not body.name.strip():
            raise HTTPException(422, "Enter your name. It is printed on what you release.")
        if store.one("SELECT id FROM accounts WHERE email=?", (email,)):
            raise HTTPException(409, "There is already an account with this address. Sign in instead.")
        acc = {"id": new_id("acc"), "email": email, "name": body.name.strip()[:120]}
        store.execute("INSERT INTO accounts VALUES (?,?,?,?,?)", (acc["id"], email, acc["name"], hash_password(body.password), time.time()))
        return open_session(acc, request, response)

    @api.post("/login")
    def login(body: Login, request: Request, response: Response):
        enabled()
        email = body.email.strip().lower()
        slow_down("l:" + request.state.ip)
        slow_down("l:" + email)
        acc = store.one("SELECT * FROM accounts WHERE email=?", (email,))
        if not password_ok(body.password, acc["secret"] if acc else decoy) or not acc:
            raise HTTPException(401, "Email or password is wrong.")
        return open_session(acc, request, response)

    @api.post("/logout")
    def logout(request: Request, response: Response):
        token = request.cookies.get(SESSION)
        if token:
            store.execute("DELETE FROM sessions WHERE token=?", (token_hash(token),))
        response.delete_cookie(SESSION)
        return {"ok": True}

    return api
