"""The building blocks the planner may choose from.

The planner never invents code: it picks step kinds, methods, tools, council protocols and
roles from this catalogue, and the orchestrator binds each choice to a prewritten function and
prompt template. Every entry carries the description and trade-off the plan studio shows.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = {
    "data": {"label": "Data", "color": "#0ea5e9"},
    "retrieval": {"label": "Retrieval", "color": "#6366f1"},
    "analysis": {"label": "Analysis", "color": "#14b8a6"},
    "agent": {"label": "Agent", "color": "#8b5cf6"},
    "council": {"label": "Council", "color": "#f59e0b"},
    "guard": {"label": "Guardrail", "color": "#ef4444"},
    "output": {"label": "Output", "color": "#64748b"},
}

TOOLS: dict[str, dict[str, str]] = {
    "file_reader": {
        "label": "File reader",
        "description": "Parses uploaded PDF, DOCX, HTML, Markdown, CSV and text files into plain text.",
        "risk": "low",
    },
    "web_fetch": {
        "label": "Web fetch",
        "description": "Fetches only the URLs you supplied (plus same-site links one level deep). "
        "Private and internal addresses are blocked.",
        "risk": "medium",
    },
    "search_corpus": {
        "label": "Corpus search",
        "description": "Hybrid search over your indexed sources. Returns passages with source ids "
        "that an agent must cite.",
        "risk": "low",
    },
    "read_source": {
        "label": "Read passage",
        "description": "Reads the full text of one passage by its id, for close reading.",
        "risk": "low",
    },
    "kg_neighbors": {
        "label": "Knowledge-graph lookup",
        "description": "Returns an entity's strongest neighbours and its theme in the knowledge graph.",
        "risk": "low",
    },
}

MODULES = {
    "evidence": {
        "label": "Evidence retrieval",
        "description": "Ingest, clean, chunk, index and retrieve passages for each research question. "
        "Always on: every other module cites what it finds.",
        "locked": True,
    },
    "knowledge_graph": {
        "label": "Knowledge graph",
        "description": "Builds an entity graph from the corpus, finds communities (themes), central "
        "concepts and bridges between themes.",
    },
    "council": {
        "label": "Stakeholder council",
        "description": "Simulated stakeholders assess options from their own perspective with their "
        "own evidence; a chair synthesises agreement and dissent.",
    },
    "scenarios": {
        "label": "Scenarios",
        "description": "Turns themes into drivers, picks the two most important and uncertain as axes "
        "and writes four contrasting futures plus a wildcard.",
    },
}

PROTOCOLS: dict[str, dict[str, Any]] = {
    "independent_chair": {
        "label": "Independent positions + chair",
        "description": "Each role assesses every option on its own, without seeing the others. A "
        "chair then synthesises. The verdict per option is counted in code, so the chair cannot "
        "manufacture consensus.",
        "stages": ["Evidence per role", "Independent positions", "Code-computed verdict", "Chair synthesis"],
        "when": "Fast, unbiased first read of a proposal.",
        "rounds": 1,
    },
    "structured_debate": {
        "label": "Structured debate",
        "description": "After independent positions, each role reads the others' arguments and may "
        "rebut or revise. Changes of stance are tracked and must be justified.",
        "stages": ["Independent positions", "Rebuttal round(s)", "Stance-change log", "Chair synthesis"],
        "when": "Contested proposals where arguments should meet.",
        "rounds": 2,
    },
    "delphi": {
        "label": "Delphi rounds",
        "description": "Anonymous iterative rounds: roles see only an aggregated summary of the group "
        "and revise. Convergence is measured each round; the process stops when stances settle.",
        "stages": ["Round 1 positions", "Anonymous group summary", "Revision rounds", "Convergence report"],
        "when": "Reduce anchoring and dominance; estimate where a group would converge.",
        "rounds": 3,
    },
    "mamca": {
        "label": "Multi-actor multi-criteria (MAMCA)",
        "description": "Each role weights shared criteria (summing to 100) and scores every option 1-5 "
        "per criterion. Weighted scores per actor are computed in code and compared.",
        "stages": ["Criteria weights per actor", "Option scores", "Weighted ranking per actor", "Chair synthesis"],
        "when": "Comparing several alternatives against explicit criteria.",
        "rounds": 1,
    },
}

ROLE_LIBRARY = [
    {"name": "Industry", "perspective": "Companies that must invest, build or comply.",
     "interests": ["cost", "market certainty", "competitiveness"]},
    {"name": "Research", "perspective": "Scientists judging the evidence base and feasibility.",
     "interests": ["evidence quality", "technical feasibility", "unintended effects"]},
    {"name": "Policy maker", "perspective": "Public authority responsible for law, budget and delivery.",
     "interests": ["legal competence", "fiscal cost", "political feasibility"]},
    {"name": "Civil society", "perspective": "Citizens, NGOs and affected communities.",
     "interests": ["fairness", "access", "environment", "participation"]},
    {"name": "Operator", "perspective": "Organisations running the infrastructure or service day to day.",
     "interests": ["operability", "safety", "maintenance"]},
    {"name": "Finance", "perspective": "Investors and lenders pricing risk and return.",
     "interests": ["return", "risk", "bankability"]},
]

STEP_KINDS: dict[str, dict[str, Any]] = {
    "ingest": {
        "title": "Ingest sources",
        "category": "data",
        "function": "steps.ingest",
        "description": "Reads uploaded files and fetches the supplied URLs into a normalised document set.",
        "tools": ["file_reader", "web_fetch"],
        "params": [
            {"name": "max_pages_per_url", "type": "int", "default": 3, "min": 1, "max": 4,
             "label": "Pages per URL", "help": "Same-site links followed one level deep."},
        ],
    },
    "clean": {
        "title": "Clean and shield",
        "category": "guard",
        "function": "steps.clean",
        "description": "Repairs text, strips repeated boilerplate, removes near-duplicates and quarantines passages that look like "
        "prompt injections, so retrieved text is always treated as data.",
        "params": [
            {"name": "dedup_threshold", "type": "float", "default": 0.9, "min": 0.7, "max": 0.99,
             "label": "Near-duplicate threshold", "help": "Cosine similarity above which a document is a duplicate."},
        ],
    },
    "chunk": {
        "title": "Chunk documents",
        "category": "data",
        "function": "steps.chunk",
        "description": "Splits documents into retrievable passages.",
        "methods": {
            "fixed": {"label": "Fixed window", "description": "Equal word windows with overlap. Predictable, "
                      "but cuts through sentences."},
            "sentence": {"label": "Sentence-aware", "description": "Packs whole sentences up to the size "
                         "limit. Good default for news and reports."},
            "semantic": {"label": "Semantic", "description": "Starts a new chunk where the topic shifts "
                         "(similarity drop between sentences). Best for long, mixed documents."},
            "late": {"label": "Late chunking", "description": "Embeds chunks with their document context. "
                     "Uses Jina's true late chunking with a Jina key, otherwise a local contextual-pooling "
                     "approximation. Best when passages rely on surrounding context (pronouns, abbreviations)."},
        },
        "default_method": "sentence",
        "params": [
            {"name": "size", "type": "int", "default": 120, "min": 60, "max": 400, "label": "Chunk size (words)"},
            {"name": "overlap", "type": "int", "default": 30, "min": 0, "max": 100, "label": "Overlap (words)",
             "help": "Used by the fixed window only."},
        ],
    },
    "index": {
        "title": "Build the index",
        "category": "retrieval",
        "function": "steps.index",
        "description": "Builds a BM25 keyword index and a vector index over all chunks.",
        "methods": {
            "local": {"label": "Local vectors (LSA)", "description": "Hashed TF-IDF projected with "
                      "randomised SVD. No external calls, no cost; semantic quality is moderate."},
            "openai": {"label": "OpenAI embeddings", "description": "text-embedding-3-small through your "
                       "OpenAI key. Strong multilingual semantics."},
            "jina": {"label": "Jina v3 (late chunking)", "description": "jina-embeddings-v3 with late "
                     "chunking through your Jina key. Context-aware chunk vectors."},
        },
        "default_method": "local",
        "params": [
            {"name": "dims", "type": "int", "default": 192, "min": 64, "max": 384, "label": "LSA dimensions",
             "help": "Local method only."},
        ],
    },
    "queries": {
        "title": "Plan search queries",
        "category": "agent",
        "function": "steps.queries",
        "agent": "Query strategist",
        "description": "An agent turns each research question into precise search queries, including "
        "synonyms and opposing viewpoints, so retrieval is not one-sided.",
        "params": [
            {"name": "per_question", "type": "int", "default": 3, "min": 1, "max": 5, "label": "Queries per question"},
        ],
    },
    "retrieve": {
        "title": "Retrieve evidence",
        "category": "retrieval",
        "function": "steps.retrieve",
        "description": "Runs the queries and assembles a numbered evidence pack [S1], [S2], ... that every "
        "later agent must cite.",
        "tools": ["search_corpus"],
        "methods": {
            "hybrid": {"label": "Hybrid (BM25 + vectors, RRF)", "description": "Fuses keyword and vector "
                       "rankings with Reciprocal Rank Fusion. Robust default."},
            "dense": {"label": "Vectors only", "description": "Semantic matches; misses exact names and numbers."},
            "bm25": {"label": "Keywords only (BM25)", "description": "Exact terms; misses paraphrases."},
        },
        "default_method": "hybrid",
        "params": [
            {"name": "top_k", "type": "int", "default": 6, "min": 2, "max": 12, "label": "Passages per query"},
            {"name": "max_per_doc", "type": "int", "default": 3, "min": 1, "max": 8,
             "label": "Max passages per document", "help": "Keeps one source from dominating."},
            {"name": "max_evidence", "type": "int", "default": 40, "min": 10, "max": 80, "label": "Evidence pack size"},
        ],
    },
    "kg_build": {
        "title": "Build knowledge graph",
        "category": "analysis",
        "function": "steps.kg_build",
        "description": "Extracts entities and their relations into a weighted graph whose every edge "
        "keeps the passages it came from.",
        "methods": {
            "cooccurrence": {"label": "Co-occurrence (statistical)", "description": "Entities linked when "
                             "they appear in the same passage, weighted by PMI and pruned to a significance "
                             "backbone. Deterministic and cheap."},
            "llm_relations": {"label": "LLM relation extraction", "description": "An agent extracts typed "
                              "relations (causes, enables, competes with...) from the top passages."},
            "hybrid": {"label": "Hybrid", "description": "Statistical graph, then typed relations from the "
                       "agent on the strongest passages."},
        },
        "default_method": "cooccurrence",
        "params": [
            {"name": "max_terms", "type": "int", "default": 80, "min": 30, "max": 200, "label": "Max entities"},
            {"name": "min_cooccurrence", "type": "int", "default": 2, "min": 1, "max": 10, "label": "Min co-occurrence"},
            {"name": "backbone_alpha", "type": "float", "default": 0.3, "min": 0.01, "max": 1.0,
             "label": "Backbone significance", "help": "Disparity filter; lower keeps fewer edges."},
            {"name": "relation_passages", "type": "int", "default": 6, "min": 2, "max": 12,
             "label": "Passages for relation extraction"},
        ],
    },
    "kg_analyze": {
        "title": "Analyse graph structure",
        "category": "analysis",
        "function": "steps.kg_analyze",
        "description": "Finds communities (Louvain), central concepts (PageRank) and bridge concepts "
        "between themes (betweenness). Pure code, no LLM.",
        "params": [
            {"name": "resolution", "type": "float", "default": 1.0, "min": 0.3, "max": 2.5,
             "label": "Community resolution", "help": "Higher gives more, smaller themes."},
        ],
    },
    "themes": {
        "title": "Interpret themes",
        "category": "agent",
        "function": "steps.themes",
        "agent": "Theme analyst",
        "description": "An agent names and explains each community using only the passages behind it.",
        "tools": ["kg_neighbors", "search_corpus"],
        "params": [
            {"name": "max_themes", "type": "int", "default": 5, "min": 2, "max": 8, "label": "Themes to interpret"},
        ],
    },
    "council_positions": {
        "title": "Council: positions",
        "category": "council",
        "function": "council.positions",
        "agent": "Council roles",
        "description": "Each stakeholder agent gathers its own evidence with its permitted tools, then "
        "assesses every option.",
        "tools": ["search_corpus", "read_source", "kg_neighbors"],
        "params": [
            {"name": "tool_turns", "type": "int", "default": 2, "min": 0, "max": 3,
             "label": "Tool calls per role", "help": "Bounded research loop before the position is written."},
        ],
    },
    "council_rounds": {
        "title": "Council: deliberation rounds",
        "category": "council",
        "function": "council.rounds",
        "agent": "Council roles",
        "description": "Rebuttal (debate) or anonymous revision (Delphi) rounds. Stance changes are logged.",
        "params": [],
    },
    "council_synthesis": {
        "title": "Council: synthesis",
        "category": "council",
        "function": "council.synthesis",
        "agent": "Chair",
        "description": "Verdicts and agreement are computed in code from the positions; the chair "
        "writes the narrative and must list dissent explicitly.",
        "params": [],
    },
    "scenarios": {
        "title": "Build scenarios",
        "category": "agent",
        "function": "steps.scenarios",
        "agent": "Foresight analyst",
        "description": "Derives drivers from the themes, chooses the two most important and uncertain "
        "as axes (in code) and writes four futures plus a wildcard that bridges distant themes.",
        "params": [
            {"name": "horizon", "type": "int", "default": 2040, "min": 2027, "max": 2075, "label": "Time horizon (year)"},
        ],
    },
    "report": {
        "title": "Write the report",
        "category": "agent",
        "function": "steps.report",
        "agent": "Lead writer",
        "description": "Writes the deliverable from the evidence pack and earlier results. Every factual "
        "sentence must cite [S#].",
        "params": [
            {"name": "style", "type": "enum", "default": "brief", "options": ["brief", "detailed"], "label": "Style"},
            {"name": "max_words", "type": "int", "default": 900, "min": 300, "max": 2000, "label": "Length (words)"},
        ],
    },
    "verify": {
        "title": "Verify citations",
        "category": "guard",
        "function": "guard.verify",
        "description": "Checks every sentence: does each cited source exist and support it? Unsupported "
        "claims are flagged or removed according to the citation policy.",
        "methods": {
            "lexical": {"label": "Lexical support", "description": "Content-word overlap between the claim "
                        "and its cited passages. Free and deterministic."},
            "lexical_llm": {"label": "Lexical + LLM judge", "description": "Borderline claims go to an "
                            "LLM judge that sees only the claim and its sources."},
        },
        "default_method": "lexical",
        "params": [
            {"name": "judge_limit", "type": "int", "default": 8, "min": 0, "max": 20,
             "label": "Max judged claims", "help": "Bounded cost for the LLM judge."},
        ],
    },
    "render": {
        "title": "Render outputs",
        "category": "output",
        "function": "steps.render",
        "description": "Produces the report (Markdown, HTML), the evidence table, graph and council data, "
        "and a zip with the plan and the full trace.",
        "params": [],
    },
}

# Rough LLM calls per step for the estimate shown before approval.
def estimate_calls(kind: str, plan_like: dict[str, Any]) -> int:
    q = max(1, len(plan_like.get("questions", [])))
    council = plan_like.get("council", {}) or {}
    roles = max(1, len(council.get("roles", [])))
    params = plan_like.get("_params", {}).get(kind, {})
    if kind == "queries":
        return q
    if kind == "kg_build":
        return 0 if plan_like.get("_methods", {}).get(kind, "cooccurrence") == "cooccurrence" else 2
    if kind == "themes":
        return int(params.get("max_themes", 5))
    if kind == "council_positions":
        return roles * (1 + int(params.get("tool_turns", 2)))
    if kind == "council_rounds":
        return roles * max(0, int(council.get("rounds", 1)) - 1)
    if kind == "council_synthesis":
        return 1
    if kind == "scenarios":
        return 3
    if kind == "report":
        return 1
    if kind == "verify":
        return int(params.get("judge_limit", 0)) if plan_like.get("_methods", {}).get(kind) == "lexical_llm" else 0
    return 0


def param_defaults(kind: str) -> dict[str, Any]:
    return {p["name"]: p["default"] for p in STEP_KINDS[kind].get("params", [])}


def public_catalog() -> dict[str, Any]:
    return {
        "categories": CATEGORIES,
        "tools": TOOLS,
        "modules": MODULES,
        "protocols": PROTOCOLS,
        "roles": ROLE_LIBRARY,
        "steps": STEP_KINDS,
    }
