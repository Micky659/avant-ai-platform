"""The same record as a spreadsheet with three tabs, which anyone can fill in without Avant."""

from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .record import OUTCOMES, RESULTS, blank
from .seal import FORMAT, sealed

COVER = [
    ("schema", "Format", "Leave as it is"),
    ("report.title", "Report title", ""),
    ("report.version", "Version", "A whole number"),
    ("report.date", "Date of this version", "YYYY-MM-DD"),
    ("report.file", "File name", ""),
    ("report.sha256", "SHA-256 of the exact file", "Windows: Get-FileHash report.docx · Mac or Linux: shasum -a 256 report.docx"),
    ("report.pages", "Pages", ""),
    ("ai_use.statement", "Use of AI", "“none”, or one plain sentence"),
    ("ai_use.systems", "AI systems", "One per line: name | version | purpose"),
    ("release.name", "Released by", "The person who answers for the report"),
    ("release.role", "Role", ""),
    ("release.organisation", "Organisation", ""),
    ("release.date", "Released on", "YYYY-MM-DD"),
    ("release.identity", "How the name was established", ""),
    ("release.outcome", "Outcome", "released or released_with_reservations"),
    ("release.read_full_report", "Read the full report", "yes or no"),
    ("release.sections_read", "Sections read", "One per line, if not the full report"),
    ("release.reservations", "Reservations", ""),
    ("release.not_checked", "Not checked", "One per line. For example: whether the sources are right"),
    ("seal", "Seal", "Filled in by software. Leave empty if you have none"),
]
SOURCES = [("id", 14), ("title", 44), ("publisher", 26), ("date", 13), ("link", 40), ("opened", 13), ("supplied", 10),
           ("sha256", 20)]
CLAIMS = [("id", 9), ("where", 26), ("text", 60), ("is_fact", 9), ("source", 14), ("page", 8), ("passage", 60),
          ("result", 24), ("checked_by", 26), ("kept_reason", 34), ("in", 18), ("difference", 34), ("why_not_fact", 22)]
LISTS = {"ai_use.systems", "release.sections_read", "release.not_checked"}
_HEAD = Font(bold=True, color="FFFFFF", name="Calibri")
_FILL = PatternFill("solid", fgColor="1F3A34")


def _put(ws, row: int, col: int, value: Any) -> None:
    cell = ws.cell(row=row, column=col)
    if isinstance(value, bool):
        value = "yes" if value else "no"
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # text that starts with "=" must stay text and never become a formula
    cell.alignment = Alignment(wrap_text=True, vertical="top")


def _get(record: dict[str, Any], path: str) -> Any:
    obj: Any = record
    for k in path.split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def write(record: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "cover"
    for c, (head, width) in enumerate([("Field", 30), ("Value", 70), ("Help", 60)], 1):
        _put(ws, 1, c, head)
        ws.cell(1, c).font, ws.cell(1, c).fill = _HEAD, _FILL
        ws.column_dimensions[get_column_letter(c)].width = width
    for r, (path, label, help_text) in enumerate(COVER, 2):
        v = _get(record, path)
        if path == "ai_use.systems":
            v = "\n".join(f"{s['name']} | {s['version']} | {s['purpose']}" for s in v or [])
        elif path in LISTS:
            v = "\n".join(v or [])
        _put(ws, r, 1, label)
        _put(ws, r, 2, v)
        _put(ws, r, 3, help_text)
        ws.cell(r, 1).font = Font(bold=True, name="Calibri")
        ws.cell(r, 3).font = Font(italic=True, color="5F6B66", name="Calibri")
    outcome = DataValidation(type="list", formula1=f'"{",".join(OUTCOMES)}"', allow_blank=True)
    ws.add_data_validation(outcome)
    outcome.add(f"B{2 + [p for p, *_ in COVER].index('release.outcome')}")
    for name, cols, rows in (("sources", SOURCES, record.get("sources") or []), ("claims", CLAIMS, record.get("claims") or [])):
        ws = wb.create_sheet(name)
        for c, (col, width) in enumerate(cols, 1):
            _put(ws, 1, c, col)
            ws.cell(1, c).font, ws.cell(1, c).fill = _HEAD, _FILL
            ws.column_dimensions[get_column_letter(c)].width = width
        for r, item in enumerate(rows, 2):
            for c, (col, _) in enumerate(cols, 1):
                v = item.get(col)
                if col == "checked_by" and isinstance(v, dict):
                    v = f"{v.get('kind', '')}: {v.get('name', '')}"
                elif col == "in":
                    v = ", ".join(v or [])
                _put(ws, r, c, v)
        ws.freeze_panes = "A2"
        last = max(len(rows) + 1, 200)
        for col, options in (("is_fact", ("yes", "no")), ("supplied", ("yes", "no")), ("result", RESULTS)):
            names = [n for n, _ in cols]
            if col in names:
                dv = DataValidation(type="list", formula1=f'"{",".join(options)}"', allow_blank=True)
                ws.add_data_validation(dv)
                letter = get_column_letter(names.index(col) + 1)
                dv.add(f"{letter}2:{letter}{last}")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def template() -> bytes:
    return write(blank())


def _str(v: Any) -> str:
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _yes(v: Any) -> bool:
    return _str(v).lower() in ("yes", "true", "1", "ja", "y", "x")


def read(data: bytes) -> dict[str, Any]:
    """Turn a filled-in spreadsheet back into a record. Raises ValueError if a tab is missing."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:
        raise ValueError("This is not a readable .xlsx file.") from exc
    tabs = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    for t in ("cover", "sources", "claims"):
        if t not in tabs:
            raise ValueError(f"The tab “{t}” is missing.")
    record = blank()
    values = {_str(r[0]): (r[1] if len(r) > 1 else None) for r in tabs["cover"].iter_rows(min_row=2, values_only=True) if r}
    for path, label, _ in COVER:
        v = values.get(label)
        if path == "schema":
            record["schema"] = _str(v) or FORMAT
            continue
        if path == "seal":
            if _str(v):
                record["seal"] = _str(v)
            continue
        top, key = path.split(".")
        if path == "ai_use.systems":
            rows = [[x.strip() for x in line.split("|")] + ["", ""] for line in _str(v).splitlines() if line.strip()]
            value: Any = [{"name": r[0], "version": r[1], "purpose": r[2]} for r in rows]
        elif path in LISTS:
            value = [x.strip() for x in _str(v).splitlines() if x.strip()]
        elif path == "report.version":
            value = int(float(_str(v))) if _str(v).replace(".", "", 1).isdigit() else 1
        elif path == "report.pages":
            value = int(float(_str(v))) if _str(v).replace(".", "", 1).isdigit() else None
        elif path == "release.read_full_report":
            value = _yes(v)
        else:
            value = _str(v)
        record[top][key] = value
    for tab, cols in (("sources", SOURCES), ("claims", CLAIMS)):
        rows = list(tabs[tab].iter_rows(values_only=True))
        head = [_str(x).lower() for x in rows[0]] if rows else []
        for r in rows[1:]:
            item = {h: v for h, v in zip(head, r, strict=False) if h}
            if not any(_str(v) for v in item.values()):
                continue
            row: dict[str, Any] = {}
            for col, _ in cols:
                v = item.get(col)
                if col in ("supplied", "is_fact"):
                    row[col] = _yes(v)
                elif col == "checked_by":
                    kind, _, name = _str(v).partition(":")
                    row[col] = {"kind": kind.strip().lower() or "nobody", "name": name.strip()}
                elif col == "in":
                    row[col] = [x.strip() for x in _str(v).split(",") if x.strip()]
                elif col == "page":
                    t = _str(v)
                    row[col] = int(t) if t.isdigit() else (t or None)
                elif col in ("source", "passage", "kept_reason"):
                    row[col] = _str(v) or None
                elif col in ("sha256", "difference", "why_not_fact"):
                    if _str(v):
                        row[col] = _str(v)
                else:
                    row[col] = _str(v)
            record[tab].append(row)
    return record


def seal_sheet(record: dict[str, Any]) -> dict[str, Any]:
    return sealed(record)
