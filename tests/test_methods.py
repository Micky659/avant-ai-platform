from pathlib import Path

import pytest

from agora.data import kg
from agora.data.chunking import chunk_documents
from agora.data.index import CorpusIndex, rrf
from agora.data.vectors import LocalEmbedder, contextual_pool

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DOCS = [{"id": f"d{i}", "title": p.stem, "text": p.read_text(encoding="utf-8"), "url": "", "source_name": p.name}
        for i, p in enumerate(sorted(EXAMPLES.glob("*.md")))]


@pytest.mark.parametrize("method", ["fixed", "sentence", "semantic", "late"])
def test_chunking_methods(method):
    chunks = chunk_documents(DOCS, method, 100, 20, 500)
    assert chunks and all(c["text"].strip() for c in chunks)
    assert {c["doc_id"] for c in chunks} == {d["id"] for d in DOCS}
    assert [c["id"] for c in chunks] == [f"c{i + 1}" for i in range(len(chunks))]
    assert all(c["late"] == (method == "late") for c in chunks)
    if method != "fixed":  # sentence-aware methods never end mid-sentence
        assert all(c["text"].rstrip()[-1] in ".?!:*)\"'" or c["text"].rstrip()[-1].isalnum() for c in chunks)


def test_chunk_cap():
    assert len(chunk_documents(DOCS, "fixed", 60, 0, 5)) == 5


def _index():
    chunks = chunk_documents(DOCS, "sentence", 100, 0, 500)
    emb = LocalEmbedder(dims=64)
    vecs = emb.fit([c["text"] for c in chunks])
    return chunks, vecs, CorpusIndex(chunks, vecs, emb)


@pytest.mark.parametrize("mode", ["hybrid", "bm25", "dense"])
def test_retrieval_finds_relevant_passages(mode):
    _, _, idx = _index()
    hits = idx.search("injuries per 100,000 trips at the hospital", top_k=3, mode=mode, max_per_doc=2)
    assert hits
    if mode != "dense":
        assert "injur" in hits[0]["text"].lower()


def test_diversity_cap():
    _, _, idx = _index()
    hits = idx.search("e-scooter", top_k=8, mode="hybrid", max_per_doc=1)
    assert len({h["doc_id"] for h in hits}) == len(hits)


def test_rrf_rewards_agreement():
    fused = rrf([[1, 2, 3], [2, 1, 4]])
    top = sorted(fused, key=fused.get, reverse=True)
    assert set(top[:2]) == {1, 2} and fused[1] == fused[2] > fused[3]


def test_contextual_pooling_mixes_document_context():
    chunks, vecs, _ = _index()
    pooled = contextual_pool(vecs, chunks)
    assert pooled.shape == vecs.shape
    assert not (pooled == vecs).all()


def test_knowledge_graph_build_and_analysis():
    chunks = chunk_documents(DOCS, "sentence", 100, 0, 500)
    g = kg.build_graph(chunks, max_terms=40, min_cooc=1, alpha=0.3)
    assert g.number_of_nodes() > 5 and g.number_of_edges() > 3
    for _, _, d in g.edges(data=True):
        assert d["evidence"], "every edge keeps the passages it came from"
    a = kg.analyze(g, 1.0)
    assert a["communities"] and abs(sum(n["pagerank"] for n in a["nodes"]) - 1) < 0.01
    node = a["nodes"][0]["label"]
    near = kg.neighbors(a, node)
    assert near["found"] and near["neighbors"]


def test_relations_attach_and_create_nodes():
    chunks = chunk_documents(DOCS, "sentence", 100, 0, 500)
    g = kg.build_graph(chunks, 30, 1, 0.3)
    n = kg.add_relations(g, [{"subject": "Lindenfeld", "relation": "regulates", "object": "VoltRide", "source": "c1"}])
    assert n == 1
