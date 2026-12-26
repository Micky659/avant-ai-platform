"""The building blocks the planner may choose from.

The planner never invents code: it picks step kinds, methods, tools, council protocols and
roles from this catalogue, and the orchestrator binds each choice to a prewritten function and
prompt template. Every entry carries the description and trade-off the plan studio shows.
"""

from __future__ import annotations

from typing import Any

CATEGORIES = {
    "data": {"label": "Data", "color": "#2F6F8F"},
    "retrieval": {"label": "Retrieval", "color": "#0F766E"},
    "analysis": {"label": "Analysis", "color": "#5B8C3A"},
    "agent": {"label": "Agent", "color": "#8E3B6A"},
    "council": {"label": "Council", "color": "#D08A1E"},
    "guard": {"label": "Guardrail", "color": "#C8431A"},
    "output": {"label": "Output", "color": "#5E6B66"},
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
        "label": "Search in the passages",
        "description": "Searches your sources and returns numbered passages that have "
        "to be cited.",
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
        "label": "Report with citations",
        "description": "Finds passages for each question and writes the report from them. Always on.",
        "locked": True,
    },
    "knowledge_graph": {
        "label": "Graph of the subject",
        "description": "Shows which terms and themes belong together, which ones connect them, and where your sources leave a gap.",
    },
    "council": {
        "label": "Simulated critics",
        "description": "Invented roles read the evidence and say where they would push back. For your preparation, never in the report.",
    },
    "scenarios": {
        "label": "Scenarios",
        "description": "Four pictures of the future along the two most uncertain and important drivers, and one that fits no box.",
    },
}

PROTOCOLS: dict[str, dict[str, Any]] = {
    "independent_chair": {
        "label": "Separate objections",
        "description": "Each simulated role reads the approved evidence on its own and writes down where it would push back. "
        "A last pass merges duplicates and keeps at most eight objections.",
        "stages": ["Evidence per role", "Separate positions", "List of objections"],
        "when": "Preparing for a meeting or a consultation.",
        "rounds": 1,
    },
    "structured_debate": {
        "label": "Debate (frozen)",
        "ref": "debate",
        "description": "As above, then each role reads what the others argued and may revise. Not developed further.",
        "stages": ["Separate positions", "Rebuttal", "List of objections"],
        "when": "Only for comparison with earlier runs.",
        "rounds": 2,
    },
    "delphi": {
        "label": "Delphi rounds (frozen)",
        "ref": "delphi",
        "description": "As above, but the roles see the others' arguments without names. Not developed further.",
        "stages": ["Separate positions", "Revision rounds", "List of objections"],
        "when": "Only for comparison with earlier runs.",
        "rounds": 3,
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
        "title": "Read the sources",
        "category": "data",
        "function": "steps.ingest",
        "description": "Reads your files, the documents you picked and the pages behind your links.",
        "tools": ["file_reader", "web_fetch"],
        "params": [
            {"name": "max_pages_per_url", "type": "int", "default": 3, "min": 1, "max": 4,
             "label": "Pages per URL", "help": "Same-site links followed one level deep."},
        ],
    },
    "clean": {
        "title": "Clean and screen",
        "category": "guard",
        "function": "steps.clean",
        "description": "Removes repeated headers and duplicate passages, and sets aside text that reads like an order to a model.",
        "params": [
            {"name": "dedup_threshold", "type": "float", "default": 0.9, "min": 0.7, "max": 0.99,
             "label": "Near-duplicate threshold", "help": "Cosine similarity above which a document is a duplicate."},
        ],
    },
    "chunk": {
        "title": "Cut into passages",
        "category": "data",
        "function": "steps.chunk",
        "description": "Cuts each document into passages that can be found, quoted and shown to you.",
        "methods": {
            "fixed": {"label": "Fixed window", "description": "Equal word windows with overlap. Predictable, "
                      "but cuts through sentences."},
            "sentence": {"label": "Sentence-aware", "description": "Packs whole sentences up to the size "
                         "limit. Good default for news and reports."},
            "semantic": {"label": "Semantic", "description": "Starts a new chunk where the topic shifts "
                         "(similarity drop between sentences). Best for long, mixed documents."},
            "late": {"label": "Late chunking", "ref": "late", "description": "Embeds chunks with their document context. "
                     "Uses Jina's true late chunking with a Jina key, otherwise a local contextual-pooling "
                     "approximation. Best when passages rely on surrounding context (pronouns, abbreviations)."},
        },
        "default_method": "sentence",
        "params": [
            {"name": "size", "type": "int", "default": 120, "min": 60, "max": 400, "label": "Words per passage"},
            {"name": "overlap", "type": "int", "default": 30, "min": 0, "max": 100, "label": "Overlap (words)",
             "help": "Used by the fixed window only."},
        ],
    },
    "index": {
        "title": "Prepare the search",
        "category": "retrieval",
        "function": "steps.index",
        "description": "Makes the passages searchable twice: by the words they use and by what they are about.",
        "methods": {
            "local": {"label": "Local vectors (LSA)", "ref": "lsa", "description": "Hashed TF-IDF projected with "
                      "randomised SVD. No external calls, no cost; semantic quality is moderate."},
            "openai": {"label": "OpenAI embeddings", "description": "text-embedding-3-small through your "
                       "OpenAI key. Strong multilingual semantics."},
            "jina": {"label": "Jina v3 (late chunking)", "ref": "late", "description": "jina-embeddings-v3 with late "
                     "chunking through your Jina key. Context-aware chunk vectors."},
        },
        "default_method": "local",
        "params": [
            {"name": "dims", "type": "int", "default": 192, "min": 64, "max": 384, "label": "LSA dimensions",
             "help": "Local method only."},
        ],
    },
    "queries": {
        "title": "Plan the searches",
        "category": "agent",
        "function": "steps.queries",
        "agent": "Query strategist",
        "description": "A model turns each question into several searches, with synonyms and the opposite view, so that the "
        "result is not one-sided.",
        "params": [
            {"name": "per_question", "type": "int", "default": 3, "min": 1, "max": 5, "label": "Searches per question"},
        ],
    },
    "retrieve": {
        "title": "Find the passages",
        "category": "retrieval",
        "function": "steps.retrieve",
        "description": "Runs the searches and numbers the best passages. You read them and take out what does not belong. The "
        "report may use nothing else.",
        "tools": ["search_corpus"],
        "methods": {
            "hybrid": {"label": "Words and meaning together", "ref": "rrf", "description": "Joins a keyword "
                       "ranking (BM25) and a vector ranking by reciprocal rank. A good default."},
            "dense": {"label": "Meaning only", "description": "Vector search. Misses exact names and numbers."},
            "bm25": {"label": "Words only", "ref": "bm25", "description": "Keyword search, BM25. Misses the same idea in other words."},
        },
        "default_method": "hybrid",
        "params": [
            {"name": "top_k", "type": "int", "default": 6, "min": 2, "max": 12, "label": "Passages per search"},
            {"name": "max_per_doc", "type": "int", "default": 3, "min": 1, "max": 8,
             "label": "At most from one document", "help": "Keeps one source from dominating."},
            {"name": "max_evidence", "type": "int", "default": 40, "min": 10, "max": 80, "label": "Passages in all"},
        ],
    },
    "kg_build": {
        "title": "Draw a graph of the subject",
        "category": "analysis",
        "function": "steps.kg_build",
        "description": "Links terms that belong together. Each link keeps the passages it came from.",
        "methods": {
            "cooccurrence": {"label": "Co-occurrence (statistical)", "ref": "backbone", "description": "Entities linked when "
                             "they appear in the same passage, weighted by PMI and pruned to a significance "
                             "backbone. Deterministic and cheap."},
            "llm_relations": {"label": "LLM relation extraction", "description": "An agent extracts typed "
                              "relations (causes, enables, competes with...) from the top passages."},
            "hybrid": {"label": "Hybrid", "description": "Statistical graph, then typed relations from the "
                       "agent on the strongest passages."},
        },
        "default_method": "cooccurrence",
        "params": [
            {"name": "max_terms", "type": "int", "default": 80, "min": 30, "max": 200, "label": "Terms in the graph"},
            {"name": "min_cooccurrence", "type": "int", "default": 2, "min": 1, "max": 10, "label": "Passages two terms must share"},
            {"name": "backbone_alpha", "type": "float", "default": 0.3, "min": 0.01, "max": 1.0,
             "label": "Backbone significance", "help": "Disparity filter; lower keeps fewer edges."},
            {"name": "relation_passages", "type": "int", "default": 6, "min": 2, "max": 12,
             "label": "Passages for relation extraction"},
        ],
    },
    "kg_analyze": {
        "title": "Find its themes",
        "category": "analysis",
        "function": "steps.kg_analyze",
        "description": "Finds groups of terms, the central ones and those that connect two groups. Code only, no model.",
        "params": [
            {"name": "resolution", "type": "float", "default": 1.0, "min": 0.3, "max": 2.5,
             "label": "Community resolution", "help": "Higher gives more, smaller themes."},
        ],
    },
    "themes": {
        "title": "Name the themes",
        "category": "agent",
        "function": "steps.themes",
        "agent": "Theme analyst",
        "description": "A model names and explains each group, using only the passages behind it.",
        "tools": ["kg_neighbors", "search_corpus"],
        "params": [
            {"name": "max_themes", "type": "int", "default": 5, "min": 2, "max": 8, "label": "Themes to interpret"},
        ],
    },
    "council_positions": {
        "title": "Simulated critics read",
        "category": "council",
        "function": "council.positions",
        "agent": "Council roles",
        "description": "Each simulated role looks things up with the tools you allow and then judges every option.",
        "tools": ["search_corpus", "read_source", "kg_neighbors"],
        "params": [
            {"name": "tool_turns", "type": "int", "default": 2, "min": 0, "max": 3,
             "label": "Tool calls per role", "help": "Bounded research loop before the position is written."},
        ],
    },
    "council_rounds": {
        "title": "Simulated critics answer",
        "category": "council",
        "function": "council.rounds",
        "agent": "Council roles",
        "description": "The roles react to each other, by name or without names. Every change of mind is logged.",
        "params": [],
    },
    "council_synthesis": {
        "title": "Collect the objections",
        "category": "council",
        "function": "council.synthesis",
        "agent": "Chair",
        "description": "Merges what the critics said into at most eight objections. They stay outside the report.",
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
        "description": "A model writes the report from the approved passages. Each factual sentence has to name its passage.",
        "params": [
            {"name": "style", "type": "enum", "default": "brief", "options": ["brief", "detailed"], "label": "Style"},
            {"name": "max_words", "type": "int", "default": 900, "min": 300, "max": 2000, "label": "Length (words)"},
        ],
    },
    "verify": {
        "title": "Check and repair the report",
        "category": "guard",
        "function": "guard.verify",
        "agent": "Lead writer",
        "description": "Compares every sentence with the approved passages. Doubtful sentences go back to the writer with the "
        "objection, and the changed report is checked again. What a passage still contradicts is taken out.",
        "methods": {
            "checker": {"label": "Claim checker", "ref": "cove", "description": "A model reads the report beside the passages; code confirms "
                        "each quotation and compares numbers and names. One call for every 60 sentences."},
            "words": {"label": "Word counting", "description": "Counts shared words. Free, and it says nothing about meaning."},
        },
        "default_method": "checker",
        "params": [
            {"name": "repair_rounds", "type": "int", "default": 1, "min": 0, "max": 2, "label": "Repair rounds",
             "help": "How often doubtful sentences go back to the writer. 0 only checks."},
        ],
    },
    "render": {
        "title": "Make the files",
        "category": "output",
        "function": "steps.render",
        "description": "Writes the report as Word, PDF, web page and text, and packs the passages, the plan and every model call.",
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
        return 1 + 2 * int(params.get("repair_rounds", 1)) if plan_like.get("_methods", {}).get(kind) == "checker" else 0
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
