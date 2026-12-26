"""The test harnesses themselves: planted errors in CI, the blind sheet, and the council decision."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "eval" / d) for d in ("blind", "council", "planted")] + [str(ROOT / "eval")]


def tool(*args):
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


def test_planted_errors_meet_the_marks_with_this_code():
    r = tool("eval/planted/run.py")
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads((ROOT / "eval/planted/results.json").read_text(encoding="utf-8"))
    assert d["planted"] == 300 and set(n for _, n in d["by_kind"].values()) == {50} and d["honest"] == 120


def findings(n):
    f = lambda i, res: {"id": f"c{i}", "text": f"Sentence {i} of report {n}, ask jo@example.org.", "is_fact": True, "result": res,  # noqa: E731
                        "evidence": [{"source": "s", "page": 3, "text": "What the source says."}]}
    return {"report": f"r{n}.docx", "sources": {"s": "Source"}, "findings":
            [f(i, "source_says_otherwise") for i in range(16)] + [f(i, "worth_a_look") for i in range(16, 20)] + [f(i, "no_problem_found") for i in range(20, 60)]}


def test_the_judging_sheet_is_blind_and_scored(tmp_path):
    pytest.importorskip("calibragate")
    for n in range(10):
        (tmp_path / f"f{n}.json").write_text(json.dumps(findings(n)), encoding="utf-8")
    out = tmp_path / "judging"
    r = tool("eval/blind/judge.py", "make", str(tmp_path / "f*.json"), "--out", str(out), "--flags", "200")
    assert r.returncode == 0, r.stderr
    sheet = (out / "judge_A.csv").read_text(encoding="utf-8-sig")
    assert "otherwise" not in sheet and "jo@example.org" not in sheet and "report 1" in sheet
    key = json.loads((out / "key_do_not_open.json").read_text())
    for who in "AB":
        rows = list(csv.DictReader((out / f"judge_{who}.csv").open(encoding="utf-8-sig", newline="")))
        assert len(rows) == 300
        for x in rows:
            x["answer"] = "backed" if key[x["row"]]["result"] == "no_problem_found" else "not_backed"
        with (out / f"judge_{who}.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    r = tool("eval/blind/judge.py", "score", str(out))
    assert r.returncode == 0 and r.stdout.count("mark met") == 3, r.stdout + r.stderr


def test_council_rules_are_the_ones_written_down():
    pytest.importorskip("calibragate")
    import importlib.util
    spec = importlib.util.spec_from_file_location("council_run", ROOT / "eval/council/run.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    text = (ROOT / "prereg/council_v1.md").read_text(encoding="utf-8")
    assert "120 US rule dockets" in text and "at least 1.0" in text and (m.NEED, m.TOP, m.GAIN) == (120, 20, 1.0)
    base = [5 + i % 4 for i in range(120)]
    better, same = m.interval([b + 1 + i % 3 for i, b in enumerate(base)], base), m.interval(base[::-1], base)
    assert m.wins(better) and not m.wins(same)
    assert m.decision(better, better, same, True)[0].startswith("D beats both") and len(m.decision(better, better, same, True)) == 2
    assert m.decision(better, better, better, False) == ["Void. The council stays off."]
    assert m.decision(same, same, same, True)[0].startswith("D beats neither")
    labels = [1, 0] * 150
    assert m.valid(labels, labels, labels)["valid"] and not m.valid(labels, labels, [1] * 300)["valid"]
    rows = [{"id": str(i), "agency": f"a{i % 12}", "date": "2026-08-01", "claims": ["x"], "proposal": "p"} for i in range(140)]
    assert not m.data_problems(rows, "2026-06-30") and len(m.data_problems(rows, "2026-09-01")) == 2
    debug, test = m.split(rows)
    assert len(debug) == 20 and len(test) == 120 and not {r["id"] for r in debug} & {r["id"] for r in test}

    class Stub:
        tokens_in = tokens_out = 0

        def structured(self, task, system, user, schema):
            Stub.tokens_in += 100
            assert "Affected residents" not in system or task != "objections"
            return schema(objections=[f"{task} {len(user)}"])
    assert len(m.ask(Stub(), "D", rows[0])) == 5 and len(m.ask(Stub(), "B", rows[0], budget=350)) == 4
