"""Compare a claim with source sentences in code: numbers, dates, names, negation, direction, sums.

Each rule returns `Signal`s. A signal says what looks different, how sure the rule is and, where
possible, what the source has instead. No rule here ever says that a claim is right.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .find import Line, Sources
from .quantities import Quantity, find
from .words import NEGATION, SIDE, STOP, WEAK, content, is_negated, stem, tokens

PLACES = {p.lower() for p in json.loads(Path(__file__).with_name("places.json").read_text(encoding="utf-8"))}
CLAUSE = re.compile(r"[,;:()–]\s|\s[–-]\s|\b(?:but|while|whereas|although|compared (?:to|with)|aber|während|jedoch|"
                    r"dagegen|obwohl|wobei|gegenüber)\b", re.I)


@dataclass
class Signal:
    kind: str      # number | wrong_place | date | name | negation | reversal | sum | added_detail | not_found
    strength: float
    message: str
    line: int | None = None
    fix: dict[str, str] | None = None      # {"from": as written in the claim, "to": as written in the source}
    marks: list[tuple[int, int]] = field(default_factory=list)   # where in the claim
    source_marks: list[tuple[int, int]] = field(default_factory=list)  # where in the source line


def clauses(text: str) -> list[tuple[int, int]]:
    cuts = [0] + [m.start() + 1 for m in CLAUSE.finditer(text)] + [len(text)]
    return [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if text[a:b].strip(" ,;:()–-")]


def _clause_at(text: str, pos: int) -> tuple[int, int]:
    return next(((a, b) for a, b in clauses(text) if a <= pos < b), (0, len(text)))


def _linked_year(text: str, q: Quantity, nums: list[Quantity]) -> int | None:
    """The year a number belongs to: one in the same clause first, otherwise the nearest in the sentence."""
    years = []
    for x in nums:
        y = int(x.value) if x.kind == "year" else x.key[2] if x.kind == "date" and x.key[2] else None
        if y:
            years.append((x, y))
    if not years or q.kind in ("year", "date"):
        return None
    a, b = _clause_at(text, q.start)
    same = [(x, y) for x, y in years if a <= x.start < b]
    x, y = min(same or years, key=lambda t: abs(t[0].start - q.start))
    return y


def _near(stems: list[tuple[str, str, int, int]], at: int) -> dict[str, float]:
    """Weight of each word by its distance from position `at`, counted in characters."""
    out: dict[str, float] = {}
    for s, _, a, _ in stems:
        w = 1.0 / (1.0 + abs(a - at) / 45.0)
        out[s] = max(out.get(s, 0.0), w)
    return out


def _comparable(a: Quantity, b: Quantity) -> bool:
    if {a.kind, b.kind} <= {"count"}:
        return True
    if a.kind != b.kind:
        return {a.kind, b.kind} == {"percent", "points"}
    return a.unit == b.unit


def _fit(src: Sources, claim_ctx: dict[str, float], claim_year: int | None, ln: Line, q: Quantity) -> float:
    """How well the surroundings of a number in a source match the surroundings of the number in the claim."""
    ctx = _near(ln.stems, q.start)
    total = sum(src.weight(s) * w for s, w in claim_ctx.items()) or 1.0
    got = 0.0
    for s, w in claim_ctx.items():
        if s in ctx:
            got += src.weight(s) * w * (0.55 + 0.45 * min(1.0, 1.6 * ctx[s]))
        elif s in ln.head_stems:
            got += src.weight(s) * w * 0.45
    score = got / total
    if claim_year:
        y = _linked_year(ln.text, q, ln.numbers)
        if y and y != claim_year:
            score -= 0.35
        elif y == claim_year:
            score += 0.1
    return score


def derived(q: Quantity, pool: list[Quantity]) -> bool:
    """Is the value a simple sum on two other numbers: difference, total, share or percentage change?"""
    vals = [(x.value, x.unit, x.kind) for x in pool if x.kind in ("count", "money", "measure", "percent") and x.value > 0]
    tol = max(q._step() / 2, 1e-9)
    for i, (a, ua, ka) in enumerate(vals):
        for b, ub, kb in vals[i + 1:]:
            if ua != ub:
                continue
            if q.kind == "percent" and ka == kb != "percent":
                for v in (abs(a - b) / a, abs(a - b) / b, a / b, b / a):
                    if abs(100 * v - q.value) <= max(tol, 0.5):
                        return True
            elif (q.unit, q.kind) in ((ua, ka), ("pp", "points")) and (
                    abs(abs(a - b) - q.value) <= tol or abs(a + b - q.value) <= tol):
                return True
    return False


# ----------------------------------------------------------------------- numbers
def check_numbers(src: Sources, claim: str, lang: str, only: set[str] | None, hits: list[tuple[float, int]]) -> list[Signal]:
    nums = find(claim, lang)
    if not nums:
        return []
    stems = content(claim, lang)
    out: list[Signal] = []
    lines = [(i, ln) for i, ln in enumerate(src.lines) if ln.numbers and (not only or ln.source in only)]
    top = {i for _, i in hits[:3]}
    for q in nums:
        if q.kind == "time" or (q.kind == "count" and q.word and q.value <= 2):
            continue
        rest = [x for x in nums if x is not q]
        noun = _noun_after(claim, q, lang)
        ctx = _near(stems, q.start)
        year = _linked_year(claim, q, nums)
        equal: tuple[float, int, Quantity] | None = None
        other: tuple[float, int, Quantity] | None = None
        for i, ln in lines:
            for x in ln.numbers:
                same = q.same(x) and (_comparable(q, x) or q.kind in ("year", "date") and x.kind in ("year", "date"))
                if q.kind == "year" and x.kind == "date" and x.key[2] == int(q.value):
                    same = True
                if not same and not _comparable(q, x):
                    continue
                fit = _fit(src, ctx, year, ln, x)
                if noun and noun == _noun_after(ln.text, x, ln.lang):
                    fit += 0.12
                if not same and any(r.same(x) for r in rest):
                    continue  # the claim states this number too, so it is not a rival
                if not same and _digits(q) == _digits(x) and len(_digits(q)) > 1:
                    fit += 0.15  # same digits in another order: most likely a slip of the keys
                if same and (equal is None or fit > equal[0]):
                    equal = (fit, i, x)
                elif not same and (other is None or fit > other[0]):
                    other = (fit, i, x)
        soft = q.word or q.kind == "year"
        mark = [(q.num_start, q.num_end)]
        gap = other[0] - equal[0] if equal and other else 0.0
        if equal and other and equal[1] == other[1]:
            gap = 0.3 if _closer(src, stems, src.lines[other[1]], other[2], equal[2]) else 0.0
        if gap and equal and other and equal[1] != other[1] and _backed(claim, stems, q, src.lines[equal[1]], src.lines[other[1]]):
            continue
        if equal and other and other[0] >= 0.5 and gap >= 0.22 and not q.word:
            i, x = other[1], other[2]
            if not derived(q, src.lines[i].numbers + nums):
                eq = src.lines[equal[1]]
                kind = "date" if q.kind in ("year", "date") else "wrong_place"
                out.append(Signal(kind, min(0.95, 0.45 + gap),
                                  f"The source has {x.text} here. {q.text} stands in another place: “{_cut(eq.text)}”",
                                  i, _fix(claim, q, src.lines[i].text, x), mark, [(x.num_start, x.num_end)]))
            continue
        if equal and (equal[0] >= 0.3 or equal[1] in top):
            continue
        pool = [x for _, i in hits[:3] for x in src.lines[i].numbers] + [x for x in nums if x is not q]
        if q.kind not in ("year", "date") and derived(q, pool):
            continue
        if equal is None and other and other[0] >= (0.6 if soft else 0.42):
            i, x = other[1], other[2]
            kind = "date" if q.kind in ("year", "date") else "number"
            out.append(Signal(kind, min(0.95, 0.35 + other[0] * (0.7 if soft else 0.9)),
                              f"The source says {x.text}, not {q.text}.", i, _fix(claim, q, src.lines[i].text, x), mark,
                              [(x.num_start, x.num_end)]))
        elif equal is None and not soft:
            out.append(Signal("not_found", 0.45, f"{q.text} does not appear in the sources supplied.", None, None, mark))
    return out


def _backed(claim: str, stems: list[tuple[str, str, int, int]], q: Quantity, same: Line, rival: Line) -> bool:
    """The words nearest to the number all stand beside the same number in the source, but not beside its rival."""
    a, b = _clause_at(claim, q.start)
    near = {s for s, _, x, _ in stems if a <= x < b}
    if not near or len(near) > 3:
        near = {s for s, *_ in sorted(stems, key=lambda t: min(abs(t[2] - q.end), abs(t[3] - q.start)))[:3]}
    return bool(near) and near <= same.stemset and not near <= rival.stemset


def _digits(q: Quantity) -> str:
    return "".join(sorted(c for c in q.text if c.isdigit()))


def _noun_after(text: str, q: Quantity, lang: str) -> str:
    m = re.match(r"\s*([A-Za-zÀ-ÿ-]{3,})(?:\s+([A-Za-zÀ-ÿ-]{3,}))?", text[q.end:])
    if not m or m[1].lower() in STOP:
        return ""
    if m[2] and lang == "de" and m[1][0].islower() and m[2][0].isupper():
        return stem(m[2], lang)
    return stem(m[1], lang)


def _closer(src: Sources, stems: list[tuple[str, str, int, int]], ln: Line, rival: Quantity, stated: Quantity) -> bool:
    """Two numbers in one source sentence: do the claim's telling words stand next to the rival instead?"""
    claim = {s for s, *_ in stems}

    def pull(q: Quantity) -> float:
        best: dict[str, float] = {}
        for s, _, a, b in ln.stems:
            if s in claim:
                lo, hi = min(b, q.start), max(a, q.end)
                d = max(0, q.start - b, a - q.end)
                between = ln.text[min(b, q.end):max(a, q.start)] if d else ""
                other_number = any(min(lo, hi) <= x.start < max(lo, hi) for x in ln.numbers if x not in (q,) and x.kind == q.kind)
                near = 1.0 / (1.0 + d / 12.0) * (0.35 if other_number or re.search(r"[,;]| und | and ", between) else 1.0)
                best[s] = max(best.get(s, 0.0), near)
        return sum(src.weight(s) * v for s, v in best.items())

    a, b = pull(rival), pull(stated)
    return a > 1.6 * b and a > 0.8


def _cut(t: str, n: int = 150) -> str:
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _fix(claim: str, q: Quantity, line: str, x: Quantity) -> dict[str, str]:
    if q.kind in ("date", "year") or q.scale != x.scale or q.word or x.word:
        return {"from": claim[q.start:q.end].strip(), "to": x.text}
    return {"from": claim[q.num_start:q.num_end], "to": line[x.num_start:x.num_end]}


# ------------------------------------------------------------------ sums inside the claim
_FROM_TO = re.compile(r"\b(?:from|von)\b.{1,40}?\b(?:to|auf)\b", re.I)


def check_sums(claim: str, lang: str) -> list[Signal]:
    nums = [q for q in find(claim, lang) if q.kind not in ("year", "date", "time")]
    out: list[Signal] = []
    m = _FROM_TO.search(claim)
    if m:
        a = next((q for q in nums if m.start() < q.start < m.end()), None)
        b = next((q for q in nums if q.start >= m.end() - 1), None)
        if a and b and b.start - m.end() < 12 and a.value != b.value and (a.unit == b.unit or not a.unit):
            sides = {(p, s) for w, _, _ in tokens(claim) for p, s in SIDE.get(w.lower(), ()) if p == 0}
            says = {s for _, s in sides}
            real = 0 if b.value > a.value else 1
            if len(says) == 1 and real not in says and not is_negated(claim):
                out.append(Signal("sum", 0.9, f"From {a.text} to {b.text} is a {'rise' if real == 0 else 'fall'}, "
                                  "but the sentence says the opposite.", None, None, [(a.start, b.end)]))
            for p in nums:
                if p.kind == "percent" and p not in (a, b) and a.kind != "percent" and a.value:
                    v = abs(b.value - a.value) / a.value * 100
                    if abs(v - p.value) > max(1.0, p._step()):
                        out.append(Signal("sum", 0.85, f"From {a.text} to {b.text} is a change of {v:.1f} percent, not "
                                          f"{p.text}.", None, None, [(p.num_start, p.num_end)]))
    for m in re.finditer(r"\b(?:of|von)\b(?: the| den)?\s", claim):
        a = next((q for q in reversed(nums) if q.end <= m.start() and m.start() - q.end < 25), None)
        b = next((q for q in nums if q.start == m.end() or 0 <= q.start - m.end() < 3), None)
        if a and b and a.kind == b.kind == "count" and 0 < a.value < b.value:
            share = 100 * a.value / b.value
            for p in nums:
                if p.kind == "percent" and 0 <= p.start - b.end < 12 and abs(p.value - share) > max(1.0, p._step()):
                    out.append(Signal("sum", 0.85, f"{a.text} of {b.text} is {share:.0f} percent, not {p.text}.", None,
                                      None, [(p.num_start, p.num_end)]))
    return out


# ------------------------------------------------------------------------ names
FURNITURE = {"journal", "proceedings", "vol", "volume", "figure", "fig", "table", "section", "chapter", "page", "pages", "abstract",
             "keywords", "doi", "isbn", "issn", "abbildung", "tabelle", "band", "seite", "zeitschrift", "kapitel"}


def names(text: str, lang: str) -> list[tuple[str, int, int]]:
    """Capitalised words and runs of them. German nouns are capitalised too, so there the rule is stricter later."""
    out: list[tuple[str, int, int]] = []
    toks = tokens(text)
    for i, (w, a, b) in enumerate(toks):
        if not w[0].isupper() or w.lower() in STOP or w.lower() in SIDE or w[0].isdigit():
            continue
        if i == 0 and lang == "en" and not (len(toks) > 1 and toks[1][0][0].isupper()) and not w.isupper():
            out.append((w, a, b))
            continue
        if out and out[-1][2] + 1 == a and text[out[-1][2]] == " " and lang == "en":
            pw, pa, _ = out[-1]
            out[-1] = (f"{pw} {w}", pa, b)
        else:
            out.append((w, a, b))
    return out


def _is_name(name: str, text: str, at: int) -> bool:
    """In German every noun has a capital, so only places, abbreviations and words after a title or a first name count."""
    pieces = re.split(r"[ -]", name)
    if name.lower() in PLACES or any(p.lower() in PLACES for p in pieces) or name.lower().rstrip("s") in PLACES:
        return True
    if len(name) > 1 and name.isupper():
        return True
    return bool(re.search(r"\b(Dr\.|Prof\.|Herr|Frau|Minister(?:in)?|Präsident(?:in)?|Oberbürgermeister(?:in)?|Firma|"
                          r"Studie von|Stadt)\s+$", text[:at]))


def check_names(src: Sources, claim: str, lang: str, hits: list[tuple[float, int]], only: set[str] | None) -> list[Signal]:
    if not hits or hits[0][0] < 0.42:
        return []
    score, best = hits[0]
    ln = src.lines[best]
    near = " ".join(src.lines[i].text for _, i in hits[:2]) + " " + ln.heading + " " + ln.title
    near_words = {w.lower() for w, _, _ in tokens(near)}
    near_stems = {stem(w, lang) for w in near_words}
    out: list[Signal] = []
    first = tokens(claim)[0] if tokens(claim) else ("", 0, 0)
    for name, a, b in names(claim, lang):
        parts = [p for p in re.split(r"[ ]", name) if p.lower() not in STOP and len(p) > 1]
        if not parts:
            continue
        if lang == "de" and not _is_name(name, claim, a):
            continue
        absent = [p for p in parts if p.lower() not in near_words and stem(p, lang) not in near_stems]
        if len(absent) < len(parts):
            continue
        if any(_akin(p, w) for p in absent for i in range(max(0, best - 3), min(len(src.lines), best + 4))
               if src.lines[i].source == ln.source for w, _, _ in tokens(src.lines[i].text)):
            continue  # “a Victorian analysis” and “Victoria, Newstead et al.” a line above name the same thing
        anywhere = any(p.lower() in src.words or stem(p, lang) in src.vocab for p in parts)
        if a == first[1] and " " not in name and not (name.lower() in PLACES or name.isupper() or name.lower() in src.names):
            continue  # any first word has a capital, so this is no sign of a name
        swap = _swap(src, ln, claim, a, lang)
        if swap:
            sname, sa, sb = swap
            out.append(Signal("name", min(0.9, 0.3 + score * 0.75),
                              f"The source names {sname} here, not {name}.", best, {"from": name, "to": sname},
                              [(a, b)], [(sa, sb)]))
        elif not anywhere:
            out.append(Signal("name", 0.35, f"“{name}” does not appear in the sources supplied.",
                              best, None, [(a, b)]))
        if len(out) == 2:
            break
    return out


def _akin(a: str, b: str) -> bool:
    """Victoria and Victorian are too far apart for the stemmer and the same for a reader."""
    a, b = a.lower(), b.lower()
    n = min(len(a), len(b))
    return n >= 5 and a[:max(5, n - 1)] == b[:max(5, n - 1)]


def _swap(src: Sources, ln: Line, claim: str, at: int, lang: str) -> tuple[str, int, int] | None:
    """The name in the source sentence that stands where the claim has another one."""
    claim_stems = {stem(w, lang) for w, _, _ in tokens(claim)}
    around = _near(content(claim, lang), at)
    before = _word_left(claim, at)
    best: tuple[float, tuple[str, int, int]] | None = None
    for name, a, b in names(ln.text, ln.lang):
        parts = [p for p in name.split(" ") if p.lower() not in STOP]
        if not parts or parts[0].lower() in FURNITURE or any(stem(p, lang) in claim_stems for p in parts):
            continue
        if ln.lang == "de" and not _is_name(name, ln.text, a):
            continue
        ctx = _near(ln.stems, a)
        score = sum(src.weight(s) * w * ctx[s] for s, w in around.items() if s in ctx)
        if before and before == _word_left(ln.text, a):
            score += 1.5
        if best is None or score > best[0]:
            best = (score, (name, a, b))
    return best[1] if best else None


def _word_left(text: str, at: int) -> str:
    m = re.search(r"([^\s,.;()]+)\s+$", text[:at])
    return m[1].lower() if m else ""


# -------------------------------------------------------- negation and direction
def _best_clause(src: Sources, stems: set[str], ln: Line) -> str:
    best, text = -1.0, ln.text
    for a, b in clauses(ln.text):
        part = {s for s, _, x, _ in ln.stems if a <= x < b}
        sc = sum(src.weight(s) for s in stems & part)
        if sc > best:
            best, text = sc, ln.text[a:b]
    return text


def _next_word(text: str, word: str, lang: str) -> str:
    m = re.search(rf"\b{re.escape(word)}\b(?:\s+(?:than|als|the|den|die|der|das))?\s+([^\s,.;]+)", text)
    return stem(m[1], lang) if m else ""


def _same_next(claim: str, w: str, line: str, sw: str, lang: str) -> bool:
    """For small words such as "over" or "mehr": is the same thing being compared?"""
    a = _next_word(claim, w, lang)
    return bool(a) and a == _next_word(line, sw, lang)


def _denied(line: str, stems: set[str], lang: str) -> bool:
    """ "Keine Umweltzonen gibt es in ...": the word right after "no" is what the claim is about."""
    for m in re.finditer(r"\b(?:no|kein\w*)\s+([^\s,.;]+)", line, re.I):
        if stem(m[1], lang) in stems:
            return True
    return False


def check_direction(src: Sources, claim: str, lang: str, hits: list[tuple[float, int]]) -> list[Signal]:
    stems = {s for s, *_ in content(claim, lang)}
    directional = {stem(w, lang) for w in SIDE}
    plain = stems - directional
    ranked = sorted(((src.overlap(plain, src.lines[i]), i) for _, i in hits[:5]), reverse=True)
    if not ranked or ranked[0][0] < 0.5:
        return []
    out: list[Signal] = []
    for score, i in ranked[:2]:
        if score < 0.5 or score < ranked[0][0] - 0.12:
            continue
        ln = src.lines[i]
        clause = _best_clause(src, plain, ln) if len(clauses(claim)) == 1 else ln.text
        neg_c, neg_s = is_negated(claim) % 2, is_negated(clause) % 2
        if neg_c and is_negated(ln.text):
            neg_s = 1
        elif not neg_c and not neg_s and _denied(ln.text, plain, lang):
            neg_s, clause = 1, ln.text
        c_side = {(p, s): w for w, a, b in tokens(claim) for p, s in SIDE.get(w.lower(), ())}
        s_side = {(p, s): w for w, a, b in tokens(ln.text) for p, s in SIDE.get(w.lower(), ())}
        flipped = None
        for (p, s), w in c_side.items():
            if (p, 1 - s) in s_side and (p, s) not in s_side and (p, 1 - s) not in c_side:
                if (w.lower() in WEAK or s_side[(p, 1 - s)].lower() in WEAK) and not _same_next(
                        claim, w, ln.text, s_side[(p, 1 - s)], lang):
                    continue
                flipped = (w, s_side[(p, 1 - s)])
                break
        if flipped and neg_c == neg_s:
            w, sw = flipped
            at = re.search(rf"\b{re.escape(w)}\b", claim)
            sat = re.search(rf"\b{re.escape(sw)}\b", ln.text)
            out.append(Signal("reversal", min(0.9, 0.2 + 0.75 * score), f"The source says “{sw}”, the draft says “{w}”.",
                              i, {"from": w, "to": sw}, [at.span()] if at else [], [sat.span()] if sat else []))
            break
        if neg_c != neg_s and not flipped:
            say = "The draft denies what the source states." if neg_c else "The source says “not”; the draft does not."
            marks = [(a, b) for w, a, b in tokens(claim) if w.lower() in NEGATION or w.lower().endswith("n't")]
            smarks = [(a, b) for w, a, b in tokens(ln.text) if w.lower() in NEGATION or w.lower().endswith("n't")]
            out.append(Signal("negation", min(0.9, 0.15 + 0.75 * score), say, i, None, marks, smarks))
            break
    return out


# ------------------------------------------------------------------ added detail
_JOIN = re.compile(r",\s|;\s|\s(?=(?:and|because|which|after|due|driven|at|so|mainly|und|weil|der|die|das|mit|nachdem|"
                   r"höchstens|vor allem|danach)\s)", re.I)


def parts_of(claim: str) -> list[tuple[int, int]]:
    cuts = [0] + [m.start() for m in _JOIN.finditer(claim)] + [len(claim)]
    return [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if len(claim[a:b].split()) >= 3]


def check_added(src: Sources, claim: str, lang: str, hits: list[tuple[float, int]]) -> list[Signal]:
    if not hits or hits[0][0] < 0.35:
        return []
    known: set[str] = set()
    for _, i in hits[:4]:
        known |= src.lines[i].stemset | src.lines[i].head_stems
    words = content(claim, lang)
    out: list[Signal] = []
    for a, b in parts_of(claim):
        inside = [s for s, _, x, _ in words if a <= x < b]
        rest = [s for s, _, x, _ in words if not a <= x < b]
        if len(inside) < 2 or len(rest) < 2:
            continue
        cov_in = sum(s in known for s in inside) / len(inside)
        cov_rest = sum(s in known for s in rest) / len(rest)
        if cov_in <= 0.34 and cov_rest >= 0.6:
            out.append(Signal("added_detail", 0.3 + 0.3 * (cov_rest - cov_in),
                              f"No source passage found for “{claim[a:b].strip(' ,;')}”.", hits[0][1], None, [(a, b)]))
    return out[:1]


def compare(src: Sources, claim: str, lang: str, hits: list[tuple[float, int]], only: set[str] | None = None) -> list[Signal]:
    signals = check_sums(claim, lang) + check_numbers(src, claim, lang, only, hits)
    signals += check_direction(src, claim, lang, hits)
    if not any(s.kind in ("number", "wrong_place", "date") for s in signals):
        signals += check_names(src, claim, lang, hits, only)
    signals += check_added(src, claim, lang, hits)
    return sorted(signals, key=lambda s: -s.strength)
