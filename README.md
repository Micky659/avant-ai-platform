# Agora Studio

**Plan, approve and run grounded agent pipelines.** You describe a research or decision goal and add files or links. A planner agent designs the pipeline: which retrieval and chunking methods to use, whether to build a knowledge graph, whether to convene a stakeholder council (and under which protocol), and which tools each agent may call. You edit and approve every part. The orchestrator then compiles the plan into prewritten functions and templated prompts and runs it with citations, guardrails and human gates.

It runs with no key at all (simulation mode), with a hosted demo key for one trial run, or with your own Anthropic or OpenAI-compatible key.

---

## Highlights

- **Planner → critic → policy engine.** The planner proposes. A critic agent reviews. A deterministic policy engine repairs and validates on every save: steps from the catalogue only, tools on the whitelist, parameters clamped, dependencies valid, at least one human gate.
- **Interactive plan studio.** A pipeline graph laid out in phase lanes. Each step has an inspector with its description, the planner's reasoning, method cards, parameter sliders, tool permissions, model effort and a gate toggle. Tabs cover questions, modules, the council, guardrails, the critic and the JSON. You can also say "Revise with AI" in plain language.
- **Compiled, inspectable run spec.** Every step is bound to a function and every agent prompt is rendered from a template. A locked guardrail block is appended to each prompt. Agent instructions can be edited; role prompts and guardrails cannot.
- **Methods the planner chooses from:**
  - Chunking: fixed, sentence-aware, semantic, or late chunking (true Jina v3 late chunking with a Jina key, local contextual pooling otherwise).
  - Retrieval: BM25 + dense vectors fused with Reciprocal Rank Fusion, with a per-document diversity cap.
  - Knowledge graph: PMI co-occurrence, disparity-filter backbone, Louvain themes, PageRank, bridges and structural holes, plus optional LLM relation extraction.
  - Scenarios: a 2×2 driver matrix and a wildcard drawn from a structural hole.
- **Stakeholder council** with four protocols: independent positions + chair, structured debate, Delphi, and MAMCA (multi-actor multi-criteria analysis).
  - Each role researches with its own permitted tools in a bounded tool loop.
  - Verdicts, agreement, convergence, stance changes and MAMCA weighted scores are **computed in code**, so the chair narrates and cannot invent consensus.
- **Guardrails:**
  - Goal screening.
  - Prompt-injection quarantine; source text is always fenced as data.
  - SSRF-safe fetching: every redirect hop is checked and private addresses are blocked.
  - Per-step tool whitelist.
  - Call, time and token budgets.
  - A sentence-level citation verifier: supported / weak / unsupported / invalid reference / uncited, with optional LLM-judge escalation and strict removal.
  - Two human gates: evidence review (exclude passages before agents see them) and a release gate.
- **Full trace.** Every model call (prompt, response, tokens, latency), every guardrail intervention and every gate decision. Downloads: report (Markdown and HTML), evidence, graph, council, scenarios, spec, trace, and a single zip.

## How it works

```mermaid
flowchart LR
  A[Goal + files / links] --> B[Planner agent]
  B --> C[Policy engine]
  C --> D[Critic agent]
  D --> E{Plan studio<br/>edit · revise · approve}
  E -->|approve| F[Orchestrator<br/>compile to functions + templates]
  F --> G[Ingest · clean · chunk · index]
  G --> H[Retrieve evidence pack S1…Sn]
  H --> I{{Human gate:<br/>review evidence}}
  I --> J[Knowledge graph · themes]
  I --> K[Council: roles with tools → verdicts in code → chair]
  J --> L[Scenarios]
  J & K & L --> M[Report writer]
  M --> N[Citation verifier]
  N --> O{{Human gate:<br/>release}}
  O --> P[Report · graph · council · trace · downloads]
```

| Layer | What it does |
|---|---|
| `agora/agents` | Planner, critic and all prompt templates (role, editable instructions, guardrail block) |
| `agora/guard` | Policy engine, safety (injection, SSRF, redaction), citation verifier |
| `agora/data` | Parsing, scraping, chunking, embeddings, BM25/RRF index, knowledge graph |
| `agora/llm` | Provider-neutral gateway: Anthropic SDK, OpenAI-compatible APIs, simulation; JSON validation with retries; budgets; call log |
| `agora/runtime` | Compiler (plan → spec), step functions, council protocols, run engine with gates |
| `web/` | No-build ES-module frontend (Cytoscape for graphs) |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn agora.app:app --port 8000
```

Open http://localhost:8000, pick an example and click **Load sample set** (five short synthetic documents about a fictional city). Then click **Create plan**. Everything works in simulation mode. For real model output, open the mode button in the top bar and add a key.

With Docker:

```bash
docker build -t agora-studio .
docker run -p 8000:8000 --env-file .env -v agora-data:/data agora-studio
```

## Model keys

| Mode | How |
|---|---|
| Simulation | Default. A deterministic, extractive stand-in answers every agent from your own sources. Free, and labelled as simulated. |
| Your key | Anthropic (official SDK; effort levels per step; server-side refusal fallback on current models), OpenAI, OpenRouter, Groq, Together, or any OpenAI-compatible URL. Optional embedding key for OpenAI or Jina. |
| Demo key | Set `DEMO_LLM_*` in `.env`. Each visitor gets a few plans and one run per day, with a global daily cap. |

Keys stay in the browser tab's `sessionStorage` and travel in request headers. The server keeps them in memory for the duration of a job and never writes them to the database, traces or logs.

## Deploying publicly

- Copy `.env.example` to `.env` and set the demo key and limits. Set `AGORA_TRUST_PROXY=1` behind a reverse proxy.
- Run **one** worker per instance: runs, gates and quotas live in process. Mount a volume at `AGORA_DATA_DIR`.
- Uploads are capped (6 files, 5 MB each, 12 MB total, 5 links × 4 pages). Projects are deleted after 48 h. The API is rate-limited per IP, and responses carry a strict CSP.

## Tests

```bash
pip install pytest && pytest -q
```

46 tests cover the policy engine, the SSRF and injection guards, redaction, the citation verifier, every chunking and retrieval mode, the knowledge graph, the plan → edit → revise → approve flow, and full runs under all four council protocols, including gate rejection and the release lock.

## Limitations

- Simulation mode shows the workflow, not model quality: its text is extracted from your sources.
- The local late-chunking option approximates late chunking by pooling document context into chunk vectors. True late chunking needs a Jina key.
- Lexical citation support is a screening signal, not proof. Choose the "Lexical + LLM judge" verification method for stricter checks.
- Council members are simulations informed by your sources, not statements of real organisations.

## License

MIT © Akshat Kothari
