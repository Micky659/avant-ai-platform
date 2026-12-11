"""Run engine: executes a compiled spec step by step in a background thread, pauses at human gates,
enforces the budget, and records statuses, summaries, outputs and the guardrail log."""

from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import Settings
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

    def start(self, spec: dict[str, Any], creds: Creds, sources: list[dict[str, Any]]) -> str:
        state = {"steps": {s["id"]: {"status": "pending"} for s in spec["steps"]}, "outputs": {}, "guardrails": [],
                 "usage": {}, "model": creds.label(), "simulated": creds.simulated}
        rid = self.store.create_run(spec["id"], spec["project_id"], state)
        deadline = time.time() + 60 * int(spec["budget"]["max_minutes"])
        gw = Gateway(creds, self.store, scope=rid, max_calls=int(spec["budget"]["max_llm_calls"]), deadline=deadline,
                     on_call=lambda c: self.store.add_event(rid, "llm_call", None, c))
        ctx = RunContext(self.store, self.settings, rid, spec["project_id"], spec, creds, gw, sources)
        ctx.state.update(state)
        handle = Handle(ctx=ctx)
        handle.thread = threading.Thread(target=self._run, args=(rid, handle), daemon=True, name=f"run-{rid}")
        self.handles[rid] = handle
        handle.thread.start()
        return rid

    # ------------------------------------------------------------------ control
    def decide(self, rid: str, step_id: str, approve: bool, comment: str = "", edits: dict | None = None) -> None:
        h = self.handles.get(rid)
        if not h or not h.ctx or h.ctx.state.get("awaiting") != step_id:
            raise ValueError("This run is not waiting at that gate.")
        h.decision = {"approve": approve, "comment": comment[:2000], "edits": edits or {}}
        h.gate.set()

    def cancel(self, rid: str) -> None:
        h = self.handles.get(rid)
        if h:
            h.cancelled = True
            h.decision = {"approve": False, "comment": "cancelled"}
            h.gate.set()

    # ------------------------------------------------------------------ worker
    def _save(self, rid: str, status: str, ctx: RunContext) -> None:
        ctx.state["usage"] = ctx.gw.usage()
        self.store.update_run(rid, status, ctx.state)

    def _run(self, rid: str, h: Handle) -> None:
        ctx = h.ctx
        assert ctx is not None
        spec = ctx.spec
        status = "running"
        self._save(rid, status, ctx)
        self.store.add_event(rid, "run_started", None, {"model": ctx.creds.label()})
        try:
            for step in spec["steps"]:
                if h.cancelled:
                    status = "cancelled"
                    break
                sid = step["id"]
                ctx.state["steps"][sid] = {"status": "running", "started": time.time()}
                self._save(rid, status, ctx)
                self.store.add_event(rid, "step_started", sid, {"title": step["title"]})
                t0 = time.time()
                summary = FUNCTIONS[step["kind"]](ctx, step)
                ctx.state["steps"][sid] = {"status": "done", "summary": summary, "seconds": round(time.time() - t0, 2),
                                           "calls": ctx.gw.calls}
                self.store.add_event(rid, "step_done", sid, {"summary": summary})
                if step.get("gate"):
                    if not self._gate(rid, h, ctx, step):
                        status = "cancelled" if h.cancelled else "rejected"
                        break
            else:
                status = "done"
        except BudgetExceeded as exc:
            status = "failed"
            self._fail(ctx, exc, "budget")
        except Refused as exc:
            status = "failed"
            self._fail(ctx, exc, "refusal")
        except LLMError as exc:
            status = "failed"
            self._fail(ctx, exc, "model")
        except Exception as exc:  # report any step failure on the step, keep the server alive
            status = "failed"
            self._fail(ctx, exc, "error", traceback.format_exc(limit=4))
        ctx.state.pop("awaiting", None)
        ctx.state["finished"] = time.time()
        self._save(rid, status, ctx)
        self.store.add_event(rid, "run_finished", None, {"status": status, "usage": ctx.gw.usage()})
        h.ctx = None  # release corpus memory; outputs are persisted

    def _fail(self, ctx: RunContext, exc: Exception, kind: str, tb: str = "") -> None:
        running = next((k for k, v in ctx.state["steps"].items() if v.get("status") == "running"), None)
        if running:
            ctx.state["steps"][running].update(status="failed", error=str(exc))
        ctx.state["error"] = {"kind": kind, "message": str(exc), "step": running}
        if kind in ("budget", "refusal"):
            ctx.guard(running, kind, str(exc))
        self.store.add_event(ctx.run_id, "error", running, {"kind": kind, "message": str(exc), "trace": tb[-1500:]})

    def _gate(self, rid: str, h: Handle, ctx: RunContext, step: dict[str, Any]) -> bool:
        sid = step["id"]
        ctx.state["steps"][sid]["status"] = "awaiting_approval"
        ctx.state["awaiting"] = sid
        if step["kind"] == "retrieve":
            ctx.state["outputs"]["evidence"] = ctx.evidence
        self._save(rid, "awaiting_approval", ctx)
        self.store.add_event(rid, "gate_opened", sid, {"title": step["title"]})
        h.gate.clear()
        h.gate.wait(timeout=6 * 3600)
        decision = h.decision or {"approve": False, "comment": "gate timed out"}
        h.decision = {}
        ctx.state.pop("awaiting", None)
        edits = decision.get("edits") or {}
        if decision["approve"] and step["kind"] == "retrieve":
            excluded = set(edits.get("exclude", []))
            for e in ctx.evidence:
                e["excluded"] = e["sid"] in excluded
            if excluded:
                ctx.guard(sid, "human_edit", f"Reviewer excluded {len(excluded)} passage(s) from the evidence pack.")
            ctx.state["outputs"]["evidence"] = ctx.evidence
        ctx.state["steps"][sid]["status"] = "done" if decision["approve"] else "rejected"
        ctx.state["steps"][sid]["gate"] = {"approved": decision["approve"], "comment": decision.get("comment", ""),
                                           "at": time.time()}
        self.store.add_event(rid, "gate_closed", sid, {"approved": decision["approve"],
                                                       "comment": decision.get("comment", "")})
        self._save(rid, "running", ctx)
        return bool(decision["approve"])
