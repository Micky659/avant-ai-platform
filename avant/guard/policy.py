"""Deterministic plan policy. Runs after the planner, after every user edit and before compilation.

It repairs what it safely can (missing guardrail steps, tools a step may not use, out-of-range
parameters, broken dependencies) and reports what it changed; it refuses plans that cannot run.
An LLM can propose a plan; only this code decides whether it is admissible.
"""

from __future__ import annotations

from typing import Any

from ..catalog import PROTOCOLS, STEP_KINDS, TOOLS, estimate_calls
from ..config import Limits
from ..schemas import CouncilRole, Estimates, Plan, PolicyNote
from .safety import use_warnings

REQUIRED = ["ingest", "clean", "chunk", "index", "retrieve", "report", "verify", "render"]
MODULE_STEPS = {
    "knowledge_graph": ["kg_build", "kg_analyze", "themes"],
    "council": ["council_positions", "council_rounds", "council_synthesis"],
    "scenarios": ["scenarios"],
}
ORDER = ["ingest", "clean", "chunk", "index", "queries", "retrieve", "kg_build", "kg_analyze", "themes",
         "council_positions", "council_rounds", "council_synthesis", "scenarios", "report", "verify", "render"]


def _clamp(spec: dict[str, Any], value: Any) -> tuple[Any, bool]:
    t = spec["type"]
    try:
        if t == "int":
            v = int(value)
        elif t == "float":
            v = float(value)
        elif t == "enum":
            return (value, False) if value in spec["options"] else (spec["default"], True)
        else:
            return value, False
    except (TypeError, ValueError):
        return spec["default"], True
    lo, hi = spec.get("min"), spec.get("max")
    c = min(max(v, lo), hi) if lo is not None and hi is not None else v
    return c, c != v


class PolicyError(ValueError):
    pass


def default_roles() -> list[CouncilRole]:
    names = [("Budget holder", "Pays for it and answers for the spending", ["cost", "risk"]),
             ("People affected", "Live with the result every day", ["fairness", "access"]),
             ("Operator", "Has to make it work", ["workload", "feasibility"]),
             ("Regulator", "Checks that it is lawful", ["legal basis", "safety"])]
    return [CouncilRole(id=f"role{i + 1}", name=n, perspective=p, interests=x) for i, (n, p, x) in enumerate(names)]


def enforce(plan: Plan, limits: Limits, corpus_chunks: int = 0) -> Plan:
    notes: list[PolicyNote] = []

    def note(level: str, msg: str, step: str | None = None, fixed: bool = False) -> None:
        notes.append(PolicyNote(level=level, message=msg, step=step, fixed=fixed))

    # modules: scenarios need themes, which need the graph
    plan.modules["evidence"] = True
    if plan.modules.get("scenarios") and not plan.modules.get("knowledge_graph"):
        plan.modules["knowledge_graph"] = True
        note("warning", "Scenarios derive drivers from graph themes, so the knowledge graph was switched on.", fixed=True)

    # steps: unknown kinds out, module steps in or out, required steps present
    known = [s for s in plan.steps if s.kind in STEP_KINDS]
    for s in plan.steps:
        if s.kind not in STEP_KINDS:
            note("warning", f"Removed unknown step kind '{s.kind}'.", s.id, True)
    by_kind = {s.kind: s for s in known}
    wanted = set(REQUIRED)
    if "queries" in by_kind:  # optional: without it, retrieval searches with the questions themselves
        wanted.add("queries")
    for mod, kinds in MODULE_STEPS.items():
        if plan.modules.get(mod):
            wanted |= set(kinds)
    if plan.modules.get("council") and plan.council.protocol == "independent_chair":
        wanted.discard("council_rounds")
    steps = []
    from ..agents.planner import make_step  # local import: planner imports policy

    for kind in ORDER:
        if kind in wanted:
            if kind in by_kind:
                steps.append(by_kind[kind])
            else:
                steps.append(make_step(kind, plan))
                if kind in REQUIRED or kind in sum(MODULE_STEPS.values(), []):
                    note("info", f"Added required step '{STEP_KINDS[kind]['title']}'.", kind, True)
        elif kind in by_kind:
            why = ("the chosen council protocol has no deliberation rounds" if kind == "council_rounds"
                   and plan.modules.get("council") else "its module is off")
            note("info", f"Removed '{STEP_KINDS[kind]['title']}' because {why}.", kind, True)
    ids = [s.id for s in steps]

    # dependencies: the canonical chain, plus whatever valid extra links the user added
    for i, s in enumerate(steps):
        valid = [d for d in s.depends_on if d in ids and ids.index(d) < i]
        if not valid and i > 0:
            valid = [ids[i - 1]]
        if set(valid) != set(s.depends_on):
            s.depends_on = valid

    # per-step checks
    for s in steps:
        spec = STEP_KINDS[s.kind]
        s.title = s.title or spec["title"]
        s.description = s.description or spec["description"]
        allowed = set(spec.get("tools", []))
        bad = [t for t in s.tools if t not in TOOLS or (t not in allowed and plan.guardrails.tool_whitelist_enforced)]
        if bad:
            s.tools = [t for t in s.tools if t not in bad]
            note("warning", f"Tools {', '.join(bad)} are not permitted for this step and were removed.", s.id, True)
        methods = spec.get("methods")
        if methods:
            if s.method not in methods:
                if s.method:
                    note("warning", f"Unknown method '{s.method}', using '{spec['default_method']}'.", s.id, True)
                s.method = spec["default_method"]
        else:
            s.method = None
        for p in spec.get("params", []):
            if p["name"] not in s.params:
                s.params[p["name"]] = p["default"]
                continue
            v, changed = _clamp(p, s.params[p["name"]])
            if changed:
                note("warning", f"{p['label']} set to {v} (allowed {p.get('min')}–{p.get('max')}).", s.id, True)
            s.params[p["name"]] = v
        s.params = {k: v for k, v in s.params.items() if any(p["name"] == k for p in spec.get("params", []))}

    # council
    c = plan.council
    c.enabled = bool(plan.modules.get("council"))
    if c.enabled:
        note("warning", "The council simulates critics. It consults nobody, and it has not been shown to beat one plain prompt. "
             "Its objections stay out of the report.")
        if not c.roles:
            c.roles = default_roles()
            note("info", "Standard roles were added to the council.", fixed=True)
        if not c.options:
            c.options = ["The proposal as described", "Keep things as they are"]
            note("info", "Two standard options were added. Replace them with yours.", fixed=True)
        c.motion = c.motion or plan.objective[:200]
        if c.protocol == "mamca":
            c.protocol = "independent_chair"
            note("info", "Weighted scoring by simulated roles was removed. To score options, use Options with real people.", fixed=True)
        if c.protocol not in PROTOCOLS:
            note("warning", "Unknown council protocol, using independent positions.", fixed=True)
            c.protocol = "independent_chair"
        if len(c.roles) < 2:
            raise PolicyError("A council needs at least two roles.")
        if len(c.roles) > limits.max_council_roles:
            c.roles = c.roles[: limits.max_council_roles]
            note("warning", f"Council limited to {limits.max_council_roles} roles.", fixed=True)
        c.options = [o.strip() for o in c.options if o.strip()][: limits.max_council_options]
        if not c.options:
            raise PolicyError("The council needs at least one option to assess.")
        default_rounds = PROTOCOLS[c.protocol]["rounds"]
        if c.protocol == "independent_chair":
            c.rounds = 1
        else:
            c.rounds = min(max(c.rounds or default_rounds, 2), limits.max_council_rounds)
        ids_seen = set()
        for i, r in enumerate(c.roles):
            r.id = r.id or f"role{i + 1}"
            if r.id in ids_seen:
                r.id = f"{r.id}_{i}"
            ids_seen.add(r.id)
            r.tools = [t for t in r.tools if t in ("search_corpus", "read_source", "kg_neighbors")] or ["search_corpus"]
            if "kg_neighbors" in r.tools and not plan.modules.get("knowledge_graph"):
                r.tools.remove("kg_neighbors")
                note("info", f"{r.name}: graph lookup removed because the knowledge graph is off.", fixed=True)

    # questions
    plan.questions = [q for q in plan.questions if q.strip()][: limits.max_questions]
    if not plan.questions:
        raise PolicyError("The plan needs at least one research question.")

    # guardrails and gates
    g = plan.guardrails
    if g.citation_policy == "off":
        note("warning", "The citation check is off. Sentences in the report will not be compared with their passages.")
    g.max_llm_calls = min(max(g.max_llm_calls, 10), limits.max_llm_calls_per_run)
    g.max_minutes = min(max(g.max_minutes, 2), limits.max_run_minutes)
    verify = next(s for s in steps if s.kind == "verify")
    g.max_tokens = min(max(g.max_tokens, 20_000), limits.max_tokens_per_run)
    retrieve = next(s for s in steps if s.kind == "retrieve")
    retrieve.gate, verify.gate = g.evidence_gate, g.release_gate
    if not g.evidence_gate or not g.release_gate:
        which = "No person approves" + (" the evidence or the report" if not g.evidence_gate and not g.release_gate else
                                        " the evidence" if not g.evidence_gate else " the report")
        note("warning", f"{which}. Every page of the output will say so.")
    for msg in use_warnings(plan.objective):
        note("warning", msg)

    plan.steps = steps
    plan_like = plan.model_dump()
    plan_like["_params"] = {s.kind: s.params for s in steps}
    plan_like["_methods"] = {s.kind: s.method for s in steps}
    calls = sum(estimate_calls(s.kind, plan_like) for s in steps) + 2
    if calls > g.max_llm_calls:
        note("warning", f"Estimated {calls} model calls exceed the budget of {g.max_llm_calls}; the run will stop "
             "at the budget. Lower roles, rounds or tool calls, or raise the budget.")
    plan.estimates = Estimates(llm_calls=calls, minutes=round(0.3 + calls * 0.12, 1), chunks=corpus_chunks)
    plan.policy = notes
    return plan
