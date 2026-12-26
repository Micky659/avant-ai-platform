"""Check a draft against its sources and sort every sentence into one of four results.

source_says_otherwise   a conflict that two different methods found; blocks sealing until fixed or kept with a reason
worth_a_look            everything else suspicious, at most eight, ranked by likely error times what rests on it
no_problem_found        always shown with "by software only"
could_not_check         no passage found, source not supplied, or doubtful but below the eight listed

How it works: a language model reads the whole draft beside all the sources and lists doubtful sentences with a
quotation. Code then confirms that the quotation exists and compares numbers, dates, names, negation and direction
itself. A more elaborate version with five layers was built, tested against this one and lost
(eval/pilot/PREREG.md). Nothing here ever says that a sentence is right.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from ..record.seal import text_digest
from .ask import Answer, Tally, backing, whole_draft
from .blocks import Document, sentence_rows
from .compare import Signal, compare
from .find import Sources
from .quantities import find, language

OTHERWISE, LOOK, CLEAR, UNKNOWN = "source_says_otherwise", "worth_a_look", "no_problem_found", "could_not_check"
RESULTS = (OTHERWISE, LOOK, CLEAR, UNKNOWN)
NOT_CHECKED = "not_checked"     # set aside: the sentence does not state a fact
CONFLICT = {"number", "wrong_place", "date", "name", "negation", "reversal", "sum"}
MAX_LOOK = 8
RULE_MIN = 0.55                 # a comparison in code counts as a conflict from here
FOUND = 0.33                    # share of a sentence's telling words that a source line must contain

SUMMARY = re.compile(r"\b(summary|abstract|key (?:points|findings|messages)|at a glance|zusammenfassung|kurzfassung|"
                     r"das wichtigste|kernaussagen|überblick)\b", re.I)
RECOMMEND = re.compile(r"\b(recommend\w*|conclusions?|advice|empfehl\w*|fazit|schlussfolgerung\w*)\b", re.I)
_NORM = re.compile(r"\b(should|recommend\w*|ought to|propose[sd]?|suggest\w*|sollte[nst]?|empf[ie]\w+|empfohlen)\b", re.I)
_VERB = re.compile(r"\b(is|are|was|were|be|been|has|have|had|will|would|can|could|may|might|must|does|do|did|fell|rose|grew|made|"
                   r"makes?|costs?|needs?|saves?|says?|shows?|takes?|keeps?|gives?|ist|sind|war|waren|hat|haben|hatte|wird|werden|"
                   r"wurde|wurden|kann|können|muss|müssen|kostet|liegt|liegen|sank|stieg|zeigt)\b", re.I)
_META = re.compile(r"^(this|the following|the next|diese[rs]?|der folgende|im folgenden|the present)\b.{0,40}\b(section|"
                   r"chapter|paper|report|document|annex|table|figure|abschnitt|kapitel|bericht|papier|tabelle|abbildung)\b"
                   r".{0,40}\b(sets? out|describes?|presents?|shows?|summari[sz]es|explains?|lists?|beschreibt|zeigt|fasst|"
                   r"stellt|erläutert|enthält)\b", re.I)
RECOMMENDS = "a recommendation, not a statement of fact"


@dataclass
class Finding:
    id: str
    n: int
    text: str
    where: str
    section: str
    page: int | None
    is_fact: bool
    why_not_fact: str = ""
    flags: list[str] = field(default_factory=list)       # summary | recommendation | number
    result: str = CLEAR
    kind: str = ""                                       # number | wrong_place | date | name | ...
    headline: str = ""
    methods: list[str] = field(default_factory=list)     # which methods objected: model, code
    evidence: list[dict[str, Any]] = field(default_factory=list)
    passage: dict[str, Any] | None = None                # what a reader is shown: source, page, text, found_by
    marks: list[tuple[int, int]] = field(default_factory=list)
    fix: dict[str, str] | None = None
    score: float = 0.0                                   # only for ordering, never shown
    rank: float = 0.0
    decision: dict[str, Any] | None = None               # {"what": fixed | kept | not_a_fact, "reason": ...}
    block: int = 0
    start: int = 0
    end: int = 0
    digest: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _recommends(t: str) -> bool:
    if any(not q.word for q in find(t)):
        return False
    return bool(re.search(r"\b(should|ought to|sollte[nst]?)\b", t, re.I) or re.match(
        r"(we|i|this (?:paper|report)|therefore,? we|wir)\s+(?:\w+\s+)?(recommend|propose|suggest|advise|empfehlen|schlagen)", t, re.I))


def fact_status(text: str, kind: str = "text") -> tuple[bool, str]:
    """A cautious guess, always shown to the author and to the reader, who can both change it."""
    t = text.strip()
    if t.endswith("?"):
        return False, "a question"
    if len(re.findall(r"\w+", t)) < 4:
        return False, "fewer than four words"
    if _META.search(t):
        return False, "describes the report itself"
    if _recommends(t):
        return False, RECOMMENDS
    if kind == "cell" and not _VERB.search(t) and not any(not q.word for q in find(t)):
        return False, "a label in a table"
    return True, ""


def flags_for(section: str, text: str, lang: str) -> list[str]:
    out = []
    if SUMMARY.search(section or ""):
        out.append("summary")
    if RECOMMEND.search(section or "") or _NORM.search(text):
        out.append("recommendation")
    if any(not q.word for q in find(text, lang)):
        out.append("number")
    return out


def cited(text: str, labels: dict[str, str]) -> tuple[set[str], list[str]]:
    """Which supplied sources does the sentence name, and which bracketed references are missing?"""
    found = {sid for label, sid in labels.items() if label and re.search(
        rf"[\[(;,]\s*{re.escape(label)}\s*(?:[\]);,]|,?\s*(?:p|S)\.)", text, re.I)}
    missing = []
    if any(label.isdigit() for label in labels):
        for group in re.findall(r"\[(\d{1,3}(?:\s?[,;]\s?\d{1,3})*)\]", text):
            missing += [n for n in re.findall(r"\d+", group) if n not in labels]
    return found, missing


class Checker:
    """`gateway` is the model. Without one only `hints` works, and that is not a check."""

    def __init__(self, sources: list[tuple[str, Document]], gateway=None, labels: dict[str, str] | None = None,
                 max_look: int | None = MAX_LOOK, passages: bool = True):
        self.docs = sources
        self.src = Sources(sources)
        self.gw = gateway
        self.labels = labels or {}
        self.max_look = max_look
        self.want_passages = passages
        self.tally = Tally()

    def draft(self, doc: Document, progress: Callable[[int, int], None] | None = None) -> list[Finding]:
        return self.rows(sentence_rows(doc), language(doc.text), progress)

    def rows(self, rows: list[dict[str, Any]], lang: str, progress: Callable[[int, int], None] | None = None) -> list[Finding]:
        if self.gw is None:
            raise ValueError("A check needs a model. Use hints() for numbers and names only.")
        out: list[Finding] = []
        for r in rows:
            ok, why = (True, "") if r.get("author_says_fact") else fact_status(r["text"], r.get("kind", "text"))
            f = Finding(r["id"], r["n"], r["text"], r["where"], r["section"], r["page"], ok, why,
                        flags_for(r["section"], r["text"], lang), block=r["block"], start=r["start"], end=r["end"],
                        digest=text_digest(r["text"]))
            if not ok:
                f.result, f.headline = NOT_CHECKED, f"Set aside: {why}."
            out.append(f)
        ask = [f for f in out if f.is_fact or f.why_not_fact == RECOMMENDS]
        work = {f.id: self._look(f, lang) for f in ask}
        answers = whole_draft(self.gw, [{"id": f.id, "text": f.text} for f in ask], self.docs, self.src, lang, self.tally,
                              progress)
        for f in ask:
            a = answers.get(f.id)
            if not f.is_fact:
                if not a or a.result != "contradicted":
                    continue
                f.is_fact, f.why_not_fact, f.headline = True, "", ""  # it states something after all
            self._decide(f, work[f.id], a)
        self._limit([f for f in out if f.is_fact])
        if self.want_passages:
            self.passages([f for f in out if f.is_fact], lang)
        return out

    def passages(self, facts: list[Finding], lang: str) -> None:
        """Pick the passage a reader will see beside each sentence. Never changes a result."""
        found = backing(self.gw, [{"id": f.id, "text": f.text} for f in facts], self.docs, self.src, lang, self.tally)
        for f in facts:
            line = None
            if f.id in found:
                sid, quote = found[f.id]
                line = next((i for i, ln in enumerate(self.src.lines) if ln.source == sid and _overlaps(ln.text, quote)), None)
                if line is not None:
                    f.passage = {"source": sid, "page": self.src.lines[line].page, "section": self.src.lines[line].heading,
                                 "text": quote.strip(), "found_by": "model"}
            if f.passage is None and f.evidence:
                e = f.evidence[0]
                f.passage = {"source": e["source"], "page": e["page"], "section": e["section"], "text": e["sentence"],
                             "found_by": "words"}

    # ----------------------------------------------------------------- pieces
    def _look(self, f: Finding, lang: str) -> dict[str, Any]:
        only, missing = cited(f.text, self.labels)
        hits = self.src.search(f.text, lang, only=only or None)
        if only and (not hits or hits[0][0] < FOUND):
            hits, only = self.src.search(f.text, lang), set()
        return {"hits": hits, "missing": missing,
                "signals": compare(self.src, f.text, lang, hits, only or None) if hits else []}

    def _decide(self, f: Finding, w: dict[str, Any], a: Answer | None) -> None:
        rule = next((s for s in w["signals"] if s.kind in CONFLICT and s.strength >= RULE_MIN), None)
        top = w["hits"][0][0] if w["hits"] else 0.0
        f.methods = [m for m, on in (("model", a and a.result == "contradicted"), ("code", rule)) if on]
        if a and a.result == "contradicted":
            second = rule is not None or values_differ(f.text, a)
            f.result, f.score = (OTHERWISE, 0.95) if second else (LOOK, 0.8)
            if second and "code" not in f.methods:
                f.methods.append("code")
        elif a:  # not in the sources
            if top >= FOUND:
                f.result, f.score, f.methods = LOOK, 0.65, ["model"]
            else:
                f.result, f.headline = UNKNOWN, "No passage in the sources supplied seems to cover this."
        elif rule and rule.kind == "sum":
            f.result, f.score = LOOK, 0.7
        else:
            f.result, f.methods = CLEAR, []
        if w["missing"] and f.result in (CLEAR, UNKNOWN):
            f.result = UNKNOWN
            f.headline = f"The sentence cites {', '.join(f'[{n}]' for n in w['missing'])}, which was not supplied."
        self._explain(f, w, rule, a)
        rests = 1.0 + 0.5 * ("recommendation" in f.flags) + 0.4 * ("summary" in f.flags) + 0.2 * ("number" in f.flags)
        f.rank = round(f.score * rests, 4)

    def _explain(self, f: Finding, w: dict[str, Any], rule: Signal | None, a: Answer | None) -> None:
        lines: list[tuple[int, list[tuple[int, int]]]] = []
        if f.result in (OTHERWISE, LOOK):
            if rule:
                f.kind, f.headline, f.fix, f.marks = rule.kind, rule.message, rule.fix, rule.marks
                if rule.line is not None:
                    lines.append((rule.line, rule.source_marks))
            if a:
                quoted = next((i for i, ln in enumerate(self.src.lines) if ln.source == a.source and
                               _overlaps(ln.text, a.quote)), None) if a.quote else None
                if quoted is not None and not any(i == quoted for i, _ in lines):
                    lines.insert(0, (quoted, _marks(self.src.lines[quoted].text, a.source_value)))
                if rule and rule.kind in ("negation", "reversal") and a.why:
                    f.headline = _tidy(a.why)  # the rule only knows that a word differs, the model says what it means
                if not rule:
                    f.kind = "contradiction" if a.result == "contradicted" else "added_detail"
                    f.headline = _tidy(a.why) or ("The source says something else." if f.kind == "contradiction" else
                                                  "No source supplied says this.")
                    f.marks = _marks(f.text, a.draft_value)
                    if a.result == "contradicted" and f.marks and a.source_value and len(a.source_value) <= 60 \
                            and values_differ(f.text, a):
                        f.fix = {"from": a.draft_value, "to": a.source_value}
        lines += [(i, []) for _, i in w["hits"][:3]]
        seen: set[tuple[str, int]] = set()
        for i, marks in lines:
            p = self.src.passage(i)
            if (p["source"], p["block"]) in seen or len(f.evidence) == 3:
                continue
            seen.add((p["source"], p["block"]))
            p["marks"] = [(p["at"] + x, p["at"] + y) for x, y in marks]
            f.evidence.append(p)

    def _limit(self, facts: list[Finding]) -> None:
        if self.max_look is None:
            return
        for f in sorted((f for f in facts if f.result == LOOK), key=lambda f: -f.rank)[self.max_look:]:
            f.result = UNKNOWN
            f.headline = "Doubtful, but ranked below the eight listed. " + f.headline


def values_differ(text: str, a: Answer) -> bool:
    """The model names two values. Code confirms that both are where it says and that they are not the same."""
    if not a.draft_value or not a.source_value or a.draft_value not in text or a.source_value not in a.quote:
        return False
    mine, theirs = find(a.draft_value, language(text)), find(a.source_value, language(a.quote))
    return len(mine) == len(theirs) == 1 and not mine[0].same(theirs[0])


def _marks(text: str, value: str) -> list[tuple[int, int]]:
    if value and text.count(value) == 1:
        at = text.index(value)
        return [(at, at + len(value))]
    return []


def _overlaps(line: str, quote: str) -> bool:
    from .ask import flat
    a, b = flat(line), flat(quote)
    return bool(b) and (b[:60] in a or a[:60] in b)


def _tidy(t: str) -> str:
    t = t.strip()
    t = t.rstrip(" .,;:")
    return t[0].upper() + t[1:] + "." if t else ""


def counts(findings: list[Any]) -> dict[str, int]:
    rows = [f if isinstance(f, dict) else f.as_dict() for f in findings]
    facts = [r for r in rows if r["is_fact"]]
    return {"facts": len(facts), "set_aside": len(rows) - len(facts),
            **{k: sum(r["result"] == k for r in facts) for k in RESULTS}}


def match_old(old: list[dict[str, Any]], new_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Match the sentences of a new draft with the last check by their text. Returns (unchanged, to check)."""
    pool: dict[str, list[dict[str, Any]]] = {}
    for r in old:
        pool.setdefault(r["digest"], []).append(r)
    same, todo = [], []
    for r in new_rows:
        match = pool.get(text_digest(r["text"]))
        if match:
            keep = ("id", "n", "where", "section", "page", "block", "start", "end")
            same.append({**match.pop(0), **{k: r[k] for k in keep}})
        else:
            todo.append(r)
    return same, todo


def hints(sources: list[tuple[str, Document]], doc: Document) -> list[dict[str, Any]]:
    """Numbers, dates and names only, compared in code. This is not a check: meaning is not looked at."""
    src, lang = Sources(sources), language(doc.text)
    out = []
    for r in sentence_rows(doc):
        if not fact_status(r["text"], r["kind"])[0]:
            continue
        hits = src.search(r["text"], lang)
        if not hits or hits[0][0] < FOUND:
            continue
        s = next((s for s in compare(src, r["text"], lang, hits)
                  if s.kind in ("number", "wrong_place", "date", "name", "sum") and s.strength >= RULE_MIN), None)
        if s:
            out.append({"id": r["id"], "where": r["where"], "text": r["text"], "kind": s.kind, "message": s.message,
                        "source": src.lines[s.line].title if s.line is not None else "",
                        "page": src.lines[s.line].page if s.line is not None else None})
    return out
