# Avant AI Platform

**Check a report against its sources, sentence by sentence. Release it under a name. Let the reader test it.**

Research firms, consultancies and public bodies send reports in which a sentence says something its source does not. Avant finds those sentences before the report goes out. It then gives the person who receives the report a way to test it, with sentences that chance picks and not the author.

[Open the site](https://avant-ai-platform.onrender.com/) (it sleeps when nobody uses it, so the first visit can take a minute) · [How often it is wrong](https://avant-ai-platform.onrender.com/accuracy) · [The reader page](web/reader)

![A sentence of a report beside the passage it rests on](docs/img/check.png)

## What it does

1. **Check.** Drop in a finished report (Word, PDF, Markdown) and its sources. Every sentence is compared with the passages it rests on. You see both side by side and decide: correct it, reword it, or keep it with a reason. Your Word file comes back with comments and tracked changes.
2. **Release.** A named person reads the open points and seals the report. The seal is a SHA-256 over the final file, the list of all its claims and the hashes of the sources. No script or assistant can press that button.
3. **Test.** The reader opens [one offline HTML file](web/reader). It confirms that the file is the sealed one, cuts the report into sentences itself, and draws ten of them with a random number that did not exist when the author sealed. The reader compares each with its source and gets a sentence that says what the result proves.

![The reader compares a drawn sentence with its source](docs/img/reader.png)

Nothing here says "verified". If software found nothing, the label is "No problem found (by software only)".

## How often it is wrong

| Test | Result |
| --- | --- |
| 300 planted errors in ten public texts, English and German | 291 found |
| 120 honest sentences in the same texts | 0 flagged |
| One prompt over the whole draft, against sentence-by-sentence checking (90 errors, 60 honest) | 88 found and 0 false flags, against 78 and 8 |
| Flags on real reports, judged by two people | **Not done yet.** Red flags therefore carry the word "beta" |

Measured with deepseek-flash. The marks were [written down first](eval/MARKS.md), and the recorded answers are in the repository, so `python eval/planted/run.py` repeats the first two rows for free. Seven in ten sentences of that set are wrong, which is far more than in a real draft, so it says little about how many flags are fair in daily use. More in [eval/](eval).

## What else is inside

| Tool | What comes out |
| --- | --- |
| **Options** | Options against criteria, entered by each party with its own weights and reasons. Shows what would change each one's mind. Parties are never averaged |
| **Votes** | Fix the rule first, then send each member a personal link. The result is names and counts |
| **Sealed envelopes** | Write down the objections you expect and seal them. Compare them later with the real ones |
| **Published positions** | What an organisation has really published on a question, word for word and linked. Where nothing is found, it says so |
| **Challenge rounds** | People challenge single sentences of a sealed report. Every challenge gets an answer with a name before the round closes |
| **Practice file** | Train the one question a reader has to answer: does this passage back this sentence? |
| **Research pipelines** (experiment) | A planner proposes steps, methods and tools for a question. You edit and approve the plan, then agents retrieve, map themes, draft and check. A person approves the passages and the report. One [recorded run](https://avant-ai-platform.onrender.com/app#/lab/run/recorded) with a real model is published with its mistakes |

Simulated critics are off by default, are marked as simulated, and never appear in a delivered report. They are not evidence of what anyone thinks.

## Start it

```bash
git clone https://github.com/Micky659/avant-ai-platform.git
cd avant-ai-platform
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e .
avant serve
```

Open http://127.0.0.1:8000 and choose the sample. It needs no key, because its result was recorded with a real model. For your own reports, add a key in Settings: Anthropic, OpenAI, or any address that speaks the OpenAI format, including a model on your own computer. The key stays in the browser tab and is never written to disk.

From the command line:

```bash
avant check report.docx --sources sources/*.pdf --word checked.docx
avant hint report.docx --sources sources/*.pdf          # numbers and names only, no key
avant draw verify claim-record.json result.json         # recompute what a reader sent back
```

With Docker: `docker build -t avant . && docker run -p 8000:8000 --env-file .env -v avant-data:/data avant`

Settings are listed in [.env.example](.env.example). On a public site, set `AVANT_UPLOADS=sample`, so that nobody uploads a confidential draft. For an always-on server with HTTPS, see [deploy/vm](deploy/vm).

## How it is built

```mermaid
flowchart LR
  R[Report] --> S[Split into sentences<br/>with place and page]
  Q[Sources] --> P[Passages]
  S & P --> M[One model call<br/>over the whole draft]
  M --> C{Code checks the answer:<br/>quotation really there?<br/>numbers, names, negation, direction}
  C --> D[A person decides<br/>on each sentence]
  D --> N[Name and seal]
  N --> Z[Report, claim record, sources]
  Z --> O[Reader page, offline:<br/>random draw]
  O --> B[Result file,<br/>recomputed by the author]
```

| Folder | What is in it |
| --- | --- |
| `avant/check` | Splitting, finding passages, the one prompt, the comparison code, Word comments and tracked changes |
| `avant/record` | Claim record ([format](docs/claim-record.md)), seal, draw, limits, change sheet |
| `avant/decide` | Options, votes, envelopes, positions, challenge rounds |
| `avant/agents`, `runtime`, `data`, `guard` | The research pipelines: planner, policy rules, steps, retrieval, graph, limits |
| `web` | The site, without a build step |
| `web/reader` | The reader page and its sources. The same code in Python and JavaScript, tested against each other |
| `eval` | Every test of accuracy, with recorded answers |

Python with FastAPI and SQLite, plain JavaScript modules, no framework and no tracker.

```bash
pip install -e ".[dev,eval]"
ruff check avant tests scripts eval && pytest -q
python eval/planted/run.py           # the marks, from recorded answers
python scripts/build_reader.py       # after a change to web/reader/src
```

## Limits you should know

- A check compares a sentence with the documents you supply. A source can itself be wrong, out of date or badly chosen.
- A clean draw is a floor, not a guarantee. A long report in which one sentence in ten is unbacked still passes a draw of ten in 48 of 100 cases. The reader page says so.
- Names on a release are typed, not verified.
- Text you check goes to the model provider you choose. For confidential drafts, run Avant yourself with a local model.
- The injection filter flags some common phrases and will miss others. Documents reach the model as data, and a model's answer only counts if code finds the quotation in the source.
- Once a report is disputed, its records can be demanded. The release screen says that before anybody seals.
- It is made for reports. Do not use it to award tenders, score applications or judge people. See the [terms](docs/terms.md).

## Licence

MIT, Akshat Kothari. Fonts: Atkinson Hyperlegible Next and STIX Two, SIL Open Font License.
