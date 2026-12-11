"""Simulation mode: a deterministic stand-in for a model.

It answers every agent task with schema-valid JSON built from the evidence it is shown (extractive,
so citations really point at supporting passages). It lets visitors explore the whole workflow
without a key, and it is what the test suite runs on. Results are labelled as simulated in the UI.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ..data.text import content_words, sentences, shorten


def _h(*parts: str) -> int:
    return int(hashlib.sha1("|".join(parts).encode()).hexdigest()[:8], 16)


def _best_sentence(text: str, about: str) -> str:
    sents = [s for s in sentences(text) if 6 <= len(s.split()) <= 45] or sentences(text)[:1] or [text[:200]]
    target = set(content_words(about))
    return max(sents, key=lambda s: (len(target & set(content_words(s))), -abs(len(s.split()) - 22)))


def _cite(sentence: str, sid: str) -> str:
    """Put the marker before the final punctuation, the way the report prompt asks for it."""
    s = sentence.rstrip()
    end = s[-1] if s and s[-1] in ".!?" else "."
    return f"{s.rstrip('.!?')} [{sid}]{end}"


def _terms(text: str, n: int = 6) -> list[str]:
    seen, out = set(), []
    for w in content_words(text):
        if w not in seen and len(w) > 4:
            seen.add(w)
            out.append(w)
    return out[:n]


# ----------------------------------------------------------------------- planner
def planner(ctx: dict[str, Any]) -> dict[str, Any]:
    goal = ctx["goal"]
    g = goal.lower()
    feedback = (ctx.get("feedback") or "").lower()
    prev = ctx.get("previous") or {}
    council = bool(re.search(r"stakeholder|council|debate|perspective|policy|option|proposal|decide|accept", g))
    kg = bool(re.search(r"graph|relation|network|theme|trend|map|landscape|actor|signal|connect", g))
    scen = bool(re.search(r"scenario|future|foresight|2030|2035|2040|2050|outlook|signal", g))
    if prev:
        mods = prev.get("modules", {})
        council, kg, scen = mods.get("council", council), mods.get("knowledge_graph", kg), mods.get("scenarios", scen)
    for word, flag in (("council", "council"), ("graph", "kg"), ("scenario", "scen")):
        if re.search(rf"(add|include|with|use)\b[^.]*\b{word}", feedback):
            council, kg, scen = (True, kg, scen) if flag == "council" else (council, True, scen) if flag == "kg" else (council, kg, True)
        if re.search(rf"(remove|drop|without|no)\b[^.]*\b{word}", feedback):
            council, kg, scen = (False, kg, scen) if flag == "council" else (council, False, scen) if flag == "kg" else (council, kg, False)
    topic = shorten(re.sub(r"\s+", " ", re.split(r"(?<=[?.!])\s", goal.strip())[0].rstrip("?.")), 90)
    first = re.split(r"(?<=[?.!])\s", goal.strip())[0].strip()
    lead = first if first.endswith("?") else f"What do the sources say about {shorten(first.rstrip('.'), 80).lower()}?"
    questions = [
        lead,
        "Which actors, drivers and barriers matter most, and how do they interact?",
        "Where does the evidence disagree, and what remains uncertain?",
    ]
    if council:
        questions.append("How would the main stakeholder groups assess the options, and why?")
    protocol = "structured_debate" if "debate" in g or "debate" in feedback else \
        "delphi" if "delphi" in g or "delphi" in feedback else \
        "mamca" if re.search(r"criteria|compare|rank", g + feedback) else "independent_chair"
    options = re.findall(r"(?:option|alternative)s?\s*[:\-]\s*([^.\n)]+)", goal, re.I)
    opts = [o.strip() for o in re.split(r";|,| or ", options[0])] if options else []
    opts = [o.strip(' .') for o in opts if len(o.strip(' .')) >= 3][:5] or ["Proceed as proposed", "Proceed with safeguards and a pilot",
                                                    "Do not proceed now"]
    roles = [{"name": "Industry", "perspective": "Firms that must invest, build or comply.",
              "interests": ["cost", "market certainty"]},
             {"name": "Research", "perspective": "Scientists judging evidence and feasibility.",
              "interests": ["evidence quality", "feasibility"]},
             {"name": "Policy maker", "perspective": "Authority responsible for law, budget and delivery.",
              "interests": ["legal competence", "fiscal cost"]},
             {"name": "Civil society", "perspective": "Citizens, NGOs and affected communities.",
              "interests": ["fairness", "access", "environment"]}]
    chunking = "semantic" if "long" in g or "report" in g else "late" if "context" in feedback else "sentence"
    prev_chunk = next((s.get("method") for s in prev.get("steps", []) if s.get("kind") == "chunk"), None)
    if prev_chunk and "chunk" not in feedback:
        chunking = prev_chunk
    return {
        "title": shorten(re.split(r"(?<=[?.!])\s", goal.strip())[0], 90),
        "interpretation": f"You want an evidence-grounded answer to: {topic}. The plan retrieves passages from your "
                          "sources for each research question" + (", maps how concepts connect" if kg else "")
                          + (", simulates how stakeholder groups would judge the options" if council else "")
                          + (", and sketches contrasting futures" if scen else "") + ", then writes a cited report.",
        "audience": "Researchers and decision makers",
        "deliverables": ["Cited research brief", "Evidence table"] + (["Knowledge graph"] if kg else [])
                        + (["Council matrix and synthesis"] if council else []) + (["Scenario set"] if scen else []),
        "questions": questions,
        "use_knowledge_graph": kg or scen,
        "knowledge_graph_reason": "The goal asks how actors and concepts connect, which a graph shows directly." if kg
        else ("Scenarios need themes from the graph." if scen else ""),
        "use_council": council,
        "council_reason": "The goal involves a decision on which stakeholder groups would disagree." if council else "",
        "use_scenarios": scen,
        "scenarios_reason": "The goal looks ahead, so contrasting futures help test robustness." if scen else "",
        "chunking": chunking,
        "chunking_reason": "",
        "retrieval": "hybrid",
        "retrieval_reason": "Your sources mix names, numbers and paraphrase; hybrid search covers both.",
        "kg_method": "hybrid" if "relation" in g else "cooccurrence",
        "council_protocol": protocol,
        "council_protocol_reason": "",
        "council_motion": topic if council else "",
        "council_options": opts if council else [],
        "council_criteria": ["Effectiveness", "Cost", "Fairness", "Feasibility"] if protocol == "mamca" else [],
        "council_roles": roles if council else [],
    }


def critic(ctx: dict[str, Any]) -> dict[str, Any]:
    plan = ctx["plan"]
    issues, suggestions = [], []
    if plan["council"]["enabled"] and len(plan["council"]["roles"]) < 3:
        issues.append("The council has fewer than three roles, so dissent may be under-represented.")
    if not plan["modules"].get("knowledge_graph"):
        suggestions.append("Add the knowledge graph if you want to see how actors and concepts connect.")
    if len(plan["questions"]) > 4:
        suggestions.append("Five or more questions dilute the evidence per question; consider merging two.")
    suggestions.append("Review the evidence pack at the first gate and exclude off-topic passages.")
    return {"verdict": "revise" if issues else "approve",
            "summary": "The plan matches the goal: retrieval feeds every analysis, guardrail steps are in place and "
                       "a human approves before evidence is used and before results are released." +
                       (" One issue should be fixed first." if issues else ""),
            "issues": issues, "suggestions": suggestions}


# ------------------------------------------------------------------- retrieval
def queries(ctx: dict[str, Any]) -> dict[str, Any]:
    q = ctx["question"]
    terms = _terms(q, 8)
    base = " ".join(terms[:4]) or q
    out = [base, f"{' '.join(terms[:3])} evidence data", f"{' '.join(terms[:3])} criticism risks barriers",
           f"{' '.join(terms[1:4])} actors policy", f"{' '.join(terms[:2])} uncertainty future"]
    return {"queries": out[: max(1, int(ctx.get("n", 3)))]}


def relations(ctx: dict[str, Any]) -> dict[str, Any]:
    rels = []
    for p in ctx["passages"]:
        caps = re.findall(r"\b[A-Z][a-zA-Z]{3,}(?:\s+[A-Z][a-zA-Z]{3,})?", p["text"])
        uniq = list(dict.fromkeys(c for c in caps if c.lower() not in ("the", "this", "however")))
        for a, b in zip(uniq, uniq[1:3]):
            rels.append({"subject": a, "relation": "related_to", "object": b, "source": p["sid"]})
    return {"relations": rels[:8]}


def themes(ctx: dict[str, Any]) -> dict[str, Any]:
    terms = ctx["terms"]
    label = " & ".join(t.title() for t in terms[:2]) or "Theme"
    parts = []
    for p in ctx["passages"][:2]:
        parts.append(_cite(_best_sentence(p["text"], " ".join(terms)), p["sid"]))
    summary = f"This theme connects {', '.join(terms[:4])}. " + " ".join(parts)
    return {"label": label[:60], "summary": summary}


# --------------------------------------------------------------------- council
def council_tool(ctx: dict[str, Any]) -> dict[str, Any]:
    role, turn, tools = ctx["role"], ctx["turn"], ctx["tools"]
    if turn == 0 and "search_corpus" in tools:
        return {"action": "search_corpus", "query": f"{' '.join(role['interests'][:2])} {ctx['options'][0]}"}
    if turn == 1 and "kg_neighbors" in tools and role["interests"]:
        return {"action": "kg_neighbors", "entity": role["interests"][0]}
    if turn == 1 and "read_source" in tools and ctx["found"]:
        return {"action": "read_source", "source_id": ctx["found"][0]}
    return {"action": "final", "note": "Enough evidence to take a position."}


def _assess(role: dict[str, Any], option: str, evidence: list[dict[str, Any]], criteria: list[str],
            shift: int = 0) -> dict[str, Any]:
    stances = ["support", "modify", "oppose", "modify", "support"]
    lean = {"industry": 0, "research": 1, "policy maker": 3, "civil society": 2, "operator": 1, "finance": 2}
    idx = (lean.get(role["name"].lower(), _h(role["name"]) % 5) + _h(option) % 3 + shift) % 5
    stance = stances[idx]
    ev = sorted(evidence, key=lambda e: -len(set(content_words(option + " " + " ".join(role["interests"])))
                                                & set(content_words(e["text"]))))[:2]
    because = " ".join(_cite(_best_sentence(e["text"], option), e["sid"]) for e in ev) or \
        "The available evidence is thin on this option."
    verb = {"support": "supports", "modify": "would accept, with changes,", "oppose": "opposes"}[stance]
    return {
        "option": option, "stance": stance,
        "rationale": f"From the {role['name'].lower()} perspective ({', '.join(role['interests'][:2])}), this role "
                     f"{verb} the option. {because}",
        "conditions": [f"Clear evidence on {role['interests'][0] if role['interests'] else 'impacts'}",
                       "A review point after an initial pilot"],
        "scores": {c: 1 + (_h(role["name"], option, c) % 5) for c in criteria},
    }


def council_position(ctx: dict[str, Any], shift: int = 0) -> dict[str, Any]:
    role, crit = ctx["role"], ctx.get("criteria", [])
    assessments = [_assess(role, o, ctx["evidence"], crit, shift) for o in ctx["options"]]
    weights = {}
    if crit:
        raw = [1 + _h(role["name"], c) % 6 for c in crit]
        weights = {c: round(100 * r / sum(raw)) for c, r in zip(crit, raw)}
    return {"summary": f"As {role['name']}, the priority is {', '.join(role['interests'][:2]) or 'the public interest'}.",
            "assessments": assessments, "criteria_weights": weights}


def council_revision(ctx: dict[str, Any]) -> dict[str, Any]:
    prev = ctx["previous"]
    out = council_position(ctx)
    for a, old in zip(out["assessments"], prev["assessments"]):
        a["stance"] = old["stance"]
        if old["stance"] == "oppose" and _h(ctx["role"]["name"], a["option"], "r") % 3 == 0:
            a["stance"] = "modify"
            a["rationale"] = "After reading the other members' evidence, this role accepts the option with conditions. " \
                             + old["rationale"]
    return out


def chair(ctx: dict[str, Any]) -> dict[str, Any]:
    v = ctx["verdicts"]
    agree = [f"{o}: {x['verdict']} (agreement {int(x['agreement'] * 100)}%)" for o, x in v.items() if x["agreement"] >= 0.6]
    disagree = [f"{o}: positions split {x['counts']}" for o, x in v.items() if x["agreement"] < 0.6]
    return {"summary": f"The council assessed {len(v)} option(s). " + (
        f"Members broadly agree on {len(agree)} and remain divided on {len(disagree)}." if v else ""),
            "agreements": agree, "disagreements": disagree,
            "recommendations": ["Pilot the most supported option and revisit contested ones with better evidence."]}


# ------------------------------------------------------------------- scenarios
def drivers(ctx: dict[str, Any]) -> dict[str, Any]:
    out = []
    for i, t in enumerate(ctx["themes"][:5]):
        out.append({"name": t["label"], "importance": 5 - i % 3, "uncertainty": 3 + _h(t["label"]) % 3,
                    "poles": [f"Strong {t['label'].lower()}", f"Weak {t['label'].lower()}"],
                    "evidence": t["sources"][0] if t["sources"] else ""})
    while len(out) < 2:
        out.append({"name": f"Driver {len(out) + 1}", "importance": 3, "uncertainty": 3, "poles": ["High", "Low"]})
    return {"drivers": out}


def scenarios(ctx: dict[str, Any]) -> dict[str, Any]:
    ev = ctx["evidence"]
    names = ["Fast lane", "Patchwork", "Holding pattern", "Bottom-up"]
    out = []
    for i, (a, b) in enumerate(ctx["quadrants"]):
        e = ev[i % len(ev)] if ev else None
        cite = " " + _cite(_best_sentence(e["text"], a + " " + b), e["sid"]) if e else ""
        out.append({"name": names[i % 4],
                    "narrative": f"By {ctx['horizon']}, {a.lower()} meets {b.lower()}.{cite} Actors adapt to this "
                                 "combination, and the strongest effects appear where both conditions reinforce each other.",
                    "signposts": [f"Early signs of {a.lower()}", f"Indicators of {b.lower()}", "Shifts in public funding"]})
    return {"scenarios": out}


def wildcard(ctx: dict[str, Any]) -> dict[str, Any]:
    a, b, ev = ctx["a"], ctx["b"], ctx["evidence"]
    cites = " ".join(f"[{e['sid']}]" for e in ev[:2])
    return {"scenarios": [{"name": f"When {a['label']} meets {b['label']}",
                           "narrative": f"Speculative: by {ctx['horizon']}, developments in {a['label'].lower()} "
                                        f"collide with {b['label'].lower()}, two themes the evidence rarely links "
                                        f"{cites}. The surprise lies in their interaction, not in either alone.",
                           "signposts": ["Cross-sector partnerships", "Unexpected regulatory overlap"]}]}


# ---------------------------------------------------------------------- report
def report(ctx: dict[str, Any]) -> dict[str, Any]:
    sections, summary, used = [], [], set()
    for q, items in ctx["evidence_by_q"].items():
        paras = []
        for e in items[:3]:
            paras.append({"text": _cite(_best_sentence(e["text"], q), e["sid"])})
        fresh = [e for e in items if e["sid"] not in used]
        if fresh:
            used.add(fresh[0]["sid"])
            summary.append(_cite(_best_sentence(fresh[0]["text"], q), fresh[0]["sid"]))
        sections.append({"heading": q, "paragraphs": paras or [{"text": "The sources do not address this question."}]})
    if ctx.get("council"):
        syn = ctx["council"]["synthesis"]
        sections.append({"heading": "Stakeholder council (simulated)",
                         "paragraphs": [{"text": syn["summary"]}] + [{"text": d} for d in syn["disagreements"][:2]]})
    if ctx.get("scenarios"):
        sections.append({"heading": "Scenarios", "paragraphs": [
            {"text": f"{s['name']}: {s['narrative']}"} for s in ctx["scenarios"]["quadrants"][:4]]})
    return {"title": shorten(re.split(r"(?<=[?.!])\s", ctx["objective"].strip())[0], 90),
            "executive_summary": " ".join(summary[:3]) or "The sources contain little on this goal.",
            "sections": sections,
            "limitations": ["Simulation mode: text is extracted from the sources, not reasoned by a model.",
                            "Findings are limited to the documents provided."]}


def judge(ctx: dict[str, Any]) -> dict[str, Any]:
    claim = set(content_words(ctx["claim"]))
    best = max((len(claim & set(content_words(s))) / max(1, len(claim)) for s in ctx["sources"]), default=0)
    return {"supported": best >= 0.25, "reason": f"overlap {best:.2f}"}


HANDLERS = {
    "planner": planner, "critic": critic, "queries": queries, "relations": relations, "themes": themes,
    "council_tool": council_tool, "council_position": council_position, "council_rebuttal": council_revision,
    "council_delphi": council_revision, "chair": chair, "drivers": drivers, "scenarios": scenarios,
    "wildcard": wildcard, "report": report, "judge": judge,
}


def respond(task: str, ctx: dict[str, Any], messages: list[dict[str, str]]) -> str:
    handler = HANDLERS.get(task)
    if handler is None:
        return json.dumps({"text": "Simulated answer."})
    return json.dumps(handler(ctx), ensure_ascii=False)
