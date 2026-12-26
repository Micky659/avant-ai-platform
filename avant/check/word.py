"""Write findings back into the author's own Word file: comments on the exact words, fixes as tracked changes.

The file is edited in place at XML level. Everything Avant does not touch (styles, fields, images,
existing comments) stays byte for byte as it was. Nothing is ever changed silently: a fix is a tracked
change that the author accepts or rejects in Word, unless `clean=True` is asked for.
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import re
import zipfile
from collections.abc import Iterable
from typing import Any

from lxml import etree

from .blocks import ReadError, W, open_docx, paragraph_chars, paragraphs

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
R_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
CT_COMMENTS = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
AUTHOR = "Avant check (software)"


def _parse(raw: bytes) -> etree._Element:
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
        raise ReadError("The Word file contains a document type definition and was refused.")
    return etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))


def _dump(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _run_of(t: etree._Element) -> etree._Element:
    while t.tag != W + "r":
        t = t.getparent()
        if t is None:
            raise ReadError("Text outside a run cannot be marked.")
    return t


def _split_run(t: etree._Element, at: int) -> None:
    """Split the run that holds text element `t` so that a new run starts at character `at` of it."""
    run = _run_of(t)
    if at <= 0 and all(c.tag == W + "rPr" for c in t.itersiblings(preceding=True)):
        return
    new = etree.Element(W + "r", nsmap=run.nsmap)
    for k, v in run.attrib.items():
        new.set(k, v)
    rpr = run.find(W + "rPr")
    if rpr is not None:
        new.append(copy.deepcopy(rpr))
    after = list(t.itersiblings())
    if at > 0:
        rest = etree.SubElement(new, W + "t")
        rest.text = (t.text or "")[at:]
        rest.set(XML_SPACE, "preserve")
        t.text = (t.text or "")[:at]
        t.set(XML_SPACE, "preserve")
    else:
        new.append(t)
    for el in after:
        new.append(el)
    new.tail, run.tail = run.tail, None
    run.addnext(new)


def _isolate(p: etree._Element, start: int, end: int) -> list[etree._Element]:
    """The runs that cover exactly the characters [start, end) of the paragraph's text."""
    _, origin, _ = paragraph_chars(p)
    end = min(end, len(origin))
    inside = [i for i in range(start, end) if origin[i][0] is not None]
    if not inside:
        return []
    last_el, last_i = origin[inside[-1]]
    if last_i + 1 < len(last_el.text or "") or list(last_el.itersiblings()):
        _split_run_after(last_el, last_i + 1)
    first_el, first_i = origin[inside[0]]
    _split_run(first_el, first_i)
    _, origin, _ = paragraph_chars(p)
    runs: list[etree._Element] = []
    for i in range(start, end):
        if origin[i][0] is not None:
            r = _run_of(origin[i][0])
            if not runs or runs[-1] is not r:
                runs.append(r)
    return runs


def _split_run_after(t: etree._Element, at: int) -> None:
    if at < len(t.text or ""):
        _split_run(t, at)
        return
    nxt = t.getnext()
    if nxt is None:
        return
    run = _run_of(t)
    new = etree.Element(W + "r", nsmap=run.nsmap)
    rpr = run.find(W + "rPr")
    if rpr is not None:
        new.append(copy.deepcopy(rpr))
    for el in list(t.itersiblings()):
        new.append(el)
    new.tail, run.tail = run.tail, None
    run.addnext(new)


def _next_id(root: etree._Element) -> int:
    ids = [int(v) for el in root.iter() if isinstance(el.tag, str) for v in [el.get(W + "id")]
           if v and v.lstrip("-").isdigit()]
    return max(ids, default=0) + 1


class Marker:
    def __init__(self, data: bytes, author: str = AUTHOR, now: dt.datetime | None = None):
        self.zip = open_docx(data)
        self.doc = _parse(self.zip.read("word/document.xml"))
        self.paras = paragraphs(self.doc)
        self.author = author
        self.when = (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.next = _next_id(self.doc)
        self.parts: dict[str, bytes] = {}
        self.comments = self._comments_part()

    # ----------------------------------------------------------------- parts
    def _comments_part(self) -> etree._Element:
        rels = _parse(self.zip.read("word/_rels/document.xml.rels"))
        target = next((r.get("Target", "") for r in rels if r.get("Type") == R_COMMENTS), None)
        if target:
            self.comments_name = target.lstrip("/") if target.startswith("/") else "word/" + target
            root = _parse(self.zip.read(self.comments_name))
            self.next = max(self.next, _next_id(root))
            return root
        self.comments_name = "word/comments.xml"
        used = {r.get("Id") for r in rels}
        n = 1
        while f"rIdAvant{n}" in used:
            n += 1
        etree.SubElement(rels, f"{{{NS_REL}}}Relationship", Id=f"rIdAvant{n}", Type=R_COMMENTS, Target="comments.xml")
        self.parts["word/_rels/document.xml.rels"] = _dump(rels)
        types = _parse(self.zip.read("[Content_Types].xml"))
        etree.SubElement(types, f"{{{NS_CT}}}Override", PartName="/word/comments.xml", ContentType=CT_COMMENTS)
        self.parts["[Content_Types].xml"] = _dump(types)
        return etree.Element(W + "comments", nsmap={"w": W[1:-1]})

    def _id(self) -> str:
        self.next += 1
        return str(self.next - 1)

    # ----------------------------------------------------------------- edits
    def comment(self, para: int, start: int, end: int, lines: list[str]) -> bool:
        runs = _isolate(self.paras[para], start, end)
        if not runs:
            return False
        cid = self._id()
        open_el = etree.Element(W + "commentRangeStart")
        open_el.set(W + "id", cid)
        close = etree.Element(W + "commentRangeEnd")
        close.set(W + "id", cid)
        runs[0].addprevious(open_el)
        tail = runs[-1]
        ref = etree.Element(W + "r")
        etree.SubElement(ref, W + "commentReference").set(W + "id", cid)
        tail.addnext(close)
        close.addnext(ref)
        c = etree.SubElement(self.comments, W + "comment")
        for k, v in (("id", cid), ("author", self.author), ("date", self.when), ("initials", "AV")):
            c.set(W + k, v)
        for line in lines:
            r = etree.SubElement(etree.SubElement(c, W + "p"), W + "r")
            t = etree.SubElement(r, W + "t")
            t.text = _legal(line)
            t.set(XML_SPACE, "preserve")
        return True

    def replace(self, para: int, start: int, end: int, new: str, clean: bool = False) -> bool:
        runs = _isolate(self.paras[para], start, end)
        if not runs:
            return False
        rpr = runs[0].find(W + "rPr")
        insert = etree.Element(W + "r")
        if rpr is not None:
            insert.append(copy.deepcopy(rpr))
        t = etree.SubElement(insert, W + "t")
        t.text = _legal(new)
        t.set(XML_SPACE, "preserve")
        if clean:
            runs[-1].addnext(insert)
            for r in runs:
                _drop(r)
            return True
        ins = self._change("ins")
        ins.append(insert)
        runs[-1].addnext(ins)
        for r in runs:
            d = self._change("del")
            r.addprevious(d)
            tail, r.tail = r.tail, None
            d.append(r)
            d.tail = tail
            for tt in list(r.iter(W + "t")):
                tt.tag = W + "delText"
                tt.set(XML_SPACE, "preserve")
        return True

    def _change(self, kind: str) -> etree._Element:
        el = etree.Element(W + kind)
        for k, v in (("id", self._id()), ("author", self.author), ("date", self.when)):
            el.set(W + k, v)
        return el

    def save(self) -> bytes:
        self.parts["word/document.xml"] = _dump(self.doc)
        if len(self.comments):
            self.parts[self.comments_name] = _dump(self.comments)
        else:
            for k in ("word/_rels/document.xml.rels", "[Content_Types].xml"):
                self.parts.pop(k, None)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for item in self.zip.infolist():
                z.writestr(item, self.parts.pop(item.filename, None) or self.zip.read(item.filename))
            for name, raw in self.parts.items():
                z.writestr(name, raw)
        return out.getvalue()


def _drop(run: etree._Element) -> None:
    parent = run.getparent()
    parent.remove(run)


def _legal(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)


def _where_from(f: dict[str, Any]) -> tuple[int, int] | None:
    """Position of the words to replace inside the sentence. None if they are not there exactly once."""
    src = (f.get("fix") or {}).get("from", "")
    if not src:
        return None
    for a, b in f.get("marks") or []:
        if f["text"][a:b] == src:
            return a, b
    found = [m.start() for m in re.finditer(re.escape(src), f["text"])]
    return (found[0], found[0] + len(src)) if len(found) == 1 else None


def comment_lines(f: dict[str, Any], sources: dict[str, str], corrected: bool = False) -> list[str]:
    head = "Corrected" if corrected else {"source_says_otherwise": "Source says otherwise", "worth_a_look": "Worth a look"}.get(f["result"], "Note")
    out = [f"{head} ({f['id']})", f["headline"]]
    if f.get("evidence"):
        e = f["evidence"][0]
        place = ", ".join(x for x in (sources.get(e["source"], e["source"]), f"p. {e['page']}" if e.get("page") else
                                      e.get("section") or "") if x)
        out.append(f"Source ({place}): {e['sentence']}")
    out.append("You took this correction in Avant. Accept or reject the change here." if corrected else
               "Found by software. Fix it, or keep it and give your reason in Avant.")
    return out


def annotate(data: bytes, refs: list[int], findings: Iterable[dict[str, Any]], sources: dict[str, str],
             comments: bool = True, clean: bool = False, now: dt.datetime | None = None) -> tuple[bytes, dict[str, int]]:
    """Return the Word file with comments for open findings and tracked changes for accepted fixes.

    refs maps a finding's block number to the paragraph number in the file.
    """
    m = Marker(data, now=now)
    done = {"comments": 0, "changes": 0, "skipped": 0}
    # From the end to the start, so that earlier positions stay valid.
    for f in sorted(findings, key=lambda f: (f["block"], f["start"]), reverse=True):
        para = refs[f["block"]]
        decision = (f.get("decision") or {}).get("what")
        if decision == "fixed" and f.get("fix"):
            at = _where_from(f)
            if at and comments and not clean:      # the comment goes first, so that it encloses both the old and the new words
                m.comment(para, f["start"] + at[0], f["start"] + at[1], comment_lines(f, sources, corrected=True))
            ok = bool(at) and m.replace(para, f["start"] + at[0], f["start"] + at[1], f["fix"]["to"], clean)
            done["changes" if ok else "skipped"] += 1
        elif comments and decision is None and f["result"] in ("source_says_otherwise", "worth_a_look"):
            marks = [(a, b) for a, b in f.get("marks") or [] if b <= len(f["text"])]
            a, b = marks[0] if len(marks) == 1 else (0, len(f["text"]))
            ok = m.comment(para, f["start"] + a, f["start"] + b, comment_lines(f, sources))
            done["comments" if ok else "skipped"] += 1
    return m.save(), done


def read_comments(data: bytes) -> list[dict[str, str]]:
    """Comments that people wrote in Word: who, what, and the words they are attached to. Avant's own comments are left out."""
    with open_docx(data) as z:
        if "word/comments.xml" not in z.namelist():
            return []
        notes = _parse(z.read("word/comments.xml"))
        body = _parse(z.read("word/document.xml"))
    anchors: dict[str, list[str]] = {}
    running: set[str] = set()
    for el in body.iter():
        if el.tag == W + "commentRangeStart":
            running.add(el.get(W + "id"))
        elif el.tag == W + "commentRangeEnd":
            running.discard(el.get(W + "id"))
        elif el.tag == W + "t" and running:
            for cid in running:
                anchors.setdefault(cid, []).append(el.text or "")
    out = []
    for c in notes.iter(W + "comment"):
        text = " ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in c.iter(W + "p")).strip()
        if text and (c.get(W + "author") or "") != AUTHOR:
            out.append({"author": c.get(W + "author") or "", "text": text[:2000], "about": "".join(anchors.get(c.get(W + "id"), []))[:500]})
    return out


def fix_text(raw: str, findings: Iterable[dict[str, Any]]) -> tuple[str, dict[str, int]]:
    """Apply accepted fixes to a Markdown or plain text draft."""
    done = {"changes": 0, "skipped": 0}
    for f in findings:
        if (f.get("decision") or {}).get("what") != "fixed" or not f.get("fix"):
            continue
        at = _where_from(f)
        words = [re.escape(w) for w in f["text"].split()]
        hit = list(re.finditer(r"[\s*_`]+".join(words), raw)) if at and words else []
        if len(hit) == 1:
            piece = hit[0].group(0)
            k = len(f["text"][:at[0]].split()) if f["text"][:at[0]].endswith(" ") or not at[0] else None
            if piece == f["text"]:
                new = piece[:at[0]] + f["fix"]["to"] + piece[at[1]:]
            elif k is not None and piece.count(f["fix"]["from"]) == 1:
                new = piece.replace(f["fix"]["from"], f["fix"]["to"])
            else:
                done["skipped"] += 1
                continue
            raw = raw[:hit[0].start()] + new + raw[hit[0].end():]
            done["changes"] += 1
        else:
            done["skipped"] += 1
    return raw, done
