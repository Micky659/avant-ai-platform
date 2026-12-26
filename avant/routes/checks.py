"""Check a report, work through the findings, release it, and verify what a reader sends back.

A check belongs to the person who made it. Nobody else sees a finding before the report is sealed, except someone the
owner gives a review link to. There is no claim record until a person presses Seal.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import shutil
import threading
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..check import NAME
from ..check import blocks as blk
from ..check import whole as whole_mod
from ..check import word as word_mod
from ..check.ask import contains, fingerprint, flat, within
from ..check.engine import NOT_CHECKED, OTHERWISE, RESULTS, UNKNOWN, Checker, counts, match_old
from ..check.find import source_id
from ..check.split import sentences, squash
from ..config import Limits, repo_url
from ..data import discover
from ..data.ingest import parse_file
from ..data.scrape import download
from ..guard.safety import UnsafeURL
from ..record import build as build_mod
from ..record import limits as limits_mod
from ..record import sheet
from ..record.record import load, verify_sample
from ..record.seal import sha256_hex
from .deps import Deps

KIND = "check"
EXAMPLES = Path(__file__).resolve().parent.parent.parent / "examples"
RECORDED = EXAMPLES / "recorded_check.json"
DRAFT_TYPES = {".docx", ".pdf", ".md", ".txt"}
MEDIA = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".pdf": "application/pdf",
         ".md": "text/markdown; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".json": "application/json",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".zip": "application/zip"}
LOCK = threading.RLock()


class Details(BaseModel):
    title: str | None = None
    ai_statement: str | None = None
    ai_systems: list[dict[str, str]] | None = None
    hold: bool | None = None


class SourceEdit(BaseModel):
    title: str | None = None
    publisher: str | None = None
    date: str | None = None
    link: str | None = None
    label: str | None = None
    share: bool | None = None


class SourceMissing(BaseModel):
    title: str
    link: str = ""
    label: str = ""


class Links(BaseModel):
    urls: list[str]


class RunIn(BaseModel):
    full: bool = False


class Decide(BaseModel):
    what: str                 # fix | reword | keep | not_a_fact | is_fact | undo
    reason: str = ""
    text: str = ""


class PassageIn(BaseModel):
    source: str
    text: str
    page: int | None = None


class ReleaseIn(BaseModel):
    outcome: str              # released | released_with_reservations | returned
    name: str = ""
    role: str = ""
    organisation: str = ""
    read_full_report: bool = False
    sections_read: list[str] = []
    reservations: str = ""
    file_sha256: str = ""


class WholeIn(BaseModel):
    criteria: list[str] = []


# ------------------------------------------------------------------- the document
def new_doc(title: str) -> dict[str, Any]:
    return {"title": title, "status": "new", "report": None, "sources": [], "findings": [], "todo": [], "notes": [],
            "model": "", "fingerprint": "", "usage": {}, "progress": None, "error": "", "checked_sources": [], "checked_at": None,
            "history": [], "releases": [], "returned": [], "whole": None, "draws": [], "opened": [], "ai_statement": "",
            "ai_systems": [], "recorded": None, "origin": None, "watch": None}


@lru_cache(maxsize=64)
def _parsed(path: str, stamp: int) -> blk.Document:
    p = Path(path)
    return blk.read(p.name, p.read_bytes())


def parsed(path: Path) -> blk.Document:
    return _parsed(str(path), path.stat().st_mtime_ns)


def set_draft(folder: Path, doc: dict[str, Any], name: str, data: bytes, limits: Limits) -> None:
    """Store a new version of the report and find out which sentences are new."""
    name = Path(name).name[:120]
    ext = Path(name).suffix.lower()
    paper = blk.read(name, data, DRAFT_TYPES)
    rows = blk.sentence_rows(paper)
    if not rows:
        raise blk.ReadError("The file holds no sentences.")
    if len(rows) > limits.max_check_sentences:
        raise blk.ReadError(f"The report has {len(rows)} sentences. The limit here is {limits.max_check_sentences}. "
                            "Split it, or raise the limit on your own server.")
    version = (doc["report"]["version"] + 1) if doc["report"] else 1
    sha = sha256_hex(data)
    if doc["report"] and doc["report"]["sha256"] == sha:
        raise blk.ReadError("This is the same file as the current version.")
    stored = f"draft_v{version}{ext}"
    (folder / stored).write_bytes(data)
    old = doc["findings"]
    doc["report"] = {"title": doc["title"] or paper.title or Path(name).stem, "version": version, "file": name, "stored": stored,
                     "kind": ext[1:], "sha256": sha, "pages": paper.pages, "sentences": len(rows)}
    doc["title"] = doc["report"]["title"]
    same, todo = match_old(old, rows) if old else ([], rows)
    for f in same:
        if (f.get("decision") or {}).get("what") == "fixed":
            f["decision"] = None  # the correction did not reach the file, so the finding is open again
    doc["findings"], doc["todo"] = same, [r["id"] for r in todo]
    doc["todo_rows"] = todo if doc.get("recorded") else []
    doc["paper_notes"] = paper.notes
    doc["status"] = "draft" if todo or not old else "checked"
    doc["whole"] = None


def add_source(folder: Path, doc: dict[str, Any], name: str, data: bytes, limits: Limits, link: str = "", title: str = "",
               publisher: str = "", date: str = "") -> dict[str, Any]:
    name = Path(name).name[:120]
    sid = source_id(data)
    if any(s["id"] == sid for s in doc["sources"]):
        raise blk.ReadError("this file is already in the list.")
    if sum(1 for s in doc["sources"] if s["supplied"]) >= limits.max_check_sources:
        raise blk.ReadError(f"at most {limits.max_check_sources} sources.")
    source = blk.read(name, data)
    if len(source.text) < 40:
        raise blk.ReadError("no readable text.")
    stored = f"{sid}{Path(name).suffix.lower()}"
    (folder / stored).write_bytes(data)
    row = {"id": sid, "title": title or source.title or Path(name).stem, "publisher": publisher, "date": date, "link": link,
           "opened": dt.date.today().isoformat() if link else "", "supplied": True, "sha256": sha256_hex(data), "file": name,
           "stored": stored, "kind": Path(name).suffix.lower()[1:], "pages": source.pages, "label": "", "share": False,
           "notes": source.notes}
    doc["sources"].append(row)
    return row


# --------------------------------------------------------- a report that Avant wrote
def report_text(out: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """The report of a run as Markdown, and its documents in the order they are cited. A passage number says nothing to a
    reader, so [S4] becomes the number of the document it was taken from."""
    doc_of = {e["sid"]: e["doc_id"] for e in evidence}
    order: list[str] = []

    def cite(m: re.Match[str]) -> str:
        numbers = []
        for sid in re.findall(r"S\d+", m[0]):
            if sid in doc_of:
                if doc_of[sid] not in order:
                    order.append(doc_of[sid])
                numbers.append(order.index(doc_of[sid]) + 1)
        return "[" + ", ".join(map(str, sorted(set(numbers)))) + "]" if numbers else ""

    def numbered(text: str) -> str:
        return re.sub(r"\s*\[(?:S\d+(?:\s*[,;]\s*)?)+\]", lambda m: f" {c}" if (c := cite(m)) else "", text)

    def para(items: list[dict[str, Any]]) -> str:
        return numbered(" ".join(s["text"] for s in items if not s["removed"]))

    lines = [f"# {out['title']}", "", "## Summary", "", para(out["checked"]["summary"]), ""]
    for sec in out["checked"]["sections"]:
        body = [t for t in (para(p) for p in sec["paragraphs"]) if t.strip()]
        lines += [f"## {sec['heading']}", "", *[x for t in body for x in (t, "")]] if body else []
    if out.get("limitations"):
        lines += ["## Limitations", ""] + [f"- {numbered(x)}" for x in out["limitations"]] + [""]
    return "\n".join(lines), order


def from_run(folder: Path, doc: dict[str, Any], out: dict[str, Any], evidence: list[dict[str, Any]], texts: dict[str, str],
             metas: dict[str, dict[str, Any]], model: str, limits: Limits) -> None:
    """Turn a finished pipeline report into a check: the draft in Word, and every document it cites as a labelled source."""
    from .. import export
    text, order = report_text(out, evidence)
    set_draft(folder, doc, "report.docx", export.report_docx(out["title"], text, [], ""), limits)
    info = {e["doc_id"]: e for e in evidence}
    for n, did in enumerate(order[: limits.max_check_sources], 1):
        e, meta = info[did], metas.get(did, {})
        name = re.sub(r"[^\w-]+", "_", e["doc_title"]).strip("_")[:60] or f"source_{n}"
        row = add_source(folder, doc, f"{name}.md", texts[did].encode("utf-8"), limits, link=e.get("url") or "", title=e["doc_title"],
                         publisher=meta.get("publisher", ""), date=str(meta.get("year") or ""))
        row.update(label=str(n), doi=meta.get("doi", ""), part=meta.get("part", ""), fetch=meta.get("file", ""))
    doc["ai_statement"] = "The first draft was written by software from the listed sources. A person decided on every flagged sentence."
    doc["ai_systems"] = [{"name": model, "version": "", "purpose": "Wrote the first draft"}]


# ------------------------------------------------------------- are the sources still the same?
def watch(folder: Path, doc: dict[str, Any], allow_private: bool, max_kb: int) -> dict[str, Any]:
    """Fetch every linked source again and ask OpenAlex about retractions. For each source: the same, changed but the passages
    are still there, passages gone, another text altogether, or not reachable. The sentences that rested on a missing passage are listed."""
    supplied = [s for s in doc["sources"] if s["supplied"]]

    def used(sid: str) -> list[tuple[str, str]]:
        out = []
        for f in doc["findings"]:
            if f["is_fact"]:
                out += [(f["id"], e["sentence"]) for e in f["evidence"] if e["source"] == sid and e.get("sentence")]
                if (f.get("passage") or {}).get("source") == sid:
                    out.append((f["id"], f["passage"]["text"]))
        return out

    def one(s: dict[str, Any]) -> dict[str, Any]:
        row = {"id": s["id"], "state": "no_link", "claims": []}
        if not s["link"] or s.get("part") == "abstract only":
            return row
        try:
            name, data = download(s.get("fetch") or s["link"], allow_private, max_kb)
            if sha256_hex(data) == s["sha256"]:
                return {**row, "state": "same"}
            old = parsed(folder / s["stored"]).text
            # A source that Avant fetched is read again in the same way, or two readers of one PDF would look like a change.
            fresh = blk.read("a.md", parse_file(name, data).encode()).text if s.get("fetch") else blk.read(name, data).text
        except Exception:  # the many ways in which a page can fail all mean the same to the reader
            return {**row, "state": "unreachable"}
        if squash(fresh) == squash(old):
            return {**row, "state": "same"}
        new, was = flat(fresh), flat(old)
        long = [x for x in sentences(old) if len(x) > 50]
        sample = long[:: max(1, len(long) // 20)]
        if sum(within(new, x) for x in sample) < 0.25 * len(sample):     # a summary page, a login page, a new document
            return {**row, "state": "other", "claims": sorted({fid for fid, _ in used(s["id"])})}
        gone = sorted({fid for fid, quote in used(s["id"]) if within(was, quote) and not within(new, quote)})
        return {**row, "state": "gone" if gone else "changed", "claims": gone}

    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(one, supplied))
    dois = {s["id"]: s.get("doi") or discover.clean_doi(s["link"]) or (discover.clean_doi(parsed(folder / s["stored"]).text[:4000])
            if s["kind"] == "pdf" else "") for s in supplied}
    try:
        known, asked = discover.retracted([x for x in dois.values() if x]), True
    except Exception:
        known, asked = {}, False
    for r in rows:
        if dois[r["id"]] in known:
            r["retracted"] = known[dois[r["id"]]]
            if r["retracted"]:
                r["claims"] = sorted({fid for fid, _ in used(r["id"])})
    return {"at": time.time(), "sources": rows, "retractions_asked": asked}


def sources_changed(doc: dict[str, Any]) -> bool:
    return sorted(s["id"] for s in doc["sources"] if s["supplied"]) != sorted(doc["checked_sources"])


def run_check(folder: Path, doc: dict[str, Any], gateway, model: str, full: bool = False,
              progress: Callable[[int, int], None] | None = None) -> dict[str, Any]:
    """Returns the fields to store. Works on a copy, so an error leaves the old result untouched."""
    supplied = [s for s in doc["sources"] if s["supplied"]]
    paper = parsed(folder / doc["report"]["stored"])
    rows = blk.sentence_rows(paper)
    docs = [(s["id"], _titled(parsed(folder / s["stored"]), s["title"])) for s in supplied]
    full = full or sources_changed(doc)
    old = doc["findings"]
    todo = rows if full else [r for r in rows if r["id"] in set(doc["todo"])]
    done = [] if full else old
    says_fact = {f["digest"] for f in old if f.get("author_says_fact")}
    from ..record.seal import text_digest
    for r in todo:
        r["author_says_fact"] = text_digest(r["text"]) in says_fact
    labels = {s["label"]: s["id"] for s in supplied if s.get("label")}
    looks = sum(1 for f in done if f["result"] == "worth_a_look")
    ck = Checker(docs, gateway, labels, max_look=max(0, 8 - looks))
    found = [f.as_dict() for f in ck.rows(todo, blk_language(paper), progress)] if todo else []
    if full:
        keep = {f["digest"]: f for f in old}
        for f in found:
            before = keep.get(f["digest"])
            if not before:
                continue
            what = (before.get("decision") or {}).get("what")
            if what == "kept" and f["result"] == before["result"]:
                f["decision"] = before["decision"]
            elif what == "not_a_fact" and f["result"] != OTHERWISE:
                set_aside(f)
    findings = sorted(done + found, key=lambda f: f["n"])
    notes = reading_notes(doc)
    if ck.tally.quotes_missing:
        notes.append(f"{ck.tally.quotes_missing} objection(s) by the model were dropped because the quotation is in no source.")
    if ck.tally.excerpts:
        notes.append("The sources are long. The model saw the passages that a search found, not every page.")
    return {"findings": findings, "todo": [], "notes": notes, "model": model, "fingerprint": fingerprint(model),
            "checked_sources": sorted(s["id"] for s in supplied), "checked_at": time.time(), "status": "checked", "error": "",
            "progress": None, "recorded": None}


def reading_notes(doc: dict[str, Any]) -> list[str]:
    """What could not be read, said once for each kind of note."""
    groups: dict[str, list[str]] = {}
    for s in doc["sources"]:
        for n in s.get("notes", []) if s["supplied"] else []:
            groups.setdefault(n, []).append(s["title"])
    out = list(doc.get("paper_notes") or [])
    for n, titles in groups.items():
        out.append(f"{titles[0]}: {n}" if len(titles) == 1 else f"{len(titles)} sources: {n}")
    return out


def _titled(d: blk.Document, title: str) -> blk.Document:
    return blk.Document(d.kind, title, d.blocks, d.pages, d.notes)


def blk_language(paper: blk.Document) -> str:
    from ..check.quantities import language
    return language(paper.text)


def set_aside(f: dict[str, Any]) -> None:
    f["before"] = {k: f[k] for k in ("is_fact", "why_not_fact", "result", "headline")}
    f.update(is_fact=False, why_not_fact="marked by the author", result=NOT_CHECKED, headline="Set aside by the author.",
             decision={"what": "not_a_fact", "at": time.time()})


def decide(f: dict[str, Any], body: Decide) -> None:
    what, now = body.what, time.time()
    if what == "undo":
        d = f.get("decision") or {}
        if d.get("what") in ("not_a_fact", "is_fact") and f.get("before"):
            f.update(f.pop("before"))
            f.pop("author_says_fact", None)
        if "suggested" in f:
            f["fix"] = f.pop("suggested")
        f["decision"] = None
    elif what == "fix":
        if not f.get("fix"):
            raise HTTPException(422, "There is no ready correction for this sentence. Write your own wording.")
        f["decision"] = {"what": "fixed", "at": now}
    elif what == "reword":
        new = " ".join(body.text.split())[:2000]
        if len(new) < 3 or new == f["text"]:
            raise HTTPException(422, "Write the new wording of the sentence.")
        f.setdefault("suggested", f.get("fix"))
        f["fix"] = {"from": f["text"], "to": new}
        f["decision"] = {"what": "fixed", "own_words": True, "at": now}
    elif what == "keep":
        reason = " ".join(body.reason.split())[:600]
        if len(reason) < 3:
            raise HTTPException(422, "Give the reason. The reader will see it.")
        f["decision"] = {"what": "kept", "reason": reason, "at": now}
    elif what == "not_a_fact":
        if f["result"] == OTHERWISE:
            raise HTTPException(422, "A source contradicts this sentence. Correct it, or keep it and give your reason.")
        if f["is_fact"]:
            set_aside(f)
    elif what == "is_fact":
        if not f["is_fact"]:
            f["before"] = {k: f[k] for k in ("is_fact", "why_not_fact", "result", "headline")}
            f.update(is_fact=True, why_not_fact="", result=UNKNOWN, author_says_fact=True, decision={"what": "is_fact", "at": now},
                     headline="Marked as a statement of fact after the check. Run the full check again to compare it.")
    else:
        raise HTTPException(422, "Unknown decision.")


# ------------------------------------------------------------------------ files
def annotated(folder: Path, doc: dict[str, Any], clean: bool) -> bytes:
    rep = doc["report"]
    data = (folder / rep["stored"]).read_bytes()
    titles = {s["id"]: s["title"] for s in doc["sources"]}
    if rep["kind"] == "docx":
        refs = [b.ref for b in parsed(folder / rep["stored"]).blocks]
        out, done = word_mod.annotate(data, refs, doc["findings"], titles, comments=not clean, clean=clean)
    elif rep["kind"] in ("md", "txt"):
        text, done = word_mod.fix_text(blk.decode(data), doc["findings"])
        out = text.encode("utf-8")
    else:
        raise HTTPException(409, "Corrections cannot be written into a PDF. Change the original file and upload it again.")
    if clean and done["skipped"]:
        raise HTTPException(409, f"{done['skipped']} correction(s) could not be placed in the file. Download the version with "
                                 "tracked changes, finish it in Word and upload it.")
    return out


def findings_list(doc: dict[str, Any]) -> str:
    """The open and decided findings as text, for people who work without Word."""
    titles = {s["id"]: s["title"] for s in doc["sources"]}
    out = [f"# {doc['title']}: findings", "", "Found by software. Nothing here says that a sentence is right.", ""]
    for name, head in (("source_says_otherwise", "Source says otherwise"), ("worth_a_look", "Worth a look")):
        rows = [f for f in doc["findings"] if f["is_fact"] and f["result"] == name]
        out += [f"## {head} ({len(rows)})", ""]
        for f in rows:
            d = f.get("decision") or {}
            state = {"fixed": f"Corrected to: {(f.get('fix') or {}).get('to', '')}", "kept": f"Kept: {d.get('reason', '')}"}.get(
                d.get("what", ""), "Open")
            out += [f"- **{f['id']}** ({f['where']}) {f['text']}", f"  - {f['headline']}"]
            if f["evidence"]:
                e = f["evidence"][0]
                out.append(f"  - {titles.get(e['source'], '')}{', p. ' + str(e['page']) if e['page'] else ''}: “{e['sentence']}”")
            out.append(f"  - {state}")
        out.append("")
    return "\n".join(out)


def model_name(label: str) -> str:
    """“openai · deepseek-flash · your key” names the protocol, the model and whose key it was. Only the model matters here."""
    parts = [x.strip() for x in label.split("·")]
    return parts[1] if len(parts) > 1 else label


def test_page() -> str:
    return repo_url() + "/tree/master/web/reader"


def delivery(folder: Path, doc: dict[str, Any], rel: dict[str, Any]) -> bytes:
    record = json.loads((folder / rel["record"]).read_text(encoding="utf-8"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(folder / rel["stored"], rel["file"])
        z.writestr("claim-record.json", json.dumps(record, ensure_ascii=False, indent=1))
        z.writestr("claim-record.xlsx", sheet.write(record))
        z.writestr("HOW_TO_CHECK.txt", build_mod.HOW_TO_CHECK.format(seal=record["seal"], page=test_page()))
        for s in doc["sources"]:
            if s["supplied"] and s["share"]:
                z.write(folder / s["stored"], f"sources/{s['stored']}")
    return buf.getvalue()


def page_image(path: Path, number: int, find: str) -> bytes:
    """One page of a PDF source with the passage marked."""
    import pypdfium2 as pdfium
    from PIL import ImageDraw

    with blk.PDFIUM:
        pdf = pdfium.PdfDocument(path)
        try:
            if not 1 <= number <= len(pdf):
                raise HTTPException(404, "No such page.")
            page = pdf[number - 1]
            scale = min(2.0, 1400 / max(page.get_size()))
            image = page.render(scale=scale).to_pil().convert("RGB")
            rects, tp, height = [], page.get_textpage(), page.get_height()
            words = find.split()
            for size in (len(words), 8, 5):  # line breaks in the PDF often split a long quotation
                hit = tp.search(" ".join(words[:size])).get_next() if words else None
                if hit:
                    for i in range(tp.count_rects(*hit)):
                        rects.append(tp.get_rect(i))
                    break
            draw = ImageDraw.Draw(image, "RGBA")
            for left, bottom, right, top in rects:
                draw.rectangle([left * scale - 2, (height - top) * scale - 2, right * scale + 2, (height - bottom) * scale + 2],
                               fill=(255, 214, 64, 110))
            tp.close()
            page.close()
        finally:
            pdf.close()
    buf = io.BytesIO()
    image.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def recover(d: Deps) -> None:
    """A check that was running when the server stopped has to be started again."""
    for row in d.store.all("SELECT id FROM items WHERE kind=?", (KIND,)):
        item = d.store.item(row["id"])
        if item and item["doc"].get("status") == "checking":
            item["doc"].update(status="draft", progress=None, error="The server restarted during the check. Start it again.")
            d.store.save_item(row["id"], item["doc"])


# ----------------------------------------------------------------------- routes
def routes(d: Deps) -> APIRouter:
    api = APIRouter(prefix="/api/checks", tags=["checks"])
    store, limits, settings = d.store, d.limits, d.settings

    def folder(iid: str) -> Path:
        return d.folder("items", iid)

    def view(item: dict[str, Any], role: str = "owner") -> dict[str, Any]:
        doc = item["doc"]
        facts = [f for f in doc["findings"] if f["is_fact"]]
        return {"id": item["id"], "role": role, "hold": bool(item["hold"]), "created": item["created"], "updated": item["updated"],
                "expires": None if item["hold"] or not limits.project_ttl_hours else item["updated"] + 3600 * limits.project_ttl_hours,
                "counts": counts(doc["findings"]) if doc["findings"] else None, "sources_changed": bool(doc["checked_sources"])
                and sources_changed(doc), "open": sum(1 for f in facts if f["result"] in RESULTS[:2] and not f.get("decision")),
                "sections": build_mod.sections(doc) if doc["findings"] else [], **doc}

    def get(iid: str, request: Request, allow: tuple[str, ...] = ()) -> tuple[dict[str, Any], str]:
        return d.item(iid, request, KIND, allow)

    def change(iid: str, request: Request, fn: Callable[[dict[str, Any]], Any], allow: tuple[str, ...] = (),
               while_checking: bool = False) -> dict[str, Any]:
        with LOCK:
            item, role = get(iid, request, allow)
            if item["doc"]["status"] == "checking" and not while_checking:
                raise HTTPException(409, "The check is running. Wait until it has finished.")
            try:
                fn(item["doc"])
            except blk.ReadError as exc:
                raise HTTPException(422, str(exc)) from exc
            store.save_item(iid, item["doc"], item["doc"]["title"] or "Untitled")
            return view(store.item(iid), role)  # type: ignore[arg-type]

    def own_files() -> None:
        if settings.uploads == "sample":
            raise HTTPException(403, "This public site only works with the sample report. Install Avant to check your own.")

    async def content(f: UploadFile) -> bytes:
        cap = int(limits.max_check_mb * 1024 * 1024)
        data = await f.read(cap + 1)
        if len(data) > cap:
            raise HTTPException(413, f"{f.filename}: larger than {limits.max_check_mb:g} MB.")
        return data

    # ------------------------------------------------------------ list and start
    @api.get("")
    def mine(request: Request):
        rows = store.items_of(d.who(request), KIND)
        return [{"id": r["id"], "title": r["title"], "status": r["doc"]["status"], "updated": r["updated"], "hold": bool(r["hold"]),
                 "version": (r["doc"]["report"] or {}).get("version"), "recorded": bool(r["doc"].get("recorded")),
                 "counts": counts(r["doc"]["findings"]) if r["doc"]["findings"] else None} for r in rows]

    @api.post("")
    async def create(request: Request, file: UploadFile = File(...)):
        own_files()
        data = await content(file)
        doc = new_doc("")
        item = store.add_item(KIND, d.who(request), "Untitled", doc)
        try:
            set_draft(folder(item["id"]), doc, file.filename or "report", data, limits)
        except blk.ReadError as exc:
            store.delete_item(item["id"])
            shutil.rmtree(folder(item["id"]), ignore_errors=True)
            raise HTTPException(422, str(exc)) from exc
        store.save_item(item["id"], doc, doc["title"])
        return view(store.item(item["id"]))  # type: ignore[arg-type]

    @api.post("/sample")
    def sample(request: Request, empty: bool = False):
        """The Lindenfeld options paper with five sources and seven planted mistakes. Its result was recorded with a real
        model, so it can be explored without a key. `empty` leaves the check to the visitor's own model."""
        doc = new_doc("")
        item = store.add_item(KIND, d.who(request), "Sample", doc)
        load_sample(folder(item["id"]), doc, limits, recorded=not empty)
        store.save_item(item["id"], doc, doc["title"])
        return view(store.item(item["id"]))  # type: ignore[arg-type]

    @api.post("/from-run/{rid}")
    def take_run(rid: str, request: Request):
        """The step from building to checking: the report of a pipeline becomes a draft, its documents become the sources."""
        if rid == "recorded":
            from .lab import _recorded
            rec = _recorded()
            out, project, model = rec["outputs"], "", rec["run"]["state"]["model"]
            files = {p.name: p.read_text(encoding="utf-8") for p in EXAMPLES.glob("0*.md")}
            texts, metas = {e["doc_id"]: files[e["source_name"]] for e in out["evidence"]}, {}
        else:
            r, _ = d.run(rid, request)
            out, project = r["state"].get("outputs", {}), r["project_id"]
            if "report" not in out or r["status"] not in ("done", "awaiting_approval"):
                raise HTTPException(409, "This run has no report to check.")
            model = r["state"].get("model") or (store.spec(r["spec_id"]) or {}).get("model", "")
            rows, base = {s["name"]: s for s in store.sources(project)}, d.folder("projects", project)
            point = settings.data_dir / "runs" / rid / "checkpoint.json"
            fetched = {x["id"]: x["text"] for x in json.loads(point.read_text(encoding="utf-8"))["docs"]} if point.is_file() else {}
            texts, metas = {}, {}
            for e in out["evidence"]:
                row = rows.get(e["source_name"])
                own = base / f"{row['id']}.txt" if row and row["kind"] != "url" else None
                texts[e["doc_id"]] = own.read_text(encoding="utf-8") if own and own.is_file() else fetched.get(e["doc_id"], e["text"])
                metas[e["doc_id"]] = row["meta"] if row else {}
        doc = new_doc("")
        item = store.add_item(KIND, d.who(request), "Report", doc)
        try:
            from_run(folder(item["id"]), doc, out["report"], out["evidence"], texts, metas, model_name(model), limits)
        except blk.ReadError as exc:
            store.delete_item(item["id"])
            shutil.rmtree(folder(item["id"]), ignore_errors=True)
            raise HTTPException(422, str(exc)) from exc
        doc["origin"] = {"run": rid, "project": project}
        store.save_item(item["id"], doc, doc["title"])
        return view(store.item(item["id"]))  # type: ignore[arg-type]

    @api.post("/{iid}/watch")
    def look_again(iid: str, request: Request):
        """Works after the release too, because that is when sources change."""
        doc = get(iid, request)[0]["doc"]
        if not doc["findings"]:
            raise HTTPException(409, "Run the check first. Then Avant knows which passages the report rests on.")

        def work(jid: str) -> dict[str, Any]:
            store.job_progress(jid, "Opening the sources again")
            got = watch(folder(iid), doc, settings.allow_private_urls, int(limits.max_check_mb * 1024))
            with LOCK:
                row = store.item(iid)
                if row:
                    row["doc"]["watch"] = got
                    store.save_item(iid, row["doc"])
            return {"check": iid}

        return {"job": d.job("watch", work)}

    @api.get("/{iid}")
    def one(iid: str, request: Request):
        return view(*get(iid, request, ("reviewer",)))

    @api.patch("/{iid}")
    def details(iid: str, body: Details, request: Request):
        def fn(doc: dict[str, Any]) -> None:
            if body.title is not None and body.title.strip():
                doc["title"] = body.title.strip()[:200]
                if doc["report"]:
                    doc["report"]["title"] = doc["title"]
            if body.ai_statement is not None:
                doc["ai_statement"] = body.ai_statement.strip()[:1000]
            if body.ai_systems is not None:
                doc["ai_systems"] = [{k: str(x.get(k, "")).strip()[:200] for k in ("name", "version", "purpose")}
                                     for x in body.ai_systems[:10] if str(x.get("name", "")).strip()]
        out = change(iid, request, fn)
        if body.hold is not None:
            store.set_hold(iid, body.hold)
            out["hold"] = body.hold
        return out

    @api.delete("/{iid}")
    def delete(iid: str, request: Request):
        item, _ = get(iid, request)
        if item["hold"]:
            raise HTTPException(409, "This check is on legal hold. Nothing may be deleted while a dispute is open.")
        if item["doc"]["status"] == "checking":
            raise HTTPException(409, "The check is running. Wait until it has finished.")
        store.delete_item(iid)
        shutil.rmtree(folder(iid), ignore_errors=True)
        return {"ok": True}

    # ------------------------------------------------------------------ versions
    @api.post("/{iid}/draft")
    async def new_version(iid: str, request: Request, file: UploadFile = File(...)):
        own_files()
        data = await content(file)
        return change(iid, request, lambda doc: set_draft(folder(iid), doc, file.filename or "report", data, limits))

    @api.post("/{iid}/apply")
    def apply(iid: str, request: Request):
        """Write the accepted corrections into a new version of the file. The changed sentences are then checked."""
        def fn(doc: dict[str, Any]) -> None:
            if not any((f.get("decision") or {}).get("what") == "fixed" for f in doc["findings"]):
                raise HTTPException(409, "No correction has been accepted yet.")
            data = annotated(folder(iid), doc, clean=True)
            set_draft(folder(iid), doc, doc["report"]["file"], data, limits)
        return change(iid, request, fn)

    # ------------------------------------------------------------------- sources
    @api.post("/{iid}/sources")
    async def upload(iid: str, request: Request, files: list[UploadFile] = File(...)):
        own_files()
        got = [(f.filename or "source", await content(f)) for f in files]
        errors: list[str] = []

        def fn(doc: dict[str, Any]) -> None:
            for name, data in got:
                try:
                    add_source(folder(iid), doc, name, data, limits)
                except blk.ReadError as exc:
                    errors.append(f"{name}: {exc}")
        return {**change(iid, request, fn), "errors": errors}

    @api.post("/{iid}/sources/links")
    def links(iid: str, body: Links, request: Request):
        own_files()
        get(iid, request)
        got, errors = [], []
        for url in [u.strip() for u in body.urls if u.strip()][:10]:
            try:
                got.append((url, *download(url, settings.allow_private_urls, int(limits.max_check_mb * 1024))))
            except (UnsafeURL, ValueError) as exc:
                errors.append(f"{url}: {exc}")
            except Exception:  # network errors come in many types
                errors.append(f"{url}: could not be fetched. Download it yourself and upload the file.")

        def fn(doc: dict[str, Any]) -> None:
            for url, name, data in got:
                try:
                    add_source(folder(iid), doc, name, data, limits, link=url)
                except blk.ReadError as exc:
                    errors.append(f"{url}: {exc}")
        return {**change(iid, request, fn), "errors": errors}

    @api.post("/{iid}/sources/missing")
    def missing(iid: str, body: SourceMissing, request: Request):
        """A source that the report cites and that you do not have. The record says so."""
        if len(body.title.strip()) < 3:
            raise HTTPException(422, "Give the title of the source.")

        def fn(doc: dict[str, Any]) -> None:
            sid = source_id(("missing:" + body.title.strip() + body.link).encode())
            if any(s["id"] == sid for s in doc["sources"]):
                raise blk.ReadError("This source is already in the list.")
            doc["sources"].append({"id": sid, "title": body.title.strip()[:200], "publisher": "", "date": "", "link": body.link.strip(),
                                   "opened": "", "supplied": False, "sha256": "", "file": "", "stored": "", "kind": "", "pages": None,
                                   "label": body.label.strip()[:20], "share": False, "notes": []})
        return change(iid, request, fn)

    @api.patch("/{iid}/sources/{sid}")
    def edit_source(iid: str, sid: str, body: SourceEdit, request: Request):
        def fn(doc: dict[str, Any]) -> None:
            s = _find(doc["sources"], sid, "source")
            for k, v in body.model_dump(exclude_none=True).items():
                s[k] = v if isinstance(v, bool) else v.strip()[:500]
            s["title"] = s["title"] or s["file"] or "Untitled source"
        return change(iid, request, fn)

    @api.delete("/{iid}/sources/{sid}")
    def drop_source(iid: str, sid: str, request: Request):
        def fn(doc: dict[str, Any]) -> None:
            s = _find(doc["sources"], sid, "source")
            doc["sources"].remove(s)
            if s["stored"] and not doc["releases"]:
                (folder(iid) / s["stored"]).unlink(missing_ok=True)
        return change(iid, request, fn)

    # --------------------------------------------------------------------- check
    @api.post("/{iid}/run")
    def run(iid: str, body: RunIn, request: Request):
        item, _ = get(iid, request)
        doc = item["doc"]
        if doc["status"] == "checking":
            raise HTTPException(409, "The check is already running.")
        if not any(s["supplied"] for s in doc["sources"]):
            raise HTTPException(409, "Add at least one source.")
        need = body.full or sources_changed(doc)
        if not need and not doc["todo"]:
            raise HTTPException(409, "Nothing has changed since the last check.")
        rec = None if need else recorded_answers(doc)
        if rec is not None:  # corrected sentences of the sample were recorded too
            return {"job": None, **change(iid, request, lambda x: x.update(rec))}
        creds = d.creds(request, "check")
        if creds.simulated:
            raise HTTPException(400, "A check needs a language model. Add your key in Settings, or open the recorded sample.")
        gw = d.gateway(creds, iid, max_calls=40, minutes=20)
        change(iid, request, lambda x: x.update(status="checking", error="", progress={"done": 0, "total": 0, "since": time.time()}))

        def progress(done: int, total: int) -> None:
            with LOCK:
                row = store.item(iid)
                if row:
                    row["doc"]["progress"].update(done=done, total=total)
                    store.save_item(iid, row["doc"])

        def work(jid: str) -> dict[str, Any]:
            new = run_check(folder(iid), doc, gw, creds.label(), need, progress)
            with LOCK:
                row = store.item(iid)
                if not row:
                    return {}
                x = row["doc"]
                x.update(new)
                x["usage"] = _add(x["usage"], gw.usage())
                x["history"].append({"version": x["report"]["version"], "at": time.time(), "model": new["model"],
                                     "sha256": x["report"]["sha256"], "counts": counts(new["findings"])})
                store.save_item(iid, x)
            return {"check": iid}

        def failed(message: str) -> None:
            with LOCK:
                row = store.item(iid)
                if row:
                    row["doc"].update(status="draft", progress=None, error=message)
                    store.save_item(iid, row["doc"])

        return {"job": d.job("check", work, failed)}

    @api.get("/{iid}/estimate")
    def estimate(iid: str, request: Request):
        doc = get(iid, request)[0]["doc"]
        base = folder(iid)
        chars = sum(len(parsed(base / s["stored"]).text) for s in doc["sources"] if s["supplied"])
        n = len(doc["todo"]) if doc["todo"] and not sources_changed(doc) else (doc["report"] or {}).get("sentences", 0)
        calls = 2 * max(1, -(-n // 60))
        return {"sentences": n, "calls": calls, "tokens": calls * min(chars, 240_000) // 4 + n * 160}

    @api.patch("/{iid}/findings/{fid}")
    def decide_one(iid: str, fid: str, body: Decide, request: Request):
        return change(iid, request, lambda doc: decide(_find(doc["findings"], fid, "sentence"), body))

    @api.put("/{iid}/findings/{fid}/passage")
    def passage(iid: str, fid: str, body: PassageIn, request: Request):
        def fn(doc: dict[str, Any]) -> None:
            f, s = _find(doc["findings"], fid, "sentence"), _find(doc["sources"], body.source, "source")
            text = " ".join(body.text.split())[:3000]
            if not s["supplied"] or len(text) < 10 or not contains(parsed(folder(iid) / s["stored"]).text, text):
                raise HTTPException(422, "The passage has to be copied word for word from that source.")
            f["passage"] = {"source": s["id"], "page": body.page, "section": "", "text": text, "found_by": "author"}
        return change(iid, request, fn)

    @api.post("/{iid}/whole")
    def whole(iid: str, body: WholeIn, request: Request):
        doc = get(iid, request)[0]["doc"]
        if doc["status"] != "checked":
            raise HTTPException(409, "Run the check first.")
        creds = d.creds(request, "whole")
        if creds.simulated:
            raise HTTPException(400, "This needs a language model. Add your key in Settings.")
        gw = d.gateway(creds, iid, max_calls=4)

        def work(jid: str) -> dict[str, Any]:
            base = folder(iid)
            got = whole_mod.review(gw, doc["findings"], [(s["id"], _titled(parsed(base / s["stored"]), s["title"]))
                                                         for s in doc["sources"] if s["supplied"]],
                                   parsed(base / doc["report"]["stored"]), body.criteria or None)
            with LOCK:
                row = store.item(iid)
                if row:
                    row["doc"]["whole"] = {**got, "model": creds.label(), "at": time.time()}
                    row["doc"]["usage"] = _add(row["doc"]["usage"], gw.usage())
                    store.save_item(iid, row["doc"])
            return {"check": iid}

        return {"job": d.job("whole", work)}

    # ------------------------------------------------------------------- reading
    @api.get("/{iid}/document")
    def document(iid: str, request: Request):
        doc = get(iid, request, ("reviewer",))[0]["doc"]
        paper = parsed(folder(iid) / doc["report"]["stored"])
        return {"title": doc["title"], "blocks": [{"kind": b.kind, "text": b.text, "page": b.page} for b in paper.blocks]}

    @api.get("/{iid}/sources/{sid}/text")
    def source_text(iid: str, sid: str, request: Request):
        doc = get(iid, request, ("reviewer",))[0]["doc"]
        s = _find(doc["sources"], sid, "source")
        if not s["supplied"]:
            raise HTTPException(404, "This source was not supplied.")
        _opened(iid, sid)
        src = parsed(folder(iid) / s["stored"])
        return {"title": s["title"], "kind": s["kind"], "pages": src.pages,
                "blocks": [{"kind": b.kind, "text": b.text, "page": b.page, "section": b.section} for b in src.blocks]}

    @api.get("/{iid}/sources/{sid}/page/{number}")
    def source_page(iid: str, sid: str, number: int, request: Request, find: str = ""):
        doc = get(iid, request, ("reviewer",))[0]["doc"]
        s = _find(doc["sources"], sid, "source")
        if s["kind"] != "pdf":
            raise HTTPException(404, "Only PDF sources have page images.")
        _opened(iid, sid)
        return Response(page_image(folder(iid) / s["stored"], number, find[:400]), media_type="image/png")

    def _opened(iid: str, what: str) -> None:
        """The record says what was opened. It never says for how long."""
        with LOCK:
            row = store.item(iid)
            if row and what not in row["doc"]["opened"] and row["doc"]["status"] != "checking":
                row["doc"]["opened"].append(what)
                store.save_item(iid, row["doc"])

    # ------------------------------------------------------------------- release
    @api.get("/{iid}/release")
    def release_state(iid: str, request: Request):
        item, role = get(iid, request, ("reviewer",))
        doc = item["doc"]
        _opened(iid, "report")
        return {**build_mod.state(doc), "role": role, "report": doc["report"], "status": doc["status"], "changed": len(doc["todo"]),
                "blockers": _stops(doc, {"name": "x", "read_full_report": True}, doc["report"]["sha256"]), "releases": doc["releases"],
                "returned": doc["returned"], "identity": d.identity(request),
                "titles": {f["id"]: {"text": f["text"], "reason": (f.get("decision") or {}).get("reason", "")}
                           for f in doc["findings"] if f["is_fact"] and f["result"] in RESULTS[:2]}}

    def _stops(doc: dict[str, Any], rel: dict[str, Any], sha: str) -> list[str]:
        out = build_mod.blockers(doc, rel, sha) if doc["findings"] else []
        if doc["status"] in ("new", "checking") or (not doc["findings"] and not doc["todo"]):
            out.append("There is no finished check.")
        if doc["todo"]:
            n = len(doc["todo"])
            out.append(f"{n} sentence{'s have' if n > 1 else ' has'} changed since the last check. Check {'them' if n > 1 else 'it'} first.")
        elif sources_changed(doc):
            out.append("The sources have changed since the last check. Check again.")
        return out

    @api.post("/{iid}/release")
    def release(iid: str, body: ReleaseIn, request: Request):
        d.person_present(request)
        rel = body.model_dump()
        done: dict[str, Any] = {}

        def fn(doc: dict[str, Any]) -> None:
            if not doc["report"]:
                raise HTTPException(409, "There is no report.")
            if body.outcome == "returned":
                if not body.name.strip() or not body.reservations.strip():
                    raise HTTPException(422, "Give your name and say what has to change.")
                doc["returned"].append({"version": doc["report"]["version"], "name": body.name.strip()[:120], "role": body.role.strip()[:120],
                                        "what": body.reservations.strip()[:4000], "at": time.time()})
                doc["status"] = "returned" if not doc["todo"] else "draft"
                return
            if body.outcome not in ("released", "released_with_reservations"):
                raise HTTPException(422, "Unknown outcome.")
            base, rep = folder(iid), doc["report"]
            sha = sha256_hex((base / rep["stored"]).read_bytes())
            stops = _stops(doc, rel, sha)
            if body.file_sha256 != rep["sha256"]:
                stops.append("The file on this page is no longer the current version. Reload the page.")
            if stops:
                raise HTTPException(409, " ".join(stops))
            check = {**doc, "ai_systems": doc["ai_systems"]}
            try:
                record = build_mod.build(check, {**rel, "identity": d.identity(request),
                                                 "opened": [x for x in doc["opened"] if x == "report" or x.startswith("src_")]})
            except ValueError as exc:
                raise HTTPException(409, f"The record is incomplete. {exc}") from exc
            name = f"record_v{rep['version']}_{len(doc['releases']) + 1}.json"
            (base / name).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            doc["releases"].append({"version": rep["version"], "outcome": body.outcome, "name": record["release"]["name"],
                                    "role": record["release"]["role"], "at": time.time(), "seal": record["seal"], "record": name,
                                    "stored": rep["stored"], "file": rep["file"], "sha256": rep["sha256"],
                                    "facts": sum(c["is_fact"] for c in record["claims"])})
            doc["status"] = "released"
            done["seal"] = record["seal"]

        return {**change(iid, request, fn, ("reviewer",)), **done}

    @api.post("/{iid}/share")
    def share(iid: str, request: Request):
        get(iid, request)
        return {"key": store.share(KIND, iid, "reviewer")}

    @api.delete("/{iid}/share")
    def unshare(iid: str, request: Request):
        get(iid, request)
        store.unshare(KIND, iid)
        return {"ok": True}

    # ------------------------------------------------------------ returned draws
    @api.post("/{iid}/draws")
    async def returned_draw(iid: str, request: Request, file: UploadFile = File(...)):
        """Recompute a result file that a reader sent back."""
        data = await content(file)
        try:
            got = load(data.decode("utf-8-sig"))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

        def fn(doc: dict[str, Any]) -> None:
            rel = next((r for r in reversed(doc["releases"]) if r["seal"] == got.get("seal")), None)
            if not rel:
                raise HTTPException(409, "This result belongs to another report or version. Its seal matches none of yours.")
            record = json.loads((folder(iid) / rel["record"]).read_text(encoding="utf-8"))
            res = verify_sample(record, got)
            rows = {c["id"]: c for c in record["claims"]}
            # Only the draw from the whole list gives a rate. Other samples keep their own count.
            random = [x for x in res["draws"] if x["chosen_by"] == "random"]
            pool = "all" if any(x["from"] == "all" for x in random) else "everything"
            main = [(x["drawn"], x["missed"]) for x in random if x["from"] == pool]
            total = res["total"] if pool == "all" else len(rows)
            drawn, missed = sum(a for a, _ in main), sum(b for _, b in main)
            head = any(m["answer"] in ("not_backed", "source_does_not_say") and set(rows[m["id"]].get("in") or []) & {"summary", "recommendation"}
                       for x in res["draws"] for m in x["misses"] if m["id"] in rows)
            step = limits_mod.next_step(main, head) if main else ""
            notes = got.get("notes") if isinstance(got.get("notes"), dict) else {}
            doc["draws"].append({**res, "at": time.time(), "seal": rel["seal"], "version": rel["version"],
                                 "reader": str(got.get("reader", ""))[:120], "comment": str(got.get("comment", ""))[:2000],
                                 "sentence": limits_mod.result_sentence(total, drawn, missed) if main and res["ok"] else "",
                                 "next": limits_mod.NEXT_STEP_TEXT.get(step, "") if res["ok"] else "",
                                 "misses": [{**m, "text": rows[m["id"]]["text"], "where": rows[m["id"]]["where"],
                                             "note": str(notes.get(m["id"], ""))[:600]}
                                            for x in res["draws"] for m in x["misses"] if m["id"] in rows]})
        return change(iid, request, fn)

    # ----------------------------------------------------------------- downloads
    @api.get("/{iid}/files/{name}")
    def files(iid: str, name: str, request: Request):
        item, role = get(iid, request, ("reviewer",))
        doc, base = item["doc"], folder(iid)
        rep = doc["report"]
        stem = Path(rep["file"]).stem
        if name in ("comments", "clean"):
            data = annotated(base, doc, clean=name == "clean")
            return _file(data, f"{stem} ({'corrected' if name == 'clean' else 'comments'}).{rep['kind']}")
        if name == "findings":
            return _file(findings_list(doc).encode("utf-8"), f"{stem} findings.md")
        if name == "draft":
            return _file((base / rep["stored"]).read_bytes(), rep["file"])
        if name in ("record", "sheet", "delivery"):
            if not doc["releases"]:
                raise HTTPException(409, "There is no record before a person seals the report.")
            rel = doc["releases"][-1]
            raw = (base / rel["record"]).read_bytes()
            if name == "record":
                return _file(raw, "claim-record.json")
            if name == "sheet":
                return _file(sheet.write(json.loads(raw)), "claim-record.xlsx")
            return _file(delivery(base, doc, rel), f"{stem} v{rel['version']}.zip")
        raise HTTPException(404, "No such file.")

    return api


def _file(data: bytes, name: str) -> Response:
    media = MEDIA.get(Path(name).suffix.lower(), "application/octet-stream")
    plain = name.encode("ascii", "ignore").decode().replace('"', "").replace("\\", "") or "file"
    return Response(data, media_type=media, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"})


def _find(rows: list[dict[str, Any]], rid: str, what: str) -> dict[str, Any]:
    row = next((r for r in rows if r["id"] == rid), None)
    if row is None:
        raise HTTPException(404, f"No such {what}.")
    return row


def _add(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    return {k: a.get(k, 0) + b.get(k, 0) for k in ("calls", "tokens_in", "tokens_out")}


# ----------------------------------------------------------------------- sample
SAMPLE_SOURCES = [("01_pilot_evaluation.md", "City of Lindenfeld"), ("02_safety_review.md", "Lindenfeld General Hospital"),
                  ("03_operator_economics.md", "Operators' association"), ("04_citizen_survey.md", "City of Lindenfeld"),
                  ("05_climate_lifecycle.md", "Institute for Urban Transport")]


def sample_bytes(name: str) -> bytes:
    """Text files get the same line ends on every system, so that their hashes and ids are the same."""
    data = (EXAMPLES / name).read_bytes()
    return data if name.endswith(".docx") else data.replace(b"\r\n", b"\n")


def load_sample(folder: Path, doc: dict[str, Any], limits: Limits, recorded: bool = True) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    set_draft(folder, doc, "options_paper.docx", sample_bytes("options_paper.docx"), limits)
    for name, publisher in SAMPLE_SOURCES:
        add_source(folder, doc, name, sample_bytes(name), limits, publisher=publisher)["share"] = True
    if recorded and RECORDED.is_file():
        rec = json.loads(RECORDED.read_text(encoding="utf-8"))
        if rec["report_sha256"] == doc["report"]["sha256"] and rec["source_ids"] == sorted(s["id"] for s in doc["sources"]):
            doc.update({k: rec[k] for k in ("findings", "model", "fingerprint", "whole")}, notes=reading_notes(doc))
            doc.update(status="checked", todo=[], checked_sources=rec["source_ids"], checked_at=rec["at"],
                       recorded={"model": rec["model"], "date": rec["date"]})


def recorded_answers(doc: dict[str, Any]) -> dict[str, Any] | None:
    """Results for the corrected sentences of the sample, if all changed sentences were recorded."""
    if not doc.get("recorded") or not RECORDED.is_file() or not doc["todo"]:
        return None
    from ..record.seal import text_digest
    rec = {f["digest"]: f for f in json.loads(RECORDED.read_text(encoding="utf-8"))["after_fixes"]}
    rows = doc.get("todo_rows") or []
    if not rows or any(text_digest(r["text"]) not in rec for r in rows):
        return None
    keep = ("id", "n", "where", "section", "page", "block", "start", "end")
    found = [{**rec[text_digest(r["text"])], **{k: r[k] for k in keep}} for r in rows]
    return {"findings": sorted(doc["findings"] + found, key=lambda f: f["n"]), "todo": [], "todo_rows": [], "status": "checked",
            "checked_at": time.time()}


__all__ = ["KIND", "NAME", "routes", "recover", "load_sample", "run_check", "set_draft", "add_source", "new_doc"]
