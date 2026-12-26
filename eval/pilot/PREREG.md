# Pre-registration: checker head-to-head, pilot

Written 2026-12-26 02:22, before any test item was scored. Nothing above the line "Results" may change afterwards.

## Question

Does the layered checker (F) find wrong sentences better than one good prompt (P)? Is the offline version (S) good enough for drafts that must not leave the computer?

## Arms

| Arm | What runs |
| --- | --- |
| P | One prompt with the whole draft and all sources. Code confirms that each quotation exists |
| S | Rules in code and an entailment model on this computer. Nothing is sent anywhere |
| F | S, then the larger model where the two disagree or neither is sure, plus a random 10% of passes. Total tokens may not exceed those of P |

Larger model for P and F: the one set in `.env` (DeepSeek, model name saved with the results). Each arm runs once.

## Items

Ten packs of 15 sentences, six English and four German: 90 planted errors (15 of each kind: number, number in the wrong place, negation, name, reversal, added detail) and 60 honest paraphrases. Sources are public statistics (UK, Open Government Licence) and Wikipedia articles (CC BY-SA). **The same person wrote the items and the checker**, so the items may suit it. Two practice packs with 30 other items were used for all tuning.

| File | SHA-256 (first 16) |
| --- | --- |
| `packs/de1.json` | `71f40dd209272abe` |
| `packs/de2.json` | `2db48b8817f28253` |
| `packs/de3.json` | `3de58b7f23d906cd` |
| `packs/de4.json` | `51ac2832ef2255c5` |
| `packs/en1.json` | `ad9cca18ef415b4f` |
| `packs/en2.json` | `34d53099d0786aa6` |
| `packs/en3.json` | `d1ca0ad3dc5c8d2b` |
| `packs/en4.json` | `724099c9d60f5af8` |
| `packs/en5.json` | `5fe994610c55c9b3` |
| `packs/en6.json` | `b79a01ffed918dd5` |

Checker code: `17246e37b55538d1` (first 16 characters of the SHA-256 over `avant/check/*.py`, as computed by `run_pilot.py`).

## Measures

- **Catch**: a planted error in either list. **False flag**: an honest sentence in either list. The limit of eight is off, because 60% of these sentences are wrong.
- **Useful flags at 10% wrong**: `0.1 c / (0.1 c + 0.9 f)`, with c the catch rate and f the false flag rate. The raw share of right flags is not reported as a quality figure.
- **"Source says otherwise" that is wrong**: honest sentences in that list.

## Decision rule

Differences between arms use the exact McNemar test on the same items, two-sided, 5%. "Clearly better" means p < 0.05. "Losing" means clearly worse.

| Result | Action |
| --- | --- |
| F clearly beats P on catches or false flags and loses on neither | Use F |
| Neither is clearly better | Use P when there is a key and S for offline drafts. F is not offered |
| P clearly wins | Use P. Offline, show number hints only |
| No arm reaches one useful flag in two at 10% wrong | No draft checker |

S may be offered offline only if it reaches one useful flag in two at 10% wrong.

A result here does not remove the word "beta". That needs the marks in `eval/MARKS.md`, on real reports, judged by two people.

## Known limits, stated in advance

- With 90 planted errors a difference of 15 points is found about 70 to 77% of the time. A smaller one will often be missed.
- Items from one source are not independent, so true uncertainty is larger than the tests suggest.
- Each pack has one short source. Real reports have many long ones, where finding the passage is harder.
- The larger model may have seen the Wikipedia articles in training.

---

## Results

Scored once on 2026-12-26. Larger model: deepseek-flash. Entailment model: mDeBERTa-v3 multilingual NLI (b5113eb, full precision). Written by `eval/score_pilot.py` from the saved answers in `results/`.

| Arm | Planted errors caught | Honest sentences flagged | Useful flags at 10% wrong | Tokens |
| --- | --- | --- | --- | --- |
| P: One prompt | 88 of 90 (92% to 99%) | 0 of 60 (0% to 6%) | 100% | 60,125 |
| S: Offline: rules + entailment model | 78 of 90 (78% to 92%) | 8 of 60 (7% to 24%) | 42% | 0 |
| F: All five layers | 80 of 90 (81% to 94%) | 3 of 60 (2% to 14%) | 66% | 62,545 |

In brackets: 95% Wilson interval, treating items as independent.

| Kind | P | S | F |
| --- | --- | --- | --- |
| number | 15/15 | 15/15 | 15/15 |
| wrong place | 15/15 | 14/15 | 14/15 |
| negation | 15/15 | 13/15 | 15/15 |
| name | 15/15 | 13/15 | 13/15 |
| reversal | 14/15 | 11/15 | 11/15 |
| added detail | 14/15 | 12/15 | 12/15 |

P against F, catches: 8 errors found only by P, 0 only by F (p = 0.0078). False flags: 0 only by P, 3 only by F (p = 0.25).
P against S, catches: 10 only by P, 0 only by S (p = 0.002). False flags: 0 against 8 (p = 0.0078).

**Decision by the rule above: use P; offline shows number hints only.**

F also broke its own limit: it used 62,545 tokens, more than the 60,125 of P.

The layered checker was the more interesting thing to build and it lost. The app therefore uses the single prompt, with code confirming quotations and, as a second method, comparing numbers, names, negation and direction. The frozen copy of everything that was tested is in `frozen/`.
