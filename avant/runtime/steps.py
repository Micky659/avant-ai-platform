"""Prewritten step functions. Each takes the run context and its compiled step, does its work,
and returns a short summary for the run view. Methods and parameters come from the plan."""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

import numpy as np

from .. import export
from ..data import kg as kgmod
from ..data.chunking import chunk_documents
from ..data.index import CorpusIndex
from ..data.scrape import fetch
from ..data.text import normalise, sentences, shorten
from ..data.vectors import JinaEmbedder, LocalEmbedder, OpenAIEmbedder, contextual_pool, hash_vectors
from ..guard import citations
from ..guard.safety import UnsafeURL, looks_like_injection
from ..record.seal import sha256_hex
from ..schemas import DriverSet, QuerySet, RelationSet, RepairSet, ReportDraft, ScenarioSet, Theme
from .context import RunContext


# ------------------------------------------------------------------------ data
def ingest(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    p = step["params"]
    project_dir = ctx.settings.data_dir / "projects" / ctx.project_id
    skipped = 0
    for src in ctx.sources:
        if src["kind"] in ("file", "sample"):
            if "file_reader" not in step["tools"]:
                skipped += 1
                ctx.guard(step["id"], "tool_blocked", f"File reader not permitted; skipped {src['name']}.")
                continue
            path = project_dir / f"{src['id']}.txt"
            if path.exists():
                ctx.docs.append({"id": f"d{len(ctx.docs) + 1}", "title": src["meta"].get("title") or src["name"],
                                 "text": path.read_text(encoding="utf-8"), "url": src["meta"].get("url", ""), "source_name": src["name"]})
        elif src["kind"] == "url":
            if "web_fetch" not in step["tools"]:
                skipped += 1
                ctx.guard(step["id"], "tool_blocked", f"Web fetch not permitted; skipped {src['name']}.")
                continue
            try:
                pages = fetch(src["name"], max_pages=int(p.get("max_pages_per_url", 3)),
                              allow_private=ctx.settings.allow_private_urls, max_kb=ctx.settings.limits.max_page_kb)
            except UnsafeURL as exc:
                ctx.guard(step["id"], "url_blocked", f"{src['name']}: {exc}")
                continue
            for page in pages:
                ctx.docs.append({"id": f"d{len(ctx.docs) + 1}", "title": page.title, "text": page.text,
                                 "url": page.url, "source_name": src["name"]})
            ctx.log(step["id"], f"Fetched {len(pages)} page(s) from {src['name']}")
    total = 0
    kept = []
    for d in ctx.docs:  # corpus cap protects the hosted instance
        if total >= ctx.settings.limits.max_corpus_chars:
            ctx.guard(step["id"], "limit", "Corpus limit reached; remaining documents were not used.")
            break
        d["text"] = d["text"][: ctx.settings.limits.max_corpus_chars - total]
        total += len(d["text"])
        kept.append(d)
    ctx.docs = kept
    if not ctx.docs:
        raise RuntimeError("No usable documents. Add files or links (or load the sample set) and run again.")
    return {"documents": len(ctx.docs), "words": total // 6, "skipped_sources": skipped,
            "titles": [d["title"] for d in ctx.docs[:12]]}


def _boilerplate(docs: list[dict[str, Any]]) -> set[str]:
    """Sentences repeated across at least three documents (headers, footers, disclaimers)."""
    if len(docs) < 3:
        return set()
    seen: dict[str, int] = {}
    for d in docs:
        for s in {re.sub(r"\W+", " ", x).strip().lower() for x in sentences(d["text"])}:
            if len(s.split()) >= 4:
                seen[s] = seen.get(s, 0) + 1
    return {s for s, n in seen.items() if n >= max(3, len(docs) // 2)}


def _demarkdown(text: str) -> str:
    """Headings become sentences ("## Safety" -> "Safety."), emphasis markers go."""
    text = re.sub(r"(?m)^#{1,6}[ \t]*(.+?)[ \t]*$",lambda m: m.group(1) if m.group(1)[-1] in ".:!?" else m.group(1) + ".", text)
    return re.sub(r"(\*\*|__|\*|_)(\S[^*_\n]*?\S|\S)\1", r"\2", text)


def clean(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    quarantined = 0
    for d in ctx.docs:
        d["text"] = _demarkdown(d["text"])
    boiler = _boilerplate(ctx.docs)
    removed_boiler = 0
    for d in ctx.docs:
        kept_s = []
        for para in d["text"].split("\n\n"):
            parts = [x for x in sentences(para) if re.sub(r"\W+", " ", x).strip().lower() not in boiler]
            removed_boiler += len(sentences(para)) - len(parts)
            if parts or not sentences(para):
                kept_s.append(" ".join(parts) if len(parts) != len(sentences(para)) else para)
        d["text"] = "\n\n".join(kept_s)
    for d in ctx.docs:
        paras = []
        for para in normalise(d["text"]).split("\n\n"):
            hit = looks_like_injection(para) if ctx.guardrails.get("injection_shield", True) else None
            if hit:
                quarantined += 1
                ctx.guard(step["id"], "injection_quarantined",
                          f"{d['title']}: removed a passage containing “{hit}”.")
                continue
            paras.append(para)
        d["text"] = "\n\n".join(paras)
    ctx.docs = [d for d in ctx.docs if len(d["text"]) > 80]
    vecs = hash_vectors([d["text"][:20000] for d in ctx.docs], dims=4096)
    sims = vecs @ vecs.T
    drop: set[int] = set()
    thr = float(step["params"].get("dedup_threshold", 0.9))
    for i in range(len(ctx.docs)):
        if i in drop:
            continue
        for j in range(i + 1, len(ctx.docs)):
            if j not in drop and sims[i, j] >= thr:
                drop.add(j)
                ctx.log(step["id"], f"Near-duplicate removed: {ctx.docs[j]['title']} (≈ {ctx.docs[i]['title']})")
    ctx.docs = [d for k, d in enumerate(ctx.docs) if k not in drop]
    return {"documents": len(ctx.docs), "duplicates_removed": len(drop), "passages_quarantined": quarantined,
            "boilerplate_sentences_removed": removed_boiler}


def _is_prose(text: str) -> bool:
    """At least half of the words are made of letters. A table that explains its figures passes, a bare axis does not."""
    if text.count("....") > 2:      # a table of contents
        return False
    words = text.split()
    return sum(bool(re.search(r"[^\W\d_]{2,}", w)) for w in words) >= 0.5 * len(words)


def chunk(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    p = step["params"]
    ctx.chunks = chunk_documents(ctx.docs, step["method"], int(p["size"]), int(p["overlap"]),
                                 ctx.settings.limits.max_chunks)
    if not ctx.chunks:
        raise RuntimeError("Chunking produced no passages.")
    prose = [c for c in ctx.chunks if _is_prose(c["text"])]     # axis labels and number columns from a PDF are no evidence
    dropped = len(ctx.chunks) - len(prose) if prose else 0
    ctx.chunks = prose or ctx.chunks
    lengths = [len(c["text"].split()) for c in ctx.chunks]
    return {"without_sentences": dropped, "method": step["method"], "chunks": len(ctx.chunks), "mean_words": round(float(np.mean(lengths)), 1),
            "example": shorten(ctx.chunks[0]["text"], 220)}


def index(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    method = step["method"]
    late = any(c.get("late") for c in ctx.chunks)
    texts = [f"{c['doc_title']}. {c['text']}" for c in ctx.chunks]
    embedder: Any
    note = ""
    if method == "jina" and ctx.creds.embed_provider == "jina" and ctx.creds.embed_key:
        embedder = JinaEmbedder(ctx.creds.embed_key, late)
        vecs = embedder.fit_chunks(ctx.chunks)
        note = "true late chunking" if late else ""
    elif method == "openai" and ctx.creds.embed_provider == "openai" and ctx.creds.embed_key:
        embedder = OpenAIEmbedder(ctx.creds.embed_key)
        vecs = embedder.fit(texts)
    else:
        if method != "local":
            ctx.guard(step["id"], "fallback", f"No key for {method} embeddings; used local vectors instead.")
        embedder = LocalEmbedder(dims=int(step["params"].get("dims", 192)))
        vecs = embedder.fit(texts)
    if late and not isinstance(embedder, JinaEmbedder):
        vecs = contextual_pool(vecs, ctx.chunks)
        note = "contextual pooling (local late-chunking approximation)"
    ctx.index = CorpusIndex(ctx.chunks, vecs, embedder)
    return {"embedder": embedder.name, "vectors": int(vecs.shape[0]), "dims": int(vecs.shape[1]),
            "bm25_terms": len(ctx.index.bm25.idf), "late_chunking": note or "off"}


# ------------------------------------------------------------------- retrieval
def queries(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    system, instructions = ctx.prompt(step, "queries")
    n = int(step["params"].get("per_question", 3))
    for i, q in enumerate(ctx.questions):
        user = f"{instructions}\n\nResearch question: {q}\nWrite {n} search queries."
        out = ctx.gw.structured("queries", system, user, QuerySet, model_class=step["model_class"],
                                context={"question": q, "n": n})
        ctx.queries[i] = [x.strip() for x in out.queries if x.strip()][:n]
    return {"queries": {ctx.questions[i]: qs for i, qs in ctx.queries.items()}}


def retrieve(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    p = step["params"]
    if "search_corpus" not in step["tools"]:
        raise RuntimeError("Retrieval needs the corpus search tool; it was removed from this step.")
    per_q: dict[str, int] = {}
    for i, q in enumerate(ctx.questions):
        before = len(ctx.evidence)
        for query in [q, *ctx.queries.get(i, [])]:
            for hit in ctx.index.search(query, top_k=int(p["top_k"]), mode=step["method"],
                                        max_per_doc=int(p["max_per_doc"])):
                if len(ctx.evidence) >= int(p["max_evidence"]) and hit["id"] not in ctx._by_chunk:
                    break
                ctx.add_evidence(hit, "retrieval", i)
        per_q[q] = sum(1 for e in ctx.evidence if i in e["questions"])
        ctx.log(step["id"], f"Q{i + 1}: {len(ctx.evidence) - before} new passages")
    docs = {e["doc_id"] for e in ctx.evidence}
    return {"evidence": len(ctx.evidence), "documents_covered": len(docs), "per_question": per_q,
            "gate_hint": "Read the passages and take out what is off topic or unreliable. The pack closes when you "
                         "approve it. Agents cannot add anything afterwards."}


# --------------------------------------------------------------------- graph
def kg_build(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    p = step["params"]
    method = step["method"]
    usable = [c for c in ctx.chunks if not (ctx.sid_for_chunk(c["id"]) is None and c["id"] in ctx._by_chunk)]
    g = kgmod.build_graph(usable, int(p["max_terms"]), int(p["min_cooccurrence"]), float(p["backbone_alpha"]))
    added = 0
    if method in ("llm_relations", "hybrid"):
        system, instructions = ctx.prompt(step, "relations")
        items = ctx.active_evidence()[: int(p["relation_passages"])]
        for start in range(0, len(items), 3):
            batch = items[start : start + 3]
            user = f"{instructions}\n\nPASSAGES:\n{ctx.render_evidence(batch)}"
            out = ctx.gw.structured("relations", system, user, RelationSet, model_class="fast",
                                    context={"passages": [{"sid": e["sid"], "text": e["text"]} for e in batch]})
            rels = []
            for r in out.relations:
                if r.source not in {e["sid"] for e in batch}:
                    ctx.guard(step["id"], "citation", f"Dropped relation citing unknown source {r.source}.")
                    continue
                chunk_id = ctx.evidence_by_sid(r.source)["chunk_id"]
                rels.append({**r.model_dump(), "source": chunk_id})
            added += kgmod.add_relations(g, rels)
        if method == "llm_relations":
            for u, v, d in list(g.edges(data=True)):
                if not d["relations"]:
                    g.remove_edge(u, v)
            g.remove_nodes_from([n for n in list(g) if g.degree(n) == 0])
            if g.number_of_edges() < 5:
                ctx.guard(step["id"], "fallback", "Too few typed relations; kept the co-occurrence graph.")
                g = kgmod.build_graph(usable, int(p["max_terms"]), int(p["min_cooccurrence"]), float(p["backbone_alpha"]))
                kgmod.add_relations(g, [])
    ctx.graph = g
    return {"method": method, "entities": g.number_of_nodes(), "edges": g.number_of_edges(), "typed_relations": added}


def kg_analyze(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    ctx.kg = kgmod.analyze(ctx.graph, float(step["params"].get("resolution", 1.0)))
    ctx.state["outputs"]["kg"] = _kg_for_view(ctx)
    return {"communities": len(ctx.kg["communities"]),
            "central": [n["label"] for n in sorted(ctx.kg["nodes"], key=lambda n: -n["pagerank"])[:8]],
            "bridges": [b["label"] for b in ctx.kg["bridges"][:5]]}


def _kg_for_view(ctx: RunContext) -> dict[str, Any]:
    kg = dict(ctx.kg)
    kg["edges"] = [{**e, "evidence": [ctx.sid_for_chunk(c) or c for c in e["evidence"]]} for e in kg["edges"]]
    kg["themes"] = ctx.themes
    return kg


def _passages_for(ctx: RunContext, chunk_ids: list[str], origin: str, limit: int = 4) -> list[dict[str, Any]]:
    items = []
    for cid in chunk_ids:
        chunk = ctx.index.by_id.get(cid)
        if not chunk:
            continue
        sid = ctx._by_chunk.get(cid) if ctx.frozen else ctx.add_evidence(chunk, origin)
        if sid is None:
            continue  # the graph covers the whole corpus, but agents only quote the approved pack
        e = ctx.evidence_by_sid(sid)
        if not e["excluded"]:
            items.append(e)
        if len(items) >= limit:
            break
    return items


def themes(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    system, instructions = ctx.prompt(step, "themes")
    comms = [c for c in ctx.kg.get("communities", []) if c["size"] >= 3][: int(step["params"]["max_themes"])]
    for c in comms:
        passages = _passages_for(ctx, c["evidence"], "theme")
        if len(passages) < 2 and "search_corpus" in step["tools"]:
            have = {e["sid"] for e in passages}
            passages += [e for e in ctx.search_pack(" ".join(c["terms"][:5]), top_k=3) if e["sid"] not in have]
        if not passages:
            ctx.guard(step["id"], "not_in_pack", f"No approved passage covers the cluster “{', '.join(c['terms'][:3])}”. Skipped.")
            continue
        user = (f"{instructions}\n\nCluster terms (most central first): {', '.join(c['terms'])}\n\n"
                f"PASSAGES:\n{ctx.render_evidence(passages)}")
        out = ctx.gw.structured("themes", system, user, Theme, model_class="balanced",
                                context={"terms": c["terms"], "passages": [{"sid": e["sid"], "text": e["text"]}
                                                                           for e in passages]})
        ctx.themes.append({"community": c["id"], "label": out.label, "summary": out.summary, "terms": c["terms"][:8],
                           "sources": [e["sid"] for e in passages], "size": c["size"]})
    ctx.state["outputs"]["kg"] = _kg_for_view(ctx)
    return {"themes": [t["label"] for t in ctx.themes]}


# ----------------------------------------------------------------- scenarios
def scenarios(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    horizon = int(step["params"]["horizon"])
    if len(ctx.themes) < 2:
        raise RuntimeError("Scenarios need at least two themes from the knowledge graph.")
    sys_d, ins_d = ctx.prompt(step, "drivers")
    theme_text = "\n".join(f"- {t['label']}: {t['summary']} (sources: {', '.join(t['sources'])})" for t in ctx.themes)
    evidence = [ctx.evidence_by_sid(s) for t in ctx.themes for s in t["sources"]]
    user = f"{ins_d}\n\nHorizon: {horizon}\nTHEMES:\n{theme_text}\n\nEVIDENCE:\n{ctx.render_evidence(evidence)}"
    drivers = ctx.gw.structured("drivers", sys_d, user, DriverSet, model_class="balanced",
                                context={"themes": ctx.themes}).drivers
    ranked = sorted(drivers, key=lambda d: d.importance * d.uncertainty, reverse=True)
    axes = [ranked[0]] + [d for d in ranked[1:] if d.name.lower() != ranked[0].name.lower()][:1]
    if len(axes) < 2:
        raise RuntimeError("Need two distinct drivers for the scenario axes.")
    quadrants = [(a, b) for a in axes[0].poles for b in axes[1].poles]
    sys_s, ins_s = ctx.prompt(step, "scenarios")
    qtext = "\n".join(f"{i + 1}. {axes[0].name} = {a}; {axes[1].name} = {b}" for i, (a, b) in enumerate(quadrants))
    user = f"{ins_s}\n\nHorizon: {horizon}\nAXES:\n{qtext}\n\nEVIDENCE:\n{ctx.render_evidence(evidence)}"
    scen = ctx.gw.structured("scenarios", sys_s, user, ScenarioSet, model_class="deep",
                             context={"axes": [a.model_dump() for a in axes], "quadrants": quadrants,
                                      "evidence": [{"sid": e["sid"], "text": e["text"]} for e in evidence],
                                      "horizon": horizon}).scenarios
    wildcard = None
    holes = ctx.kg.get("holes", [])
    by_comm = {t["community"]: t for t in ctx.themes}
    hole = next((h for h in holes if h["a"] in by_comm and h["b"] in by_comm), None)
    if hole:
        ta, tb = by_comm[hole["a"]], by_comm[hole["b"]]
        sys_w, ins_w = ctx.prompt(step, "wildcard")
        ev = [ctx.evidence_by_sid(s) for s in ta["sources"][:2] + tb["sources"][:2]]
        user = (f"{ins_w}\n\nTheme A: {ta['label']} — {ta['summary']}\nTheme B: {tb['label']} — {tb['summary']}\n"
                f"Horizon: {horizon}\n\nEVIDENCE:\n{ctx.render_evidence(ev)}")
        out = ctx.gw.structured("wildcard", sys_w, user, ScenarioSet, model_class="balanced",
                                context={"a": ta, "b": tb, "evidence": [{"sid": e["sid"], "text": e["text"]} for e in ev],
                                         "horizon": horizon})
        wildcard = {**out.scenarios[0].model_dump(), "themes": [ta["label"], tb["label"]], "gap": hole["gap"]}
    ctx.scenarios = {
        "horizon": horizon,
        "drivers": [d.model_dump() for d in drivers],
        "axes": [a.model_dump() for a in axes],
        "quadrants": [{"poles": list(q), **s.model_dump()} for q, s in zip(quadrants, scen, strict=False)],
        "wildcard": wildcard,
    }
    ctx.state["outputs"]["scenarios"] = ctx.scenarios
    return {"axes": [a.name for a in axes], "scenarios": [s.name for s in scen],
            "wildcard": wildcard["name"] if wildcard else None}


# -------------------------------------------------------------------- report
def report(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    system, instructions = ctx.prompt(step, "report")
    p = step["params"]
    blocks, shown = [], {}
    ev_by_q: dict[str, list[dict[str, Any]]] = {}
    for i, q in enumerate(ctx.questions):
        items = [e for e in ctx.active_evidence() if i in e["questions"]][:10]
        ev_by_q[q] = items
        shown.update({e["sid"]: e for e in items})
        blocks.append(f"QUESTION {i + 1}: {q}\nPassages found for it: {', '.join(e['sid'] for e in items) or 'none'}")
    blocks.append("EVIDENCE:\n" + ctx.render_evidence(sorted(shown.values(), key=lambda e: int(e["sid"][1:]))))
    extra = []
    if ctx.themes:
        extra.append("THEMES FROM THE KNOWLEDGE GRAPH:\n" + "\n".join(
            f"- {t['label']}: {t['summary']}" for t in ctx.themes))
    if ctx.scenarios:
        extra.append("SCENARIOS:\n" + "\n".join(f"- {s['name']}: {shorten(s['narrative'], 300)}"
                                               for s in ctx.scenarios["quadrants"]))
    user = (f"{instructions}\n\nStyle: {p['style']}, about {p['max_words']} words. Audience: "
            f"{ctx.spec.get('audience', 'researchers')}.\nObjective: {ctx.spec['objective']}\n\n" + "\n\n".join(blocks)
            + ("\n\n" + "\n\n".join(extra) if extra else "")
            + "\n\nWrite the report: a title, an executive summary, one section per question (plus a section on the "
              "scenarios if given), and limitations.")
    draft = ctx.gw.structured("report", system, user, ReportDraft, model_class=step["model_class"], max_tokens=12000,
                              context={"questions": ctx.questions,
                                       "evidence_by_q": {q: [{"sid": e["sid"], "text": e["text"]} for e in v]
                                                         for q, v in ev_by_q.items()},
                                       "themes": ctx.themes, "scenarios": ctx.scenarios,
                                       "objective": ctx.spec["objective"]})
    ctx.report_draft = draft.model_dump()
    words = sum(len(p_.text.split()) for s in draft.sections for p_ in s.paragraphs)
    return {"title": draft.title, "sections": [s.heading for s in draft.sections], "words": words}


REPAIR = ("source_says_otherwise", "worth_a_look", "uncited", "invalid_ref")


def _repair(ctx: RunContext, step: dict[str, Any], checked: dict[str, Any]) -> list[dict[str, Any]]:
    """The writer gets its doubtful sentences back, each with the objection and the approved passages, and may reword or drop
    them. The changed draft is then checked again from the start, so a repair earns nothing by being a repair."""
    parts = [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]]
    bad = [s for part in parts for s in part if s["status"] in REPAIR][:24]
    if not bad:
        return []
    pack = {e["sid"]: e for e in ctx.active_evidence()}
    rows, shown = [], {}
    for n, s in enumerate(bad, 1):
        near = [c for c in s["cites"] if c in pack] or [e["sid"] for e in ctx.search_pack(s["text"], top_k=3)]
        shown.update({c: pack[c] for c in near})
        rows.append(f"SENTENCE {n}: {s['text']}\nOBJECTION: {s['note'] or citations.STATUS_TEXT[s['status']]}\nPASSAGES: {', '.join(near) or 'none'}")
    system, instructions = ctx.prompt(step, "repair")
    user = (f"{instructions}\n\n" + "\n\n".join(rows) + "\n\nEVIDENCE:\n"
            + ctx.render_evidence(sorted(shown.values(), key=lambda e: int(e["sid"][1:]))))
    answer = ctx.gw.structured("repair", system, user, RepairSet, model_class="deep", max_tokens=6000,
                               context={"sentences": [s["text"] for s in bad]})
    done, d = [], ctx.report_draft
    for r in answer.repairs:
        if not 1 <= r.n <= len(bad):
            continue
        old, new = bad[r.n - 1], " ".join(r.text.split())
        if new == old["text"]:
            continue
        places = [(d, "executive_summary")] + [(p, "text") for sec in d["sections"] for p in sec["paragraphs"]]
        for holder, key in places:
            if old["text"] in holder[key]:
                holder[key] = re.sub(r"  +", " ", holder[key].replace(old["text"], new, 1)).strip()
                done.append({"before": old["text"], "after": new, "status": old["status"], "why": old["note"]})
                break
    for sec in d["sections"]:
        sec["paragraphs"] = [p for p in sec["paragraphs"] if p["text"]]
    return done


def verify(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    g = ctx.guardrails
    gw = ctx.gw if step["method"] == "checker" and not ctx.creds.simulated else None
    pack = ctx.active_evidence()  # an excluded passage counts as unknown, so sentences that cite it are removed
    checked = citations.verify(ctx.report_draft, pack, g["citation_policy"], float(g["min_shared"]), gw)
    repairs: list[dict[str, Any]] = []
    for _ in range(int(step["params"].get("repair_rounds", 0)) if gw and "repair" in step["prompts"] else 0):
        done = _repair(ctx, step, checked)
        if not done:
            break
        repairs += done
        ctx.log(step["id"], f"{len(done)} doubtful sentences went back to the writer. Checking the whole report again.")
        checked = citations.verify(ctx.report_draft, pack, g["citation_policy"], float(g["min_shared"]), gw)
    now = {s["text"]: s["status"] for part in [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]] for s in part}
    for r in repairs:
        r["result"] = now.get(r["after"], "") if r["after"] else "dropped"
    checked["repairs"] = repairs
    for part in [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]]:
        for s in part:
            if s["removed"]:
                ctx.guard(step["id"], "claim_removed", f"{citations.STATUS_TEXT[s['status']]}: {shorten(s['text'], 140)}")
    ctx.checked = checked
    put_report(ctx)
    c = checked["counts"]
    return {"result": citations.summary_line(checked), "removed": c["removed"], "uncited": c["uncited"], "repaired": len(repairs),
            "gate_hint": "Read the full report below. Approve it to release the files, or return it. Your name goes on it."}


# -------------------------------------------------------------------- render
def notices(ctx: RunContext) -> list[str]:
    """Printed at the top of every output and on every page. Nothing leaves without them."""
    out = []
    if ctx.creds.simulated or ctx.state.get("simulated"):
        out.append("Simulation: no language model was used. The sentences are cut from the sources and prove nothing.")
    gates = [s.get("gate") for s in ctx.state["steps"].values() if (s.get("gate") or {}).get("approved")]
    release = next((g for k, g in ((k, v.get("gate")) for k, v in ctx.state["steps"].items()) if k == "verify" and g), None)
    if not release or not release.get("approved"):
        out.append("Not reviewed by a person.")
    elif not ctx.guardrails.get("evidence_gate", True) or len(gates) < 2:
        out.append("The evidence behind this report was not reviewed by a person.")
    if ctx.scenarios:
        out.append("Scenarios are written by software. They are not forecasts.")
    return out


def put_report(ctx: RunContext) -> None:
    title = ctx.report_draft["title"]
    limits = ctx.report_draft.get("limitations", [])
    ctx.state["outputs"]["report"] = {
        "title": title, "checked": ctx.checked, "limitations": limits, "notices": notices(ctx),
        "markdown": citations.to_markdown(title, ctx.checked, limits, ctx.evidence, notices(ctx))}
    ctx.state["outputs"]["evidence"] = ctx.evidence


def render(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    put_report(ctx)  # again, because the release gate has closed since
    rep = ctx.state["outputs"]["report"]
    gate = (ctx.state["steps"].get("verify") or {}).get("gate") or {}
    released = f"Released by {gate['name']}{', ' + gate['role'] if gate.get('role') else ''} (typed, not verified)" \
        if gate.get("name") else ""
    files: dict[str, str | bytes] = export.report_files(rep["title"], rep["markdown"], rep["notices"], released)
    dump = lambda x: json.dumps(x, indent=1, ensure_ascii=False)  # noqa: E731
    files["evidence.json"] = dump(ctx.evidence)
    if ctx.kg:
        files["knowledge_graph.json"] = dump(ctx.state["outputs"]["kg"])
    if ctx.council:
        files["simulated_objections.json"] = dump(ctx.council)
    if ctx.scenarios:
        files["scenarios.json"] = dump(ctx.scenarios)
    files["run_spec.json"] = dump(ctx.spec)
    files["guardrail_log.json"] = dump(ctx.state["guardrails"])
    for name, content in files.items():
        ctx.write(name, content)
    ctx.state["outputs"]["files"] = sorted(files)
    return {"files": sorted(files)}


def finish(ctx: RunContext, status: str) -> None:
    """After the last step or a stop: the complete trace, a list of hashes, and the zip.

    The full prompts and answers may hold personal data from the sources, so they go into a file of their own that
    is not part of the zip.
    """
    store, rid = ctx.store, ctx.run_id
    events = [{k: e[k] for k in ("seq", "ts", "type", "step", "data")} for e in store.all_events(rid)]
    ctx.write("trace.json", json.dumps({"run": rid, "status": status, "usage": ctx.gw.usage(), "calls": store.calls(rid),
                                        "events": events}, indent=1, default=str))
    with open(ctx.out_dir / "full_calls.jsonl", "w", encoding="utf-8") as f:
        for c in store.calls(rid):
            f.write(json.dumps(store.call(c["id"]), ensure_ascii=False, default=str) + "\n")
    if status != "done":
        return
    names = [n for n in ctx.state["outputs"]["files"] if n not in ("manifest.json", "avant_outputs.zip")]
    names = sorted({*names, "trace.json"})
    manifest = {n: sha256_hex((ctx.out_dir / n).read_bytes()) for n in [*names, "full_calls.jsonl"]}
    ctx.write("manifest.json", json.dumps({"run": rid, "sha256": manifest}, indent=1))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in [*names, "manifest.json"]:
            z.write(ctx.out_dir / n, n)
    ctx.write("avant_outputs.zip", buf.getvalue())
    ctx.state["outputs"]["files"] = [*names, "manifest.json", "avant_outputs.zip"]
