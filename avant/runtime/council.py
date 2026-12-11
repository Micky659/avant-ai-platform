"""The stakeholder council.

Protocols: independent positions + chair, structured debate, Delphi rounds, MAMCA. Every role
gathers its own evidence first (seeded retrieval plus a bounded tool loop limited to its permitted
tools), then assesses each option. Verdicts, agreement, stance changes, convergence and MAMCA
weighted scores are computed in code; the chair only narrates them.
"""

from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..data.text import shorten
from ..schemas import ChairSynthesis, RolePosition, ToolCall
from .context import RunContext

STANCE_SCORE = {"support": 2, "modify": 1, "abstain": 0, "oppose": -1}


def _option_block(ctx: RunContext) -> str:
    c = ctx.council_plan
    lines = [f"MOTION: {c['motion']}", "OPTIONS:"] + [f"- {o}" for o in c["options"]]
    if c["protocol"] == "mamca":
        lines.append("CRITERIA: " + ", ".join(c["criteria"]))
        lines.append("Give criteria_weights (integers summing to 100) and, for every option, scores 1-5 per "
                     "criterion in `scores`.")
    return "\n".join(lines)


def _seed_evidence(ctx: RunContext, role: dict[str, Any]) -> list[str]:
    c = ctx.council_plan
    sids: list[str] = []
    queries = [c["motion"]] + [f"{o} {' '.join(role['interests'][:3])}" for o in c["options"][:4]]
    for q in queries:
        for hit in ctx.index.search(q, top_k=2, mode="hybrid", max_per_doc=1):
            sid = ctx.add_evidence(hit, f"council:{role['name']}")
            if sid not in sids and not ctx.evidence_by_sid(sid)["excluded"]:
                sids.append(sid)
    return sids[:8]


def _research(ctx: RunContext, step: dict[str, Any], role: dict[str, Any], sids: list[str], log: list[dict]) -> None:
    turns = int(step["params"].get("tool_turns", 2))
    if turns == 0 or not role["tools"]:
        return
    system, _ = ctx.prompt(step, f"role:{role['id']}")
    tool_text = {
        "search_corpus": "search_corpus(query): find more passages",
        "read_source": "read_source(source_id): read one passage in full",
        "kg_neighbors": "kg_neighbors(entity): an entity's neighbours in the knowledge graph",
    }
    for turn in range(turns):
        user = (f"{_option_block(ctx)}\n\nYou may research before taking a position. Your tools:\n"
                + "\n".join(f"- {tool_text[t]}" for t in role["tools"])
                + f"\n\nEvidence you already have:\n{ctx.render_evidence([ctx.evidence_by_sid(s) for s in sids], 300)}"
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
    user = (f"{instructions}\n\n{_option_block(ctx)}\n\n{extra}\n\nYOUR EVIDENCE:\n{ctx.render_evidence(evidence, 600)}"
            "\n\nAssess every option exactly as named.")
    pos = ctx.gw.structured(task, system, user, RolePosition, model_class=role.get("model_class", "balanced"),
                            context={"role": role, "options": ctx.council_plan["options"],
                                     "criteria": ctx.council_plan.get("criteria", []),
                                     "protocol": ctx.council_plan["protocol"],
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
        ctx.guard(step["id"], "incomplete", f"{role['name']} did not assess: {', '.join(missing)} (recorded as abstain).")
    pos.assessments = kept
    return pos


def _as_dict(pos: RolePosition, role: dict[str, Any], sids: list[str]) -> dict[str, Any]:
    d = pos.model_dump()
    d["role"] = role["name"]
    d["role_id"] = role["id"]
    d["evidence"] = sids
    return d


def verdicts(ctx: RunContext, positions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = {}
    n_roles = len(positions)
    for option in ctx.council_plan["options"]:
        stances = []
        for p in positions.values():
            a = next((x for x in p["assessments"] if x["option"] == option), None)
            stances.append(a["stance"] if a else "abstain")
        counts = Counter(stances)
        voting = n_roles - counts["abstain"]
        pro = counts["support"] + counts["modify"]
        if voting == 0:
            verdict = "no position"
        elif counts["oppose"] >= max(1, voting / 2):
            verdict = "rejected" if counts["oppose"] > pro else "contested"
        elif pro >= 2 * voting / 3:
            verdict = "endorsed" if counts["support"] >= counts["modify"] else "endorsed with modifications"
        else:
            verdict = "contested"
        modal = counts.most_common(1)[0][1]
        out[option] = {"verdict": verdict, "counts": dict(counts), "agreement": round(modal / n_roles, 2),
                       "mean_score": round(sum(STANCE_SCORE[s] for s in stances) / n_roles, 2)}
    return out


def _mamca(ctx: RunContext, positions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    criteria = ctx.council_plan.get("criteria", [])
    table: dict[str, dict[str, float]] = {}
    for rid, p in positions.items():
        w = {c: max(0, int(p.get("criteria_weights", {}).get(c, 0))) for c in criteria}
        total = sum(w.values()) or 1
        w = {c: v * 100 / total for c, v in w.items()} if sum(w.values()) else {c: 100 / len(criteria) for c in criteria}
        row = {}
        for a in p["assessments"]:
            sc = {c: min(5, max(1, int(a.get("scores", {}).get(c, 3)))) for c in criteria}
            row[a["option"]] = round(sum(w[c] * sc[c] for c in criteria) / 100, 2)
        table[p["role"]] = row
        p["normalised_weights"] = {c: round(v, 1) for c, v in w.items()}
    overall = {o: round(sum(r.get(o, 0) for r in table.values()) / max(1, len(table)), 2)
               for o in ctx.council_plan["options"]}
    return {"criteria": criteria, "weighted": table, "overall": overall,
            "ranking": sorted(overall, key=overall.get, reverse=True)}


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
    ctx.council = {"protocol": ctx.council_plan["protocol"], "motion": ctx.council_plan["motion"],
                   "options": ctx.council_plan["options"], "roles": roles, "rounds": [ordered],
                   "tool_log": tool_log, "stance_changes": [], "convergence": []}
    ctx.council["convergence"].append(_agreement(ctx, ordered))
    ctx.council["verdicts"] = verdicts(ctx, ordered)
    ctx.state["outputs"]["council"] = ctx.council
    return {"positions": {p["role"]: {a["option"][:40]: a["stance"] for a in p["assessments"]} for p in ordered.values()},
            "tool_calls": len([t for t in tool_log if t["action"] != "final"])}


def _agreement(ctx: RunContext, pos: dict[str, dict[str, Any]]) -> float:
    v = verdicts(ctx, pos)
    return round(sum(x["agreement"] for x in v.values()) / max(1, len(v)), 3)


def rounds(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    protocol = ctx.council_plan["protocol"]
    total = int(ctx.council_plan.get("rounds", 2))
    roles = ctx.council_plan["roles"]
    for rnd in range(1, total):
        current = ctx.council["rounds"][-1]

        def revise(role: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            prev = current[role["id"]]
            if protocol == "delphi":
                peers = _group_summary(ctx, current, exclude=role["id"])
                extra = "ANONYMOUS GROUP SUMMARY (other members):\n" + json.dumps(peers, ensure_ascii=False, indent=1)
            else:
                peers = [{"role": p["role"], "summary": p["summary"],
                          "assessments": [{k: a[k] for k in ("option", "stance", "rationale")} for a in p["assessments"]]}
                         for rid, p in current.items() if rid != role["id"]]
                extra = "OTHER MEMBERS' POSITIONS:\n" + json.dumps(peers, ensure_ascii=False, indent=1)
            extra += "\n\nYOUR PREVIOUS POSITION:\n" + json.dumps(
                {"summary": prev["summary"], "assessments": prev["assessments"]}, ensure_ascii=False, indent=1)
            task = "council_delphi" if protocol == "delphi" else "council_rebuttal"
            pos = _position(ctx, step, role, prev["evidence"], f"role:{role['id']}", task, extra, prev, peers)
            return role["id"], _as_dict(pos, role, prev["evidence"])

        with ThreadPoolExecutor(max_workers=min(4, len(roles))) as pool:
            new = dict(pool.map(revise, roles))
        new = {r["id"]: new[r["id"]] for r in roles}
        changes = 0
        for rid, p in new.items():
            for a in p["assessments"]:
                old = next((x for x in current[rid]["assessments"] if x["option"] == a["option"]), None)
                if old and old["stance"] != a["stance"]:
                    changes += 1
                    ctx.council["stance_changes"].append({"round": rnd + 1, "role": p["role"], "option": a["option"],
                                                          "from": old["stance"], "to": a["stance"],
                                                          "reason": shorten(a["rationale"], 300)})
        ctx.council["rounds"].append(new)
        ctx.council["convergence"].append(_agreement(ctx, new))
        ctx.log(step["id"], f"Round {rnd + 1}: {changes} stance change(s), agreement {ctx.council['convergence'][-1]}")
        if protocol == "delphi" and changes == 0:
            ctx.log(step["id"], "Stances settled; Delphi stopped early.")
            break
    ctx.council["verdicts"] = verdicts(ctx, ctx.council["rounds"][-1])
    ctx.state["outputs"]["council"] = ctx.council
    return {"rounds_run": len(ctx.council["rounds"]), "stance_changes": len(ctx.council["stance_changes"]),
            "agreement_by_round": ctx.council["convergence"]}


def _group_summary(ctx: RunContext, pos: dict[str, dict[str, Any]], exclude: str) -> list[dict[str, Any]]:
    out = []
    for option in ctx.council_plan["options"]:
        stances, reasons = Counter(), []
        for rid, p in pos.items():
            if rid == exclude:
                continue
            a = next((x for x in p["assessments"] if x["option"] == option), None)
            if a:
                stances[a["stance"]] += 1
                reasons.append(shorten(a["rationale"], 220))
        out.append({"option": option, "stances": dict(stances), "arguments": reasons})
    return out


def synthesis(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    final = ctx.council["rounds"][-1]
    v = verdicts(ctx, final)
    ctx.council["verdicts"] = v
    if ctx.council_plan["protocol"] == "mamca":
        ctx.council["mamca"] = _mamca(ctx, final)
    system, instructions = ctx.prompt(step, "chair")
    sids = sorted({s for p in final.values() for s in p["evidence"]}, key=lambda s: int(s[1:]))
    evidence = [ctx.evidence_by_sid(s) for s in sids if not ctx.evidence_by_sid(s)["excluded"]]
    computed = {"verdicts": v, "convergence": ctx.council["convergence"], "mamca": ctx.council.get("mamca")}
    user = (f"{instructions}\n\n{_option_block(ctx)}\n\nCOMPUTED RESULTS (authoritative):\n"
            f"{json.dumps(computed, ensure_ascii=False, indent=1)}\n\nFINAL POSITIONS:\n"
            + json.dumps([{"role": p["role"], "summary": p["summary"], "assessments": p["assessments"]}
                          for p in final.values()], ensure_ascii=False, indent=1)
            + f"\n\nEVIDENCE:\n{ctx.render_evidence(evidence, 400)}")
    syn = ctx.gw.structured("chair", system, user, ChairSynthesis, model_class=step["model_class"],
                            context={"verdicts": v, "positions": final, "options": ctx.council_plan["options"],
                                     "mamca": ctx.council.get("mamca")})
    ctx.council["synthesis"] = syn.model_dump()
    ctx.state["outputs"]["council"] = ctx.council
    return {"verdicts": {o: x["verdict"] for o, x in v.items()}, "dissent_points": len(syn.disagreements)}
