"""Prewritten step functions. Each takes the run context and its compiled step, does its work,
and returns a short summary for the run view. Methods and parameters come from the plan."""

from __future__ import annotations

import html
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import markdown as md
import numpy as np

from ..data import kg as kgmod
from ..data.chunking import chunk_documents
from ..data.index import CorpusIndex
from ..data.ingest import parse_file
from ..data.scrape import fetch
from ..data.text import normalise, sentences, shorten
from ..data.vectors import JinaEmbedder, LocalEmbedder, OpenAIEmbedder, contextual_pool, hash_vectors
from ..guard import citations
from ..guard.safety import UnsafeURL, looks_like_injection
from ..schemas import DriverSet, QuerySet, RelationSet, ReportDraft, ScenarioSet, Theme, Verdict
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
                                 "text": path.read_text(encoding="utf-8"), "url": "", "source_name": src["name"]})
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


def chunk(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    p = step["params"]
    ctx.chunks = chunk_documents(ctx.docs, step["method"], int(p["size"]), int(p["overlap"]),
                                 ctx.settings.limits.max_chunks)
    if not ctx.chunks:
        raise RuntimeError("Chunking produced no passages.")
    lengths = [len(c["text"].split()) for c in ctx.chunks]
    return {"method": step["method"], "chunks": len(ctx.chunks), "mean_words": round(float(np.mean(lengths)), 1),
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
            "gate_hint": "Review the evidence pack. Exclude passages that are off-topic or unreliable; agents "
                         "will only see what you keep."}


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
        sid = ctx.add_evidence(chunk, origin)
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
        if not passages and "search_corpus" in step["tools"]:
            res = ctx.tool("search_corpus", step["tools"], "Theme analyst", query=" ".join(c["terms"][:5]))
            passages = [ctx.evidence_by_sid(r["id"]) for r in res.get("results", [])[:3]]
        user = (f"{instructions}\n\nCluster terms (most central first): {', '.join(c['terms'])}\n\n"
                f"PASSAGES:\n{ctx.render_evidence(passages, 700)}")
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
    user = f"{ins_d}\n\nHorizon: {horizon}\nTHEMES:\n{theme_text}\n\nEVIDENCE:\n{ctx.render_evidence(evidence, 500)}"
    drivers = ctx.gw.structured("drivers", sys_d, user, DriverSet, model_class="balanced",
                                context={"themes": ctx.themes}).drivers
    ranked = sorted(drivers, key=lambda d: d.importance * d.uncertainty, reverse=True)
    axes = [ranked[0]] + [d for d in ranked[1:] if d.name.lower() != ranked[0].name.lower()][:1]
    if len(axes) < 2:
        raise RuntimeError("Need two distinct drivers for the scenario axes.")
    quadrants = [(a, b) for a in axes[0].poles for b in axes[1].poles]
    sys_s, ins_s = ctx.prompt(step, "scenarios")
    qtext = "\n".join(f"{i + 1}. {axes[0].name} = {a}; {axes[1].name} = {b}" for i, (a, b) in enumerate(quadrants))
    user = f"{ins_s}\n\nHorizon: {horizon}\nAXES:\n{qtext}\n\nEVIDENCE:\n{ctx.render_evidence(evidence, 500)}"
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
                f"Horizon: {horizon}\n\nEVIDENCE:\n{ctx.render_evidence(ev, 500)}")
        out = ctx.gw.structured("wildcard", sys_w, user, ScenarioSet, model_class="balanced",
                                context={"a": ta, "b": tb, "evidence": [{"sid": e["sid"], "text": e["text"]} for e in ev],
                                         "horizon": horizon})
        wildcard = {**out.scenarios[0].model_dump(), "themes": [ta["label"], tb["label"]], "gap": hole["gap"]}
    ctx.scenarios = {
        "horizon": horizon,
        "drivers": [d.model_dump() for d in drivers],
        "axes": [a.model_dump() for a in axes],
        "quadrants": [{"poles": list(q), **s.model_dump()} for q, s in zip(quadrants, scen)],
        "wildcard": wildcard,
    }
    ctx.state["outputs"]["scenarios"] = ctx.scenarios
    return {"axes": [a.name for a in axes], "scenarios": [s.name for s in scen],
            "wildcard": wildcard["name"] if wildcard else None}


# -------------------------------------------------------------------- report
def report(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    system, instructions = ctx.prompt(step, "report")
    p = step["params"]
    blocks = []
    ev_by_q: dict[str, list[dict[str, Any]]] = {}
    for i, q in enumerate(ctx.questions):
        items = [e for e in ctx.active_evidence() if i in e["questions"]][:10]
        ev_by_q[q] = items
        blocks.append(f"QUESTION {i + 1}: {q}\nEVIDENCE:\n{ctx.render_evidence(items, 700)}")
    extra = []
    if ctx.themes:
        extra.append("THEMES FROM THE KNOWLEDGE GRAPH:\n" + "\n".join(
            f"- {t['label']}: {t['summary']}" for t in ctx.themes))
    if ctx.council:
        syn = ctx.council["synthesis"]
        extra.append("STAKEHOLDER COUNCIL (simulated):\n" + syn["summary"] + "\nVerdicts: " + "; ".join(
            f"{o}: {v['verdict']} ({v['counts']})" for o, v in ctx.council["verdicts"].items()))
    if ctx.scenarios:
        extra.append("SCENARIOS:\n" + "\n".join(f"- {s['name']}: {shorten(s['narrative'], 300)}"
                                               for s in ctx.scenarios["quadrants"]))
    user = (f"{instructions}\n\nStyle: {p['style']}, about {p['max_words']} words. Audience: "
            f"{ctx.spec.get('audience', 'researchers')}.\nObjective: {ctx.spec['objective']}\n\n" + "\n\n".join(blocks)
            + ("\n\n" + "\n\n".join(extra) if extra else "")
            + "\n\nWrite the report: a title, an executive summary, one section per question (plus a section on the "
              "council or scenarios if given), and limitations.")
    draft = ctx.gw.structured("report", system, user, ReportDraft, model_class=step["model_class"], max_tokens=12000,
                              context={"questions": ctx.questions,
                                       "evidence_by_q": {q: [{"sid": e["sid"], "text": e["text"]} for e in v]
                                                         for q, v in ev_by_q.items()},
                                       "themes": ctx.themes, "council": ctx.council, "scenarios": ctx.scenarios,
                                       "objective": ctx.spec["objective"]})
    ctx.report_draft = draft.model_dump()
    words = sum(len(p_.text.split()) for s in draft.sections for p_ in s.paragraphs)
    return {"title": draft.title, "sections": [s.heading for s in draft.sections], "words": words}


def verify(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    g = ctx.guardrails
    judge = None
    if step["method"] == "lexical_llm":
        system, _ = ctx.prompt(step, "judge")

        def judge(claim: str, sources: list[str]) -> bool:
            user = "CLAIM:\n" + claim + "\n\nSOURCES:\n" + "\n\n".join(
                f"<<<SOURCE\n{shorten(s, 900)}\nSOURCE>>>" for s in sources)
            return ctx.gw.structured("judge", system, user, Verdict, model_class="fast",
                                     context={"claim": claim, "sources": sources}).supported

    checked = citations.verify(ctx.report_draft, ctx.active_evidence() + [e for e in ctx.evidence if e["excluded"]],
                               g["citation_policy"], float(g["min_support"]), judge,
                               int(step["params"].get("judge_limit", 0)))
    excluded = {e["sid"] for e in ctx.evidence if e["excluded"]}
    for part in [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]]:
        for s in part:
            if set(s["cites"]) & excluded and not s["removed"]:
                s["removed"] = True
                s["status"] = "invalid_ref"
                checked["counts"]["removed"] += 1
                ctx.guard(step["id"], "citation", "Removed a sentence citing an excluded passage.")
    for part in [checked["summary"]] + [p for s in checked["sections"] for p in s["paragraphs"]]:
        for s in part:
            if s["removed"]:
                ctx.guard(step["id"], "claim_removed", f"{s['status']}: {shorten(s['text'], 140)}")
    ctx.checked = checked
    title = ctx.report_draft["title"]
    md_text = citations.to_markdown(title, checked, ctx.report_draft.get("limitations", []), ctx.evidence)
    ctx.state["outputs"]["report"] = {"title": title, "checked": checked, "markdown": md_text,
                                      "limitations": ctx.report_draft.get("limitations", [])}
    ctx.state["outputs"]["evidence"] = ctx.evidence
    c = checked["counts"]
    return {"grounded_ratio": checked["grounded_ratio"], "supported": c["supported"], "weak": c["weak"],
            "uncited": c["uncited"], "removed": c["removed"], "judged": c["judged"],
            "gate_hint": "Read the checked report. Approve to release the outputs, or reject to stop."}


# -------------------------------------------------------------------- render
HTML_SHELL = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:820px;margin:40px auto;padding:0 20px;color:#1e293b}}
h1{{font-size:28px}}h2{{margin-top:32px;border-bottom:1px solid #e2e8f0;padding-bottom:4px}}
li{{margin:6px 0}}code{{background:#f1f5f9;padding:1px 4px}}em{{color:#64748b}}</style></head>
<body>{body}<p><em>Generated by Avant AI Platform. Simulated stakeholder positions are evidence-informed simulations,
not statements by real organisations.</em></p></body></html>"""


def render(ctx: RunContext, step: dict[str, Any]) -> dict[str, Any]:
    rep = ctx.state["outputs"]["report"]
    files = {"report.md": rep["markdown"],
             "report.html": HTML_SHELL.format(title=html.escape(rep["title"]),
                                              body=md.markdown(html.escape(rep["markdown"], quote=False)))}
    files["evidence.json"] = json.dumps(ctx.evidence, indent=1, ensure_ascii=False)
    if ctx.kg:
        files["knowledge_graph.json"] = json.dumps(ctx.state["outputs"]["kg"], indent=1, ensure_ascii=False)
    if ctx.council:
        files["council.json"] = json.dumps(ctx.council, indent=1, ensure_ascii=False)
    if ctx.scenarios:
        files["scenarios.json"] = json.dumps(ctx.scenarios, indent=1, ensure_ascii=False)
    files["run_spec.json"] = json.dumps(ctx.spec, indent=1, ensure_ascii=False)
    files["guardrail_log.json"] = json.dumps(ctx.state["guardrails"], indent=1, ensure_ascii=False)
    for name, content in files.items():
        ctx.write(name, content)
    trace = {"usage": ctx.gw.usage(), "calls": ctx.store.calls(ctx.run_id),
             "events": [{k: e[k] for k in ("ts", "type", "step", "data")} for e in ctx.store.events(ctx.run_id)]}
    ctx.write("trace.json", json.dumps(trace, indent=1, default=str))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(Path(ctx.out_dir).iterdir()):
            if f.suffix in (".md", ".html", ".json"):
                z.write(f, f.name)
    ctx.write("avant_outputs.zip", buf.getvalue())
    ctx.state["outputs"]["files"] = sorted([*files, "trace.json", "avant_outputs.zip"])
    return {"files": ctx.state["outputs"]["files"]}
