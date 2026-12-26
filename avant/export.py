"""Write a report as Markdown, HTML, Word and PDF.

Every format carries the same notices ("Simulation", "Not reviewed by a person"), and the paged formats carry them on
every page, because a notice that stands only on page one is lost with the first forwarded extract.
"""

from __future__ import annotations

import html
import io
import re
from pathlib import Path
from typing import Any

import nh3

TAGS = {"h1", "h2", "h3", "h4", "p", "ul", "ol", "li", "strong", "em", "blockquote", "code", "hr", "a", "br", "table",
        "thead", "tbody", "tr", "th", "td"}
FONTS = Path(__file__).resolve().parent / "fonts"


def clean_html(raw: str) -> str:
    """Keeps plain text markup. No scripts, no javascript: links, no pictures loaded from elsewhere."""
    return nh3.clean(raw, tags=TAGS, attributes={"a": {"href"}}, url_schemes={"http", "https", "mailto"},
                     link_rel="noopener noreferrer nofollow")


def markdown_html(text: str) -> str:
    import markdown as md
    return clean_html(md.markdown(html.escape(text, quote=False).replace("\n&gt; ", "\n> "), extensions=["tables"]))


SHELL = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>body{{font:17px/1.6 Georgia,'Times New Roman',serif;max-width:44rem;margin:3rem auto;padding:0 1.25rem;color:#16202b}}
h1,h2,h3{{font-family:system-ui,sans-serif;line-height:1.2}}h1{{font-size:1.9rem}}h2{{font-size:1.25rem;margin-top:2.2rem}}
blockquote{{margin:1rem 0;padding:.6rem 1rem;background:#fbeee6;font-family:system-ui,sans-serif;font-size:.95rem}}
a{{color:#1b4b8f}}hr{{border:0;border-top:1px solid #c9d1d9;margin:2rem 0}}footer{{font:.85rem/1.5 system-ui,sans-serif;color:#53606d}}
.notice{{display:none}}@media print{{.notice{{display:block;position:fixed;top:0;left:0;right:0;font:700 9pt system-ui,sans-serif}}
body{{margin-top:1.5rem}}}}</style></head><body>{running}{body}<footer>{footer}</footer></body></html>"""


def report_html(title: str, text: str, notices: list[str], released: str) -> str:
    running = f'<div class="notice">{html.escape(" ".join(notices))}</div>' if notices else ""
    return SHELL.format(title=html.escape(title), running=running, body=markdown_html(text), footer=html.escape(released))


# ------------------------------------------------------------------- blocks
def blocks(text: str) -> list[tuple[str, str]]:
    """The few Markdown forms that Avant's own reports use: (kind, text)."""
    out: list[tuple[str, str]] = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"(#{1,4}) (.*)", line)
        if m:
            out.append((f"h{len(m.group(1))}", m.group(2)))
        elif line == "---":
            out.append(("rule", ""))
        elif line.startswith("- "):
            out.append(("item", line[2:]))
        elif line.startswith("> "):
            out.append(("notice", line[2:]))
        else:
            out.append(("p", line))
    return out


def runs(text: str) -> list[tuple[str, str]]:
    """Bold and italic pieces: (style, text)."""
    out = []
    for part in re.split(r"(\*\*.+?\*\*|(?<!\*)\*[^*]+\*(?!\*))", text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(("b", part[2:-2]))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append(("i", part[1:-1]))
        elif part:
            out.append(("", part))
    return out


def report_docx(title: str, text: str, notices: list[str], released: str) -> bytes:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.5)
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    d.core_properties.title, d.core_properties.author = title[:250], ""
    head = sec.header.paragraphs[0]
    for n in notices:
        r = head.add_run(n + " ")
        r.bold, r.font.size, r.font.color.rgb = True, Pt(8.5), RGBColor(0x9A, 0x34, 0x12)
    foot = sec.footer.paragraphs[0]
    foot.add_run((released + " · " if released else "") + "Page ").font.size = Pt(8.5)
    r = foot.add_run()
    r.font.size = Pt(8.5)
    for kind, body in (("begin", None), (None, "PAGE"), ("end", None)):
        el = OxmlElement("w:fldChar" if kind else "w:instrText")
        if kind:
            el.set(qn("w:fldCharType"), kind)
        else:
            el.text = body
        r._r.append(el)
    for kind, body in blocks(text):
        if kind == "h1":
            p = d.add_heading(level=0)
        elif kind.startswith("h"):
            p = d.add_heading(level=min(3, int(kind[1]) - 1))
        elif kind == "item":
            p = d.add_paragraph(style="List Bullet")
        elif kind == "rule":
            continue
        else:
            p = d.add_paragraph()
        for style, piece in runs(body):
            run = p.add_run(piece)
            run.bold, run.italic = (True if style == "b" else None), (True if style == "i" else None)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pdf_fonts() -> tuple[str, str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    names = {"AvantR": ("Atkinson-Regular.ttf", "Vera.ttf"), "AvantB": ("Atkinson-Bold.ttf", "VeraBd.ttf"),
             "AvantI": ("Atkinson-Italic.ttf", "VeraIt.ttf")}
    known = set(pdfmetrics.getRegisteredFontNames())
    for name, (own, spare) in names.items():
        if name not in known:
            pdfmetrics.registerFont(TTFont(name, str(FONTS / own) if (FONTS / own).is_file() else spare))
    pdfmetrics.registerFontFamily("AvantR", normal="AvantR", bold="AvantB", italic="AvantI", boldItalic="AvantB")
    return "AvantR", "AvantB", "AvantI"


def report_pdf(title: str, text: str, notices: list[str], released: str) -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

    regular, bold, _ = _pdf_fonts()
    base = ParagraphStyle("p", fontName=regular, fontSize=10, leading=15, spaceAfter=7, textColor=HexColor("#16202b"))
    styles = {"h1": ParagraphStyle("h1", base, fontName=bold, fontSize=20, leading=25, spaceAfter=12),
              "h2": ParagraphStyle("h2", base, fontName=bold, fontSize=13, leading=17, spaceBefore=12, spaceAfter=6, keepWithNext=1),
              "h3": ParagraphStyle("h3", base, fontName=bold, fontSize=11, leading=15, spaceBefore=8, keepWithNext=1),
              "item": ParagraphStyle("item", base, leftIndent=12, bulletIndent=2, spaceAfter=4),
              "notice": ParagraphStyle("notice", base, backColor=HexColor("#fbeee6"), borderPadding=6, spaceAfter=12)}

    def markup(body: str) -> str:
        body = body.replace("⚠", "(!)")
        return "".join(f"<{s}>{html.escape(t)}</{s}>" if s else html.escape(t) for s, t in runs(body))

    story: list[Any] = []
    for kind, body in blocks(text):
        if kind == "rule":
            story.append(HRFlowable(width="100%", color=HexColor("#c9d1d9"), spaceBefore=8, spaceAfter=8))
        elif kind == "item":
            story.append(Paragraph(markup(body), styles["item"], bulletText="•"))
        else:
            story.append(Paragraph(markup(body), styles.get(kind, base)))
    if released:
        story += [Spacer(1, 6), Paragraph(html.escape(released), base)]

    def page(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(bold, 7.5)
        canvas.setFillColor(HexColor("#9a3412"))
        for i, n in enumerate(notices[:3]):
            canvas.drawString(20 * mm, A4[1] - (9 + 3.6 * i) * mm, n[:130])
        canvas.setFillColor(HexColor("#53606d"))
        canvas.setFont(regular, 7.5)
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Page {doc.page}")
        canvas.drawString(20 * mm, 10 * mm, title[:90])
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=24 * mm, bottomMargin=20 * mm,
                      title=title[:200], author="").build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def report_files(title: str, text: str, notices: list[str], released: str) -> dict[str, str | bytes]:
    foot = f"\n\n*{released}*\n" if released else "\n"
    return {"report.md": text + foot, "report.html": report_html(title, text, notices, released),
            "report.docx": report_docx(title, text, notices, released), "report.pdf": report_pdf(title, text, notices, released)}
