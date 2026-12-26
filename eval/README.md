# How often is Avant wrong?

Everything here can be run again. The answers of the models are recorded, so the first two runs are free and need no key.

| Folder | Question | Run it | State |
| --- | --- | --- | --- |
| `pilot/` | Which of three checkers should run at all? | `python eval/score_pilot.py` | Done. One plain prompt over the whole draft won |
| `planted/` | Does it find 300 planted errors, and does it leave 120 honest sentences alone? | `python eval/planted/run.py` | 291 of 300, no false alarm |
| `blind/` | Are the flags fair on real reports? | `python eval/blind/judge.py make …` | Open. Two people have to judge at least 10 reports |
| `council/` | Do simulated critics foresee what real people object to? | `python eval/council/run.py …` | Open. Needs data, a key and [the plan](../prereg/council_v1.md) |

The marks were written down before the first run: [MARKS.md](MARKS.md).

**Seen to slip past the check** in recorded reports that a model wrote (`examples/recorded_run_review.json`): one source's view given to a
whole group, one hospital's count given as the total, and a word that is too kind for the figures beside it. In an earlier recording it also
passed "majority support" for a measure with 49 percent. The planted set has no such errors yet, so 291 of 300 says nothing about them.

**Read the planted result with care.** Seven in ten sentences in that set are wrong. In a real draft perhaps one in ten is. The set shows
which kinds of error the checker can see. It does not show how many of its flags are fair in daily use.

After a change to the prompts, the model or the comparison code, `planted/run.py` stops with exit code 3 because the recorded answers no
longer belong to that version. Record new ones with `--record`. It prints an estimate of the cost first.
