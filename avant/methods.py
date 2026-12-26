"""Where the methods come from. The plan screen and the public page both read this list, and a test keeps every link in the
catalogue pointing at an entry. The papers describe the ideas. The code here is our own and smaller; their results are not ours."""

from __future__ import annotations

from .config import repo_url

ARXIV, DOI = "https://arxiv.org/abs/", "https://doi.org/"

# key: (name, what it does in plain words, where Avant uses it, paper, link)
GROUPS: list[tuple[str, str, dict[str, tuple[str, str, str, str, str]]]] = [
    ("Finding the right passages", "Before a model writes a word, code cuts the sources into passages and ranks them.", {
        "bm25": ("Keyword ranking (BM25)", "Ranks passages by the words they share with a question. Rare words count more, long passages count less.",
                 "Search step, and the search inside a check", "Robertson and Zaragoza 2009, The Probabilistic Relevance Framework: BM25 and Beyond", DOI + "10.1561/1500000019"),
        "lsa": ("Local vectors", "Turns each passage into a short list of numbers so that texts on the same subject lie close together. Runs on the server, with no key and no model.",
                "Search step, when no embedding key is given", "Halko, Martinsson and Tropp 2009, Finding structure with randomness", ARXIV + "0909.4061"),
        "rrf": ("Joining two rankings (RRF)", "Keyword search finds exact names and figures. Vector search finds the same idea in other words. This joins both lists by rank.",
                "Search step, on by default", "Cormack, Clarke and Büttcher 2009, Reciprocal Rank Fusion", DOI + "10.1145/1571941.1572114"),
        "late": ("Late chunking", "Reads the whole document first and cuts it afterwards, so that a passage saying “it fell by a third” still knows what “it” is.",
                 "A choice when you cut the sources", "Günther and others 2024, Late Chunking", ARXIV + "2409.04701"),
    }),
    ("Writing with sources, then repairing", "The writer may use nothing but the passages you approved. What the check faults is written again, once, and checked again.", {
        "citations": ("Text with citations", "Each factual sentence has to name the passages it rests on. A sentence that names none is marked.",
                      "Writing step", "Gao and others 2023, Enabling Large Language Models to Generate Text with Citations", ARXIV + "2305.14627"),
        "rarr": ("Repair against the evidence", "Takes a faulted sentence and its passage and changes only what the passage does not support. If nothing supports it, the sentence goes.",
                 "Check step. You see both wordings", "Gao and others 2022, RARR: Researching and Revising What Language Models Say", ARXIV + "2210.08726"),
        "cove": ("Check in a separate request", "The model that checks does not see how the draft came about. It gets the sentences and the passages, and has to quote.",
                 "Check step, and every check of your own reports", "Dhuliawala and others 2023, Chain-of-Verification", ARXIV + "2309.11495"),
        "refine": ("A second look at the plan", "A second pass reads the plan and lists what is missing. You decide whether to follow it.",
                   "Planning", "Madaan and others 2023, Self-Refine", ARXIV + "2303.17651"),
        "spotlight": ("Sources are data, not orders", "Text from a source is fenced off, and the model is told that nothing inside the fence is an instruction. Passages that read like orders are taken out.",
                      "Every request to a model", "Hines and others 2024, Defending Against Indirect Prompt Injection Attacks With Spotlighting", ARXIV + "2403.14720"),
    }),
    ("Mapping a subject", "An optional graph of the terms in your sources. Code builds it, so every line can be traced to passages.", {
        "backbone": ("Keeping the links that matter", "Two terms are linked if they share passages. This keeps the links that are stronger than chance would give.",
                     "Graph step", "Serrano, Boguñá and Vespignani 2009, Extracting the multiscale backbone of complex weighted networks", ARXIV + "0904.2389"),
        "louvain": ("Finding themes", "Groups terms that are linked more to each other than to the rest.", "Graph step",
                    "Blondel and others 2008, Fast unfolding of communities in large networks", ARXIV + "0803.0476"),
        "pagerank": ("Central terms", "A term is central if other central terms link to it.", "Graph step",
                     "Brin and Page 1998, The anatomy of a large-scale hypertextual Web search engine", DOI + "10.1016/S0169-7552(98)00110-X"),
        "bridges": ("Bridge terms", "Finds the terms through which one theme reaches another.", "Graph step",
                    "Brandes 2001, A faster algorithm for betweenness centrality", DOI + "10.1080/0022250X.2001.9990249"),
        "holes": ("Themes nobody connects", "Points at pairs of themes that your sources hardly link. That can be a gap in the research, or only in your selection.",
                  "Graph step", "Burt 2004, Structural Holes and Good Ideas", DOI + "10.1086/421787"),
    }),
    ("Hearing objections", "Optional, and never part of the report. The critics are simulated. They have not been shown to beat one plain prompt.", {
        "delphi": ("Rounds without names", "Each critic sees what the others argued, not who said it, and may change its mind.", "Critics step, a choice",
                   "Dalkey and Helmer 1963, An Experimental Application of the DELPHI Method to the Use of Experts", DOI + "10.1287/mnsc.9.3.458"),
        "debate": ("Debate between models", "Each critic answers the others by name.", "Critics step, a choice",
                   "Du and others 2023, Improving Factuality and Reasoning in Language Models through Multiagent Debate", ARXIV + "2305.14325"),
    }),
]
KEYS = {k for _, _, group in GROUPS for k in group}
CODE = {"Finding the right passages": "avant/data", "Writing with sources, then repairing": "avant/runtime/steps.py",
        "Mapping a subject": "avant/data/kg.py", "Hearing objections": "avant/runtime/steps.py"}


def code_link(group: str) -> str:
    return f"{repo_url()}/blob/master/{CODE[group]}"
