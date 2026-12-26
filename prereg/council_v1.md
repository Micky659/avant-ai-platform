# Council test, version 1

Fixed on 26 December 2026, before any data was opened. The simulated council is off until it passes this test. "Void" means off.

**Question.** Does a council of simulated stakeholders find clearly more of the objections that real people raised than two cheap rivals at
the same cost?

| Item | Fixed value |
| --- | --- |
| Data | 120 US rule dockets from the DOCKET benchmark, dated after the newest model's training cutoff, from at least 10 agencies. 20 more are for debugging and are never counted |
| Arm B | One good prompt, repeated to the council's token budget, then merged |
| Arm C | The council with its seats renamed "Reviewer 1" to "Reviewer 5" |
| Arm D | Avant's council, independent positions only |
| Arm E | Arm D plus discussion rounds |
| Output | Each arm cut to its top 20 objections by one shared ranker that does not know the arm |
| Measure | Distinct real claims matched, out of 20 |
| **Pass** | D beats **both** B and C by at least 1.0 match on average, and both paired 95% intervals stay above zero |
| Valid only if | On 300 pairs labelled blind by two people, agreement (kappa) is at least 0.6 and the automatic matcher is right on at least 80% of matches and at least 80% of non-matches. Otherwise the test is void |
| Looks | One. Published within 14 days, whatever the result |
| Interval | Mean of the paired differences per docket, 95% t interval |

**Power.** With 120 dockets a true gain of 1.5 matches passes 86% to 94% of the time, and a true gain of 1.0 about a third of the time
(calculated; the spread between dockets is assumed). That is deliberate. A feature that costs this much attention should help clearly.

| Result | Action |
| --- | --- |
| D beats both | On by default for US regulatory topics only. Elsewhere it stays opt-in and is labelled "untested here" |
| D beats B only | Several reviewers help, stakeholder roles do not. Keep the reviewers, drop the role names |
| D beats C only | Roles help, the machinery does not. Use one prompt that names the groups |
| D beats neither | Remove the council. Keep one button: "What might they object to?" |
| E does not beat D by 1.0 | Delete debate and Delphi |

**Before the start**

1. DOCKET's data page states no licence. Ask the authors first. Publish scripts and scores, never comment text.
2. Check that 140 dockets are later than the training cutoff of the model that will be used. `python eval/council/run.py data FILE
   --cutoff YYYY-MM-DD` refuses to go on otherwise.
3. Personas in DOCKET raised the number of real claims found by 12 to 27 points, mostly because in four of five models they wrote three to
   six times more claims. The cut to 20 exists to remove that effect.

**Changes to this file after data was opened make the test void.** The harness stores the SHA-256 of this file with every result.
