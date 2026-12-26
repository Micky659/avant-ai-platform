"""Simulated objections: what might critics say about each option?

Nobody is consulted here. Each role reads the approved evidence and writes down where it would push back. The result is
a list of at most eight objections with the passages they touch on, so that a person can prepare answers or ask real
people. There are no votes, no agreement figures and no verdicts, because counting invented opinions produces a number
that means nothing. The step is off by default until it beats a single prompt in a test fixed in advance
(prereg/council_v1.md).
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..data.text import shorten
from ..schemas import Objections, RolePosition, ToolCall
from .context import RunContext

NOTICE = "Simulated by software. Nobody was consulted."
MAX_OBJECTIONS = 8


def _option_block(ctx: RunContext) -> str:
    c = ctx.council_plan
    return "\n".join([f"QUESTION: {c['motion']}", "OPTIONS:"] + [f"- {o}" for o in c["options"]])


def _seed_evidence(ctx: RunContext, role: dict[str, Any]) -> list[str]:
    """Passages from the approved pack only. The pack was closed when a person approved it."""
    c = ctx.council_plan
    sids: list[str] = []
    for q in [c["motion"]] + [f"{o} {' '.join(role['interests'][:3])}" for o in c["options"][:4]]:
        for e in ctx.search_pack(q, top_k=2, max_per_doc=1):
            if e["sid"] not in sids:
                sids.append(e["sid"])
    return sids[:8]


def _research(ctx: RunContext, step: dict[str, Any], role: dict[str, Any], sids: list[str], log: list[dict]) -> None:
    turns = int(step["params"].get("tool_turns", 2))
    if turns == 0 or not role["tools"]:
        return
    system, _ = ctx.prompt(step, f"role:{role['id']}")
    tool_text = {
        "search_corpus": "search_corpus(query): find more passages in the approved evidence pack",
        "read_source": "read_source(source_id): read one passage in full",
        "kg_neighbors": "kg_neighbors(entity): an entity's neighbours in the knowledge graph",
    }
    for turn in range(turns):
        user = (f"{_option_block(ctx)}\n\nYou may look things up before you answer. Your tools:\n"
                + "\n".join(f"- {tool_text[t]}" for t in role["tools"])
                + f"\n\nEvidence you already have:\n{ctx.render_evidence([ctx.evidence_by_sid(s) for s in sids])}"
                + "\n\nChoose one action: a tool call, or `final` if you have enough evidence.")
        call = ctx.gw.structured("council_tool", system, user, ToolCall, model_class="fast",
                                 context={"role": role, "turn": turn, "tools": role["tools"],
                                          "options": ctx.council_plan["options"], "found": sids})
        if call.action == "final":
            log.append({"role": role["name"], "action": "final", "note": call.note})
            break
        args = {"query": call.query, "source_id": call.source_id, "entity": call.entity}
        result = ctx.tool(call.action, role["tools"], role["name"], **args)
        log.append({"role": role["name"], "action": call.action, "args": {k: v for k, v in args.items() if v},
                    "result": shorten(json.dumps(result, ensure_ascii=False), 300)})
        for r in result.get("results", []):
            if r["id"] not in sids:
                sids.append(r["id"])


def _position(ctx: RunContext, step: dict[str, Any], role: dict[str, Any], sids: list[str], key: str,
              task: str, extra: str = "", previous: dict | None = None, peers: Any = None) -> RolePosition:
    system, instructions = ctx.prompt(step, key)
    evidence = [ctx.evidence_by_sid(s) for s in sids if not ctx.evidence_by_sid(s)["excluded"]]
    user = (f"{instructions}\n\n{_option_block(ctx)}\n\n{extra}\n\nYOUR EVIDENCE:\n{ctx.render_evidence(evidence)}"
            "\n\nAssess every option exactly as named.")
    pos = ctx.gw.structured(task, system, user, RolePosition, model_class=role.get("model_class", "balanced"),
                            context={"role": role, "options": ctx.council_plan["options"],
                                     "evidence": [{"sid": e["sid"], "text": e["text"]} for e in evidence],
                                     "previous": previous, "peers": peers})
    names = {o.lower(): o for o in ctx.council_plan["options"]}
    kept = []
    for a in pos.assessments:
        match = names.get(a.option.lower()) or next((o for k, o in names.items() if k[:25] in a.option.lower()), None)
        if match:
            a.option = match
            kept.append(a)
    missing = [o for o in ctx.council_plan["options"] if o not in {a.option for a in kept}]
    if missing:
        ctx.guard(step["id"], "incomplete", f"{role['name']} said nothing about: {', '.join(missing)}.")
    pos.assessments = kept
    return pos


def _as_dict(pos: RolePosition, role: dict[str, Any], sids: list[str]) -> dict[str, Any]:
    return {**pos.model_dump(), "role": role["name"], "role_id": role["id"], "evidence": sids}


def positions(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    roles = ctx.council_plan["roles"]
    tool_log: list[dict[str, Any]] = []

    def run(role: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sids = _seed_evidence(ctx, role)
        _research(ctx, step, role, sids, tool_log)
        pos = _position(ctx, step, role, sids, f"role:{role['id']}", "council_position")
        return role["id"], _as_dict(pos, role, sids)

    with ThreadPoolExecutor(max_workers=min(4, len(roles))) as pool:
        results = dict(pool.map(run, roles))
    ordered = {r["id"]: results[r["id"]] for r in roles}
    ctx.council = {"notice": NOTICE, "protocol": ctx.council_plan["protocol"], "motion": ctx.council_plan["motion"],
                   "options": ctx.council_plan["options"], "roles": roles, "rounds": [ordered], "tool_log": tool_log,
                   "changes": [], "objections": []}
    ctx.state["outputs"]["council"] = ctx.council
    return {"roles": len(ordered), "lookups": len([t for t in tool_log if t["action"] != "final"])}


def rounds(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    """Debate and Delphi, kept as they were but frozen: no new work goes into them (see the module note)."""
    protocol = ctx.council_plan["protocol"]
    roles = ctx.council_plan["roles"]
    for rnd in range(1, int(ctx.council_plan.get("rounds", 2))):
        current = ctx.council["rounds"][-1]

        def revise(role: dict[str, Any], current=current) -> tuple[str, dict[str, Any]]:
            prev = current[role["id"]]
            others = [p for rid, p in current.items() if rid != role["id"]]
            if protocol == "delphi":
                peers: Any = [{"option": o, "arguments": [shorten(a["rationale"], 220) for p in others for a in p["assessments"]
                                                          if a["option"] == o]} for o in ctx.council_plan["options"]]
                extra = "WHAT OTHERS ARGUED (names withheld):\n" + json.dumps(peers, ensure_ascii=False, indent=1)
            else:
                peers = [{"role": p["role"], "summary": p["summary"],
                          "assessments": [{k: a[k] for k in ("option", "stance", "rationale")} for a in p["assessments"]]}
                         for p in others]
                extra = "WHAT OTHERS ARGUED:\n" + json.dumps(peers, ensure_ascii=False, indent=1)
            extra += "\n\nWHAT YOU SAID BEFORE:\n" + json.dumps(
                {"summary": prev["summary"], "assessments": prev["assessments"]}, ensure_ascii=False, indent=1)
            task = "council_delphi" if protocol == "delphi" else "council_rebuttal"
            pos = _position(ctx, step, role, prev["evidence"], f"role:{role['id']}", task, extra, prev, peers)
            return role["id"], _as_dict(pos, role, prev["evidence"])

        with ThreadPoolExecutor(max_workers=min(4, len(roles))) as pool:
            got = dict(pool.map(revise, roles))
        new = {r["id"]: got[r["id"]] for r in roles}
        changed = 0
        for rid, p in new.items():
            for a in p["assessments"]:
                old = next((x for x in current[rid]["assessments"] if x["option"] == a["option"]), None)
                if old and old["stance"] != a["stance"]:
                    changed += 1
                    ctx.council["changes"].append({"round": rnd + 1, "role": p["role"], "option": a["option"],
                                                   "reason": shorten(a["rationale"], 300)})
        ctx.council["rounds"].append(new)
        if protocol == "delphi" and changed == 0:
            ctx.log(step["id"], "Nothing changed; stopped early.")
            break
    ctx.state["outputs"]["council"] = ctx.council
    return {"rounds": len(ctx.council["rounds"])}


def synthesis(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    """Collect the objections. Passages that do not exist in the pack are dropped, the list stops at eight."""
    final = ctx.council["rounds"][-1]
    system, instructions = ctx.prompt(step, "chair")
    sids = sorted({s for p in final.values() for s in p["evidence"]}, key=lambda s: int(s[1:]))
    evidence = [ctx.evidence_by_sid(s) for s in sids if not ctx.evidence_by_sid(s)["excluded"]]
    user = (f"{instructions}\n\n{_option_block(ctx)}\n\nWHAT THE ROLES SAID:\n"
            + json.dumps([{"role": p["role"], "assessments": p["assessments"]} for p in final.values()],
                         ensure_ascii=False, indent=1)
            + f"\n\nEVIDENCE:\n{ctx.render_evidence(evidence)}")
    got = ctx.gw.structured("chair", system, user, Objections, model_class=step["model_class"],
                            context={"positions": final, "options": ctx.council_plan["options"]})
    active = {e["sid"] for e in ctx.active_evidence()}
    out = []
    for o in got.objections[:MAX_OBJECTIONS]:
        d = o.model_dump()
        d["sources"] = [s for s in d["sources"] if s in active]
        out.append(d)
    ctx.council["objections"] = out
    ctx.state["outputs"]["council"] = ctx.council
    return {"objections": len(out), "notice": NOTICE}
