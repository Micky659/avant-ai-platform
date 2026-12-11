"""Small, dependency-free text utilities shared by chunking, indexing, the graph and the citation check."""

from __future__ import annotations

import re
import unicodedata

STOPWORDS = set("""
a about above after again against all also am an and any are as at be because been before being below between
both but by can could did do does doing down during each either else even ever every few for from further had
has have having he her here hers herself him himself his how however i if in into is it its itself just less
let like made make many may me might more most much must my myself near need neither new no nor not now of off
often on once one only or other others our ours ourselves out over own per perhaps rather same she should since
so some still such than that the their theirs them themselves then there these they this those though through
thus to too toward under until up upon us use used using very via was we well were what when where whether which
while who whom whose why will with within without would yet you your yours yourself yourselves said says say
year years percent including include includes based according around across among already although another
de der die das und ein eine einer eines im ist mit von zu zum zur den dem des auf für fur nicht sich auch es
als wie bei aus nach oder sind wird werden wurde hat haben
""".split())

_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ0-9\-]+")
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ö0-9\"'(\[])")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line breaks
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def content_words(text: str) -> list[str]:
    return [w for w in words(text) if w not in STOPWORDS and len(w) > 2]


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for block in re.split(r"\n{2,}", text):
        block = " ".join(block.split())
        if not block:
            continue
        out.extend(s.strip() for s in _SENT.split(block) if s.strip())
    return out


def shorten(text: str, n: int = 240) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"
