"""Word lists and light stemming for the comparison rules. English and German only."""

from __future__ import annotations

import re

STOP = set("""
a about above after again all also although am an and any are as at be because been before being below between both but
by can could did do does doing down during each either few for from further had has have having he her here his how
however i if in into is it its itself just less may me might more most much must my nor now of off on once one only or
other our out over own per rather same she should since so some still such than that the their them then there these
they this those though through thus to too under until up upon us very via was we well were what when where whether
which while who whom whose why will with within would yet you your about around almost nearly roughly approximately
estimated including according said says overall total compared
aber alle allem allen aller alles als also am an ander andere anderen auch auf aus außer bei beim bereits bis da dabei
dafür damit dann das dass dem den denn der des die dies diese diesem diesen dieser dieses doch dort durch ein eine einem
einen einer eines er es etwa für gegen hat hatte hatten hier ihre ihrem ihren ihrer im in ins ist je jede jeden jeder
jedoch jetzt kann können man mehr mit nach noch nun nur ob oder ohne pro rund sehr sein seine seit sich sie sind so
sowie sowohl über um und uns unter vom von vor wann war waren was weil welche wenn werden wie wieder wird wo wurde wurden
zu zum zur zwischen etwa circa rund schätzungsweise insgesamt laut gemäß
""".split())

NEGATION = set("""not no never none neither nor cannot without nobody nothing nowhere unable
nicht kein keine keinen keinem keiner keines nie niemals niemand nichts ohne weder nirgends""".split())

# Each pair is (one direction, the other). A word from one side in the claim and the other side in the source is a conflict.
OPPOSITES: list[tuple[str, str]] = [
    ("rise rises rose risen rising increase increases increased increasing grow grows grew grown growing growth up climb climbed climbing gain gained upward higher raise raised expand expanded expanding steigen steigt stieg gestiegen steigend zunehmen zugenommen nahm zunahme anstieg gewachsen wuchs wachsen wächst erhöht erhöhen erhöhte aufwärts höher",
     "fall falls fell fallen falling decrease decreases decreased decreasing decline declines declined declining drop drops dropped dropping down shrink shrank reduce reduced reduces reducing reduction downward lower lowered cut sinken sinkt sank gesunken sinkend abnehmen abgenommen abnahme rückgang zurückgegangen zurück verringert verringern verringerte reduziert abwärts niedriger gesenkt senken"),
    ("more greater higher above exceed exceeds exceeded over mehr höher größer oberhalb über",
     "less fewer lower below under weniger niedriger geringer kleiner unterhalb unter"),
    ("most highest largest biggest greatest maximum best meisten höchste höchsten größte größten",
     "least lowest smallest fewest minimum worst wenigsten niedrigste niedrigsten kleinste kleinsten geringste"),
    ("support supports supported favour favours backed approve approved accept accepted befürwortet befürworten unterstützt zugestimmt",
     "oppose opposes opposed reject rejects rejected against abgelehnt lehnte lehnten ablehnen ablehnt"),
    ("male males men man männer männlich", "female females women woman frauen weiblich"),
    ("doubled double verdoppelt verdoppelten verdoppelte", "halved half halbiert halbierten halbierte"),
    ("improve improves improved better verbessert verbessern verbesserte besser",
     "worsen worsens worsened worse verschlechtert verschlechtern schlechter"),
    ("tightened stricter verschärft verschärfen strenger", "loosened relaxed eased gelockert lockerer"),
    ("before earlier vorher früher", "after later nachher später"),
    ("permitted allowed exempt possible zulässig erlaubt erlaubte befreit",
     "prohibited forbidden banned impossible unzulässig verboten untersagt"),
    ("start starts started begin begins began opened introduced eingeführt begann beginnt",
     "end ends ended stop stopped closed abolished abgeschafft endete endet aufgehoben"),
    ("advantage advantages benefit benefits vorteil vorteile", "disadvantage disadvantages harm harms nachteil nachteile"),
    ("faster schneller", "slower langsamer"),
    ("positive positiv positiver positivsten", "negative negativ negativer negativsten"),
]
# Small words that point in a direction only together with what follows them.
WEAK = set("""up down over under above below before after more less higher lower most least fewer greater earlier later
start end best worst mehr weniger über unter oberhalb unterhalb vorher nachher früher später zurück""".split())
SIDE: dict[str, list[tuple[int, int]]] = {}
for _i, (_a, _b) in enumerate(OPPOSITES):
    for _w in _a.split():
        SIDE.setdefault(_w, []).append((_i, 0))
    for _w in _b.split():
        SIDE.setdefault(_w, []).append((_i, 1))

_TOKEN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[-’'][A-Za-zÀ-ÖØ-öø-ÿ]+)*|\d+(?:[.,]\d+)*")
_SUFFIX_EN = ("ations", "ation", "ments", "ment", "ingly", "ings", "ing", "edly", "ied", "ies", "ed", "es", "ly", "s")
_SUFFIX_DE = ("ungen", "ung", "erten", "erte", "eten", "ten", "tet", "ern", "em", "en", "er", "es", "et", "te", "e", "n", "s", "t")


def tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m[0], m.start(), m.end()) for m in _TOKEN.finditer(text)]


def stem(word: str, lang: str = "en") -> str:
    w = word.lower().replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    for suf in _SUFFIX_DE if lang == "de" else _SUFFIX_EN:
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            w = w[: -len(suf)]
            break
    return w[:8]


def content(text: str, lang: str = "en") -> list[tuple[str, str, int, int]]:
    """(stem, word, start, end) for words that carry meaning."""
    out = []
    for w, a, b in tokens(text):
        low = w.lower()
        if low in STOP or low in NEGATION or w[0].isdigit() or len(w) < 2:
            continue
        out.append((stem(w, lang), w, a, b))
    return out


def is_negated(text: str) -> int:
    n = 0
    for w, _, _ in tokens(text):
        low = w.lower().replace("’", "'")
        if low in NEGATION or low.endswith("n't"):
            n += 1
    if re.search(r"\bnot only\b|\bnicht nur\b", text, re.I):
        n -= 1
    return n
