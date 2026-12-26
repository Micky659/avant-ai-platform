"""Command line. It can check, hint, validate and serve. It cannot approve or seal: that takes a person on a page.

    avant check report.docx --sources sources/*.pdf      needs a model key, see below
    avant hint report.docx --sources sources/*.pdf       numbers and names only, no key
    avant record validate claim-record.json
    avant draw verify claim-record.json result.json
    avant serve

The key comes from AVANT_PROVIDER, AVANT_KEY, AVANT_MODEL and AVANT_BASE_URL. Keys are never printed or stored.
Exit code 0: nothing open. 1: a source says otherwise, or a file did not pass. 2: the command could not run.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from pathlib import Path

from .check import blocks, engine, word
from .check.find import source_id
from .record.limits import result_sentence
from .record.record import load, problems, verify_sample
from .record.seal import sha256_hex


def _sources(patterns: list[str]) -> list[tuple[str, blocks.Document]]:
    paths = sorted({Path(p) for pat in patterns for p in (glob.glob(pat, recursive=True) or [pat]) if Path(p).is_file()})
    if not paths:
        raise blocks.ReadError("No source file was found.")
    return [(source_id(p.read_bytes()), blocks.read(p.name, p.read_bytes())) for p in paths]


def _gateway():
    from .config import load_settings
    from .llm import Creds, Gateway
    provider, demo = os.getenv("AVANT_PROVIDER", ""), load_settings().demo
    if provider:
        creds = Creds(provider, os.getenv("AVANT_KEY", ""), os.getenv("AVANT_MODEL", ""), os.getenv("AVANT_BASE_URL", ""), allow_private=True)
    elif demo.enabled:
        creds = Creds(demo.provider, demo.api_key, demo.model, demo.base_url)
    else:
        raise blocks.ReadError("A check needs a model. Set AVANT_PROVIDER, AVANT_KEY and AVANT_MODEL, or use “avant hint”.")
    return Gateway(creds, max_calls=40, max_tokens=load_settings().limits.max_tokens_per_run)


def check(a: argparse.Namespace) -> int:
    path = Path(a.report)
    data, sources = path.read_bytes(), _sources(a.sources)
    doc, gw = blocks.read(path.name, data, {".docx", ".pdf", ".md", ".txt"}), _gateway()
    found = [f.as_dict() for f in engine.Checker(sources, gw).draft(doc)]
    n, titles = engine.counts(found), {sid: d.title for sid, d in sources}
    if a.json:
        Path(a.json).write_text(json.dumps({"report": path.name, "sha256": sha256_hex(data), "model": gw.creds.label(), "counts": n,
                                            "sources": titles, "findings": found}, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.word:
        if doc.kind != "docx":
            raise blocks.ReadError("Comments can only be written into a Word file.")
        out, _ = word.annotate(data, [b.ref for b in doc.blocks], found, titles)
        Path(a.word).write_bytes(out)
    for name, head in ((engine.OTHERWISE, "SOURCE SAYS OTHERWISE"), (engine.LOOK, "WORTH A LOOK")):
        print(f"\n{head}  {n[name]}")
        for f in found:
            if f["result"] == name:
                print(f"  {f['id']}  {f['where']}\n        {f['text']}\n        -> {f['headline']}")
    print(f"\nNo problem found (by software only)  {n[engine.CLEAR]}\nCould not check  {n[engine.UNKNOWN]}\nSet aside, not a fact  {n['set_aside']}")
    print("\nNothing here says that a sentence is right. To decide and release, open Avant in a browser.")
    return 1 if n[engine.OTHERWISE] else 0


def hint(a: argparse.Namespace) -> int:
    path = Path(a.report)
    rows = engine.hints(_sources(a.sources), blocks.read(path.name, path.read_bytes(), {".docx", ".pdf", ".md", ".txt"}))
    print("MEANING NOT CHECKED. Numbers, dates and names only.")
    print("In our test this mode caught fewer errors than a model and raised more false alarms (eval/pilot/PREREG.md).\n")
    for r in rows:
        print(f"  {r['where']}\n        {r['text']}\n        -> {r['message']}  [{r['source']}]")
    print(f"\n{len(rows)} hint(s).")
    return 0


def validate(a: argparse.Namespace) -> int:
    path = Path(a.file)
    if path.suffix.lower() == ".xlsx":
        from .record.sheet import read
        record = read(path.read_bytes())
    else:
        record = load(path.read_text(encoding="utf-8-sig"))
    bad = problems(record)
    print("\n".join(bad) if bad else f"Complete. Seal: {record.get('seal', 'not sealed')}")
    return 1 if bad else 0


def verify(a: argparse.Namespace) -> int:
    record = load(Path(a.record).read_text(encoding="utf-8-sig"))
    bad = problems(record)
    if bad:
        print("\n".join(bad))
        return 1
    res = verify_sample(record, load(Path(a.result).read_text(encoding="utf-8-sig")))
    for d in res["draws"]:
        print(f"draw {d['draw']} ({d['from']}, chosen by {d['chosen_by']}): {d['drawn']} drawn, {d['missed']} not backed"
              + ("" if d["order_ok"] else "  ORDER DOES NOT FOLLOW FROM THE RANDOM NUMBER"))
    main = [d for d in res["draws"] if d["from"] == "all" and d["chosen_by"] == "random"]
    if main and res["ok"]:
        print(result_sentence(res["total"], sum(d["drawn"] for d in main), sum(d["missed"] for d in main)))
    print("\n".join(res["issues"]) or "The draw follows from the random number in the file.")
    return 0 if res["ok"] else 1


def serve(a: argparse.Namespace) -> int:
    import uvicorn
    os.environ.setdefault("AVANT_ALLOW_PRIVATE_URLS", "1")
    uvicorn.run("avant.app:app", host=a.host, port=a.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="avant", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, text in (("check", check, "compare a report with its sources, using a model"),
                           ("hint", hint, "numbers and names only, without a model")):
        p = sub.add_parser(name, help=text)
        p.add_argument("report", help="Word, PDF, Markdown or text file")
        p.add_argument("--sources", nargs="+", required=True, help="source files or patterns")
        p.set_defaults(fn=fn)
        if name == "check":
            p.add_argument("--json", help="write all findings to this file")
            p.add_argument("--word", help="write a copy of the Word file with comments")
    rec = sub.add_parser("record", help="work with claim records").add_subparsers(dest="what", required=True)
    p = rec.add_parser("validate", help="is a record complete, and does its seal match?")
    p.add_argument("file", help="claim-record.json or .xlsx")
    p.set_defaults(fn=validate)
    draw = sub.add_parser("draw", help="work with a reader's draw").add_subparsers(dest="what", required=True)
    p = draw.add_parser("verify", help="recompute a result file that a reader sent back")
    p.add_argument("record", help="claim-record.json")
    p.add_argument("result", help="the result file of the reader")
    p.set_defaults(fn=verify)
    p = sub.add_parser("serve", help="start the web application on this computer")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on")
    p.add_argument("--port", type=int, default=8000, help="port to listen on")
    p.set_defaults(fn=serve)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (blocks.ReadError, ValueError, OSError) as exc:
        print(f"avant: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # model errors have their own types
        from .guard.safety import redact
        print(f"avant: {redact(str(exc))[:500]}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
