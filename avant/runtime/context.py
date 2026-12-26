"""Run context: what every step function receives. Holds the corpus, index, evidence pack and
results in memory, and writes the summaries, outputs and guardrail log that the browser reads."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ..agents.prompts import GUARDRAIL_BLOCK
from ..config import Settings
from ..data import kg as kgmod
from ..guard.safety import fence
from ..llm import Creds, Gateway


class RunContext:
    def __init__(self, store, settings: Settings, run_id: str, project_id: str, spec: dict[str, Any],
                 creds: Creds, gw: Gateway, sources: list[dict[str, Any]]):
        self.store, self.settings, self.run_id, self.project_id = store, settings, run_id, project_id
        self.spec, self.creds, self.gw, self.sources = spec, creds, gw, sources
        self.questions: list[str] = spec["questions"]
        self.council_plan: dict[str, Any] = spec["council"]
        self.guardrails: dict[str, Any] = spec["guardrails"]
        self.docs: list[dict[str, Any]] = []
        self.chunks: list[dict[str, Any]] = []
        self.index = None
        self.queries: dict[int, list[str]] = {}
        self.evidence: list[dict[str, Any]] = []
        self.frozen = False          # set when the evidence gate closes: nothing can be added after that
        self.refused = 0
        self._by_chunk: dict[str, str] = {}
        self._lock = threading.RLock()
        self.graph = None
        self.kg: dict[str, Any] = {}
        self.themes: list[dict[str, Any]] = []
        self.council: dict[str, Any] = {}
        self.scenarios: dict[str, Any] = {}
        self.report_draft: dict[str, Any] | None = None
        self.checked: dict[str, Any] | None = None
        self.state: dict[str, Any] = {"steps": {}, "outputs": {}, "guardrails": [], "usage": {}}
        self.out_dir = settings.data_dir / "runs" / run_id
        self.out_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ logging
    def log(self, step: str | None, message: str, **data: Any) -> None:
        self.store.add_event(self.run_id, "log", step, {"message": message, **data})

    def guard(self, step: str | None, kind: str, message: str) -> None:
        entry = {"step": step, "kind": kind, "message": message}
        self.state["guardrails"].append(entry)
        self.store.add_event(self.run_id, "guardrail", step, entry)

    # ------------------------------------------------------------------ prompts
    def prompt(self, step: dict[str, Any], key: str) -> tuple[str, str]:
        """System prompt (role + guardrails, not editable) and instructions (editable in the spec)."""
        p = step["prompts"][key]
        system = f"{p['system']}\n\n{GUARDRAIL_BLOCK}"
        return system, p.get("instructions", "")

    # ----------------------------------------------------------------- evidence
    def freeze(self, step: str | None = None) -> None:
        """Close the evidence pack. From here on, agents work with the passages a person has seen."""
        self.frozen = True
        self.state["pack"] = {"frozen": True, "passages": len(self.active_evidence())}
        self.log(step, f"Evidence pack closed with {len(self.active_evidence())} passages.")

    def add_evidence(self, chunk: dict[str, Any], origin: str, question: int | None = None) -> str | None:
        """Returns the passage id, or None if the pack is closed and does not hold this passage."""
        with self._lock:
            return self._add_evidence(chunk, origin, question)

    def _add_evidence(self, chunk: dict[str, Any], origin: str, question: int | None) -> str | None:
        sid = self._by_chunk.get(chunk["id"])
        if sid is None and self.frozen:
            self.refused += 1
            if self.refused <= 20:
                self.guard(None, "not_in_pack", f"{origin} asked for a passage from “{chunk['doc_title']}” that is not in the "
                                                "approved pack. Refused.")
            return None
        if sid is None:
            sid = f"S{len(self.evidence) + 1}"
            self._by_chunk[chunk["id"]] = sid
            self.evidence.append({
                "sid": sid, "chunk_id": chunk["id"], "doc_id": chunk["doc_id"], "doc_title": chunk["doc_title"],
                "url": chunk.get("url", ""), "source_name": chunk.get("source_name", ""), "text": chunk["text"],
                "origin": origin, "questions": [], "excluded": False,
            })
        item = self.evidence_by_sid(sid)
        if question is not None and question not in item["questions"]:
            item["questions"].append(question)
        return sid

    def evidence_by_sid(self, sid: str) -> dict[str, Any]:
        return self.evidence[int(sid[1:]) - 1]

    def active_evidence(self) -> list[dict[str, Any]]:
        return [e for e in self.evidence if not e["excluded"]]

    def sid_for_chunk(self, chunk_id: str) -> str | None:
        sid = self._by_chunk.get(chunk_id)
        if sid and self.evidence_by_sid(sid)["excluded"]:
            return None
        return sid

    def search_pack(self, query: str, top_k: int = 4, max_per_doc: int = 2) -> list[dict[str, Any]]:
        """Search the approved passages only."""
        allowed = {e["chunk_id"] for e in self.active_evidence()}
        if not allowed or not query.strip():
            return []
        hits = self.index.search(query, top_k=top_k, mode="hybrid", max_per_doc=max_per_doc, only=allowed)
        return [self.evidence_by_sid(self._by_chunk[h["id"]]) for h in hits]

    @staticmethod
    def render_evidence(items: list[dict[str, Any]]) -> str:
        """Whole passages. A passage cut in the middle once made the writer report that the source was cut."""
        return "\n\n".join(f"[{e['sid']}] {e['doc_title']}\n{fence(e['text'])}" for e in items)

    # -------------------------------------------------------------------- tools
    def tool(self, name: str, allowed: list[str], origin: str, **args: Any) -> dict[str, Any]:
        """Execute an agent tool call after the whitelist check."""
        if name not in allowed:
            self.guard(None, "tool_blocked", f"{origin} asked for '{name}', which the plan does not permit.")
            return {"error": f"Tool '{name}' is not permitted for you."}
        if name == "search_corpus":
            hits = self.search_pack(args.get("query", ""))
            return {"results": [{"id": e["sid"], "title": e["doc_title"], "text": e["text"]} for e in hits]}
        if name == "read_source":
            sid = args.get("source_id", "")
            if not sid.startswith("S") or not sid[1:].isdigit() or int(sid[1:]) > len(self.evidence):
                return {"error": "unknown source id"}
            e = self.evidence_by_sid(sid)
            return {"id": sid, "title": e["doc_title"], "text": e["text"]} if not e["excluded"] else {"error": "excluded"}
        if name == "kg_neighbors":
            return kgmod.neighbors(self.kg, args.get("entity", "")) if self.kg else {"error": "no graph"}
        return {"error": "unknown tool"}

    # -------------------------------------------------------------- checkpoints
    KEEP = ("docs", "queries", "evidence", "frozen", "refused", "kg", "themes", "council", "scenarios", "report_draft", "checked")

    def checkpoint(self) -> None:
        """Written after every step, so that a restart loses at most the step that was running."""
        data = {k: getattr(self, k) for k in self.KEEP}
        data["by_chunk"] = self._by_chunk
        data["usage"] = self.gw.usage()
        tmp = self.out_dir / "checkpoint.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(self.out_dir / "checkpoint.json")

    def restore(self) -> bool:
        path = self.out_dir / "checkpoint.json"
        if not path.is_file():
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        for k in self.KEEP:
            setattr(self, k, data[k])
        self.queries = {int(k): v for k, v in data["queries"].items()}
        self._by_chunk = data["by_chunk"]
        self.gw.calls, self.gw.tokens_in, self.gw.tokens_out = (data["usage"][k] for k in ("calls", "tokens_in", "tokens_out"))
        return True

    # ----------------------------------------------------------------- outputs
    def write(self, name: str, content: str | bytes) -> Path:
        path = self.out_dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path
