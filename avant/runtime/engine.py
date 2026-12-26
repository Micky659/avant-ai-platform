"""Run engine: executes a compiled spec step by step in a background thread.

It pauses at the gates and records who decided what. After every step it writes a checkpoint, so a run that was
interrupted by a restart continues where it stopped, and a gate can still be approved days later. Keys are never
stored, so whoever resumes a run supplies one again.
"""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings
from ..guard.safety import redact
from ..llm import BudgetExceeded, Creds, Gateway, LLMError, Refused
from . import council, steps
from .context import RunContext

FUNCTIONS: dict[str, Callable[[RunContext, dict[str, Any]], dict[str, Any]]] = {
    "ingest": steps.ingest, "clean": steps.clean, "chunk": steps.chunk, "index": steps.index,
    "queries": steps.queries, "retrieve": steps.retrieve, "kg_build": steps.kg_build,
    "kg_analyze": steps.kg_analyze, "themes": steps.themes, "council_positions": council.positions,
    "council_rounds": council.rounds, "council_synthesis": council.synthesis, "scenarios": steps.scenarios,
    "report": steps.report, "verify": steps.verify, "render": steps.render,
}
HELD_IN_MEMORY = ("chunk", "index")   # cheap to build again, so they are repeated after a restart
WAIT_SECONDS = 6 * 3600               # after that the thread ends; the gate stays open and the run can be resumed


@dataclass
class Handle:
    thread: threading.Thread | None = None
    gate: threading.Event = field(default_factory=threading.Event)
    decision: dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False
    ctx: RunContext | None = None


class RunManager:
    def __init__(self, store, settings: Settings):
        self.store, self.settings = store, settings
        self.handles: dict[str, Handle] = {}
        self._lock = threading.Lock()

    def _context(self, rid: str, spec: dict[str, Any], creds: Creds, sources: list[dict[str, Any]]) -> RunContext:
        b = spec["budget"]
        gw = Gateway(creds, self.store, scope=rid, max_calls=int(b["max_llm_calls"]), max_tokens=int(b.get("max_tokens", 0)),
                     deadline=time.time() + 60 * int(b["max_minutes"]),
                     on_call=lambda c: self.store.add_event(rid, "llm_call", None, c))
        return RunContext(self.store, self.settings, rid, spec["project_id"], spec, creds, gw, sources)

    def _launch(self, rid: str, ctx: RunContext, decision: dict[str, Any] | None = None) -> None:
        handle = Handle(ctx=ctx, decision=decision or {})
        handle.thread = threading.Thread(target=self._run, args=(rid, handle), daemon=True, name=f"run-{rid}")
        self.handles[rid] = handle
        handle.thread.start()

    def start(self, spec: dict[str, Any], creds: Creds, sources: list[dict[str, Any]]) -> str:
        state = {"steps": {s["id"]: {"status": "pending"} for s in spec["steps"]}, "outputs": {}, "guardrails": [],
                 "usage": {}, "model": creds.label(), "simulated": creds.simulated}
        rid = self.store.create_run(spec["id"], spec["project_id"], state)
        ctx = self._context(rid, spec, creds, sources)
        ctx.state.update(state)
        self._launch(rid, ctx)
        return rid

    # ------------------------------------------------------------------ control
    def live(self, rid: str) -> bool:
        h = self.handles.get(rid)
        return bool(h and h.thread and h.thread.is_alive())

    def resume(self, rid: str, spec: dict[str, Any], creds: Creds, sources: list[dict[str, Any]],
               decision: dict[str, Any] | None = None) -> None:
        """Continue an interrupted run, or a gate that outlived the process, from its checkpoint."""
        with self._lock:
            if self.live(rid):
                raise ValueError("This run is still working.")
            row = self.store.run(rid)
            if not row or row["status"] not in ("interrupted", "awaiting_approval"):
                raise ValueError("This run cannot be continued.")
            ctx = self._context(rid, spec, creds, sources)
            ctx.state.update(row["state"])
            if any(s.get("status") == "done" for s in ctx.state["steps"].values()) and not ctx.restore():
                raise ValueError("The saved state of this run is gone. Start it again.")
            if creds.simulated != bool(ctx.state.get("simulated")):
                raise ValueError("This run was started " + ("in simulation mode." if ctx.state.get("simulated") else
                                                             "with a model. Add your key to continue it."))
            ctx.state.setdefault("resumed", []).append({"at": time.time(), "model": creds.label()})
            self.store.add_event(rid, "run_resumed", None, {"model": creds.label()})
            self.store.set_run_status(rid, "running")
            self._launch(rid, ctx, decision)

    def decide(self, rid: str, step_id: str, decision: dict[str, Any]) -> bool:
        """Returns False if the run is waiting but no longer in memory: the caller then resumes it."""
        h = self.handles.get(rid)
        if self.live(rid) and h and h.ctx:
            if h.ctx.state.get("awaiting") != step_id:
                raise ValueError("This run is not waiting at that gate.")
            h.decision = decision
            self.store.set_run_status(rid, "running")  # a second click finds the gate closed
            h.ctx.state.pop("awaiting", None)
            h.gate.set()
            return True
        row = self.store.run(rid)
        if not row or row["status"] != "awaiting_approval" or row["state"].get("awaiting") != step_id:
            raise ValueError("This run is not waiting at that gate.")
        return False

    def cancel(self, rid: str) -> None:
        h = self.handles.get(rid)
        if h and self.live(rid):
            h.cancelled = True
            h.decision = {"approve": False, "comment": "cancelled"}
            h.gate.set()
            return
        row = self.store.run(rid)
        if row and row["status"] in ("interrupted", "awaiting_approval"):
            row["state"].pop("awaiting", None)
            self.store.update_run(rid, "cancelled", row["state"])

    # ------------------------------------------------------------------ worker
    def _save(self, rid: str, status: str, ctx: RunContext) -> None:
        ctx.state["usage"] = ctx.gw.usage()
        self.store.update_run(rid, status, ctx.state)

    def _steps(self, rid: str, h: Handle, ctx: RunContext) -> str:
        for step in ctx.spec["steps"]:
            if h.cancelled:
                return "cancelled"
            sid, old = step["id"], ctx.state["steps"].get(step["id"], {})
            waiting = old.get("status") == "awaiting_approval"
            if old.get("status") == "done" or waiting:
                if step["kind"] in HELD_IN_MEMORY:
                    FUNCTIONS[step["kind"]](ctx, step)
                if step["kind"] == "kg_build" and ctx.state["steps"].get("kg_analyze", {}).get("status") != "done":
                    FUNCTIONS["kg_build"](ctx, step)  # the graph object itself is not saved
            else:
                ctx.state["steps"][sid] = {"status": "running", "started": time.time()}
                self._save(rid, "running", ctx)
                self.store.add_event(rid, "step_started", sid, {"title": step["title"]})
                t0 = time.time()
                summary = FUNCTIONS[step["kind"]](ctx, step)
                ctx.state["steps"][sid] = {"status": "done", "summary": summary, "seconds": round(time.time() - t0, 2),
                                           "calls": ctx.gw.calls}
                self.store.add_event(rid, "step_done", sid, {"summary": summary})
                ctx.checkpoint()
            if step.get("gate") and (waiting or not ctx.state["steps"][sid].get("gate")):
                verdict = self._gate(rid, h, ctx, step)
                if verdict != "approved":
                    return "cancelled" if h.cancelled else verdict
            if step["kind"] == "retrieve" and not ctx.frozen:
                ctx.freeze(sid)
                ctx.checkpoint()
        return "done"

    def _run(self, rid: str, h: Handle) -> None:
        ctx = h.ctx
        assert ctx is not None
        self._save(rid, "running", ctx)
        self.store.add_event(rid, "run_started", None, {"model": ctx.creds.label()})
        try:
            status = self._steps(rid, h, ctx)
        except BudgetExceeded as exc:
            status = self._fail(ctx, exc, "budget")
        except Refused as exc:
            status = self._fail(ctx, exc, "refusal")
        except LLMError as exc:
            status = self._fail(ctx, exc, "model")
        except Exception as exc:  # report any step failure on the step, keep the server alive
            status = self._fail(ctx, exc, "error", traceback.format_exc(limit=4))
        if status == "parked":
            h.ctx = None
            return
        ctx.state.pop("awaiting", None)
        ctx.state["finished"] = time.time()
        self.store.add_event(rid, "run_finished", None, {"status": status, "usage": ctx.gw.usage()})
        try:
            steps.finish(ctx, status)
        except OSError as exc:
            self.store.add_event(rid, "error", None, {"kind": "error", "message": f"Could not write the trace: {exc}"})
        self._save(rid, status, ctx)
        h.ctx = None  # release corpus memory; outputs are persisted

    def _fail(self, ctx: RunContext, exc: Exception, kind: str, tb: str = "") -> str:
        running = next((k for k, v in ctx.state["steps"].items() if v.get("status") == "running"), None)
        message = redact(str(exc))
        if running:
            ctx.state["steps"][running].update(status="failed", error=message)
        ctx.state["error"] = {"kind": kind, "message": message, "step": running}
        if kind in ("budget", "refusal"):
            ctx.guard(running, kind, message)
        self.store.add_event(ctx.run_id, "error", running, {"kind": kind, "message": message, "trace": redact(tb[-1500:])})
        return "failed"

    def _gate(self, rid: str, h: Handle, ctx: RunContext, step: dict[str, Any]) -> str:
        """approved | rejected | parked"""
        sid = step["id"]
        ctx.state["steps"][sid]["status"] = "awaiting_approval"
        ctx.state["awaiting"] = sid
        if step["kind"] == "retrieve":
            ctx.state["outputs"]["evidence"] = ctx.evidence
        self._save(rid, "awaiting_approval", ctx)
        t0 = time.time()
        if not h.decision:
            self.store.add_event(rid, "gate_opened", sid, {"title": step["title"]})
            h.gate.clear()
            if not h.gate.wait(timeout=WAIT_SECONDS):
                return "parked"
        ctx.gw.pause(time.time() - t0)
        decision, h.decision = h.decision, {}
        ctx.state.pop("awaiting", None)
        approved = bool(decision["approve"])
        if approved and step["kind"] == "retrieve":
            excluded = set(decision.get("exclude", []))
            for e in ctx.evidence:
                e["excluded"] = e["sid"] in excluded
            if excluded:
                ctx.guard(sid, "human_edit", f"A person took {len(excluded)} {'passage' if len(excluded) == 1 else 'passages'} out of the evidence pack.")
            ctx.state["outputs"]["evidence"] = ctx.evidence
        record = {"approved": approved, "comment": decision.get("comment", "")[:2000], "name": decision.get("name", "")[:120],
                  "role": decision.get("role", "")[:120], "identity": decision.get("identity", "typed, not verified"),
                  "read": decision.get("read", "")[:400], "at": time.time()}
        ctx.state["steps"][sid]["status"] = "done" if approved else "rejected"
        ctx.state["steps"][sid]["gate"] = record
        self.store.add_event(rid, "gate_closed", sid, record)
        ctx.checkpoint()
        self._save(rid, "running", ctx)
        return "approved" if approved else "rejected"
