"""Find the passages that a sentence could rest on. Every source sentence keeps its page and heading."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from .blocks import Document
from .quantities import Quantity, find, language
from .split import spans
from .words import content


def source_id(data: bytes) -> str:
    """The id is made from the content, so the same file always gets the same id."""
    return "src_" + hashlib.sha256(data).hexdigest()[:8]


@dataclass
class Line:
    """One source sentence, parsed once."""

    source: str
    block: int
    text: str
    start: int
    page: int | None
    heading: str
    title: str
    lang: str
    stems: list[tuple[str, str, int, int]] = field(default_factory=list)
    head_stems: set[str] = field(default_factory=set)
    numbers: list[Quantity] = field(default_factory=list)

    @property
    def stemset(self) -> set[str]:
        return {s for s, *_ in self.stems}


class Sources:
    """All source documents, split into sentences and searchable."""

    def __init__(self, docs: list[tuple[str, Document]]):
        self.docs = dict(docs)
        self.lines: list[Line] = []
        self.lang: dict[str, str] = {}
        for sid, d in docs:
            lang = self.lang[sid] = language(d.text)
            title_stems = {s for s, *_ in content(d.title, lang)}
            for bi, b in enumerate(d.blocks):
                if b.kind == "heading":
                    continue
                heads = title_stems | {s for s, *_ in content(b.section, lang)}
                for a, z in spans(b.text):
                    t = b.text[a:z]
                    self.lines.append(Line(sid, bi, t, a, b.page_at(a), b.section, d.title, lang, content(t, lang),
                                           heads, find(t, lang)))
        df = Counter(s for ln in self.lines for s in ln.stemset)
        n = max(1, len(self.lines))
        self.idf = {s: math.log(1 + n / f) for s, f in df.items()}
        self.rare = math.log(1 + n)
        self.by_stem: dict[str, list[int]] = defaultdict(list)
        for i, ln in enumerate(self.lines):
            for s in ln.stemset | ln.head_stems:
                self.by_stem[s].append(i)
        self.vocab = set(self.by_stem)
        self.words = {w.lower() for ln in self.lines for _, w, _, _ in ln.stems} | {
            w.lower() for _, d in docs for _, w, _, _ in content(d.title + " " + " ".join(
                b.text for b in d.blocks if b.kind == "heading"))}

        # Words written with a capital in the middle of an English sentence are names.
        self.names = {w.lower() for ln in self.lines if ln.lang == "en" for _, w, a, _ in ln.stems if a and w[0].isupper()}

    def weight(self, stem: str) -> float:
        return self.idf.get(stem, self.rare)

    def overlap(self, stems: set[str], line: Line) -> float:
        """Share of the claim's meaning-bearing words found in the line, rare words counting more."""
        total = sum(self.weight(s) for s in stems)
        if not total:
            return 0.0
        own = line.stemset
        return sum(self.weight(s) * (1.0 if s in own else 0.5 if s in line.head_stems else 0.0) for s in stems) / total

    def search(self, claim: str, lang: str, k: int = 8, only: set[str] | None = None) -> list[tuple[float, int]]:
        stems = {s for s, *_ in content(claim, lang)}
        nums = [q for q in find(claim, lang) if not q.word]
        pool: set[int] = set()
        for s in stems:
            pool.update(self.by_stem.get(s, ()))
        scored = []
        for i in pool:
            ln = self.lines[i]
            if only and ln.source not in only:
                continue
            sc = self.overlap(stems, ln)
            if nums and any(q.same(x) and q.kind == x.kind for q in nums for x in ln.numbers):
                sc += 0.15
            scored.append((round(sc, 4), i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return scored[:k]

    def passage(self, i: int, limit: int = 1400) -> dict[str, Any]:
        """The whole paragraph around a line, plus the sentence that matched."""
        ln = self.lines[i]
        block = self.docs[ln.source].blocks[ln.block]
        text, offset = block.text, 0
        if len(text) > limit:
            offset = max(0, ln.start - limit // 3)
            offset = 0 if offset == 0 else text.find(" ", offset) + 1
            text = text[offset: offset + limit]
        return {"source": ln.source, "page": ln.page, "section": ln.heading, "text": text, "block": ln.block,
                "sentence": ln.text, "at": max(0, ln.start - offset)}


def cited_numbers(text: str) -> list[int]:
    """Numbers in square brackets such as [3] or [S2, S4]."""
    out: list[int] = []
    for group in re.findall(r"\[((?:S?\d{1,3})(?:\s?[,;–-]\s?S?\d{1,3})*)\]", text):
        out += [int(x) for x in re.findall(r"\d+", group)]
    return out
