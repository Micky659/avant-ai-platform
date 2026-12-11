"""SQLite persistence: projects, sources, plans, specs, runs, events, LLM calls, jobs, quotas.

One connection per thread, WAL mode, JSON columns for documents. API keys are never stored.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, client TEXT, goal TEXT, created REAL);
CREATE TABLE IF NOT EXISTS sources (id TEXT PRIMARY KEY, project_id TEXT, kind TEXT, name TEXT,
    status TEXT, chars INTEGER, meta TEXT, created REAL);
CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, project_id TEXT, version INTEGER, doc TEXT,
    status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS specs (id TEXT PRIMARY KEY, plan_id TEXT, project_id TEXT, doc TEXT, created REAL);
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, spec_id TEXT, project_id TEXT, status TEXT,
    state TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL,
    type TEXT, step TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS llm_calls (id TEXT PRIMARY KEY, scope TEXT, task TEXT, provider TEXT, model TEXT,
    messages TEXT, response TEXT, ok INTEGER, error TEXT, tokens_in INTEGER, tokens_out INTEGER,
    ms INTEGER, attempt INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT, status TEXT, result TEXT, error TEXT,
    progress TEXT, created REAL);
CREATE TABLE IF NOT EXISTS quota (client TEXT, day TEXT, kind TEXT, used INTEGER,
    PRIMARY KEY (client, day, kind));
CREATE INDEX IF NOT EXISTS ix_events_run ON events(run_id, seq);
CREATE INDEX IF NOT EXISTS ix_calls_scope ON llm_calls(scope, ts);
CREATE INDEX IF NOT EXISTS ix_sources_project ON sources(project_id);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Store:
    def __init__(self, path: Path):
        self.path = path
        self._local = threading.local()
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    def execute(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            conn = self._conn()
            cur = conn.execute(sql, args)
            conn.commit()
            return cur

    def one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        row = self._conn().execute(sql, args).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn().execute(sql, args).fetchall()]

    # ---------------------------------------------------------------- projects
    def create_project(self, client: str, goal: str) -> str:
        pid = new_id("prj")
        self.execute("INSERT INTO projects VALUES (?,?,?,?)", (pid, client, goal, time.time()))
        return pid

    def project(self, pid: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM projects WHERE id=?", (pid,))

    def update_goal(self, pid: str, goal: str) -> None:
        self.execute("UPDATE projects SET goal=? WHERE id=?", (goal, pid))

    def projects_of(self, client: str) -> list[dict[str, Any]]:
        return self.all("SELECT * FROM projects WHERE client=? ORDER BY created DESC LIMIT 20", (client,))

    # ----------------------------------------------------------------- sources
    def add_source(self, pid: str, kind: str, name: str, status: str, chars: int, meta: dict) -> str:
        sid = new_id("src")
        self.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?)",
                     (sid, pid, kind, name, status, chars, json.dumps(meta), time.time()))
        return sid

    def update_source(self, sid: str, status: str, chars: int, meta: dict) -> None:
        self.execute("UPDATE sources SET status=?, chars=?, meta=? WHERE id=?", (status, chars, json.dumps(meta), sid))

    def sources(self, pid: str) -> list[dict[str, Any]]:
        rows = self.all("SELECT * FROM sources WHERE project_id=? ORDER BY created", (pid,))
        for r in rows:
            r["meta"] = json.loads(r["meta"] or "{}")
        return rows

    def delete_source(self, pid: str, sid: str) -> None:
        self.execute("DELETE FROM sources WHERE id=? AND project_id=?", (sid, pid))

    # ------------------------------------------------------------------- plans
    def save_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        last = self.one("SELECT MAX(version) v FROM plans WHERE project_id=?", (plan["project_id"],))
        plan["version"] = (last["v"] or 0) + 1
        plan["id"] = new_id("pln")
        self.execute("INSERT INTO plans VALUES (?,?,?,?,?,?)",
                     (plan["id"], plan["project_id"], plan["version"], json.dumps(plan), plan.get("status", "draft"),
                      time.time()))
        return plan

    def set_plan_status(self, plan_id: str, status: str) -> None:
        row = self.plan(plan_id)
        if row:
            row["status"] = status
            self.execute("UPDATE plans SET status=?, doc=? WHERE id=?", (status, json.dumps(row), plan_id))

    def plan(self, plan_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT doc FROM plans WHERE id=?", (plan_id,))
        return json.loads(row["doc"]) if row else None

    def plans_of(self, pid: str) -> list[dict[str, Any]]:
        return self.all("SELECT id, version, status, created FROM plans WHERE project_id=? ORDER BY version", (pid,))

    # ------------------------------------------------------------------- specs
    def save_spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        spec.setdefault("id", new_id("spc"))
        self.execute("INSERT OR REPLACE INTO specs VALUES (?,?,?,?,?)",
                     (spec["id"], spec["plan_id"], spec["project_id"], json.dumps(spec), time.time()))
        return spec

    def spec(self, spec_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT doc FROM specs WHERE id=?", (spec_id,))
        return json.loads(row["doc"]) if row else None

    # -------------------------------------------------------------------- runs
    def create_run(self, spec_id: str, pid: str, state: dict[str, Any]) -> str:
        rid = new_id("run")
        now = time.time()
        self.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",
                     (rid, spec_id, pid, "queued", json.dumps(state), now, now))
        return rid

    def update_run(self, rid: str, status: str, state: dict[str, Any]) -> None:
        self.execute("UPDATE runs SET status=?, state=?, updated=? WHERE id=?",
                     (status, json.dumps(state, default=str), time.time(), rid))

    def run(self, rid: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM runs WHERE id=?", (rid,))
        if row:
            row["state"] = json.loads(row["state"] or "{}")
        return row

    def runs_of(self, pid: str) -> list[dict[str, Any]]:
        return self.all("SELECT id, spec_id, status, created, updated FROM runs WHERE project_id=? ORDER BY created DESC",
                        (pid,))

    def add_event(self, rid: str, type_: str, step: str | None, data: dict[str, Any]) -> None:
        self.execute("INSERT INTO events (run_id, ts, type, step, data) VALUES (?,?,?,?,?)",
                     (rid, time.time(), type_, step, json.dumps(data, default=str)))

    def events(self, rid: str, after: int = 0) -> list[dict[str, Any]]:
        rows = self.all("SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 500", (rid, after))
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return rows

    # --------------------------------------------------------------- llm calls
    def add_call(self, call: dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO llm_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (call["id"], call["scope"], call["task"], call["provider"], call["model"], json.dumps(call["messages"]),
             call.get("response", ""), int(call.get("ok", True)), call.get("error", ""), call.get("tokens_in", 0),
             call.get("tokens_out", 0), call.get("ms", 0), call.get("attempt", 1), time.time()),
        )

    def calls(self, scope: str) -> list[dict[str, Any]]:
        return self.all("SELECT id, task, provider, model, ok, error, tokens_in, tokens_out, ms, attempt, ts "
                        "FROM llm_calls WHERE scope=? ORDER BY ts", (scope,))

    def call(self, cid: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM llm_calls WHERE id=?", (cid,))
        if row:
            row["messages"] = json.loads(row["messages"])
        return row

    # -------------------------------------------------------------------- jobs
    def create_job(self, kind: str) -> str:
        jid = new_id("job")
        self.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?)", (jid, kind, "running", "", "", "", time.time()))
        return jid

    def finish_job(self, jid: str, result: Any = None, error: str = "") -> None:
        self.execute("UPDATE jobs SET status=?, result=?, error=? WHERE id=?",
                     ("failed" if error else "done", json.dumps(result), error, jid))

    def job_progress(self, jid: str, text: str) -> None:
        self.execute("UPDATE jobs SET progress=? WHERE id=?", (text, jid))

    def job(self, jid: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM jobs WHERE id=?", (jid,))
        if row and row["result"]:
            row["result"] = json.loads(row["result"])
        return row

    # ------------------------------------------------------------------- quota
    def quota_used(self, client: str, kind: str, day: str) -> int:
        row = self.one("SELECT used FROM quota WHERE client=? AND day=? AND kind=?", (client, day, kind))
        return row["used"] if row else 0

    def quota_add(self, client: str, kind: str, day: str) -> None:
        self.execute("INSERT INTO quota VALUES (?,?,?,1) ON CONFLICT(client, day, kind) DO UPDATE SET used=used+1",
                     (client, day, kind))

    # ----------------------------------------------------------------- cleanup
    def expired_projects(self, older_than: float) -> list[str]:
        return [r["id"] for r in self.all("SELECT id FROM projects WHERE created<?", (older_than,))]

    def delete_project(self, pid: str) -> None:
        runs = [r["id"] for r in self.all("SELECT id FROM runs WHERE project_id=?", (pid,))]
        for rid in runs:
            self.execute("DELETE FROM events WHERE run_id=?", (rid,))
            self.execute("DELETE FROM llm_calls WHERE scope=?", (rid,))
        self.execute("DELETE FROM llm_calls WHERE scope=?", (pid,))
        for table in ("runs", "specs", "plans", "sources"):
            self.execute(f"DELETE FROM {table} WHERE project_id=?", (pid,))
        self.execute("DELETE FROM projects WHERE id=?", (pid,))
