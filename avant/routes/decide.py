"""Routes for the parts where people decide: options, votes, the Sealed Envelope, published positions, the challenge round and
the drill. Guests take part through a personal link. The link is a key for one seat in one item and nothing else."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel

from ..check import blocks as blk
from ..check.word import read_comments
from ..data.scrape import download
from ..decide import envelope, options, positions, vote
from ..guard.safety import UnsafeURL
from ..record.seal import compute_seal, sealed
from . import checks
from .deps import Deps

DRILL = Path(__file__).resolve().parent.parent.parent / "examples" / "drill.json"
EXAMPLES = DRILL.with_name("decide_examples.json")
KINDS = ("options", "vote", "envelope", "positions", "challenge")


class NewItem(BaseModel):
    title: str
    check: str = ""


class Setup(BaseModel):
    title: str | None = None
    question: str | None = None
    actors: list[dict[str, Any]] | None = None
    options: list[dict[str, Any]] | None = None
    criteria: list[dict[str, Any]] | None = None
    seats: list[dict[str, Any]] | None = None
    rule: str | None = None
    claims: list[dict[str, Any]] | None = None
    closes: str | None = None
    hold: bool | None = None


class Entry(BaseModel):
    weights: dict[str, float | None] = {}
    cells: dict[str, dict[str, Any]] = {}
    done: bool = False
    by: str = ""


class VoteIn(BaseModel):
    seat: str = ""
    answer: str
    reason: str = ""


class CommentIn(BaseModel):
    author: str = ""
    text: str
    about: str = ""
    link: str = ""
    claim: str = ""


class AnswerIn(BaseModel):
    answer: str | None = None        # accepted | rebutted | open
    reason: str = ""
    by: str = ""
    match: list[str] | None = None
    objection: bool | None = None
    claim: str | None = None


class SealIn(BaseModel):
    own: list[dict[str, str]] = []


class LinkIn(BaseModel):
    who: str
    url: str


class FindIn(BaseModel):
    who: str


class DrillIn(BaseModel):
    answers: dict[str, str]


START: dict[str, dict[str, Any]] = {
    "options": {"question": "", "actors": [], "options": [], "criteria": [], "entries": {}},
    "vote": {"question": "", "seats": [], "rule": "", "votes": {}},
    "envelope": {"check": "", "claims": [], "predictions": [], "seal": "", "nonce": "", "sealed_at": None, "opened_at": None,
                 "comments": [], "model": ""},
    "positions": {"question": "", "options": [], "actors": [], "sources": [], "found": {}, "model": ""},
    "challenge": {"check": "", "claims": [], "seats": [], "closes": "", "comments": []},
}


def _rows(rows: list[dict[str, Any]], prefix: str, fields: tuple[str, ...], old: list[dict[str, Any]], most: int) -> list[dict[str, Any]]:
    """Clean a list that a person edited. Existing ids are kept, so that entries stay attached."""
    known, out = {r["id"] for r in old}, []
    for r in rows[:most]:
        name = " ".join(str(r.get("name") or r.get("text") or "").split())[:300]
        if not name:
            continue
        rid = r.get("id") if r.get("id") in known else f"{prefix}{secrets.token_hex(3)}"
        row: dict[str, Any] = {"id": rid}
        for f in fields:
            v = r.get(f)
            row[f] = float(v) if f in ("worst", "best") and v not in (None, "") else None if f in ("worst", "best") else \
                name if f in ("name", "text") else str(v or "").strip()[:500]
        out.append(row)
    return out


def routes(d: Deps) -> APIRouter:
    api = APIRouter(prefix="/api", tags=["decide"])
    store, limits, settings = d.store, d.limits, d.settings

    def get(kind: str, iid: str, request: Request, guests: bool = True) -> tuple[dict[str, Any], str]:
        if kind not in KINDS:
            raise HTTPException(404, "Not found.")
        return d.item(iid, request, kind, ("seat",) if guests else ())

    def view(item: dict[str, Any], role: str) -> dict[str, Any]:
        doc, kind = dict(item["doc"]), item["kind"]
        seat = role.partition(":")[2]
        out = {"id": item["id"], "kind": kind, "title": item["title"], "role": role, "seat": seat, "updated": item["updated"],
               "hold": bool(item["hold"])}
        if kind == "options":
            if seat:  # a guest sees their own entry only
                doc["entries"] = {seat: doc["entries"].get(seat)} if seat in doc["entries"] else {}
                doc["actors"] = [a for a in doc["actors"] if a["id"] == seat]
            else:
                out["results"] = options.results(doc)
        elif kind == "vote":
            t = vote.tally(doc)
            if seat and t["decided"] is None:  # nobody is swayed by early votes
                t = {k: t[k] for k in ("answered", "invited", "quorum", "rule", "note")} | {"line": "", "decided": None}
                doc["votes"] = {seat: doc["votes"][seat]} if seat in doc["votes"] else {}
            out["tally"], out["rules"], out["answers"] = t, vote.RULES, vote.ANSWERS
        elif kind == "envelope":
            if not doc["opened_at"]:
                doc["predictions"], doc["nonce"] = len(doc["predictions"]), ""  # sealed means nobody can read it, the owner included
            else:
                done = all(c.get("match") is not None for c in doc["comments"] if c.get("objection", True))
                out["seal_holds"] = envelope.seal_holds(item["doc"])
                if done:
                    out["report"] = envelope.report(item["doc"])
                else:
                    doc["predictions"] = [{"id": p["id"], "text": p["text"]} for p in doc["predictions"]]
                out["suggest"] = {c["id"]: envelope.suggest(c["text"], item["doc"]["predictions"]) for c in doc["comments"]
                                  if c.get("match") is None}
        elif kind == "challenge" and seat:
            doc["seats"] = [s for s in doc["seats"] if s["id"] == seat]
            doc["comments"] = [c for c in doc["comments"] if c.get("seat") == seat]
        elif kind == "positions":
            out["silent"] = positions.SILENT
        return {**out, **doc}

    def change(kind: str, iid: str, request: Request, fn: Callable[[dict[str, Any], str], Any], guests: bool = False) -> dict[str, Any]:
        with checks.LOCK:
            item, role = get(kind, iid, request, guests)
            fn(item["doc"], role)
            store.save_item(iid, item["doc"], item["title"])
            return view(store.item(iid), role)  # type: ignore[arg-type]

    def linked(check_id: str, request: Request) -> dict[str, Any] | None:
        return d.item(check_id, request, checks.KIND)[0] if check_id else None

    # ------------------------------------------------------------------- items
    @api.get("/decide/{kind}")
    def mine(kind: str, request: Request):
        if kind not in KINDS:
            raise HTTPException(404, "Not found.")
        return [{"id": r["id"], "title": r["title"], "updated": r["updated"]} for r in store.items_of(d.who(request), kind)]

    @api.post("/decide/{kind}")
    def create(kind: str, body: NewItem, request: Request):
        if kind not in KINDS:
            raise HTTPException(404, "Not found.")
        if len(body.title.strip()) < 3:
            raise HTTPException(422, "Give it a title.")
        doc = json.loads(json.dumps(START[kind]))
        check = linked(body.check, request)
        if "check" in doc:
            doc["check"] = body.check
        if kind == "challenge":
            if check and not check["doc"]["releases"]:
                raise HTTPException(409, "Release the report first. A challenge round is about a released version.")
            if check:
                rel = check["doc"]["releases"][-1]
                rec = json.loads((d.folder("items", body.check) / rel["record"]).read_text(encoding="utf-8"))
                doc["seal"] = rec["seal"]
                doc["claims"] = [{"id": c["id"], "text": c["text"], "where": c["where"]} for c in rec["claims"] if c["is_fact"]]
        return view(store.add_item(kind, d.who(request), body.title.strip(), doc), "owner")

    @api.post("/decide/{kind}/example")
    def example(kind: str, request: Request):
        """A filled-in, invented case, so that a visitor sees what comes out before typing anything."""
        if kind not in KINDS:
            raise HTTPException(404, "Not found.")
        got = json.loads(EXAMPLES.read_text(encoding="utf-8"))[kind]
        now = time.time()
        doc = {**json.loads(json.dumps(START[kind])), **got["doc"], "example": True}
        for e in [*doc.get("entries", {}).values(), *doc.get("votes", {}).values(), *doc.get("found", {}).values(), *doc.get("comments", [])]:
            e["at"] = now
        for c in doc.get("comments", []):
            c.update(id=f"n{secrets.token_hex(3)}", match=c.get("match"), objection=True, about=c.get("about", ""), link="")
        if kind == "envelope":
            doc["predictions"] = envelope.fill([{"text": t, "claim": ""} for t in doc.pop("own")], [])
            ids = {p["text"]: p["id"] for p in doc["predictions"]}
            for c in doc["comments"]:
                c["match"] = [ids[t] for t in c["match"]]
            doc.update(envelope.seal(doc["predictions"]), sealed_at=now, opened_at=now)
        files = doc.pop("files", [])
        item = store.add_item(kind, d.who(request), got["title"], doc)
        for name, who in files:
            row = checks.add_source(d.folder("items", item["id"]), doc, name, checks.sample_bytes(name), limits)
            row["who"] = who
            for st in doc["found"][who]["statements"]:
                st["source"] = row["id"]
        store.save_item(item["id"], doc)
        return view(store.item(item["id"]), "owner")  # type: ignore[arg-type]

    @api.get("/decide/{kind}/{iid}")
    def one(kind: str, iid: str, request: Request):
        return view(*get(kind, iid, request))

    @api.delete("/decide/{kind}/{iid}")
    def delete(kind: str, iid: str, request: Request):
        item, _ = get(kind, iid, request, False)
        if item["hold"]:
            raise HTTPException(409, "This is on legal hold. Nothing may be deleted while a dispute is open.")
        store.delete_item(iid)
        shutil.rmtree(d.settings.data_dir / "items" / iid, ignore_errors=True)
        return {"ok": True}

    @api.put("/decide/{kind}/{iid}")
    def setup(kind: str, iid: str, body: Setup, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            if body.question is not None and "question" in doc:
                doc["question"] = body.question.strip()[:500]
            if kind in ("options", "positions"):
                if body.options is not None:
                    doc["options"] = _rows(body.options, "o", ("name",), doc["options"], 8)
                if body.actors is not None:
                    doc["actors"] = _rows(body.actors, "a", ("name",), doc["actors"], 12)
                if kind == "options" and body.criteria is not None:
                    new = _rows(body.criteria, "k", ("name", "unit", "worst", "best"), doc["criteria"], 8)
                    old = {c["id"]: (c["worst"], c["best"]) for c in doc["criteria"]}
                    if any(e.get("done") for e in doc["entries"].values()) and any(
                            old.get(c["id"], (c["worst"], c["best"])) != (c["worst"], c["best"]) for c in new):
                        raise HTTPException(409, "Someone has already entered scores. A weight belongs to its range, so the range "
                                                 "cannot change now. Add a new criterion instead.")
                    doc["criteria"] = new
            if kind == "vote":
                if doc["votes"] and (body.rule not in (None, doc["rule"]) or body.seats is not None):
                    raise HTTPException(409, "Voting has begun. The rule and the seats are fixed.")
                if body.rule is not None:
                    if body.rule and body.rule not in vote.RULES:
                        raise HTTPException(422, "Unknown rule.")
                    doc["rule"] = body.rule
                if body.seats is not None:
                    doc["seats"] = _rows(body.seats, "s", ("name", "role"), doc["seats"], 25)
            if kind == "envelope" and body.claims is not None:
                if doc["sealed_at"]:
                    raise HTTPException(409, "The envelope is sealed. The claims are fixed.")
                doc["claims"] = _rows(body.claims, "m", ("text",), doc["claims"], 7)
            if kind == "challenge":
                if body.seats is not None:
                    doc["seats"] = _rows(body.seats, "s", ("name", "role"), doc["seats"], 25)
                if body.closes is not None:
                    try:
                        doc["closes"] = dt.date.fromisoformat(body.closes).isoformat() if body.closes else ""
                    except ValueError as exc:
                        raise HTTPException(422, "Give the closing date as year-month-day.") from exc
                if body.claims is not None and not doc["check"]:
                    doc["claims"] = _rows(body.claims, "m", ("text",), doc["claims"], 60)
        out = change(kind, iid, request, fn)
        if body.title and len(body.title.strip()) >= 3:
            store.save_item(iid, store.item(iid)["doc"], body.title.strip())  # type: ignore[index]
            out["title"] = body.title.strip()
        if body.hold is not None:
            store.set_hold(iid, body.hold)
            out["hold"] = body.hold
        return out

    @api.post("/decide/{kind}/{iid}/invite/{seat}")
    def invite(kind: str, iid: str, seat: str, request: Request):
        """A personal link for one seat. Send it yourself: Avant contacts nobody."""
        doc = get(kind, iid, request, False)[0]["doc"]
        if not any(s["id"] == seat for s in doc.get("seats", []) + (doc.get("actors", []) if kind == "options" else [])):
            raise HTTPException(404, "No such seat.")
        return {"key": store.share(kind, iid, f"seat:{seat}")}

    # ----------------------------------------------------------- options, votes
    @api.put("/decide/options/{iid}/entries/{actor}")
    def enter(iid: str, actor: str, body: Entry, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            who = next((a for a in doc["actors"] if a["id"] == actor), None)
            if not who or (role != "owner" and role != f"seat:{actor}"):
                raise HTTPException(404, "No such actor.")
            by = " ".join(body.by.split())[:120]
            if body.done and not by:
                raise HTTPException(422, "Give the name of the person who entered these scores.")
            known = {c["id"]: c for c in doc["criteria"]}
            weights = {k: min(100.0, max(0.0, float(v))) for k, v in body.weights.items() if k in known and v is not None}
            cells = {}
            for key, cell in body.cells.items():
                o, _, c = key.partition("|")
                if c not in known or not any(x["id"] == o for x in doc["options"]) or cell.get("low") in (None, ""):
                    continue
                low = float(cell["low"])
                high = float(cell["high"]) if cell.get("high") not in (None, "") else low
                reason = str(cell.get("reason") or "").strip()[:600]
                if body.done and not reason:
                    name = next(x["name"] for x in doc["options"] if x["id"] == o)
                    raise HTTPException(422, f"Give the reason for {name}, {known[c]['name']}. A score without a reason cannot be discussed.")
                cells[key] = {"low": low, "high": high, "reason": reason, "passage": str(cell.get("passage") or "").strip()[:600]}
            if body.done and not any(weights.values()):
                raise HTTPException(422, "Give at least one weight.")
            doc["entries"][actor] = {"weights": weights, "cells": cells, "done": body.done, "by": by, "at": time.time(),
                                     "from": "guest link" if role != "owner" else "owner"}
        return change("options", iid, request, fn, True)

    @api.post("/decide/vote/{iid}/votes")
    def cast(iid: str, body: VoteIn, request: Request):
        d.person_present(request)

        def fn(doc: dict[str, Any], role: str) -> None:
            seat = role.partition(":")[2] or body.seat
            if not any(s["id"] == seat for s in doc["seats"]):
                raise HTTPException(404, "No such seat.")
            if not doc["rule"]:
                raise HTTPException(409, "The rule has to be chosen before anyone votes.")
            if body.answer not in vote.ANSWERS:
                raise HTTPException(422, "Unknown answer.")
            if body.answer in ("changes", "no") and len(body.reason.strip()) < 3:
                raise HTTPException(422, "Say what should change." if body.answer == "changes" else "Say why.")
            doc["votes"][seat] = {"answer": body.answer, "reason": body.reason.strip()[:1000], "at": time.time(),
                                  "from": "guest link" if role != "owner" else "entered by the owner"}
        return change("vote", iid, request, fn, True)

    # ---------------------------------------------------------------- envelope
    @api.post("/decide/envelope/{iid}/seal")
    def seal_it(iid: str, body: SealIn, request: Request):
        doc = get("envelope", iid, request, False)[0]["doc"]
        if doc["sealed_at"]:
            raise HTTPException(409, "The envelope is already sealed.")
        if not 3 <= len(doc["claims"]) <= 7:
            raise HTTPException(409, "Mark three to seven claims that must hold.")
        own = [{"text": " ".join(x.get("text", "").split())[:300], "claim": ""} for x in body.own if x.get("text", "").strip()][:10]
        check = linked(doc["check"], request)
        paper = checks.parsed(d.folder("items", doc["check"]) / check["doc"]["report"]["stored"]).text if check else \
            "\n".join(c["text"] for c in doc["claims"])

        def store_it(avant: list[dict[str, str]], prompt: list[dict[str, str]], model: str) -> None:
            with checks.LOCK:
                item = store.item(iid)
                if not item or item["doc"]["sealed_at"]:
                    return
                x = item["doc"]
                x["predictions"] = envelope.fill(avant, prompt)
                x.update(envelope.seal(x["predictions"]), sealed_at=time.time(), model=model)
                store.save_item(iid, x)

        if own:  # predictions written by a person need no model
            store_it(own, [], "")
            return {"job": None, **view(*get("envelope", iid, request))}
        creds = d.creds(request, "envelope")
        if creds.simulated:
            raise HTTPException(400, "Predictions need a language model. Add your key in Settings, or write your own predictions.")
        gw = d.gateway(creds, iid, max_calls=6)

        def work(jid: str) -> dict[str, Any]:
            got = envelope.predict(gw, doc["claims"], paper)
            store_it(got["avant"], got["prompt"], creds.label())
            return {"id": iid}
        return {"job": d.job("envelope", work)}

    @api.post("/decide/envelope/{iid}/open")
    def open_it(iid: str, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            if not doc["sealed_at"] or doc["opened_at"]:
                raise HTTPException(409, "There is no sealed envelope to open.")
            if not doc["comments"]:
                raise HTTPException(409, "Collect the comments first. After opening, the comparison is no longer blind.")
            doc["opened_at"] = time.time()
        return change("envelope", iid, request, fn)

    def add_comment(doc: dict[str, Any], c: dict[str, Any]) -> None:
        if len(doc["comments"]) >= 200:
            raise HTTPException(409, "At most 200 comments.")
        doc["comments"].append({"id": f"n{secrets.token_hex(3)}", "answer": "", "reason": "", "by": "", "match": None, "objection": True,
                                "claim": "", "at": time.time(), **c})

    @api.post("/decide/{kind}/{iid}/comments")
    def comment(kind: str, iid: str, body: CommentIn, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            if kind not in ("envelope", "challenge"):
                raise HTTPException(404, "Not found.")
            text = body.text.strip()[:2000]
            if len(text) < 5:
                raise HTTPException(422, "Write the comment.")
            extra: dict[str, Any] = {}
            author = body.author.strip()[:120]
            if kind == "challenge":
                if doc["closes"] and dt.date.today().isoformat() > doc["closes"]:
                    raise HTTPException(409, f"This round closed on {doc['closes']}.")
                seat = role.partition(":")[2]
                if seat:
                    author, extra["seat"] = next(s["name"] for s in doc["seats"] if s["id"] == seat), seat
                if not any(c["id"] == body.claim for c in doc["claims"]):
                    raise HTTPException(422, "Choose the sentence that you challenge.")
                extra |= {"claim": body.claim, "link": body.link.strip()[:500] if body.link.strip().startswith(("http://", "https://")) else ""}
            elif not doc["sealed_at"]:
                raise HTTPException(409, "Seal the predictions before you collect comments.")
            elif doc["opened_at"]:
                raise HTTPException(409, "The envelope is open. New comments can no longer be compared fairly.")
            if not author:
                raise HTTPException(422, "Give the name of the person who made the comment.")
            add_comment(doc, {"author": author, "text": text, "about": body.about.strip()[:500], **extra})
        return change(kind, iid, request, fn, kind == "challenge")

    @api.post("/decide/envelope/{iid}/word")
    async def from_word(iid: str, request: Request, file: UploadFile = File(...)):
        data = await file.read(25 * 1024 * 1024 + 1)
        try:
            got = read_comments(data)
        except blk.ReadError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not got:
            raise HTTPException(422, "This Word file holds no comments by people.")

        def fn(doc: dict[str, Any], role: str) -> None:
            if not doc["sealed_at"] or doc["opened_at"]:
                raise HTTPException(409, "Comments are collected between sealing and opening.")
            have = {(c["author"], c["text"]) for c in doc["comments"]}
            for c in got:
                if (c["author"], c["text"]) not in have:
                    add_comment(doc, {**c, "author": c["author"] or "Unnamed reviewer"})
        return change("envelope", iid, request, fn)

    @api.patch("/decide/{kind}/{iid}/comments/{cid}")
    def answer(kind: str, iid: str, cid: str, body: AnswerIn, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            c = next((c for c in doc.get("comments", []) if c["id"] == cid), None)
            if not c:
                raise HTTPException(404, "No such comment.")
            if body.answer is not None:
                if body.answer not in ("accepted", "rebutted", "open"):
                    raise HTTPException(422, "Unknown answer.")
                if not body.by.strip():
                    raise HTTPException(422, "Give your name. An answer without a name is worth nothing.")
                if body.answer != "accepted" and len(body.reason.strip()) < 3:
                    raise HTTPException(422, "Give the reason.")
                c.update(answer=body.answer, reason=body.reason.strip()[:2000], by=body.by.strip()[:120])
            if body.objection is not None:
                c["objection"] = body.objection
            if body.claim is not None and kind == "envelope":
                c["claim"] = body.claim if any(x["id"] == body.claim for x in doc["claims"]) else ""
            if body.match is not None:
                if kind != "envelope" or not doc["opened_at"]:
                    raise HTTPException(409, "Open the envelope first.")
                ids = {p["id"] for p in doc["predictions"]}
                c["match"] = [m for m in body.match if m in ids]
        return change(kind, iid, request, fn)

    @api.post("/decide/challenge/{iid}/close")
    def close(iid: str, request: Request):
        """Seal the round with all answers, so that nothing disappears afterwards."""
        def fn(doc: dict[str, Any], role: str) -> None:
            waiting = [c for c in doc["comments"] if not c["answer"]]
            if waiting:
                raise HTTPException(409, f"{len(waiting)} challenge(s) have no answer yet. “Left open” with a reason is an answer.")
            body = {k: doc[k] for k in ("claims", "comments", "closes")} | {"report_seal": doc.get("seal", ""),
                                                                           "seats": [s["name"] for s in doc["seats"]]}
            text = json.loads(json.dumps(body))
            for c in text["comments"]:
                c["at"] = int(c["at"])
            doc["closed"] = {"at": time.time(), "seal": compute_seal(sealed(text))}
        return change("challenge", iid, request, fn)

    # --------------------------------------------------------------- positions
    def add_document(iid: str, request: Request, who: str, name: str, data: bytes, link: str = "") -> dict[str, Any]:
        def fn(doc: dict[str, Any], role: str) -> None:
            if not any(a["id"] == who for a in doc["actors"]):
                raise HTTPException(404, "No such stakeholder.")
            try:
                box: dict[str, Any] = {"sources": doc["sources"]}
                row = checks.add_source(d.folder("items", iid), box, name, data, limits, link=link)
            except blk.ReadError as exc:
                raise HTTPException(422, f"{name}: {exc}") from exc
            row["who"] = who
            doc["found"].pop(who, None)
        return change("positions", iid, request, fn)

    @api.post("/decide/positions/{iid}/links")
    def position_link(iid: str, body: LinkIn, request: Request):
        get("positions", iid, request, False)
        try:
            name, data = download(body.url.strip(), settings.allow_private_urls)
        except (UnsafeURL, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(422, "The page could not be fetched. Download it and upload the file.") from exc
        return add_document(iid, request, body.who, name, data, body.url.strip())

    @api.post("/decide/positions/{iid}/files/{who}")
    async def position_file(iid: str, who: str, request: Request, file: UploadFile = File(...)):
        data = await file.read(int(limits.max_check_mb * 1024 * 1024) + 1)
        return add_document(iid, request, who, file.filename or "document", data)

    @api.get("/decide/positions/{iid}/sources/{sid}/text")
    def position_text(iid: str, sid: str, request: Request):
        doc = get("positions", iid, request, False)[0]["doc"]
        s = checks._find(doc["sources"], sid, "document")
        src = checks.parsed(d.folder("items", iid) / s["stored"])
        return {"title": s["title"], "kind": s["kind"], "pages": src.pages, "blocks": [{"kind": b.kind, "text": b.text, "page": b.page} for b in src.blocks]}

    @api.delete("/decide/positions/{iid}/sources/{sid}")
    def drop_document(iid: str, sid: str, request: Request):
        def fn(doc: dict[str, Any], role: str) -> None:
            s = checks._find(doc["sources"], sid, "document")
            doc["sources"].remove(s)
            doc["found"].pop(s["who"], None)
            (d.folder("items", iid) / s["stored"]).unlink(missing_ok=True)
        return change("positions", iid, request, fn)

    @api.post("/decide/positions/{iid}/find")
    def find_positions(iid: str, body: FindIn, request: Request):
        doc = get("positions", iid, request, False)[0]["doc"]
        actor = next((a for a in doc["actors"] if a["id"] == body.who), None)
        if not actor:
            raise HTTPException(404, "No such stakeholder.")
        mine = [s for s in doc["sources"] if s["who"] == body.who]
        if not mine:
            change("positions", iid, request, lambda x, _: x["found"].update({body.who: {"statements": [], "at": time.time(), "searched": 0}}))
            return {"job": None, **view(*get("positions", iid, request))}
        if not doc["question"]:
            raise HTTPException(409, "Write the question first.")
        creds = d.creds(request, "positions")
        if creds.simulated:
            raise HTTPException(400, "This needs a language model. Add your key in Settings.")
        gw = d.gateway(creds, iid, max_calls=12)

        def work(jid: str) -> dict[str, Any]:
            base = d.folder("items", iid)
            got = positions.find(gw, actor["name"], doc["question"], [o["name"] for o in doc["options"]],
                                 [(s, checks.parsed(base / s["stored"])) for s in mine])
            with checks.LOCK:
                row = store.item(iid)
                if row:
                    row["doc"]["found"][body.who] = {"statements": got, "at": time.time(), "searched": len(mine)}
                    row["doc"]["model"] = creds.label()
                    store.save_item(iid, row["doc"])
            return {"id": iid}
        return {"job": d.job("positions", work)}

    # ------------------------------------------------------------------- drill
    @api.get("/drill")
    def drill():
        """A training file with planted mistakes. Mistakes are never planted in anyone's real work."""
        data = json.loads(DRILL.read_text(encoding="utf-8"))
        return {"title": data["title"], "about": data["about"],
                "items": [{k: x[k] for k in ("id", "text", "passage", "source")} for x in data["items"]]}

    @api.post("/drill")
    def drill_result(body: DrillIn):
        data = json.loads(DRILL.read_text(encoding="utf-8"))
        rows = []
        for x in data["items"]:
            said = body.answers.get(x["id"], "")
            rows.append({"id": x["id"], "text": x["text"], "passage": x["passage"], "said": said, "planted": x["kind"] != "none",
                         "kind": x["kind"], "why": x["why"], "right": bool(said) and (said == "backed") == (x["kind"] == "none")})
        planted = [r for r in rows if r["planted"]]
        honest = [r for r in rows if not r["planted"]]
        return {"rows": rows, "caught": sum(r["right"] for r in planted), "planted": len(planted),
                "wrong_alarms": sum(bool(r["said"]) and not r["right"] for r in honest), "honest": len(honest)}

    return api
