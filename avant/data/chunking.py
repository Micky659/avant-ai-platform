"""Four chunking strategies: fixed window, sentence-aware, semantic (topic-shift) and late chunking.

Late chunking changes how chunks are *embedded* (with document context), not where they are cut:
the boundaries come from the sentence-aware packer and `late=True` is recorded on each chunk so the
indexer embeds them with context.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .text import sentences, words
from .vectors import hash_vectors


def _pack(sents: list[str], size: int) -> list[str]:
    chunks, cur, n = [], [], 0
    for s in sents:
        w = len(s.split())
        if cur and n + w > size:
            chunks.append(" ".join(cur))
            cur, n = [], 0
        if w > size * 1.5:  # a giant "sentence" (tables, lists): split it by words
            toks = s.split()
            for i in range(0, len(toks), size):
                chunks.append(" ".join(toks[i : i + size]))
            continue
        cur.append(s)
        n += w
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def fixed(text: str, size: int, overlap: int) -> list[str]:
    toks = text.split()
    step = max(1, size - min(overlap, size - 1))
    return [" ".join(toks[i : i + size]) for i in range(0, max(1, len(toks) - overlap), step) if toks[i : i + size]]


def semantic(text: str, size: int) -> list[str]:
    sents = sentences(text)
    if len(sents) < 4:
        return _pack(sents, size)
    vecs = hash_vectors(sents, dims=2048)
    window = np.array([vecs[max(0, i - 1) : i + 1].mean(0) for i in range(len(sents))])
    sims = np.array([float(window[i] @ window[i + 1]) for i in range(len(sents) - 1)])
    cut = np.percentile(sims, 25) if len(sims) > 3 else -1
    chunks, cur, n = [], [], 0
    for i, s in enumerate(sents):
        cur.append(s)
        n += len(s.split())
        boundary = i < len(sims) and sims[i] <= cut and n >= size * 0.4
        if boundary or n >= size:
            chunks.append(" ".join(cur))
            cur, n = [], 0
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def chunk_documents(docs: list[dict[str, Any]], method: str, size: int, overlap: int,
                    max_chunks: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for doc in docs:
        text = doc["text"]
        if method == "fixed":
            pieces = fixed(text, size, overlap)
        elif method == "semantic":
            pieces = semantic(text, size)
        else:  # sentence and late share boundaries
            pieces = _pack(sentences(text), size)
        for pos, piece in enumerate(pieces):
            if len(words(piece)) < 8:
                continue
            out.append({
                "id": f"c{len(out) + 1}", "doc_id": doc["id"], "doc_title": doc["title"], "url": doc.get("url", ""),
                "source_name": doc.get("source_name", ""), "position": pos, "text": piece, "late": method == "late",
            })
            if len(out) >= max_chunks:
                return out
    return out
