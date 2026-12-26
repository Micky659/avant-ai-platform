"""Read a draft or a source into blocks of text that keep their page, section and position.

Word files are read from their XML directly, not through a library, for two reasons: the reader's
page has to read them the same way in the browser, and comments have to land on the exact words.
Anything this reader skips (text boxes, footnotes, images) is listed in `notes`, because a record
must say what was not checked.
"""

from __future__ import annotations

import csv
import io
import re
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .split import DROPPED, SPACES, spans, squash

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
SKIP = {W + t for t in ("del", "moveFrom", "instrText", "delText", "txbxContent", "drawing", "pict", "object",
                        "footnoteReference", "endnoteReference", "commentReference", "pPr", "rPr")} | {
    MC + "AlternateContent"}
MAX_UNZIPPED = 60 * 1024 * 1024
DRAFT_TYPES = {".docx", ".md", ".txt", ".pdf"}
SOURCE_TYPES = {".docx", ".md", ".txt", ".pdf", ".html", ".htm", ".csv"}


class ReadError(ValueError):
    pass


@dataclass
class Block:
    text: str
    kind: str = "text"  # heading | text | list | cell
    page: int | None = None
    section: str = ""
    ref: int = 0  # paragraph number in the file
    breaks: list[tuple[int, int]] = field(default_factory=list)  # (offset, page) where a page starts mid-block

    def page_at(self, offset: int) -> int | None:
        page = self.page
        for at, p in self.breaks:
            if offset >= at:
                page = p
        return page


@dataclass
class Document:
    kind: str
    title: str
    blocks: list[Block]
    pages: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


# ------------------------------------------------------------------------ Word
def open_docx(data: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
            raise ReadError("The Word file is too large once unpacked.")
        z.getinfo("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ReadError("This is not a readable .docx file. Old .doc files need saving as .docx first.") from exc
    return z


def parse_xml(raw: bytes) -> ET.Element:
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
        raise ReadError("The Word file contains a document type definition and was refused.")
    return ET.fromstring(raw)


def _on(el: ET.Element | None) -> bool:
    """Word writes a switched-off property as w:val="0"."""
    return el is not None and (el.get(W + "val") or "1").lower() not in ("0", "false", "off")


def heading_styles(z: zipfile.ZipFile) -> dict[str, int]:
    """Style id -> heading level (0 = title). Uses the built-in names, which Word keeps in English."""
    if "word/styles.xml" not in z.namelist():
        return {}
    out: dict[str, int] = {}
    for st in parse_xml(z.read("word/styles.xml")).iter(W + "style"):
        name_el = st.find(W + "name")
        name = (name_el.get(W + "val") if name_el is not None else "").lower()
        m = re.fullmatch(r"heading ([1-9])", name)
        if m:
            out[st.get(W + "styleId", "")] = int(m.group(1))
        elif name in ("title", "subtitle"):
            out[st.get(W + "styleId", "")] = 0
    return out


def paragraphs(root: ET.Element) -> list[ET.Element]:
    """Every paragraph in reading order, tables included, text boxes excluded."""
    out: list[ET.Element] = []

    def walk(el: ET.Element) -> None:
        for child in el:
            if child.tag == W + "p":
                out.append(child)
            elif child.tag not in SKIP:
                walk(child)

    body = root.find(W + "body")
    if body is not None:
        walk(body)
    return out


def paragraph_chars(p: ET.Element) -> tuple[str, list[tuple[ET.Element | None, int]], list[tuple[int, str]]]:
    """Squashed text of a paragraph, where each character came from, and page-break marks."""
    raw: list[tuple[str, ET.Element | None, int]] = []
    marks: list[tuple[int, str]] = []

    def walk(el: ET.Element) -> None:
        for c in el:
            if c.tag in SKIP:
                continue
            if c.tag == W + "t":
                raw.extend((ch, c, i) for i, ch in enumerate(c.text or ""))
            elif c.tag in (W + "tab", W + "cr", W + "br"):
                if c.tag == W + "br" and c.get(W + "type") == "page":
                    marks.append((len(raw), "break"))
                raw.append((" ", None, 0))
            elif c.tag == W + "lastRenderedPageBreak":
                marks.append((len(raw), "rendered"))
            elif c.tag == W + "noBreakHyphen":
                raw.append(("-", None, 0))
            else:
                walk(c)

    walk(p)
    text: list[str] = []
    origin: list[tuple[ET.Element | None, int]] = []
    where: list[int] = []
    for ch, el, i in raw:
        where.append(len(text))
        if ch in DROPPED:
            continue
        if ch in SPACES:
            if text and text[-1] != " ":
                text.append(" ")
                origin.append((el, i))
        else:
            text.append(ch)
            origin.append((el, i))
    where.append(len(text))
    if text and text[-1] == " ":
        text.pop()
        origin.pop()
    return "".join(text), origin, [(where[at], kind) for at, kind in marks]


def _level(p: ET.Element, styles: dict[str, int]) -> int | None:
    ppr = p.find(W + "pPr")
    if ppr is None:
        return None
    st = ppr.find(W + "pStyle")
    if st is not None and st.get(W + "val") in styles:
        return styles[st.get(W + "val", "")]
    lvl = ppr.find(W + "outlineLvl")
    if lvl is not None and (lvl.get(W + "val") or "9").isdigit() and int(lvl.get(W + "val")) < 9:
        return int(lvl.get(W + "val")) + 1
    return None


def read_docx(data: bytes, name: str = "") -> Document:
    z = open_docx(data)
    root = parse_xml(z.read("word/document.xml"))
    styles = heading_styles(z)
    paras = paragraphs(root)
    rendered = next(root.iter(W + "lastRenderedPageBreak"), None) is not None
    breaks = any(b.get(W + "type") == "page" for b in root.iter(W + "br")) or \
        any(_on(el) for el in root.iter(W + "pageBreakBefore"))
    page = 1
    blocks: list[Block] = []
    section = ""
    title = ""
    cells = {id(p) for tc in root.iter(W + "tc") for p in tc.iter(W + "p")}
    for ref, p in enumerate(paras):
        text, _, marks = paragraph_chars(p)
        ppr = p.find(W + "pPr")
        if not rendered and ppr is not None and _on(ppr.find(W + "pageBreakBefore")):
            page += 1
        start_page, mid = page, []
        for at, kind in marks:
            if (kind == "rendered") == rendered:
                page += 1
                if at == 0:
                    start_page = page
                else:
                    mid.append((at, page))
        if not text:
            continue
        level = _level(p, styles)
        is_list = ppr is not None and ppr.find(W + "numPr") is not None
        known = rendered or breaks
        if level is not None:
            if level == 0 or not title:
                title = title or text
            if level > 0:
                section = text
            blocks.append(Block(text, "heading", start_page if known else None, section, ref, mid if known else []))
            continue
        kind = "cell" if id(p) in cells else "list" if is_list else "text"
        blocks.append(Block(text, kind, start_page if known else None, section, ref, mid if known else []))
    notes = []
    if any(True for _ in root.iter(W + "txbxContent")):
        notes.append("Text boxes were not read.")
    if "word/footnotes.xml" in z.namelist() and any(
            True for f in parse_xml(z.read("word/footnotes.xml")).iter(W + "footnote")
            if f.get(W + "type") is None):
        notes.append("Footnotes were not read.")
    if any(True for _ in root.iter(W + "drawing")):
        notes.append("Images and charts were not read.")
    if not (rendered or breaks):
        notes.append("The file stores no page breaks, so places are given by section and paragraph.")
    return Document("docx", title or Path(name).stem, blocks, page if rendered or breaks else None, notes)


# ------------------------------------------------------------- Markdown and text
_MD_HEAD = re.compile(r"^#{1,6} +(.*?)(?: +#+)?$")
_MD_ITEM = re.compile(r"^(?:[-*+]|[0-9]{1,3}[.)]) +(.*)$")
_MD_RULE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,}|={3,})$")


def strip_inline(t: str) -> str:
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = t.replace("`", "")
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t)
    return re.sub(r"(^|[^A-Za-z0-9*_])([*_])([^*_ ](?:[^*_]*[^*_ ])?)\2(?![A-Za-z0-9])", r"\1\3", t)


def read_markdown(text: str, name: str = "", kind: str = "md") -> Document:
    blocks: list[Block] = []
    section = title = ""
    buf: list[str] = []
    buf_kind = "text"
    fenced = False

    def flush() -> None:
        nonlocal buf
        t = squash(strip_inline(" ".join(buf)))
        if t:
            blocks.append(Block(t, buf_kind, None, section, len(blocks)))
        buf = []

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip(" \t")
        if line.startswith("```"):
            flush()
            fenced = not fenced
            continue
        if fenced:
            continue
        if not line or _MD_RULE.match(line):
            flush()
            buf_kind = "text"
            continue
        m = _MD_HEAD.match(line)
        if m:
            flush()
            buf_kind = "text"
            head = squash(strip_inline(m.group(1)))
            if head:
                title = title or head
                section = head
                blocks.append(Block(head, "heading", None, section, len(blocks)))
            continue
        if line.startswith("|"):
            flush()
            cells = [squash(strip_inline(c)) for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) or not c for c in cells):
                for c in cells:
                    if c:
                        blocks.append(Block(c, "cell", None, section, len(blocks)))
            continue
        m = _MD_ITEM.match(line)
        if m:
            flush()
            buf_kind = "list"
            buf = [m.group(1)]
            continue
        buf.append(line.lstrip("> ") if line.startswith(">") else line)
    flush()
    notes = ["The file has no pages, so places are given by section and paragraph."]
    return Document(kind, title or Path(name).stem, blocks, None, notes)


# ------------------------------------------------------------------------- PDF
def _pdf_paragraphs(text: str) -> list[str]:
    """Join lines into paragraphs. A short line that ends a sentence closes the paragraph."""
    lines = [x.strip() for x in text.replace("\r", "\n").split("\n")]
    width = sorted((len(x) for x in lines if x), reverse=True)
    typical = width[len(width) // 5] if width else 0
    out: list[str] = []
    buf = ""
    for ln in lines:
        if not ln:
            if buf:
                out.append(buf)
            buf = ""
            continue
        if buf.endswith("-") and ln[:1].islower():
            buf = buf[:-1] + ln
        else:
            buf = f"{buf} {ln}" if buf else ln
        if ln[-1] in ".!?:" and len(ln) < 0.8 * typical:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return [p for p in (squash(x) for x in out) if p]


PDFIUM = threading.RLock()     # the library is not safe to use from two threads at once


def read_pdf(data: bytes, name: str = "", max_pages: int = 400) -> Document:
    with PDFIUM:
        return _read_pdf(data, name, max_pages)


def _read_pdf(data: bytes, name: str, max_pages: int) -> Document:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise ReadError("The PDF could not be opened. It may be damaged or need a password.") from exc
    blocks: list[Block] = []
    empty = 0
    try:
        total = len(pdf)
        for i in range(min(total, max_pages)):
            page = pdf[i]
            tp = page.get_textpage()
            paras = _pdf_paragraphs(tp.get_text_bounded())
            tp.close()
            page.close()
            if not paras:
                empty += 1
            blocks.extend(Block(t, "text", i + 1, "", len(blocks)) for t in paras)
        meta = pdf.get_metadata_dict()
    finally:
        pdf.close()
    if not blocks:
        raise ReadError("The PDF holds no text, only images. Run text recognition on it first.")
    notes = []
    if empty:
        notes.append(f"{empty} of {total} pages hold no readable text and were not read.")
    if total > max_pages:
        notes.append(f"Only the first {max_pages} of {total} pages were read.")
    return Document("pdf", squash(meta.get("Title", "")) or Path(name).stem, blocks, total, notes)


# ------------------------------------------------------------------ HTML and CSV
def read_html(raw: str, name: str = "") -> Document:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(raw, "html.parser")
    title = squash(soup.title.get_text(" ")) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "form", "svg", "iframe", "template"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    blocks: list[Block] = []
    section = ""
    for el in main.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "td", "th", "figcaption"]):
        if el.name in ("li", "blockquote", "td") and el.find(["p", "li"]):
            continue
        t = squash(el.get_text(" "))
        t = re.sub(r" ([,.;:!?)])", r"\1", t)
        if len(t) < 2:
            continue
        if el.name[0] == "h" and el.name[1:].isdigit():
            section = t
            title = title or t
            blocks.append(Block(t, "heading", None, section, len(blocks)))
        else:
            blocks.append(Block(t, "cell" if el.name in ("td", "th") else "text", None, section, len(blocks)))
    if not blocks:
        t = squash(main.get_text(" "))
        if t:
            blocks.append(Block(t))
    return Document("html", title or Path(name).stem, blocks, None, [])


def read_csv(raw: str, name: str = "") -> Document:
    rows = list(csv.reader(io.StringIO(raw)))[:5001]
    if not rows:
        return Document("csv", Path(name).stem, [])
    head = rows[0]
    blocks = [Block("; ".join(f"{h}: {v}" for h, v in zip(head, r, strict=False) if v.strip()), "cell", None, f"row {i}", i)
              for i, r in enumerate(rows[1:], start=2)]
    return Document("csv", Path(name).stem, [b for b in blocks if b.text])


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read(name: str, data: bytes, allowed: set[str] | None = None) -> Document:
    ext = Path(name).suffix.lower()
    allowed = allowed or SOURCE_TYPES
    if ext not in allowed:
        raise ReadError(f"{ext or 'This file type'} cannot be read here. Use " +
                        ", ".join(sorted(x[1:].upper() for x in allowed if x != ".htm")) + ".")
    if ext == ".docx":
        return read_docx(data, name)
    if ext == ".pdf":
        return read_pdf(data, name)
    text = decode(data)
    if ext in (".html", ".htm"):
        return read_html(text, name)
    if ext == ".csv":
        return read_csv(text, name)
    return read_markdown(text, name, ext[1:])


# --------------------------------------------------------------------- sentences
def sentence_rows(doc: Document) -> list[dict[str, Any]]:
    """Every sentence outside the headings, numbered in reading order."""
    rows: list[dict[str, Any]] = []
    para = 0
    for bi, b in enumerate(doc.blocks):
        if b.kind == "heading":
            para = 0
            continue
        para += 1
        for a, z in spans(b.text):
            n = len(rows) + 1
            page = b.page_at(a)
            place = f"p. {page}" if page else f"paragraph {para}"
            rows.append({"id": f"c{n:03d}", "n": n, "text": b.text[a:z], "section": b.section, "page": page,
                         "where": f"{b.section}, {place}" if b.section else place,
                         "block": bi, "kind": b.kind, "start": a, "end": z})
    return rows
