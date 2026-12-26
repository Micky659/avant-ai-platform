"""Find sources in open indexes, for a person to choose from.

Four public indexes answer without a key: OpenAlex (research of every field, and it knows which papers were retracted),
Europe PMC (medicine and life sciences), arXiv (preprints) and the World Bank (policy reports). Nothing found here is
used until someone has picked it. An index that does not answer is named, so that a thin list is not mistaken for a
thin literature.
"""

from __future__ import annotations

import itertools
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Any

import httpx

from ..guard.safety import UnsafeURL
from .ingest import IngestError, parse_file
from .scrape import UA, download
from .text import content_words

INDEXES = {"openalex": "OpenAlex", "europepmc": "Europe PMC", "arxiv": "arXiv", "worldbank": "World Bank"}
ATOM = "{http://www.w3.org/2005/Atom}"
DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>)\]};,]+", re.I)
MIN_FULL = 3000        # characters. Less than this is a landing page, not the document


@dataclass
class Found:
    title: str
    year: int | None
    publisher: str
    kind: str                  # paper | preprint | report
    url: str                   # the page a person can open
    file: str                  # an open copy, if there is one
    doi: str
    abstract: str
    index: str
    cited: int | None = None
    retracted: bool = False
    query: str = ""
    close: bool = False        # its title or abstract uses a phrase of the question
    fits: str = ""             # yes | partly | no, when a model has read the abstract
    why: str = ""


def _get(url: str, params: dict[str, Any]) -> httpx.Response:
    r = httpx.get(url, params=params, headers={"User-Agent": UA}, timeout=12, follow_redirects=True)
    r.raise_for_status()
    return r


def _plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def clean_doi(text: str | None) -> str:
    m = DOI.search(text or "")
    return m[0].rstrip(".").lower() if m else ""


def _abstract(index: dict[str, list[int]] | None) -> str:
    """OpenAlex stores abstracts as a word index."""
    words = sorted((at, w) for w, places in (index or {}).items() for at in places)
    return " ".join(w for _, w in words)


def _openalex(query: str, n: int) -> list[Found]:
    params = {"search": query, "per-page": n, "select": "title,publication_year,type,doi,id,is_retracted,cited_by_count,"
                                                       "abstract_inverted_index,best_oa_location,primary_location"}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    out = []
    for w in _get("https://api.openalex.org/works", params).json()["results"]:
        free, first = w.get("best_oa_location") or {}, w.get("primary_location") or {}
        out.append(Found(_plain(w.get("title")), w.get("publication_year"), ((first.get("source") or {}).get("display_name")) or "",
                         {"preprint": "preprint", "report": "report"}.get(w.get("type", ""), "paper"),
                         w.get("doi") or first.get("landing_page_url") or w["id"], free.get("pdf_url") or free.get("landing_page_url") or "",
                         clean_doi(w.get("doi")), _abstract(w.get("abstract_inverted_index")), "openalex", w.get("cited_by_count"),
                         bool(w.get("is_retracted"))))
    return out


def _europepmc(query: str, n: int) -> list[Found]:
    r = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
             {"query": query, "format": "json", "pageSize": n, "resultType": "core"})
    out = []
    for w in r.json()["resultList"]["result"]:
        pmc, doi = w.get("pmcid") or "", clean_doi(w.get("doi"))
        types = " ".join((w.get("pubTypeList") or {}).get("pubType") or []).lower()
        out.append(Found(_plain(w.get("title")).rstrip("."), int(w["pubYear"]) if str(w.get("pubYear", "")).isdigit() else None,
                         ((w.get("journalInfo") or {}).get("journal") or {}).get("title") or "", "preprint" if "preprint" in types else "paper",
                         f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/{w['source']}/{w['id']}",
                         f"https://europepmc.org/articles/{pmc}?pdf=render" if pmc and w.get("isOpenAccess") == "Y" else "",
                         doi, _plain(w.get("abstractText")), "europepmc", w.get("citedByCount"), "retracted publication" in types))
    return out


def _arxiv(query: str, n: int) -> list[Found]:
    words = [w for w in re.findall(r"[\w-]{3,}", query)][:5]
    r = _get("https://export.arxiv.org/api/query", {"search_query": " AND ".join(f"all:{w}" for w in words), "max_results": n,
                                                    "sortBy": "relevance"})
    out = []
    for e in ET.fromstring(r.content).iter(ATOM + "entry"):
        link = (e.findtext(ATOM + "id") or "").replace("http://", "https://")
        out.append(Found(_plain(e.findtext(ATOM + "title")), int((e.findtext(ATOM + "published") or "0")[:4]) or None, "arXiv", "preprint",
                         link, link.replace("/abs/", "/pdf/"), "", _plain(e.findtext(ATOM + "summary")), "arxiv"))
    return out


def _worldbank(query: str, n: int) -> list[Found]:
    r = _get("https://search.worldbank.org/api/v3/wds", {"format": "json", "qterm": query, "rows": n,
                                                        "fl": "display_title,docdt,pdfurl,abstracts,url,docty"})
    out = []
    for w in (r.json().get("documents") or {}).values():
        if not isinstance(w, dict) or not w.get("display_title"):
            continue
        text = w.get("abstracts")
        year = str(w.get("docdt", ""))[:4]
        out.append(Found(_plain(w["display_title"]), int(year) if year.isdigit() else None, "World Bank", "report",
                         (w.get("url") or w.get("pdfurl") or "").replace("http://", "https://"),
                         (w.get("pdfurl") or "").replace("http://", "https://"), "",
                         _plain(text.get("cdata!") if isinstance(text, dict) else text), "worldbank"))
    return out


SEARCH: dict[str, Callable[[str, int], list[Found]]] = {"openalex": _openalex, "europepmc": _europepmc, "arxiv": _arxiv,
                                                        "worldbank": _worldbank}


def _same(title: str) -> str:
    return re.sub(r"\W+", "", title.lower())[:90]


def _pairs(text: str) -> set[tuple[str, str]]:
    """Neighbouring words that carry meaning. “speed limits” says more about a subject than “lower” and “cities” apart."""
    words = [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in content_words(text)]
    return set(itertools.pairwise(words))


def find(queries: list[str], goal: str, per_query: int = 6, limit: int = 24) -> dict[str, Any]:
    """Ask every index with every query. Indexes like to return something rather than nothing, so a hit also has to use a
    phrase of the question, or half of its words. The rank in each list and the closeness to the question decide the order."""
    queries = [q.strip()[:200] for q in queries if q.strip()][:5]
    jobs = [(name, q) for q in queries for name in SEARCH]

    def one(job: tuple[str, str]) -> tuple[str, str, list[Found] | None]:
        try:
            return *job, SEARCH[job[0]](job[1], per_query)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, ET.ParseError):
            return *job, None

    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(one, jobs))
    silent = [INDEXES[n] for n in SEARCH if all(got is None for name, _, got in answers if name == n)]
    score: dict[str, float] = {}
    best: dict[str, Found] = {}
    wanted, phrases = set(content_words(goal)), _pairs(goal)
    for q in queries:
        phrases |= _pairs(q)
    for _, q, got in answers:
        for rank, f in enumerate(got or []):
            key = _same(f.title)
            if len(key) < 8:
                continue
            shared = len(wanted & set(content_words(f"{f.title} {f.abstract}"))) / max(1, len(wanted))
            in_title, in_text = len(phrases & _pairs(f.title)), len(phrases & _pairs(f.abstract))
            if not in_title and not in_text and shared < 0.5:
                continue
            f.close = bool(in_title) or in_text > 1
            f.query = q
            old = best.get(key)
            score[key] = score.get(key, 0) + (1 + 2 * shared + 2 * min(in_title, 2) + min(in_text, 3)) / (30 + rank)
            if old is None or (not old.file and f.file) or (not old.abstract and f.abstract):
                f.retracted = f.retracted or bool(old and old.retracted)
                best[key] = f
            elif f.retracted:
                old.retracted = True
    order = sorted(best, key=lambda k: score[k], reverse=True)[:limit]
    return {"queries": queries, "results": [asdict(best[k]) for k in order], "silent": silent,
            "asked": [INDEXES[n] for n in SEARCH if INDEXES[n] not in silent]}


def collect(f: dict[str, Any], allow_private: bool = False, max_kb: int = 8000) -> tuple[str, str, str]:
    """(text, "full text" or "abstract only", the address it was read from). The open copy counts only if it is long enough and really about this title."""
    words = set(content_words(f["title"]))
    for url in dict.fromkeys(u for u in (f.get("file"), f.get("url")) if u):
        try:
            text = parse_file(*download(url, allow_private, max_kb))
        except (UnsafeURL, IngestError, httpx.HTTPError, ValueError):
            continue
        if len(text) >= MIN_FULL and len(words & set(content_words(text[:6000]))) >= 0.6 * len(words):
            return text, "full text", url
    abstract = f.get("abstract") or ""
    return (f"{f['title']}\n\n{abstract}", "abstract only", "") if len(abstract) >= 200 else ("", "", "")


def retracted(dois: list[str]) -> dict[str, bool]:
    """Which of these papers have been retracted, as far as OpenAlex knows. Papers it does not know are left out."""
    dois = sorted({clean_doi(x) for x in dois} - {""})[:40]
    if not dois:
        return {}
    params = {"filter": "doi:" + "|".join(dois), "select": "doi,is_retracted", "per-page": len(dois)}
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    return {clean_doi(w["doi"]): bool(w["is_retracted"]) for w in _get("https://api.openalex.org/works", params).json()["results"]}
