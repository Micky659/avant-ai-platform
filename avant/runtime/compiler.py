"""The orchestrator's compiler: turns an approved plan into an executable run spec.

Each step is bound to a prewritten function, its prompt templates are rendered for the roles that
run it, its tools are bound from the whitelist, and the run budget is fixed. The spec is what the
user inspects (and may edit: agent instructions only) before pressing Run.
"""

from __future__ import annotations

import time
from typing import Any

from ..agents.prompts import GUARDRAIL_BLOCK, TEMPLATES
from ..catalog import PROTOCOLS, STEP_KINDS, TOOLS, estimate_calls
from ..schemas import Plan


def _prompt(key: str, **fmt: str) -> dict[str, str]:
    t = TEMPLATES[key]
    system = t["system"]
    for k, v in fmt.items():
        system = system.replace("{" + k + "}", v)
    return {"template": key, "role": t["role"], "system": system, "instructions": t.get("instructions", ""),
            "guardrails": GUARDRAIL_BLOCK}


def step_prompts(step: dict[str, Any], plan: Plan) -> dict[str, dict[str, str]]:
    kind = step["kind"]
    c = plan.council
    out: dict[str, dict[str, str]] = {}
    if kind == "queries":
        out["queries"] = _prompt("queries")
    elif kind == "kg_build" and step.get("method") in ("llm_relations", "hybrid"):
        out["relations"] = _prompt("relations")
    elif kind == "themes":
        out["themes"] = _prompt("themes")
    elif kind == "council_positions":
        for r in c.roles:
            out[f"role:{r.id}"] = _prompt("council_role", role_name=r.name, perspective=r.perspective,
                                          interests=", ".join(r.interests) or "not stated")
    elif kind == "council_rounds":
        key = "council_delphi" if c.protocol == "delphi" else "council_rebuttal"
        for r in c.roles:
            out[f"role:{r.id}"] = _prompt(key, role_name=r.name, perspective=r.perspective)
    elif kind == "council_synthesis":
        chair = _prompt("chair")
        chair["instructions"] += " " + c.chair_brief
        out["chair"] = chair
    elif kind == "scenarios":
        out["drivers"] = _prompt("drivers")
        out["scenarios"] = _prompt("scenarios")
        out["wildcard"] = _prompt("wildcard")
    elif kind == "verify" and step.get("method") == "checker":
        out["repair"] = _prompt("repair")
    elif kind == "report":
        out["report"] = _prompt("report", audience=plan.audience)
    return out


def compile_plan(plan: Plan, creds_label: str) -> dict[str, Any]:
    plan_like = plan.model_dump()
    plan_like["_params"] = {s.kind: s.params for s in plan.steps}
    plan_like["_methods"] = {s.kind: s.method for s in plan.steps}
    steps = []
    for s in plan.steps:
        spec = STEP_KINDS[s.kind]
        d = s.model_dump()
        method_info = spec.get("methods", {}).get(s.method or "", {})
        d.update(
            function=f"avant.runtime.{spec['function']}",
            category=spec["category"],
            method_label=method_info.get("label", ""),
            tool_bindings=[{"name": t, **TOOLS[t]} for t in s.tools],
            prompts=step_prompts(d, plan),
            calls_estimate=estimate_calls(s.kind, plan_like),
        )
        steps.append(d)
    council = plan.council.model_dump()
    if plan.council.enabled:
        council["protocol_info"] = PROTOCOLS[plan.council.protocol]
    return {
        "plan_id": plan.id,
        "project_id": plan.project_id,
        "plan_version": plan.version,
        "title": plan.title,
        "objective": plan.objective,
        "audience": plan.audience,
        "questions": plan.questions,
        "modules": plan.modules,
        "council": council,
        "guardrails": plan.guardrails.model_dump(),
        "budget": {"max_llm_calls": plan.guardrails.max_llm_calls, "max_minutes": plan.guardrails.max_minutes,
                   "max_tokens": plan.guardrails.max_tokens,
                   "estimated_calls": plan.estimates.llm_calls},
        "model": creds_label,
        "steps": steps,
        "compiled_at": time.time(),
        "edits": [],
    }


def apply_prompt_edits(spec: dict[str, Any], edits: list[dict[str, str]]) -> dict[str, Any]:
    """Only agent instructions are editable; the guardrail block and system role stay as compiled."""
    by_id = {s["id"]: s for s in spec["steps"]}
    for e in edits:
        step = by_id.get(e.get("step", ""))
        if not step or e.get("prompt") not in step["prompts"]:
            continue
        text = str(e.get("instructions", ""))[:4000]
        step["prompts"][e["prompt"]]["instructions"] = text
        spec["edits"].append({"step": step["id"], "prompt": e["prompt"], "at": time.time()})
    return spec
