"""Turn uploaded files into plain text. Supported: PDF, DOCX, HTML, Markdown, TXT, CSV, JSON."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from bs4 import BeautifulSoup

from .text import normalise

ALLOWED = {".pdf", ".docx", ".html", ".htm", ".md", ".txt", ".csv", ".json"}


class IngestError(ValueError):
    pass


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    blocks = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "td"]):
        t = " ".join(el.get_text(" ", strip=True).split())
        if len(t) > 2:
            blocks.append(t)
    text = "\n\n".join(blocks) if blocks else main.get_text("\n", strip=True)
    return title, normalise(text)


def parse_file(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise IngestError(f"{ext or 'This file type'} is not supported. Use PDF, DOCX, HTML, MD, TXT, CSV or JSON.")
    if ext == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [p.extract_text() or "" for p in reader.pages[:300]]
        except Exception as exc:  # pypdf raises many types on damaged files
            raise IngestError("The PDF could not be read.") from exc
        text = "\n\n".join(pages)
        if len(text.strip()) < 50:
            raise IngestError("The PDF has no text layer (scanned image). OCR is not available in the hosted demo.")
        return normalise(text)
    if ext == ".docx":
        import docx

        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise IngestError("The DOCX file could not be read.") from exc
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return normalise("\n\n".join(parts))
    raw = data.decode("utf-8", errors="replace")
    if ext in (".html", ".htm"):
        return html_to_text(raw)[1]
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(raw)))
        if not rows:
            return ""
        header, body = rows[0], rows[1:]
        lines = ["; ".join(f"{h}: {v}" for h, v in zip(header, r, strict=False) if v.strip()) for r in body[:5000]]
        return normalise("\n\n".join(lines))
    if ext == ".json":
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise IngestError("The JSON file is not valid.") from exc
        return normalise("\n\n".join(_json_texts(obj)))
    return normalise(raw)


def _json_texts(obj, depth: int = 0) -> list[str]:
    if depth > 6:
        return []
    if isinstance(obj, str):
        return [obj] if len(obj) > 30 else []
    if isinstance(obj, list):
        return [t for x in obj[:5000] for t in _json_texts(x, depth + 1)]
    if isinstance(obj, dict):
        return [t for v in obj.values() for t in _json_texts(v, depth + 1)]
    return []
