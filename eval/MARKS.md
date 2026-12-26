# Marks to meet before red flags lose the word "beta"

Written on 26 December 2026, before the first run of the 300-item set and before any real report was judged. If a mark changes, the old
one stays in this file with the date and the reason.

| Measure | Mark | What it shows | How it is measured | State |
| --- | --- | --- | --- | --- |
| "Source says otherwise" flags judged fair | 122 of 150 | 95% sure that at least 3 in 4 are fair | two people, real reports | open, needs people |
| "Worth a look" flags judged useful | 1 in 2 | worth the interruption | two people, real reports | open, needs people |
| Planted errors caught | 255 of 300, and at least 40 of 50 per kind | 95% sure of catching 80% | `eval/planted/run.py`, in CI | see `eval/planted/results.json` |
| Really bad sentences in the "no problem found" pile | at most 4 of 100 random ones | 95% sure that it is under 9% | two people, real reports | open, needs people |
| Against one prompt | better on one measure, not worse on the other | the machinery is worth its upkeep | `eval/pilot`, committed first | done: the prompt won, so the prompt is what runs |

Rules:

- At least 10 real reports. Two people judge each flag. Neither sees which tool, version or list a flag came from (`eval/blind/judge.py`
  writes the sheet without it and keeps the key apart).
- Any kind of error below 40 of 50 is named on the screen of every check.
- Errors cluster within reports, so the true certainty is somewhat lower than the table says.
- A guard for CI only, not a mark: more than 6 of the 120 honest sentences in the planted set flagged stops a release.
- Rates belong to one fingerprint (model, prompts, code). A new model or a changed prompt starts from "not measured".

**Log.** 26 December 2026: after the first run one planted sentence turned out to repeat a pilot sentence word for word ("People travelled
6,500 miles ..."). It was replaced by another figure in the wrong place and that text was asked again. The first run had caught 291 of 300.

**What the planted set cannot show.** Seven in ten of its sentences are wrong. In a real draft perhaps one in ten is. The share of flags
that are fair therefore looks better here than it will be on a real report. That is why the first two marks need real reports and people.
