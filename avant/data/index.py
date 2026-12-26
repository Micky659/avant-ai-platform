"""Corpus index: BM25 keyword ranking, vector ranking, Reciprocal Rank Fusion, per-document diversity."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

import numpy as np

from .text import content_words


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(content_words(t)) for t in texts]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1.0
        df: Counter = Counter()
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, d in enumerate(self.docs):
            for term in d:
                df[term] += 1
                self.postings[term].append(i)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> dict[int, float]:
        out: dict[int, float] = defaultdict(float)
        for term in set(content_words(query)):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for i in self.postings[term]:
                tf = self.docs[i][term]
                denom = tf + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg)
                out[i] += idf * tf * (self.k1 + 1) / denom
        return out


def rrf(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    fused: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            fused[idx] += 1.0 / (k + rank + 1)
    return fused


class CorpusIndex:
    def __init__(self, chunks: list[dict[str, Any]], vectors: np.ndarray, embedder: Any):
        self.chunks = chunks
        self.by_id = {c["id"]: c for c in chunks}
        self.vectors = vectors
        self.embedder = embedder
        self.bm25 = BM25([f"{c['doc_title']} {c['text']}" for c in chunks])

    def search(self, query: str, top_k: int = 6, mode: str = "hybrid", max_per_doc: int = 3,
               exclude: set[str] | None = None, only: set[str] | None = None) -> list[dict[str, Any]]:
        pool = len(self.chunks) if only else max(top_k * 6, 30)
        rankings: list[list[int]] = []
        kw: list[int] = []
        vec: list[int] = []
        if mode in ("hybrid", "bm25"):
            s = self.bm25.scores(query)
            kw = sorted(s, key=s.get, reverse=True)[:pool]
            rankings.append(kw)
        if mode in ("hybrid", "dense"):
            q = self.embedder.embed_query(query)
            sims = self.vectors @ q
            vec = list(np.argsort(-sims)[:pool])
            rankings.append(vec)
        fused = rrf(rankings)
        order = sorted(fused, key=fused.get, reverse=True)
        hits, per_doc = [], Counter()
        for idx in order:
            c = self.chunks[int(idx)]
            if (exclude and c["id"] in exclude) or (only is not None and c["id"] not in only):
                continue
            if per_doc[c["doc_id"]] >= max_per_doc:
                continue
            per_doc[c["doc_id"]] += 1
            hits.append({**c, "score": round(fused[idx], 5),
                         "kw_rank": kw.index(idx) + 1 if idx in kw else None,
                         "vec_rank": vec.index(idx) + 1 if idx in vec else None})
            if len(hits) >= top_k:
                break
        return hits
