"""Planner and critic. The planner turns a goal and a data summary into a `PlanDraft`; the
orchestrator expands it into concrete steps from the catalogue; policy repairs and checks it; a
critic reviews it. The human then edits and approves."""

from __future__ import annotations

import re

import json
from typing import Any

from ..catalog import MODULES, PROTOCOLS, ROLE_LIBRARY, STEP_KINDS, param_defaults
from ..config import Limits
from ..llm import Gateway
from ..schemas import CouncilPlan, CouncilRole, CriticReview, Decision, Guardrails, Plan, PlanDraft, Step
from .prompts import TEMPLATES

RATIONALE = {
    "ingest": "Brings your uploads and the pages behind your links into one document set, so every later step "
              "works from the same material.",
    "clean": "Duplicate articles would make a claim look better supported than it is, and injected instructions "
             "in web pages could hijack agents; both are removed before anything is indexed.",
    "index": "Keyword and vector indexes fail differently (exact names versus paraphrases), so both are built and "
             "fused at query time.",
    "queries": "Research questions are rarely good search queries; an agent expands each one, including a query "
               "for counter-evidence.",
    "retrieve": "Agents only see a numbered evidence pack. Limiting passages per document keeps one source from "
                "dominating, and you can review the pack before any agent uses it.",
    "kg_analyze": "Communities show the themes in the corpus, PageRank the central concepts and betweenness the "
                  "concepts that connect themes; all computed in code, reproducibly.",
    "themes": "Graph clusters are lists of words; an agent names and explains them from the passages behind "
              "their edges.",
    "council_positions": "Each role researches separately with its own tools before taking a position, which "
                         "keeps perspectives distinct instead of converging on the first answer.",
    "council_rounds": "Members meet each other's arguments; every change of stance is logged with its reason.",
    "council_synthesis": "Counts and agreement are computed in code so the chair cannot overstate consensus; the "
                         "chair explains them and must list dissent.",
    "scenarios": "Drivers come from the themes; the two most important and uncertain become the axes, chosen in "
                 "code, and a wildcard bridges the two themes the graph keeps furthest apart.",
    "report": "One writer composes the deliverable from the evidence pack and earlier results, citing every "
              "factual sentence.",
    "verify": "Every sentence is checked against the sources it cites before anyone reads it. You approve the "
              "checked report before it is released.",
    "render": "Produces readable and machine-readable outputs, plus the full plan and trace for reproducibility.",
}

CHUNK_WHY = {
    "fixed": "Equal windows keep passages uniform, useful for short, homogeneous texts.",
    "sentence": "Sentence-aware chunks never cut a claim in half, which keeps citations precise.",
    "semantic": "Your sources mix topics, so chunks break where the topic shifts.",
    "late": "Passages depend on their surrounding context (abbreviations, pronouns, running arguments), so chunks "
            "are embedded with their document context.",
}


def make_step(kind: str, plan: Plan) -> Step:
    spec = STEP_KINDS[kind]
    decisions = plan.decisions
    rationale = RATIONALE.get(kind, "")
    method = spec.get("default_method")
    if kind == "chunk" and "chunking" in decisions:
        method, rationale = decisions["chunking"].choice, decisions["chunking"].why or CHUNK_WHY.get(method, "")
    elif kind == "retrieve" and "retrieval" in decisions:
        method = decisions["retrieval"].choice
        rationale = (decisions["retrieval"].why + " " + rationale).strip()
    elif kind == "index" and "embedding" in decisions:
        method = decisions["embedding"].choice
        rationale = (decisions["embedding"].why + " " + rationale).strip()
    elif kind == "kg_build" and "knowledge_graph" in decisions:
        method, rationale = decisions["knowledge_graph"].choice, decisions["knowledge_graph"].why
    elif kind in ("council_positions", "council_rounds", "council_synthesis") and plan.council.why:
        if kind == "council_positions":
            rationale = plan.council.why + " " + rationale
    gate = kind in ("retrieve", "verify")
    return Step(
        id=kind, kind=kind, title=spec["title"], description=spec["description"], rationale=rationale.strip(),
        method=method, params=param_defaults(kind), tools=list(spec.get("tools", [])), agent=spec.get("agent"),
        model_class="deep" if kind in ("report", "council_synthesis") else "balanced", gate=gate,
    )


def _catalogue_text() -> str:
    lines = ["MODULES (evidence is always on):"]
    lines += [f"- {k}: {v['description']}" for k, v in MODULES.items() if k != "evidence"]
    for kind in ("chunk", "retrieve", "kg_build"):
        lines.append(f"{kind.upper()} METHODS:")
        lines += [f"- {m}: {d['description']}" for m, d in STEP_KINDS[kind]["methods"].items()]
    lines.append("COUNCIL PROTOCOLS:")
    lines += [f"- {k}: {v['description']} When: {v['when']}" for k, v in PROTOCOLS.items()]
    lines.append("ROLE LIBRARY (you may adapt or invent roles that fit the goal):")
    lines += [f"- {r['name']}: {r['perspective']}" for r in ROLE_LIBRARY]
    return "\n".join(lines)


def _data_text(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return "No sources yet. Plan as if the user will add documents about the goal."
    total = sum(s["chars"] for s in sources)
    lines = [f"{len(sources)} sources, about {total // 5:,} words in total:"]
    lines += [f"- {s['kind']}: {s['name']} ({s['chars'] // 5:,} words)" for s in sources[:20]]
    return "\n".join(lines)


def _draft_prompt(goal: str, sources: list[dict[str, Any]], limits: Limits, previous: Plan | None,
                  feedback: str) -> str:
    parts = [
        f"USER GOAL:\n{goal}",
        f"DATA:\n{_data_text(sources)}",
        f"CATALOGUE:\n{_catalogue_text()}",
        f"LIMITS: at most {limits.max_questions} research questions, {limits.max_council_roles} council roles, "
        f"{limits.max_council_options} council options.",
        "Decide: 2-5 research questions answerable from the documents; whether a knowledge graph, a council and "
        "scenarios are needed (use a module only when it serves the goal, and say why); the chunking and retrieval "
        "methods with reasons. If you use a council: the motion, 2-5 concrete options to assess, the protocol, "
        "3-5 distinct roles with conflicting interests, and criteria if the protocol is mamca.",
    ]
    if previous is not None:
        prev = {
            "title": previous.title, "questions": previous.questions, "modules": previous.modules,
            "council": previous.council.model_dump(include={"enabled", "motion", "options", "protocol", "roles"}),
            "decisions": {k: v.choice for k, v in previous.decisions.items()},
        }
        parts.append(f"CURRENT PLAN:\n{json.dumps(prev, indent=1)}")
        parts.append(f"THE USER ASKS FOR THESE CHANGES:\n{feedback}\nKeep everything the user did not ask to change.")
    return "\n\n".join(parts)


def expand(draft: PlanDraft, goal: str, creds_embed: str, guardrails: Guardrails | None = None) -> Plan:
    chunking = draft.chunking if draft.chunking in STEP_KINDS["chunk"]["methods"] else "sentence"
    retrieval = draft.retrieval if draft.retrieval in STEP_KINDS["retrieve"]["methods"] else "hybrid"
    kg_method = draft.kg_method if draft.kg_method in STEP_KINDS["kg_build"]["methods"] else "cooccurrence"
    embedding = "local"
    embed_why = "Local vectors keep your documents on this server and cost nothing."
    if creds_embed == "jina":
        embedding = "jina"
        embed_why = "A Jina key is available, so chunks get context-aware vectors from jina-embeddings-v3."
    elif creds_embed == "openai":
        embedding = "openai"
        embed_why = "An OpenAI key is available, so chunks get strong multilingual semantic vectors."
    decisions = {
        "chunking": Decision(choice=chunking, why=draft.chunking_reason or CHUNK_WHY[chunking],
                             alternatives=[m for m in STEP_KINDS["chunk"]["methods"] if m != chunking]),
        "retrieval": Decision(choice=retrieval, why=draft.retrieval_reason or
                              "Fusing keyword and vector rankings is robust to both names and paraphrases.",
                              alternatives=[m for m in STEP_KINDS["retrieve"]["methods"] if m != retrieval]),
        "embedding": Decision(choice=embedding, why=embed_why,
                              alternatives=[m for m in STEP_KINDS["index"]["methods"] if m != embedding]),
    }
    modules = {"evidence": True, "knowledge_graph": draft.use_knowledge_graph or draft.use_scenarios,
               "council": draft.use_council, "scenarios": draft.use_scenarios}
    reasons = {"evidence": "Every result must cite the passages it rests on.",
               "knowledge_graph": draft.knowledge_graph_reason or ("Scenarios need graph themes." if draft.use_scenarios else ""),
               "council": draft.council_reason, "scenarios": draft.scenarios_reason}
    if modules["knowledge_graph"]:
        decisions["knowledge_graph"] = Decision(
            choice=kg_method, why=draft.knowledge_graph_reason or STEP_KINDS["kg_build"]["methods"][kg_method]["description"],
            alternatives=[m for m in STEP_KINDS["kg_build"]["methods"] if m != kg_method])
    council = CouncilPlan()
    if draft.use_council:
        protocol = draft.council_protocol if draft.council_protocol in PROTOCOLS else "independent_chair"
        council = CouncilPlan(
            enabled=True, why=draft.council_reason, motion=draft.council_motion or goal[:200],
            options=draft.council_options, criteria=draft.council_criteria, protocol=protocol,
            rounds=PROTOCOLS[protocol]["rounds"],
            roles=[CouncilRole(id=f"role{i + 1}", name=r.name, perspective=r.perspective, interests=r.interests)
                   for i, r in enumerate(draft.council_roles)],
        )
        decisions["council_protocol"] = Decision(
            choice=protocol, why=draft.council_protocol_reason or PROTOCOLS[protocol]["when"],
            alternatives=[p for p in PROTOCOLS if p != protocol])
    plan = Plan(title=draft.title, objective=goal, interpretation=draft.interpretation, audience=draft.audience,
                deliverables=draft.deliverables or ["Evidence-grounded report"], questions=draft.questions,
                modules=modules, module_reasons=reasons, decisions=decisions, council=council,
                guardrails=guardrails or Guardrails())
    kinds = ["ingest", "clean", "chunk", "index", "queries", "retrieve"]
    if modules["knowledge_graph"]:
        kinds += ["kg_build", "kg_analyze", "themes"]
    if modules["council"]:
        kinds += ["council_positions"]
        if PROTOCOLS[plan.council.protocol]["rounds"] > 1:
            kinds += ["council_rounds"]
        kinds += ["council_synthesis"]
    if modules["scenarios"]:
        kinds += ["scenarios"]
    kinds += ["report", "verify", "render"]
    plan.steps = [make_step(k, plan) for k in kinds]
    year = re.search(r"\b(20[3-9]\d)\b", goal)
    for s in plan.steps:  # a horizon named in the goal wins over the default
        if s.kind == "scenarios" and year:
            s.params["horizon"] = int(year.group(1))
    for i, s in enumerate(plan.steps[1:], start=1):
        s.depends_on = [plan.steps[i - 1].id]
    return plan


def draft_plan(gw: Gateway, goal: str, sources: list[dict[str, Any]], limits: Limits,
               previous: Plan | None = None, feedback: str = "") -> PlanDraft:
    user = _draft_prompt(goal, sources, limits, previous, feedback)
    return gw.structured("planner", TEMPLATES["planner"]["system"], user, PlanDraft, model_class="deep",
                         context={"goal": goal, "sources": sources, "feedback": feedback,
                                  "previous": previous.model_dump() if previous else None})


def critique(gw: Gateway, plan: Plan) -> CriticReview:
    summary = {
        "goal": plan.objective, "questions": plan.questions, "modules": plan.modules,
        "decisions": {k: {"choice": v.choice, "why": v.why} for k, v in plan.decisions.items()},
        "council": plan.council.model_dump(include={"enabled", "motion", "options", "protocol", "roles", "criteria"}),
        "steps": [s.kind for s in plan.steps], "policy_notes": [n.message for n in plan.policy],
        "estimated_llm_calls": plan.estimates.llm_calls,
    }
    user = f"PLAN TO REVIEW:\n{json.dumps(summary, indent=1)}\n\nGive a verdict (approve or revise), a one-paragraph " \
           f"summary, concrete issues and suggestions."
    return gw.structured("critic", TEMPLATES["critic"]["system"], user, CriticReview, model_class="balanced",
                         context={"plan": plan.model_dump()})
