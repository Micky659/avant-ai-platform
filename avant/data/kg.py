"""Knowledge graph: entity extraction, co-occurrence with PMI weights, disparity-filter backbone,
Louvain communities, PageRank, bridges and structural holes. Every edge keeps its evidence passages."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

import networkx as nx

from .text import STOPWORDS, content_words

_CAP = re.compile(r"\b(?:[A-Z][a-zA-Z0-9\-]+|[A-Z]{2,}[0-9]*)(?:\s+(?:of\s+|for\s+|and\s+)?(?:[A-Z][a-zA-Z0-9\-]+|[A-Z]{2,}))*")
_GENERIC = {"the", "this", "these", "however", "in", "for", "and", "but", "a", "an", "it", "we", "our", "they",
            "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
            "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "figure", "table"}


def _candidates(text: str) -> list[str]:
    found = []
    for m in _CAP.finditer(text):
        phrase = m.group(0).strip()
        toks = phrase.split()
        while toks and toks[0].lower() in _GENERIC | STOPWORDS:
            toks = toks[1:]
        if not toks or len(toks) > 5:
            continue
        phrase = " ".join(toks)
        if len(phrase) < 3 and not phrase.isupper():
            continue
        found.append(phrase)
    # noun-like phrases: adjacent content words in the original text (no bridging over stopwords)
    toks = re.findall(r"[A-Za-z][A-Za-z\-]+", text.lower())
    for a, b in zip(toks, toks[1:], strict=False):
        if _termish(a, 4) and _termish(b, 4) and not b.endswith("ing"):
            found.append(f"{a} {b}")
    found.extend(w for w in content_words(text) if _termish(w, 6))
    return found


_VERBISH = {"reduce", "reduces", "increase", "increases", "include", "includes", "depends", "higher", "lower", "larger",
            "smaller", "would", "could", "should", "around", "between", "within", "without", "rather", "several",
            "likely", "unlikely", "based", "using", "making", "become", "becomes", "remain", "remains", "number",
            "percent", "per", "least", "most", "more", "less", "other", "others", "first", "second", "third", "often",
            "already", "really", "given", "found", "shows", "show", "argue", "argues", "calls", "asked", "reports",
            "report", "reported", "estimate", "estimates", "suggest", "suggests", "require", "requires", "across", "towards", "toward", "whether", "because", "although", "though", "therefore", "thus", "while"}


def _termish(w: str, min_len: int) -> bool:
    return (len(w) >= min_len and w not in STOPWORDS and w not in _VERBISH and w not in _GENERIC
            and not w.endswith(("ed", "ly")) and not w.isdigit())


def _key(phrase: str) -> str:
    """Case-folded, with a light plural merge on the last word (scooters -> scooter)."""
    words = phrase.lower().split()
    last = words[-1]
    if len(last) > 4 and last.endswith("s") and not last.endswith(("ss", "us", "is", "ics")):
        words[-1] = last[:-3] + "y" if last.endswith("ies") else last[:-1]
    return " ".join(words)


def extract_terms(chunks: list[dict[str, Any]], max_terms: int) -> tuple[dict[str, str], list[set[str]]]:
    surface: dict[str, Counter] = defaultdict(Counter)
    per_chunk: list[set[str]] = []
    df: Counter = Counter()
    for c in chunks:
        keys = set()
        for phrase in _candidates(c["text"]):
            key = _key(phrase)
            surface[key][phrase] += 1
            keys.add(key)
        per_chunk.append(keys)
        df.update(keys)
    n = max(1, len(chunks))
    scored = {}
    for key, f in df.items():
        if f < 2 or f > 0.5 * n:
            continue
        multi = 1.4 if " " in key or any(ch.isupper() for ch in surface[key].most_common(1)[0][0]) else 1.0
        scored[key] = f * math.log(1 + n / f) * multi
    # drop unigrams fully contained in a kept bigram that is nearly as frequent
    keep = sorted(scored, key=scored.get, reverse=True)
    chosen: list[str] = []
    for key in keep:
        if any(key != k and key in k.split() and df[k] >= 0.8 * df[key] for k in chosen):
            continue
        chosen.append(key)
        if len(chosen) >= max_terms:
            break
    labels = {k: surface[k].most_common(1)[0][0] for k in chosen}
    chosen_set = set(chosen)
    return labels, [s & chosen_set for s in per_chunk]


def disparity_backbone(g: nx.Graph, alpha: float) -> nx.Graph:
    keep = nx.Graph()
    keep.add_nodes_from(g.nodes(data=True))
    strength = {n: sum(d["weight"] for _, _, d in g.edges(n, data=True)) for n in g}
    for u, v, d in g.edges(data=True):
        for a in (u, v):
            k = g.degree(a)
            if k <= 1:
                keep.add_edge(u, v, **d)
                break
            p = d["weight"] / strength[a]
            if (1 - p) ** (k - 1) < alpha:
                keep.add_edge(u, v, **d)
                break
    return keep


def build_graph(chunks: list[dict[str, Any]], max_terms: int = 80, min_cooc: int = 2,
                alpha: float = 0.3) -> nx.Graph:
    labels, per_chunk = extract_terms(chunks, max_terms)
    df = Counter(t for s in per_chunk for t in s)
    pairs: Counter = Counter()
    evidence: dict[tuple[str, str], list[str]] = defaultdict(list)
    for c, terms in zip(chunks, per_chunk, strict=False):
        for a, b in combinations(sorted(terms), 2):
            if a in b or b in a:
                continue
            pairs[(a, b)] += 1
            if len(evidence[(a, b)]) < 4:
                evidence[(a, b)].append(c["id"])
    n = max(1, len(chunks))
    g = nx.Graph()
    for key, label in labels.items():
        g.add_node(key, label=label, df=df[key])
    for (a, b), cnt in pairs.items():
        if cnt < min_cooc:
            continue
        pmi = math.log(cnt * n / (df[a] * df[b]))
        if pmi <= 0:
            continue
        g.add_edge(a, b, weight=float(cnt), pmi=round(pmi, 3), evidence=evidence[(a, b)], relations=[])
    g = disparity_backbone(g, alpha) if g.number_of_edges() > 40 else g
    g.remove_nodes_from([x for x in list(g) if g.degree(x) == 0])
    return g


def add_relations(g: nx.Graph, relations: list[dict[str, str]]) -> int:
    """Attach typed relations from the extraction agent; unknown entities become new nodes."""
    added = 0
    index = {g.nodes[n]["label"].lower(): n for n in g}
    for r in relations:
        a = index.get(r["subject"].lower()) or r["subject"].lower()
        b = index.get(r["object"].lower()) or r["object"].lower()
        if a == b:
            continue
        for node, label in ((a, r["subject"]), (b, r["object"])):
            if node not in g:
                g.add_node(node, label=label, df=1)
                index[label.lower()] = node
        if not g.has_edge(a, b):
            g.add_edge(a, b, weight=1.0, pmi=0.0, evidence=[], relations=[])
        e = g.edges[a, b]
        e["relations"].append({"type": r["relation"], "from": a, "to": b})
        if r.get("source") and r["source"] not in e["evidence"]:
            e["evidence"].append(r["source"])
        added += 1
    return added


def analyze(g: nx.Graph, resolution: float = 1.0) -> dict[str, Any]:
    if g.number_of_nodes() == 0:
        return {"nodes": [], "edges": [], "communities": [], "bridges": [], "holes": []}
    comms = nx.community.louvain_communities(g, weight="weight", resolution=resolution, seed=7)
    comms = sorted(comms, key=len, reverse=True)
    member = {n: i for i, c in enumerate(comms) for n in c}
    pr = nx.pagerank(g, weight="weight")
    k = min(len(g), 120)
    btw = nx.betweenness_centrality(g, k=k if k < len(g) else None, seed=7, weight=None)
    communities = []
    for i, c in enumerate(comms):
        top = sorted(c, key=pr.get, reverse=True)
        sub = g.subgraph(c)
        ev = Counter(cid for _, _, d in sub.edges(data=True) for cid in d["evidence"])
        communities.append({
            "id": i, "size": len(c), "terms": [g.nodes[n]["label"] for n in top[:10]],
            "keys": top[:10], "evidence": [cid for cid, _ in ev.most_common(8)],
            "density": round(nx.density(sub), 3) if len(c) > 1 else 0.0,
        })
    bridges = []
    for n in sorted(g, key=btw.get, reverse=True)[:10]:
        touched = {member[m] for m in g.neighbors(n)} | {member[n]}
        if len(touched) > 1:
            bridges.append({"key": n, "label": g.nodes[n]["label"], "betweenness": round(btw[n], 4),
                            "communities": sorted(touched)})
    holes = []
    big = [c for c in communities if c["size"] >= 3][:6]
    for a, b in combinations(big, 2):
        w = sum(g.edges[u, v]["weight"] for u in comms[a["id"]] for v in g.neighbors(u) if v in comms[b["id"]])
        holes.append({"a": a["id"], "b": b["id"], "link_weight": w,
                      "gap": round(1.0 / (1.0 + w) * math.sqrt(a["size"] * b["size"]), 3)})
    holes.sort(key=lambda h: h["gap"], reverse=True)
    nodes = [{"id": n, "label": d["label"], "df": d["df"], "community": member[n], "pagerank": round(pr[n], 5),
              "betweenness": round(btw[n], 5)} for n, d in g.nodes(data=True)]
    edges = [{"source": u, "target": v, "weight": d["weight"], "pmi": d["pmi"], "evidence": d["evidence"],
              "relations": d["relations"]} for u, v, d in g.edges(data=True)]
    return {"nodes": nodes, "edges": edges, "communities": communities, "bridges": bridges, "holes": holes[:5]}


def neighbors(graph: dict[str, Any], entity: str, limit: int = 8) -> dict[str, Any]:
    """Tool view of the analysed graph for agents (`kg_neighbors`)."""
    ent = _key(entity.strip()) if entity.strip() else ""
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    key = ent if ent in nodes else next((k for k, n in nodes.items() if ent in n["label"].lower()), None)
    if key is None:
        return {"entity": entity, "found": False, "neighbors": []}
    near = []
    for e in graph.get("edges", []):
        if key in (e["source"], e["target"]):
            other = e["target"] if e["source"] == key else e["source"]
            near.append({"label": nodes[other]["label"], "weight": e["weight"],
                         "relations": [r["type"] for r in e["relations"]], "evidence": e["evidence"][:2]})
    near.sort(key=lambda x: x["weight"], reverse=True)
    return {"entity": nodes[key]["label"], "found": True, "community": nodes[key]["community"],
            "neighbors": near[:limit]}
