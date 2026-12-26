"""What a clean draw proves. Exact sampling without replacement, whole numbers only.

The browser page repeats `most_bad` with BigInt, so both give the same answer for every report size.
"""

from __future__ import annotations

from math import comb


def most_bad(total: int, drawn: int, missed: int) -> int:
    """The largest number of unbacked claims among `total` that still fits the draw, at 95% confidence.

    It is the largest K for which seeing `missed` or fewer has a chance above 5%.
    """
    if not 0 <= missed <= drawn <= total:
        raise ValueError("need 0 <= missed <= drawn <= total")
    if drawn == 0:
        return total
    ways = comb(total, drawn)
    best = missed
    for bad in range(missed, total - (drawn - missed) + 1):
        few = sum(comb(bad, x) * comb(total - bad, drawn - x) for x in range(0, min(missed, bad) + 1))
        if few * 20 > ways:
            best = bad
        else:
            break
    return best


def catch_chance(total: int, bad: int, drawn: int) -> float:
    """Chance that a draw contains at least one of the bad claims."""
    return 1 - comb(total - bad, drawn) / comb(total, drawn)


def result_sentence(total: int, drawn: int, missed: int) -> str:
    """The one sentence printed with a result. Draws under ten are a demonstration and get none."""
    if drawn == total:
        return f"All {total} claims drawn, {drawn - missed} backed."
    if drawn < 10:
        return f"{drawn} of {total} claims drawn. Too few to say anything about the rest."
    limit = most_bad(total, drawn, missed)
    seen = f"{drawn} of {total} claims drawn, " + ("all backed." if not missed else f"{drawn - missed} backed, {missed} not.")
    if limit == missed == 0:
        return f"{seen} No others are likely to be unbacked (95% confidence)."
    return f"{seen} Up to {limit} of the {total} could be unbacked (95% confidence)." if missed else \
        f"{seen} Up to {limit} of the {total} could still be unbacked (95% confidence)."


def next_step(draws: list[tuple[int, int]], summary_contradicted: bool = False) -> str:
    """The rule agreed in advance. draws: [(drawn, missed), ...] from the whole list, in order."""
    if summary_contradicted:
        return "return"
    missed = sum(m for _, m in draws)
    if missed == 0:
        return "accept"
    if missed == 1 and len(draws) == 1:
        return "draw_more"
    if missed == 1:
        return "accept"
    return "return"


NEXT_STEP_TEXT = {
    "accept": "Accept.",
    "draw_more": "Draw 10 more. Return the report on any further miss.",
    "return": "Return the report with the list of misses. The author explains or corrects them.",
}
