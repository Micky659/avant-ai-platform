"""Split text into sentences the same way in Python and in the reader's page.

The reader's page rebuilds the claim list from the report itself, so its JavaScript copy
(`web/reader/src/split.js`) must cut at exactly the same characters. That is why this is a plain
character scan with a short word list in `rules.json`, and why `tests/test_reader_parity.py` runs
both on the same texts. Change the two together.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

RULES = json.loads((Path(__file__).parent / "rules.json").read_text(encoding="utf-8"))
ABBR = set(RULES["abbreviations"])
BEFORE_NUMBER = set(RULES["before_number"])
MONTHS = set(RULES["months"])
LABELS = set(RULES["labels"])  # "option A. It ...": here a single letter ends the sentence

ENDERS = ".!?\u2026"
CLOSERS = "\"')]\u201d\u2019\u00bb\u201c"
OPENERS = "\"'([\u201c\u2018\u00ab\u201e"
# A citation that follows the full stop belongs to the sentence before it: "It fell by half. [3, 4]"
_CITE = re.compile(r" ?\[(?:S?[0-9]{1,3})(?: ?[,;\u2013-] ?S?[0-9]{1,3})*\]")
_SPACES = "\t\n\x0b\x0c\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
SPACES = set(_SPACES)
DROPPED = {"\u00ad", "\u200b"}


def squash(text: str) -> str:
    """Collapse white space to single spaces, drop soft hyphens, trim."""
    out: list[str] = []
    for ch in text:
        if ch in DROPPED:
            continue
        if ch in SPACES:
            if out and out[-1] != " ":
                out.append(" ")
        else:
            out.append(ch)
    if out and out[-1] == " ":
        out.pop()
    return "".join(out)


def _word_before(text: str, i: int) -> str:
    j = i
    while j > 0 and text[j - 1] != " " and text[j - 1] not in OPENERS:
        j -= 1
    return text[j:i]


def _word_at(text: str, k: int) -> str:
    j = k
    while j < len(text) and text[j].isalpha():
        j += 1
    return text[k:j]


def spans(text: str) -> list[tuple[int, int]]:
    """Start and end offsets of each sentence in already squashed text."""
    out: list[tuple[int, int]] = []
    start = i = 0
    n = len(text)
    while i < n:
        if text[i] not in ENDERS:
            i += 1
            continue
        first = i
        j = i + 1
        while j < n and text[j] in ENDERS:
            j += 1
        while j < n and text[j] in CLOSERS:
            j += 1
        while True:
            m = _CITE.match(text, j)
            if not m:
                break
            j = m.end()
        if j >= n:
            break
        if text[j] != " ":
            i = j
            continue
        k = j + 1
        if k >= n:
            break
        nxt = text[k]
        if text[first] == "." and j == first + 1:
            word = _word_before(text, first).lower()
            after = _word_at(text, k).lower()
            label = first > len(word) and _word_before(text, first - len(word) - 1).lower() in LABELS
            if (word in ABBR or (len(word) == 1 and word.isalpha() and not label)
                    or (word in BEFORE_NUMBER and nxt in "0123456789")
                    or (len(word) >= 3 and word[-2] == "." and word[-1].isalpha())  # z.B., e.g., U.S.
                    or (word.isdecimal() and len(word) <= 2 and after in MONTHS)):
                i = j
                continue
        if nxt.isalpha() and nxt == nxt.lower() and nxt != nxt.upper():
            i = j
            continue
        out.append((start, j))
        start = i = k
    if start < n:
        out.append((start, n))
    return out


def sentences(text: str) -> list[str]:
    text = squash(text)
    return [text[a:b] for a, b in spans(text)]
