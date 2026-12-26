"""The reader's page repeats some Python code in JavaScript. Both must give the same answer on the same input."""

import base64
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from avant.check.blocks import read, sentence_rows
from avant.check.split import RULES, spans, squash
from avant.record.limits import most_bad, next_step, result_sentence
from avant.record.seal import canonical, compute_seal, draw_order, sha256_hex

ROOT = Path(__file__).parent.parent
pytestmark = pytest.mark.skipif(not shutil.which("node") and not os.getenv("AVANT_NODE_REQUIRED"), reason="Node.js is not installed")

TEXTS = [
    "See Fig. 3. It fell by 4.5 percent, i.e. a lot. [3, 4] We recommend option A. It costs less.",
    "Am 3. März 2024 stieg der Preis. Das sind ca. 5 Mio. Euro, z.B. für Radwege. Laut Abb. 2 sinkt er.",
    "“Is it safe?” asked Dr. Weber. \"Yes.\" (No. 5 says so.)  Next\u00a0sentence…  and more. 😀 Emoji ends. Then this.",
    "J. Smith et al. wrote it. U.S. rules differ. Section B. Another one! Really?! Yes.", "", "No full stop", "a. b. c.",
    "Ends with colon: Next. \u00ad\u200bHidden\u00ad characters. Ünder. ßtart. 1. Januar 2025 begins. 12. The end.",
]


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    rng = random.Random(7)
    pieces = ["Fig.", "A.", "option", "p.", "5", "März", "3.", "\u201c", "\u201d", " ", "  ", "[2]", "[S1, S2]", ".", "!", "?", "word",
              "Wort", "ß", "É", "e.g.", "…", "(", ")", "\u00a0", "😀", "No.", "10"]
    texts = TEXTS + ["".join(rng.choice(pieces) + rng.choice(["", " ", " "]) for _ in range(40)) for _ in range(300)]
    record = {"schema": "claim-record/0.1", "b": ["ü", "\u2028", "\t\"\\", None, True, 3], "a": {"z": 1, "k": "😀"}, "seal": "x"}
    ids = [f"c{i:03d}" for i in range(80)]
    limits = [(t, d, m) for t in (10, 23, 60, 200, 999) for d in (0, 5, 10, 20, 59, t) for m in (0, 1, 3) if m <= d <= t]
    steps = [[[10, 0]], [[10, 1]], [[10, 1], [10, 0]], [[10, 1], [10, 1]], [[20, 2]]]
    sha = [b"", b"abc", bytes(range(256)) * 5] + [rng.randbytes(n) for n in (55, 56, 63, 64, 65, 119, 5000)]
    files = [str(p) for p in sorted((ROOT / "examples").iterdir()) if p.suffix in (".docx", ".md")]
    real = os.environ.get("AVANT_PARITY_DIR")  # a folder of real Word files, for a wider check on your own machine
    if real:
        files += [str(p) for p in sorted(Path(real).glob("*.docx")) if not p.name.startswith("~")]
    md = tmp_path_factory.mktemp("p") / "odd.md"
    md.write_text("# A *title* #\n\n- one **two** `x`\n- [link](http://x) a_b_c _it_\n\n> quote\n> more\n\n|a|b|\n|--|:-:|\n|1 €| x. Y. |\n\n"
                  "```\ncode. Code.\n```\n1. First. Second.\n---\nPlain\ntext. Goes on.\n", encoding="utf-8")
    files.append(str(md))
    job = {"rules": RULES, "sha": [base64.b64encode(x).decode() for x in sha], "record": record, "ids": ids, "limits": limits,
           "steps": steps, "texts": texts, "files": files}
    run = subprocess.run(["node", str(ROOT / "tests" / "reader_parity.mjs")], input=json.dumps(job).encode(),
                         capture_output=True, timeout=120)
    assert run.returncode == 0, run.stderr.decode()[-2000:]
    return job, sha, json.loads(run.stdout)


def test_hashes_seal_and_draw(both):
    job, sha, js = both
    assert js["sha"] == [sha256_hex(x) for x in sha]
    assert js["canonical"] == canonical(job["record"])
    assert js["seal"] == compute_seal(job["record"])
    assert js["order"] == draw_order("abc", "42", job["ids"])


def test_limits_and_words(both):
    job, _, js = both
    assert js["limits"] == [[most_bad(*x), result_sentence(*x)] for x in job["limits"]]
    assert js["steps"] == [next_step([tuple(d) for d in s]) for s in job["steps"]]


def test_sentences_are_cut_at_the_same_places(both):
    job, _, js = both
    for text, got in zip(job["texts"], js["spans"], strict=True):
        assert [tuple(x) for x in got] == spans(squash(text)), text


def test_reports_give_the_same_list(both):
    job, _, js = both
    for path, rows in zip(job["files"], js["files"], strict=True):
        mine = [{k: r[k] for k in ("id", "text", "page", "where")} for r in sentence_rows(read(path, Path(path).read_bytes()))]
        assert rows == mine, path


def test_the_published_page_is_built_from_these_sources():
    """The fingerprint in web/reader/README.md is only worth something if it belongs to the page beside it."""
    run = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reader.py"), "--check"], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    page = (ROOT / "web" / "reader" / "avant-reader.html").read_text(encoding="utf-8")
    assert "http://" not in page.replace("http://www.w3.org/", "").replace("http://schemas.openxmlformats.org/", "")
    assert not any(x in page for x in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "import("))
