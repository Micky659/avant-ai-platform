"""Run the layers over a draft and sort every sentence into one of four results.

source_says_otherwise   a conflict that two different methods found; blocks sealing until fixed or kept with a reason
worth_a_look            everything else suspicious, at most eight, ranked by likely error times what rests on it
no_problem_found        always shown with "by software only"
could_not_check         no passage found, source not supplied, or doubtful but below the eight listed

Nothing here says that a sentence is right.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from . import NAME
from .ask import Answer, Tally, judge, whole_draft
from .blocks import Document, sentence_rows
from .compare import Signal, compare
from .find import Sources
from .quantities import find, language

OTHERWISE, LOOK, CLEAR, UNKNOWN = "source_says_otherwise", "worth_a_look", "no_problem_found", "could_not_check"
RESULTS = (OTHERWISE, LOOK, CLEAR, UNKNOWN)
NOT_CHECKED = "not_checked"     # set aside: the sentence does not state a fact
CONFLICT = {"number", "wrong_place", "date", "name", "negation", "reversal", "sum"}
MAX_LOOK = 8

# Cut-offs, set on the practice items only and frozen before the test items were scored.
RULE_MIN = 0.55        # a code rule counts as a conflict from here
SUPPORT = 0.5          # the entailment model says the passage supports the sentence
UNSUPPORTED = 0.25     # below this the model finds no support
CONTRADICT = 0.5       # as second method beside a rule
CONTRADICT_ALONE = 0.95
FOUND = 0.33           # share of the sentence's telling words that a source line must contain

SUMMARY = re.compile(r"\b(summary|abstract|key (?:points|findings|messages)|at a glance|zusammenfassung|kurzfassung|"
                     r"das wichtigste|kernaussagen|überblick)\b", re.I)
RECOMMEND = re.compile(r"\b(recommend\w*|conclusions?|advice|empfehl\w*|fazit|schlussfolgerung\w*)\b", re.I)
_NORM = re.compile(r"\b(should|recommend\w*|ought to|propose[sd]?|suggest\w*|sollte[nst]?|empf[ie]\w+|empfohlen)\b", re.I)
_VERB = re.compile(r"\b(is|are|was|were|be|been|has|have|had|will|would|can|could|may|might|must|does|do|did|fell|rose|grew|made|"
                   r"makes?|costs?|needs?|saves?|says?|shows?|takes?|keeps?|gives?|ist|sind|war|waren|hat|haben|hatte|wird|werden|"
                   r"wurde|wurden|kann|können|muss|müssen|kostet|liegt|liegen|sank|stieg|zeigt)\b", re.I)
# "That share was 11 percent": the sentence needs the one before it to be understood.
_BACK = re.compile(r"^(?:it|they|he|she|these|those|both|es|sie|er|beide)\b|\b(?:that|this|these|those) (?:share|figure|number|rate|value|"
                   r"group|change|rise|fall|increase|decrease|total|amount|period|year)s?\b|^(?:this|that|most of them|some of them|dies|das|"
                   r"davon|die meisten davon)\b|\bdiese[rsnm]? (?:Anteil|Zahl|Wert|Gruppe|Rate|Zeit)\b", re.I)
_META = re.compile(r"^(this|the following|the next|diese[rs]?|der folgende|im folgenden|the present)\b.{0,40}\b(section|"
                   r"chapter|paper|report|document|annex|table|figure|abschnitt|kapitel|bericht|papier|tabelle|abbildung)\b"
                   r".{0,40}\b(sets? out|describes?|presents?|shows?|summari[sz]es|explains?|lists?|beschreibt|zeigt|fasst|"
                   r"stellt|erläutert|enthält)\b", re.I)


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
    methods: list[str] = field(default_factory=list)     # which layers objected
    evidence: list[dict[str, Any]] = field(default_factory=list)
    marks: list[tuple[int, int]] = field(default_factory=list)
    fix: dict[str, str] | None = None
    score: float = 0.0                                   # how likely an error, 0 to 1, only for ordering
    rank: float = 0.0
    support: float | None = None
    decision: dict[str, Any] | None = None               # {"what": fixed|kept|not_a_fact, "reason": ...}
    block: int = 0
    start: int = 0
    end: int = 0
    digest: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Options:
    mode: str = "layers"            # prompt | offline | layers
    spot_check: float = 0.10        # share of passes that the larger model sees too
    seed: int = 20261226
    max_look: int | None = MAX_LOOK  # None switches the limit off, for tests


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
        return False, "a recommendation, not a statement of fact"
    if kind == "cell" and not _VERB.search(t) and not any(not q.word for q in find(t)):
        return False, "a label in a table"
    return True, ""


def _recommends(t: str) -> bool:
    if any(not q.word for q in find(t)):
        return False
    return bool(re.search(r"\b(should|ought to|sollte[nst]?)\b", t, re.I) or re.match(
        r"(we|i|this (?:paper|report)|therefore,? we|wir)\s+(?:\w+\s+)?(recommend|propose|suggest|advise|empfehlen|schlagen)", t, re.I))


def _flags(row: dict[str, Any], text: str, lang: str) -> list[str]:
    out = []
    if SUMMARY.search(row["section"] or ""):
        out.append("summary")
    if RECOMMEND.search(row["section"] or "") or _NORM.search(text):
        out.append("recommendation")
    if any(not q.word for q in find(text, lang)):
        out.append("number")
    return out


def _cited(text: str, labels: dict[str, str]) -> tuple[set[str], list[str]]:
    """Which supplied sources does the sentence name, and which bracketed references are missing?"""
    found = {sid for label, sid in labels.items() if label and re.search(
        rf"[\[(;,]\s*{re.escape(label)}\s*(?:[\]);,]|,?\s*(?:p|S)\.)", text, re.I)}
    numeric = any(label.isdigit() for label in labels)
    missing = []
    if numeric:
        for group in re.findall(r"\[(\d{1,3}(?:\s?[,;]\s?\d{1,3})*)\]", text):
            missing += [n for n in re.findall(r"\d+", group) if n not in labels]
    return found, missing


class Checker:
    def __init__(self, sources: list[tuple[str, Document]], meaning=None, gateway=None,
                 labels: dict[str, str] | None = None, options: Options | None = None):
        self.docs = sources
        self.src = Sources(sources)
        self.meaning = meaning
        self.gw = gateway
        self.labels = labels or {}
        self.opt = options or Options()
        self.tally = Tally()
        self.spot: list[str] = []

    # ------------------------------------------------------------------ public
    def methods(self) -> list[str]:
        out = ["numbers, dates, names, negation, direction and sums compared in code"]
        if self.meaning is not None:
            out.append(f"entailment model: {self.meaning.label}")
        if self.gw is not None:
            out.append(f"larger model: {self.gw.creds.model or self.gw.creds.provider}")
        return out

    def draft(self, doc: Document, progress: Callable[[str, int, int], None] | None = None) -> list[Finding]:
        rows = sentence_rows(doc)
        return self.rows(rows, language(doc.text), progress)

    def rows(self, rows: list[dict[str, Any]], lang: str,
             progress: Callable[[str, int, int], None] | None = None) -> list[Finding]:
        from ..record.seal import text_digest

        say = progress or (lambda *_: None)
        out: list[Finding] = []
        facts: list[Finding] = []
        for r in rows:
            ok, why = fact_status(r["text"], r.get("kind", "text"))
            f = Finding(r["id"], r["n"], r["text"], r["where"], r["section"], r["page"], ok, why,
                        _flags(r, r["text"], lang), block=r["block"], start=r["start"], end=r["end"],
                        digest=text_digest(r["text"]))
            if not ok:
                f.result, f.headline = NOT_CHECKED, f"Set aside: {why}."
            out.append(f)
            if ok:
                facts.append(f)
        before = {r["id"]: p["text"] for p, r in zip(rows, rows[1:], strict=False)
                  if p.get("block") == r.get("block") and not r.get("alone") and _BACK.search(r["text"])}
        work = {f.id: self._look(f, lang, before.get(f.id, "")) for f in facts}
        say("compare", len(facts), len(facts))
        if self.meaning is not None:
            self._meaning(facts, work, say)
        answers: dict[str, Answer] = {}
        if self.gw is not None and facts:
            if self.opt.mode == "prompt":
                answers = whole_draft(self.gw, [{"id": f.id, "text": f.text} for f in facts], self.docs, self.tally)
            else:
                answers = self._ask(facts, work)
            say("ask", len(answers), len(facts))
        for f in facts:
            self._decide(f, work[f.id], answers.get(f.id))
        self._limit(facts)
        return out

    # ------------------------------------------------------------------ layers
    def _look(self, f: Finding, lang: str, before: str = "") -> dict[str, Any]:
        only, missing = _cited(f.text, self.labels)
        hits = self.src.search(f.text, lang, only=only or None)
        if before:
            best: dict[int, float] = {i: sc for sc, i in self.src.search(f"{before} {f.text}", lang, only=only or None)}
            for sc, i in hits:
                best[i] = max(sc, best.get(i, 0.0))
            hits = sorted(((sc, i) for i, sc in best.items()), key=lambda x: (-x[0], x[1]))[:8]
        if only and (not hits or hits[0][0] < FOUND):
            hits = self.src.search(f.text, lang)
            only = set()
        signals = compare(self.src, f.text, lang, hits, only or None) if hits else []
        if before:  # the rules cannot see what "that share" means, so here they only hint
            for s in signals:
                s.strength, s.fix = min(s.strength, RULE_MIN - 0.01), None
        return {"hits": hits, "missing": missing, "only": only, "before": before, "signals": signals,
                "support": None, "against": None}

    def _premises(self, w: dict[str, Any]) -> list[tuple[int, str]]:
        """Up to three paragraphs and the three best sentences. Short and long context both help."""
        out: list[tuple[int, str]] = []
        seen: set[str] = set()
        for _, i in w["hits"][:4]:
            t = self.src.passage(i)["text"]
            if t not in seen and len(out) < 3:
                seen.add(t)
                out.append((i, t))
        for _, i in w["hits"][:3]:
            t = self.src.lines[i].text
            if t not in seen:
                seen.add(t)
                out.append((i, t))
        return out

    def _meaning(self, facts: list[Finding], work: dict[str, dict[str, Any]], say) -> None:
        pairs, owner = [], []
        for f in facts:
            claim = re.sub(r"\s*\[[^\]]{1,30}\]", "", f.text)
            w = work[f.id]
            for i, p in self._premises(w):
                pairs.append((p, claim))
                owner.append((f.id, i, True))
            # One sentence may join facts from several paragraphs. The best lines together can back it, never contradict it.
            top = sorted(i for _, i in w["hits"][:5])
            if len({self.src.lines[i].block for i in top}) > 1:
                pairs.append((" ".join(self.src.lines[i].text for i in top), claim))
                owner.append((f.id, w["hits"][0][1], False))
            if w["before"]:
                for i, p in self._premises(w)[:3]:
                    pairs.append((p, f"{w['before']} {claim}"))
                    owner.append((f.id, i, False))
        scores = self.meaning.score(pairs, progress=lambda a, b: say("meaning", a, b)) if pairs else []
        for (cid, i, may_object), (e, _, c) in zip(owner, scores, strict=True):
            w = work[cid]
            if w["support"] is None or e > w["support"]:
                w["support"], w["best"] = e, i
            if may_object and (w["against"] is None or c > w["against"]):
                w["against"], w["worst"] = c, i

    def _ask(self, facts: list[Finding], work: dict[str, dict[str, Any]]) -> dict[str, Answer]:
        """Only where code and entailment disagree or neither is sure, plus a random tenth of the passes."""
        ask, passes = [], []
        for f in facts:
            w = work[f.id]
            rule = self._rule(w)
            e, c = w["support"], w["against"]
            if not w["hits"]:
                continue
            if e is None:
                ask.append(f)
            elif rule and c >= CONTRADICT and e < SUPPORT:
                continue  # both object: settled
            elif rule or e < SUPPORT or w["signals"]:
                ask.append(f)
            else:
                passes.append(f)
        k = round(self.opt.spot_check * len(passes))
        chosen = random.Random(self.opt.seed).sample(passes, k) if k else []
        self.spot = [f.id for f in chosen]
        items = []
        for f in sorted(ask + chosen, key=lambda f: f.n):
            ps, seen = [], set()
            for _, i in work[f.id]["hits"][:4]:
                p = self.src.passage(i, 700)
                if p["text"] not in seen and len(ps) < 2:
                    seen.add(p["text"])
                    ps.append((p["source"], p["text"]))
            items.append({"id": f.id, "text": f.text, "passages": ps})
        return judge(self.gw, items, self.tally) if items else {}

    @staticmethod
    def _rule(w: dict[str, Any]) -> Signal | None:
        return next((s for s in w["signals"] if s.kind in CONFLICT and s.strength >= RULE_MIN), None)

    # ---------------------------------------------------------------- decision
    def _decide(self, f: Finding, w: dict[str, Any], a: Answer | None) -> None:
        rule = self._rule(w)
        e, c = w["support"], w["against"]
        f.support = e
        top = w["hits"][0][0] if w["hits"] else 0.0
        nli_no = c is not None and c >= CONTRADICT and e < SUPPORT
        soft = [s for s in w["signals"] if s is not rule]
        says = a.result if a else ""
        votes = [m for m, on in (("rules", rule), ("meaning", nli_no), ("model", says == "contradicted")) if on]

        if len(votes) >= 2 and not (rule is None and top < FOUND):
            f.result, f.score = OTHERWISE, 0.9 + 0.03 * len(votes)
        elif votes == ["model"]:
            f.result, f.score = LOOK, 0.8
        elif votes == ["rules"]:
            # The other methods had a say and saw nothing wrong: only then is the rule overruled.
            if says == "supported" or (a is None and self.opt.mode == "prompt" and self.gw is not None and
                                       (e is None or e >= SUPPORT)):
                f.result, f.score = CLEAR, 0.2
            elif e is not None and e >= 0.9 and rule.kind in ("name", "negation", "reversal"):
                f.result, f.score = CLEAR, 0.3
            else:
                f.result, f.score = LOOK, 0.55 + 0.3 * rule.strength
        elif votes == ["meaning"] and says != "supported" and c >= CONTRADICT_ALONE and top >= FOUND:
            f.result, f.score = LOOK, 0.6
        elif says == "not_in_passages" and top >= FOUND:
            f.result, f.score = LOOK, 0.65
            votes = ["model"]
        elif says == "not_in_passages" or (top < FOUND and (e is None or e < SUPPORT) and says != "supported"):
            f.result = UNKNOWN
            f.headline = "No passage in the sources supplied seems to cover this."
        elif says != "supported" and e is not None and e < UNSUPPORTED:
            f.result, f.score = LOOK, 0.45 + (0.15 if soft else 0) + 0.2 * (UNSUPPORTED - e)
            votes = ["meaning"]
        elif says != "supported" and e is None and soft and self.opt.mode != "prompt":
            f.result, f.score = LOOK, 0.3 + 0.3 * soft[0].strength
            votes = ["rules"]
        else:
            f.result = CLEAR
        if w["missing"]:
            refs = ", ".join(f"[{n}]" for n in w["missing"])
            if f.result in (CLEAR, UNKNOWN):
                f.result, f.headline = UNKNOWN, f"The sentence cites {refs}, which was not supplied."
        f.methods = votes
        self._explain(f, w, rule, soft, a)
        rests = 1.0 + 0.5 * ("recommendation" in f.flags) + 0.4 * ("summary" in f.flags) + 0.2 * ("number" in f.flags)
        f.rank = round(f.score * rests, 4)

    def _explain(self, f: Finding, w: dict[str, Any], rule: Signal | None, soft: list[Signal], a: Answer | None) -> None:
        flagged = f.result in (OTHERWISE, LOOK)
        s = rule or (soft[0] if soft and flagged else None)
        lines: list[tuple[int, list[tuple[int, int]]]] = []
        if flagged and s:
            f.kind, f.headline, f.fix, f.marks = s.kind, s.message, s.fix, s.marks
            if s.line is not None:
                lines.append((s.line, s.source_marks))
        if flagged and a and a.result != "supported" and (not rule or not f.headline):
            f.kind = f.kind or ("contradiction" if a.result == "contradicted" else "added_detail")
            f.headline = _tidy(a.why) or f.headline
            if a.draft_value and a.source_value and f.text.count(a.draft_value) == 1 and len(a.source_value) < 60:
                f.fix = {"from": a.draft_value, "to": a.source_value}
                at = f.text.index(a.draft_value)
                f.marks = [(at, at + len(a.draft_value))]
            if a.quote:
                hit = next((i for i, ln in enumerate(self.src.lines) if ln.source == a.source and
                            _overlaps(ln.text, a.quote)), None)
                if hit is not None:
                    lines.insert(0, (hit, []))
        if flagged and not f.headline:
            f.kind = f.kind or "unsupported"
            f.headline = ("The closest passage seems to say something else." if "meaning" in f.methods and
                          (w["against"] or 0) >= CONTRADICT_ALONE else "The closest passage does not clearly say this.")
        best = w.get("best")
        if f.result == CLEAR and best is not None:
            lines.append((best, []))
        lines += [(i, []) for _, i in w["hits"][:3]]
        seen: set[tuple[str, str]] = set()
        for i, marks in lines:
            p = self.src.passage(i)
            key = (p["source"], p["text"])
            if key in seen or len(f.evidence) == 3:
                continue
            seen.add(key)
            p["marks"] = [(p["at"] + x, p["at"] + y) for x, y in marks]
            f.evidence.append(p)

    def _limit(self, facts: list[Finding]) -> None:
        look = sorted((f for f in facts if f.result == LOOK), key=lambda f: -f.rank)
        if self.opt.max_look is None:
            return
        for f in look[self.opt.max_look:]:
            f.result = UNKNOWN
            f.headline = "Doubtful, but ranked below the eight listed. " + f.headline


def _overlaps(line: str, quote: str) -> bool:
    from .ask import flat
    a, b = flat(line), flat(quote)
    return b[:60] in a or a[:60] in b


def _tidy(t: str) -> str:
    t = t.strip()
    return (t[0].upper() + t[1:]).rstrip(".") + "." if t else ""


def counts(findings: list[Finding] | list[dict[str, Any]]) -> dict[str, int]:
    rows = [f if isinstance(f, dict) else f.as_dict() for f in findings]
    facts = [r for r in rows if r["is_fact"]]
    out = {k: sum(r["result"] == k for r in facts) for k in RESULTS}
    return {"facts": len(facts), "set_aside": len(rows) - len(facts), **out}


def recheck(old: list[dict[str, Any]], new_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Match sentences of a new draft with the last check by their text. Returns (unchanged, to check)."""
    from ..record.seal import text_digest

    pool: dict[str, list[dict[str, Any]]] = {}
    for r in old:
        pool.setdefault(r["digest"], []).append(r)
    same, todo = [], []
    for r in new_rows:
        match = pool.get(text_digest(r["text"]))
        if match:
            prev = match.pop(0)
            same.append({**prev, "id": r["id"], "n": r["n"], "where": r["where"], "section": r["section"],
                         "page": r["page"], "block": r["block"], "start": r["start"], "end": r["end"]})
        else:
            todo.append(r)
    return same, todo


__all__ = ["CLEAR", "Checker", "Finding", "LOOK", "MAX_LOOK", "NAME", "NOT_CHECKED", "OTHERWISE", "Options", "RESULTS", "UNKNOWN",
           "counts", "fact_status", "recheck"]
