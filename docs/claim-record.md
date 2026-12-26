# The claim record

A claim record is one file that says, for each sentence of a report, where it comes from and who or what checked it. It travels with the
report. The person who receives the report can draw sentences from it and test them.

The format is called `claim-record/0.1`. It is a working format and not a standard. Its terms are aligned with W3C PROV: sources are
entities, a check is an activity, and the person who releases the report is an agent. You can fill one in by hand in the spreadsheet, which
takes about three hours for 60 claims, or let Avant write it.

## Seven columns

Each sentence of the report has one row.

| Column | Field | What it holds |
| --- | --- | --- |
| Claim | `text` | The sentence exactly as it stands in the report |
| Where | `where` | Section and page in the report |
| Source | `source` | The id of a source in the list below |
| Page | `page` | The page in that source, if it has pages |
| Passage | `passage` | The words of the source, copied and not paraphrased |
| Checked by | `checked_by` | `person`, `software` or `nobody`, and a name |
| Result | `result` | One of the five results below |

A row also says whether the sentence states a fact (`is_fact`). If the author marked it as "not a factual claim", the row stays visible and
can still be drawn. If a source contradicts the sentence and the author kept it, `kept_reason` holds the reason. The seal does not work
without one.

## Five results

| In the file | On screen | Meaning |
| --- | --- | --- |
| `source_says_otherwise` | Source says otherwise | A passage contradicts the sentence |
| `worth_a_look` | Worth a look | Something does not fit. It may still be right |
| `no_problem_found` | No problem found (by software only) | The comparison raised nothing. No person has confirmed it |
| `could_not_check` | Could not check | No passage in the supplied sources covers it |
| `not_checked` | Not checked | Set aside, or never compared |

There is no result called "verified". Software that compares words with words cannot give one.

## The envelope

Around the rows stand five more parts.

- **`report`**: title, version, date, number of pages and the SHA-256 hash of the file.
- **`sources`**: id, title, publisher, date, link, the day it was opened, its hash, and `supplied`. A source that the report cites and that
  nobody supplied is listed with `supplied: false`.
- **`ai_use`**: what AI did, in one sentence, and each system with its version and purpose.
- **`release`**: the person who released the report, their role, whether they read all of it or which sections, their reservations, and
  `not_checked`, a plain list of what nobody looked at. `identity` says how far the name was checked. Usually that is "typed, not verified".
- **`samples`**: the draws a reader made. They are added later and do not change the seal.

## The seal

The seal is the SHA-256 hash of the record without `seal` and `samples`, written as canonical JSON: keys sorted, no spaces, UTF-8, whole
numbers only. If one character of the record changes, the seal no longer fits. The record holds the hash of the report file, so the seal
covers the report too.

A seal shows that nothing was changed after release. It does not show who sealed it, and it does not show that the report is right.

## How a draw works

1. The author releases the report. From then on the record cannot change without breaking the seal.
2. The reader opens the file on the reader page. Only then does the page make a random number.
3. The order of the draw is the SHA-256 hash of the seal, the random number and the id of each claim. The author cannot know it in advance,
   and the reader cannot pick a pleasant one afterwards without the author noticing, because the number is stored with the result.
4. The reader compares each drawn claim with its passage and answers: backed, not backed, the source does not say this, or cannot open the
   source. All answers except "backed" count against the report.
5. The result goes back as a small file. Anyone can compute the order again and check it.

### What the result says

Ten claims out of 60, all backed, means that up to 14 of the 60 could still be unbacked (95% confidence). Ten is enough to find a careless
report and too few to accept an important one. For a public decision draw 20.

| Share of bad claims in a long report | Accepted after drawing 10, with 10 more after one miss |
| --- | --- |
| 10% | 48% of the time |
| 20% | 14% of the time |

The next step is agreed beforehand:

- No miss: accept.
- One miss: draw 10 more, and return the report on any further miss.
- Two or more: return the report with the list.
- A contradicted claim in the summary or the recommendation: return the report, whatever the count.

"Return" means that the author explains or corrects. It is not a finding of breach.

A second kind of draw takes only sentences from the summary, the recommendation and sentences with numbers. It is reported separately and
never added to the first one, because the two answer different questions.

## Files

- Schema: [`avant/record/claim-record-0.1.schema.json`](../avant/record/claim-record-0.1.schema.json)
- Check a record: `avant record validate claim-record.json`
- Check a returned draw: `avant draw verify claim-record.json result.json`
- The reader page and its hash: [`web/reader`](../web/reader)
