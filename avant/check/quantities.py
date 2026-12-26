"""Find numbers, dates and years in a sentence, with their unit, in English and German."""

from __future__ import annotations

import re
from dataclasses import dataclass

MONTHS = {m: i for i, names in enumerate([
    ("january", "januar", "jan"), ("february", "februar", "feb"), ("march", "märz", "mar", "mär"),
    ("april", "apr"), ("may", "mai"), ("june", "juni", "jun"), ("july", "juli", "jul"),
    ("august", "aug"), ("september", "sept", "sep"), ("october", "oktober", "oct", "okt"),
    ("november", "nov"), ("december", "dezember", "dec", "dez")], start=1) for m in names}
_MON = "|".join(sorted((m for m in MONTHS if len(m) > 3 or m in ("may", "mai")), key=len, reverse=True))

MAGNITUDE = {"thousand": 1e3, "tausend": 1e3, "tsd": 1e3, "k": 1e3, "million": 1e6, "millionen": 1e6, "mio": 1e6,
             "m": 1e6, "mn": 1e6, "billion": 1e9, "milliarde": 1e9, "milliarden": 1e9, "mrd": 1e9, "bn": 1e9,
             "trillion": 1e12, "billionen": 1e12}
CURRENCY = {"€": "eur", "eur": "eur", "euro": "eur", "euros": "eur", "£": "gbp", "gbp": "gbp", "pound": "gbp",
            "pounds": "gbp", "pfund": "gbp", "$": "usd", "usd": "usd", "dollar": "usd", "dollars": "usd",
            "sek": "sek", "kronor": "sek", "krona": "sek", "kronen": "kr", "kroner": "kr", "chf": "chf",
            "franken": "chf", "francs": "chf"}
UNITS = {
    "km": "km", "kilometre": "km", "kilometres": "km", "kilometer": "km", "kilometers": "km", "kilometern": "km",
    "mile": "mile", "miles": "mile", "meilen": "mile", "metre": "m", "metres": "m", "meter": "m", "metern": "m",
    "meters": "m", "km/h": "km/h", "mph": "mph", "kw": "kw", "mw": "mw", "gw": "gw", "kwp": "kwp", "wp": "wp",
    "watt": "w", "w": "w", "kwh": "kwh", "mwh": "mwh", "gwh": "gwh", "twh": "twh", "ampere": "a", "tonnes": "t",
    "tonne": "t", "tons": "t", "tonnen": "t", "t": "t", "kg": "kg", "g": "g", "gram": "g", "grams": "g", "gramm": "g",
    "hour": "h", "hours": "h", "stunde": "h", "stunden": "h", "minute": "min", "minutes": "min", "minuten": "min",
    "day": "day", "days": "day", "tag": "day", "tage": "day", "tagen": "day", "week": "week", "weeks": "week",
    "woche": "week", "wochen": "week", "month": "month", "months": "month", "monat": "month", "monate": "month",
    "monaten": "month", "year": "yr", "years": "yr", "jahr": "yr", "jahre": "yr", "jahren": "yr", "°c": "c",
    "k": "kelvin", "ha": "ha", "hectares": "ha", "hektar": "ha", "litres": "l", "liter": "l", "g/km": "g/km",
}
WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "eleven": 11, "twelve": 12, "twenty": 20, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6,
         "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwölf": 12, "zwanzig": 20}

_NUM = r"\d{1,3}(?:[.,\u202f\u00a0'’]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
_NUMBER = re.compile(rf"(?<![\w.,/])(?<!\w[-–])(?P<cur>[€£$]\s?)?(?P<sign>[-−+](?=\d))?(?P<num>{_NUM})(?![\d])")
_DATE_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?({_MON})\b\.?(?:,?\s+(\d{{4}}))?", re.I)
_DATE_MDY = re.compile(rf"\b({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DATE_MY = re.compile(rf"\b({_MON})\s+(\d{{4}})\b", re.I)
_DATE_NUM = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\b(?:\s*(am|pm|uhr))?|\b(\d{1,2})\s*(am|pm)\b", re.I)
_AFTER = re.compile(r"\s?(?:-\s?)?(%|°\s?[cC]\b|[€£$]|[A-Za-zÄÖÜäöüß]+(?:/[A-Za-z]+)?)\.?")


@dataclass
class Quantity:
    kind: str            # percent | points | money | year | date | time | measure | count
    value: float
    unit: str
    text: str            # exactly as written
    start: int
    end: int
    num_start: int = 0   # where the digits sit, so a fix can replace only them
    num_end: int = 0
    word: bool = False   # written as a word ("six")
    decimals: int = 0
    scale: float = 1.0
    key: tuple = ()

    def same(self, other: Quantity) -> bool:
        """Equal, allowing one side to be a rounding of the other."""
        if self.kind in ("date", "time") or other.kind in ("date", "time"):
            return self.kind == other.kind and _date_fits(self.key, other.key)
        if (self.kind == "year") != (other.kind == "year"):
            return False
        a, b = self.value, other.value
        if a == b:
            return True
        coarse, fine = (self, other) if self._step() >= other._step() else (other, self)
        return abs(fine.value - coarse.value) <= coarse._step() / 2 + 1e-9 and coarse._step() < abs(coarse.value) / 5

    def _step(self) -> float:
        """Size of the last written digit: 5.5 million -> 100,000; 1,400 -> 100."""
        if self.decimals:
            return self.scale * 10 ** -self.decimals
        v = self.value / self.scale
        step = 1.0
        if self.scale == 1 and v >= 1000 and v == int(v):
            while v % (step * 10) == 0 and step * 10 < v:
                step *= 10
        return self.scale * step


def _date_fits(a: tuple, b: tuple) -> bool:
    """Compare only the parts both sides state (day, month, year)."""
    return all(x is None or y is None or x == y for x, y in zip(a, b, strict=False))


def to_float(token: str, lang: str) -> tuple[float, int]:
    """Value and number of decimals. A lone separator with three digits after it is read by language."""
    t = re.sub(r"[\u202f\u00a0'’]", "", token)
    dots, commas = t.count("."), t.count(",")
    if dots and commas:
        dec = "." if t.rfind(".") > t.rfind(",") else ","
        t = t.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif dots + commas == 1:
        sep = "." if dots else ","
        head, tail = t.split(sep)
        thousands = "," if lang == "en" else "."
        t = head + tail if len(tail) == 3 and sep == thousands and head != "0" else f"{head}.{tail}"
    elif dots + commas > 1:
        t = t.replace(".", "").replace(",", "")
    return float(t), len(t.split(".")[1]) if "." in t else 0


def find(text: str, lang: str = "en") -> list[Quantity]:
    out: list[Quantity] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= x or a >= y for x, y in taken)

    def add(q: Quantity) -> None:
        if not q.num_end:
            q.num_start, q.num_end = q.start, q.end
        out.append(q)
        taken.append((q.start, q.end))

    for m in re.finditer(r"\[(?:S?\d{1,3})(?:\s?[,;–-]\s?S?\d{1,3})*\]|https?://\S+", text):
        taken.append(m.span())
    for m in _DATE_NUM.finditer(text):
        if free(*m.span()):
            add(Quantity("date", 0, "", m.group(0), *m.span(), key=(int(m[1]), int(m[2]), int(m[3]))))
    for m in _DATE_MDY.finditer(text):
        if free(*m.span()):
            add(Quantity("date", 0, "", m.group(0), *m.span(), key=(int(m[2]), MONTHS[m[1].lower()], int(m[3]))))
    for m in _DATE_DMY.finditer(text):
        if free(*m.span()):
            add(Quantity("date", 0, "", m.group(0), *m.span(),
                         key=(int(m[1]), MONTHS[m[2].lower()], int(m[3]) if m[3] else None)))
    for m in _DATE_MY.finditer(text):
        if free(*m.span()):
            add(Quantity("date", 0, "", m.group(0), *m.span(), key=(None, MONTHS[m[1].lower()], int(m[2]))))
    for m in _TIME.finditer(text):
        if free(*m.span()):
            h, mi = int(m[1] or m[4]), int(m[2] or 0)
            half = (m[3] or m[5] or "").lower()
            h = h % 12 + 12 if half == "pm" else 0 if half == "am" and h == 12 else h
            add(Quantity("time", 0, "", m.group(0), *m.span(), key=(h, mi, None)))
    for m in _NUMBER.finditer(text):
        a, b = m.start("num"), m.end("num")
        if not free(a, b):
            continue
        try:
            value, dec = to_float(m["num"], lang)
        except ValueError:
            continue
        if m["sign"] in ("-", "−"):
            value = -value
        end, unit, kind, scale = b, "", "count", 1.0
        if m["cur"]:
            unit, kind = CURRENCY[m["cur"].strip()], "money"
        tail = _AFTER.match(text, end)
        if tail and tail[1].lower() in MAGNITUDE and not (tail[1] in ("m", "M", "k", "K") and not m["cur"]):
            scale = MAGNITUDE[tail[1].lower()]
            end = tail.end()
            tail = _AFTER.match(text, end)
        if tail and kind == "count":
            w = tail[1].lower().replace(" ", "")
            rest = text[tail.end():tail.end() + 12].lower()
            if w in ("%", "percent", "prozent"):
                pts = bool(re.match(r"\s*(points?|punkte)", rest))
                unit, kind, end = ("pp", "points", tail.end()) if pts else ("%", "percent", tail.end())
            elif w == "per" and re.match(r"\s*cent\b", rest):
                unit, kind, end = "%", "percent", tail.end() + 5
            elif w == "percentage" and re.match(r"\s*points?\b", rest):
                unit, kind, end = "pp", "points", tail.end() + re.match(r"\s*points?", rest).end()
            elif w in ("prozentpunkte", "prozentpunkten"):
                unit, kind, end = "pp", "points", tail.end()
            elif w in CURRENCY:
                unit, kind, end = CURRENCY[w], "money", tail.end()
            elif w in UNITS and not (w in ("m", "t", "w", "g", "k") and tail[1] != tail[1].strip()):
                unit, kind, end = UNITS[w], "measure", tail.end()
        if kind == "count":
            before = re.search(r"\b([A-Z]{3})\s$", text[:a])
            if before and before[1].lower() in CURRENCY:
                unit, kind = CURRENCY[before[1].lower()], "money"
        if text[end - 1] == "." and scale == 1:
            end -= 1
        if kind == "count" and scale == 1 and not dec and re.fullmatch(r"(1[6-9]|20|21)\d\d", m["num"]):
            kind = "year"
        add(Quantity(kind, value * scale, unit, text[m.start("cur") if m["cur"] else a:end].strip(), a, end, a, b,
                     decimals=dec, scale=scale))
    for m in re.finditer(r"\b[A-Za-zäöüß]+\b", text):
        w = m[0].lower()
        if w in WORDS and free(*m.span()):
            add(Quantity("count", WORDS[w], "", m[0], *m.span(), word=True))
    out.sort(key=lambda q: q.start)
    for x, y in zip(out, out[1:], strict=False):  # "35 to 60 grams": the unit belongs to both ends of the range
        if x.kind == "count" and y.kind in ("measure", "money", "percent", "points") and not x.word \
                and re.fullmatch(r"\s?(?:to|and|or|bis|und|oder|[–-])\s?[£€$]?", text[x.end:y.start]):
            x.kind, x.unit = y.kind, y.unit
            if y.scale > 1 and x.scale == 1 and x.value < y.value / y.scale * 1.0001:
                x.scale, x.value = y.scale, x.value * y.scale
    return out


_DE = set("der die das und ist nicht mit für auf von den dem ein eine im zu bei wird werden wurde sind auch nach seit "
          "sich als oder durch über unter gegen um aus".split())
_EN = set("the of and to in is was were are for on with by that from at as not it this which have has been or an".split())


def language(text: str) -> str:
    words = re.findall(r"[a-zäöüß]+", text.lower()[:20000])
    de = sum(w in _DE for w in words)
    en = sum(w in _EN for w in words)
    return "de" if de > en else "en"
