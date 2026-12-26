"""Embedders. Local: hashed TF-IDF projected with randomised SVD (LSA), optional contextual pooling
as a local approximation of late chunking. Remote: OpenAI embeddings, Jina v3 with true late chunking."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from typing import Any

import httpx
import numpy as np

from .text import content_words


def _features(text: str) -> Counter:
    toks = content_words(text)
    feats = Counter(toks)
    feats.update(f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False))
    return feats


def _bucket(token: str, dims: int) -> int:
    return int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "little") % dims


def _normalise(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(n == 0, 1, n)


def hash_vectors(texts: list[str], dims: int = 4096, idf: np.ndarray | None = None) -> np.ndarray:
    m = np.zeros((len(texts), dims), dtype=np.float32)
    for i, t in enumerate(texts):
        for tok, c in _features(t).items():
            m[i, _bucket(tok, dims)] += 1.0 + np.log(c)
    if idf is not None:
        m *= idf
    return _normalise(m)


class LocalEmbedder:
    name = "local-lsa"

    def __init__(self, dims: int = 192, hash_dims: int = 4096, seed: int = 7):
        self.dims, self.hash_dims, self.seed = dims, hash_dims, seed
        self.idf: np.ndarray | None = None
        self.components: np.ndarray | None = None

    def fit(self, texts: list[str]) -> np.ndarray:
        raw = hash_vectors(texts, self.hash_dims)
        df = (raw > 0).sum(0)
        self.idf = np.log((1 + len(texts)) / (1 + df)).astype(np.float32) + 1.0
        x = _normalise(raw * self.idf)
        k = min(self.dims, max(2, min(x.shape) - 1))
        rng = np.random.default_rng(self.seed)
        omega = rng.standard_normal((x.shape[1], k + 10)).astype(np.float32)
        y = x @ omega
        for _ in range(2):  # power iterations sharpen the spectrum
            y = x @ (x.T @ y)
        q, _ = np.linalg.qr(y)
        _, _, vt = np.linalg.svd(q.T @ x, full_matrices=False)
        self.components = vt[:k].astype(np.float32)
        return _normalise(x @ self.components.T)

    def embed_query(self, text: str) -> np.ndarray:
        assert self.components is not None and self.idf is not None
        v = hash_vectors([text], self.hash_dims, self.idf)
        return _normalise(v @ self.components.T)[0]


def contextual_pool(vecs: np.ndarray, chunks: list[dict[str, Any]], weight: float = 0.25) -> np.ndarray:
    """Local stand-in for late chunking: mix each chunk vector with its document's mean vector so
    passages that depend on context (pronouns, abbreviations) inherit it."""
    by_doc: dict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(chunks):
        by_doc[c["doc_id"]].append(i)
    out = vecs.copy()
    for idx in by_doc.values():
        mean = vecs[idx].mean(0)
        out[idx] = (1 - weight) * vecs[idx] + weight * mean
    return _normalise(out)


class OpenAIEmbedder:
    name = "openai/text-embedding-3-small"

    def __init__(self, api_key: str):
        self.key = api_key

    def _embed(self, texts: list[str]) -> np.ndarray:
        rows: list[list[float]] = []
        for i in range(0, len(texts), 96):
            r = httpx.post("https://api.openai.com/v1/embeddings", timeout=120,
                           headers={"Authorization": f"Bearer {self.key}"},
                           json={"model": "text-embedding-3-small", "input": texts[i : i + 96]})
            if r.status_code >= 400:
                raise RuntimeError(f"OpenAI embeddings returned {r.status_code}")
            rows.extend(d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"]))
        return _normalise(np.array(rows, dtype=np.float32))

    def fit(self, texts: list[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]


class JinaEmbedder:
    """jina-embeddings-v3. With `late=True`, chunks of one document are sent together with
    `late_chunking: true`, so each chunk vector is pooled from token embeddings computed over the
    whole window of the document."""

    name = "jina-embeddings-v3"

    def __init__(self, api_key: str, late: bool):
        self.key, self.late = api_key, late

    def _post(self, texts: list[str], task: str, late: bool) -> list[list[float]]:
        r = httpx.post("https://api.jina.ai/v1/embeddings", timeout=180,
                       headers={"Authorization": f"Bearer {self.key}"},
                       json={"model": "jina-embeddings-v3", "task": task, "late_chunking": late, "input": texts})
        if r.status_code >= 400:
            raise RuntimeError(f"Jina embeddings returned {r.status_code}")
        return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]

    def fit_chunks(self, chunks: list[dict[str, Any]]) -> np.ndarray:
        out: list[list[float] | None] = [None] * len(chunks)
        if not self.late:
            texts = [c["text"] for c in chunks]
            for i in range(0, len(texts), 64):
                for j, v in enumerate(self._post(texts[i : i + 64], "retrieval.passage", False)):
                    out[i + j] = v
            return _normalise(np.array(out, dtype=np.float32))
        by_doc: dict[str, list[int]] = defaultdict(list)
        for i, c in enumerate(chunks):
            by_doc[c["doc_id"]].append(i)
        for idx in by_doc.values():
            window: list[int] = []
            words_in = 0
            for i in idx + [-1]:
                n = len(chunks[i]["text"].split()) if i >= 0 else 0
                if window and (i < 0 or words_in + n > 5000):  # stay inside the 8k-token window
                    for k, v in zip(window, self._post([chunks[k]["text"] for k in window], "retrieval.passage", True), strict=False):
                        out[k] = v
                    window, words_in = [], 0
                if i >= 0:
                    window.append(i)
                    words_in += n
        return _normalise(np.array(out, dtype=np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalise(np.array(self._post([text], "retrieval.query", False), dtype=np.float32))[0]
