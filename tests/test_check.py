"""The claim checker, the seal and the exact limits. No model is called: a stub stands in for it."""

from pathlib import Path

import pytest

from avant.check.ask import Backings, Doubts, contains
from avant.check.blocks import read
from avant.check.engine import CLEAR, LOOK, OTHERWISE, UNKNOWN, Checker, counts, hints, match_old
from avant.check.find import source_id
from avant.record.limits import most_bad, next_step, result_sentence
from avant.record.seal import SealError, canonical, draw_order, seal_ok, sealed

SOURCE = b"""# Pilot evaluation

Complaints fell by 63 percent once parking zones were in place. The pilot ran for 18 months.

The pass is still under negotiation with the operators.
"""
DRAFT = b"""# Paper

Complaints fell by 36 percent once parking zones were in place. The pilot ran for 18 months.

The pass has been signed with the operators.
"""


class Stub:
    def __init__(self, doubts):
        self.doubts = doubts

    def structured(self, task, *_, **kw):
        if task == "find_passages":
            return Backings.model_validate({"passages": [
                {"id": "c001", "source": source_id(SOURCE), "quote": "Complaints fell by 63 percent once parking zones were in place."},
                {"id": "c002", "source": source_id(SOURCE), "quote": "A sentence nobody wrote."}]})
        return Doubts.model_validate({"doubtful": self.doubts})


def check(doubts):
    src = [(source_id(SOURCE), read("pilot.md", SOURCE))]
    return Checker(src, Stub(doubts)).draft(read("paper.md", DRAFT)), src


def test_two_methods_are_needed_for_source_says_otherwise():
    sid = source_id(SOURCE)
    found, _ = check([
        {"id": "c001", "problem": "contradicted", "source": sid, "quote": "Complaints fell by 63 percent",
         "source_value": "63 percent", "draft_value": "36 percent"},
        {"id": "c003", "problem": "contradicted", "source": sid, "quote": "The pass is still under negotiation",
         "why": "not signed yet"}])
    assert [f.result for f in found] == [OTHERWISE, CLEAR, LOOK]
    assert found[0].fix == {"from": "36", "to": "63"}
    assert counts(found)["facts"] == 3


def test_the_reader_gets_a_real_passage_for_every_sentence():
    found, _ = check([])
    assert [f.passage["found_by"] for f in found] == ["model", "words", "words"]
    assert all(f.passage["text"] in SOURCE.decode() for f in found)


def test_an_invented_quotation_is_thrown_away():
    found, _ = check([{"id": "c002", "problem": "contradicted", "source": "src_x", "quote": "The pilot ran for 24 months."}])
    assert found[1].result == CLEAR
    assert not contains(SOURCE.decode(), "The pilot ran for 24 months.")


def test_nothing_in_the_sources_is_could_not_check():
    src = [(source_id(SOURCE), read("pilot.md", SOURCE))]
    d = read("d.md", b"Ferry tickets in Norway became cheaper last winter.")
    f = Checker(src, Stub([{"id": "c001", "problem": "not_in_sources"}])).draft(d)[0]
    assert f.result == UNKNOWN


def test_a_check_needs_a_model_and_hints_do_not():
    src = [(source_id(SOURCE), read("pilot.md", SOURCE))]
    with pytest.raises(ValueError):
        Checker(src).draft(read("paper.md", DRAFT))
    assert [h["kind"] for h in hints(src, read("paper.md", DRAFT))] == ["number"]


def test_only_changed_sentences_are_checked_again():
    found, _ = check([])
    rows = [f.as_dict() for f in found]
    same, todo = match_old(rows, [{**rows[0], "text": "Complaints fell by 63 percent."}, rows[1], rows[2]])
    assert len(same) == 2 and [t["text"] for t in todo] == ["Complaints fell by 63 percent."]


def test_the_sample_paper_still_holds_its_number_mistakes():
    ex = Path(__file__).parent.parent / "examples"
    src = [(source_id(p.read_bytes()), read(p.name, p.read_bytes())) for p in sorted(ex.glob("0*.md"))]
    assert len(hints(src, read("p.docx", (ex / "options_paper.docx").read_bytes()))) >= 3


def test_seal_and_draw():
    rec = sealed({"b": 1, "a": ["x"]})
    assert seal_ok(rec) and not seal_ok({**rec, "b": 2})
    ids = [f"c{i:03d}" for i in range(60)]
    assert draw_order(rec["seal"], "r1", ids) == draw_order(rec["seal"], "r1", ids[::-1])
    assert draw_order(rec["seal"], "r1", ids) != draw_order(rec["seal"], "r2", ids)
    with pytest.raises(SealError):
        canonical({"x": 0.5})


@pytest.mark.parametrize("total,drawn,missed,limit", [
    (60, 10, 0, 14), (60, 20, 0, 6), (60, 59, 0, 0), (200, 10, 0, 50), (200, 20, 0, 26), (200, 59, 0, 8), (60, 20, 1, 11)])
def test_exact_limits(total, drawn, missed, limit):
    assert most_bad(total, drawn, missed) == limit


def test_words_for_a_draw():
    assert "Up to 6 of the 60" in result_sentence(60, 20, 0)
    assert "Too few" in result_sentence(60, 5, 0)
    assert [next_step(d) for d in ([(10, 0)], [(10, 1)], [(10, 1), (10, 0)], [(10, 2)])] == \
        ["accept", "draw_more", "accept", "return"]
