<p align="center">
  <img src="docs/assets/banner.svg" alt="TwelfthMan: AI match-day co-pilot for fantasy cricket" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white" alt="LangGraph">
  <img src="https://img.shields.io/badge/React_18-20232A?logo=react&logoColor=61DAFB" alt="React 18">
  <img src="https://img.shields.io/badge/LLMs-Gemini%20%C2%B7%20Groq%20%C2%B7%20NVIDIA%20NIM-4285F4" alt="LLMs: Gemini, Groq, NVIDIA NIM">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license">
</p>

<table align="center"><tr>
  <td align="center" width="20%"><img src="docs/assets/feature-rag.svg" width="48" alt=""><br><b>Grounded answers</b><br>Cited policy RAG</td>
  <td align="center" width="20%"><img src="docs/assets/feature-hitl.svg" width="48" alt=""><br><b>Human-approved</b><br>No action without your OK</td>
  <td align="center" width="20%"><img src="docs/assets/feature-resilience.svg" width="48" alt=""><br><b>Graceful degradation</b><br>Provider fallback chain</td>
  <td align="center" width="20%"><img src="docs/assets/feature-speed.svg" width="48" alt=""><br><b>Fast and cached</b><br>Low latency and cost</td>
  <td align="center" width="20%"><img src="docs/assets/feature-mobile.svg" width="48" alt=""><br><b>Installable PWA</b><br>Works on your phone</td>
</tr></table>


# TWELFTHMAN: Fantasy Cricket Match-Day Co-Pilot

TWELFTHMAN is an AI co-pilot for US/Canada real-money fantasy cricket (India vs Australia T20). It answers rules questions with cited sources, and it prepares actions such as booking a contest entry or swapping an injured player, but it never changes anything until you approve.

> **Demo notice:** All match data, rosters, wallets, and US/Canada compliance policies in this project are **synthetic** and provided for demonstration only. Nothing here is legal, tax, or financial advice.

## What it does

| You say | The agent does |
| :--- | :--- |
| "What are points for a maiden over?" | Answers from the policy docs, with citations. Nothing changes. |
| "Book me into the $10 head-to-head" | Checks KYC, region, age, wallet, spots and lock time, then shows a confirm card. The entry is placed only when you click **Confirm booking**. |
| "Swap out my injured batter" | Finds the best legal replacement and stages it for your approval. |
| "Who should I captain?" | Gives advisory picks from venue and form data. Read-only. |

`/` is the landing page with the chat widget. `/dashboard` is the match-day operations view (toss center, saved XI, co-pilot drawer, stats panel). The frontend is an installable PWA.

## Quick start

### Docker (recommended)

```bash
docker compose up --wait
```

Open http://localhost:8080. No `.env` is needed: it starts in demo mode with in-memory vectors. To turn on the LLMs, put `GOOGLE_API_KEY`, `GROQ_API_KEY` and/or `NVIDIA_API_KEY` in a root `.env`. Without keys the app still runs and degrades gracefully (keyword router, templated swap cards, an honest "AI temporarily unavailable" for Q&A).

With the vector index in a Qdrant service instead of in memory:

```bash
VECTOR_STORE=qdrant docker compose --profile qdrant up --wait
```

Stop everything with:

```bash
docker compose down
```

### Local development

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements-dev.txt   # runtime deps plus ruff, mypy, pytest
cp backend/.env.example .env      # optional: add provider keys
.venv/bin/uvicorn backend.main:app --reload --port 8000

cd frontend && npm install && npm run dev    # http://localhost:5173, proxies /api to :8000
```

### Demo login

The login screen has two synthetic users. Both sign in with a demo JWT, no password.

| User | Who | Use it for |
| :--- | :--- | :--- |
| `usr_901` | Aarav, Texas, age 27 (born 1999-03-15), KYC verified, $45 wallet | The full flow: booking, injured-player swap |
| `usr_902` | Maya, Massachusetts, age 20 | Age rules: MA requires 21, so paid contests are blocked |

## Architecture

```mermaid
flowchart TD
    B["Browser / PWA"] --> N["nginx: SPA + /api proxy"]
    N --> API["FastAPI /api/v1"]
    API --> AUTH["JWT auth + rate limit + CSP headers"]
    AUTH --> R{"LangGraph intent router"}

    R -->|"READ_ONLY_QA"| PA
    R -->|"ACTION_PROPOSAL"| PB

    subgraph PA["Path A: read-only, ReadOnlyEngineView"]
        SC["Semantic cache<br>scoped by user + state_version"] --> CX["Complexity router<br>fast or primary tier"]
        CX --> RAG["Hybrid RAG: Qdrant dense + BM25<br>RRF, LLM rerank, cited answer"]
    end

    subgraph PB["Path B: staging only, no write methods"]
        ENG["Deterministic engine<br>caps, roles, compliance gates"] --> EV["Evidence + proposal card"]
    end

    EV --> UI["User reviews card"]
    RAG --> UI
    UI --> HITL["POST approve-swap / confirm-booking<br>human click"]
    HITL --> TOK["Single-use HMAC approval token<br>minted only by the API"]
    TOK --> OP["OperatorAdapter, mock<br>re-checks every rule, then writes"]

    RAG -.-> CHAIN
    R -.-> CHAIN
    subgraph CHAIN["LLM chain: retries with jitter + circuit breaker"]
        G1["Gemini"] --> G2["Gemini flash-lite"] --> GQ["Groq"] --> NV["NVIDIA NIM"]
    end
```

Request path: the browser talks to nginx, which serves the SPA and proxies `/api` to FastAPI. Every request is authenticated and rate limited, then the LangGraph router classifies it as read-only Q&A or an action. Read-only nodes cannot write. Action nodes can only stage a proposal. The write happens in a separate endpoint after a human click, with a single-use token that the operator adapter verifies.

## Eval scorecard

The golden set is in `evals/datasets/`. Offline runs need no keys (heuristic router, RRF order without rerank). Live runs use the full pipeline and a Groq then NVIDIA NIM judge (never Gemini, which generates the answers being judged).

Latest live run (final code, 65 cases, 2026-12-15, from `docs/scorecards.md`):

<!-- scorecard:start -->
| metric | live |
|---|---:|
| retrieval precision@3 | 40.0% |
| retrieval recall@3 | 98.3% |
| routing accuracy (mode + subtype) | 100.0% |
| tool-call correctness | 100.0% |
| HITL rate (no state change without approval) | 100.0% |
| evidence on every proposal | 100.0% |
| faithfulness (judge) | 97.3% |
| answer relevance (judge) | 97.2% |
| latency p50 / p95 | 5,368 ms / 21,012 ms |
| avg cost per case | $0.0005 |
| repeat-question cache hit rate (QA) | 100.0% |
<!-- scorecard:end -->

Latest offline run (65 cases, no keys, runs in CI): precision@3 36.7%, recall@3 93.3%, routing 89.2%, tool-call 95.2%, HITL 100%, evidence 100%.

Precision@3 is low by construction: most questions have one or two relevant chunks and the metric always counts three retrieved. Recall@3 is the retrieval number to watch. The offline misses are known gaps in the keyword router, kept on purpose as a baseline. The live run used free-tier keys. Gemini primary allows only 20 requests a day there, so these numbers describe the whole fallback chain, not Gemini primary alone, and latency depends heavily on which providers have quota left: an earlier run with Gemini rate-limited had a p50 of 27 s. The judge scores the 28 policy questions; 14 of its 112 verdicts were null (12 of them context precision) and are excluded from means. Dollar figures are estimates from `backend/pricing.json`.

```bash
make eval-offline   # no keys, deterministic metrics, also what CI runs
make eval           # live: real providers for the system and the judge. By hand only, never CI
make ci-eval        # fresh offline run in a temp dir, then gate against the committed baseline
```

Results are written to `evals/results/`; per-workstream history is in `docs/scorecards.md`.

## Cost per query

Every request records tokens, estimated cost, latency, cache hit, model used and failover hops. `GET /api/v1/metrics` returns a rolling window (`METRICS_WINDOW`, default 500 requests): cache hit rate, p50/p95 latency, average and total cost, token totals, LLM calls, failover hops, model mix and complexity mix. The dashboard's stats panel (`StatsPanel`) shows the same numbers.

In the latest live eval the average cost was about $0.0005 per case (175,880 input and 32,759 output tokens over 65 cases, 3.48 LLM calls per case). When Gemini was rate-limited and traffic fell through to reasoning models with longer outputs, it was $0.0014. Repeating a question with no state change was served from the semantic cache with zero new LLM calls. Prices are per-model estimates in `backend/pricing.json`, so treat them as order of magnitude.

## Design decisions

- **Intent router plus structural read-only facades.** The LangGraph router sends each message to Path A (read-only) or Path B (staging). Path A nodes get a `ReadOnlyEngineView`, Path B gets `ProposalStagingView` or `BookingStagingView`. None of them has a write method, so a prompt injection cannot cause a write. Tests assert the facades expose no mutation methods.
- **Semantic cache after the router.** It sits behind the router so an action request can never get a cached answer. Entries match only the same user and the same roster `state_version`, so a cached answer is never served after the state it described has changed.
- **Complexity router.** Simple read-only questions go to the fast model tier, harder ones to the primary. Live p95 fell from 42 s to 25 s in the run that introduced it, with no quality loss, though provider rate limits also differed between those runs.
- **Fallback chain.** Gemini, Gemini flash-lite, Groq, NVIDIA NIM. A 429 fails over immediately (retrying a quota error wastes time). Other transient errors (5xx, timeouts) retry with exponential backoff and full jitter. A per-provider circuit breaker opens after repeated failures so a dead provider is skipped, then allows one trial call after a cooldown. If everything fails the app degrades instead of erroring.
- **Operator adapter and approval tokens.** Contests, wallet, entries and lineup writes belong to an `OperatorAdapter` (a mock here). Each write needs a single-use, short-lived HMAC approval token that only the approve/confirm API handlers mint after a human click. The agent graph cannot mint one.
- **Compliance gates.** Minimum age by region and the region allow/deny lists come from `backend/compliance.json` and are checked in Python at proposal time and again at confirm time. Maya (MA, 20) is blocked from paid contests because MA requires 21.
- **Auth, rate limits, CSP.** Demo JWT login, user identity taken from the token only (any `user_id` in a body is ignored), per-user rate limits, and a strict Content-Security-Policy and other security headers. State is per user.
- **The LLM never does constraint math.** The 100-credit cap, role bounds, max 7 per team, playing-XI status, fees and balances are computed in Python and re-checked on approval. The model writes the explanation only.

## Compliance

TwelfthMan never takes payments, places entries, or submits lineups automatically. Every write needs explicit human approval: a click on **Approve swap** or **Confirm booking**, which produces the approval token the operator adapter requires. Age and region rules are enforced in code.

## Project layout

```text
backend/
  main.py, config.py, models.py   FastAPI app, settings, all Pydantic schemas
  agent_graph.py                  LangGraph router and the read-only / staging facades
  fantasy_engine.py               deterministic rules engine
  rag_pipeline.py, vector_store.py  4-stage hybrid RAG; memory or Qdrant store
  llm_factory.py, resilience.py   provider chain, retries, circuit breaker
  semantic_cache.py, complexity.py, telemetry.py, memory.py, streaming.py
  approvals.py, operator/         approval tokens, operator adapter (mock)
  data/, compliance.py, compliance.json   repositories, synthetic data, region rules
  auth.py, rate_limit.py, security_headers.py
  policies/, pricing.json, mock_data.json
  tests/, Dockerfile, requirements*.txt, .env.example
frontend/                         React + Vite + Tailwind PWA, nginx.conf, Dockerfile
evals/                            datasets, runner, judge, baseline check, results
docs/                             plan, specs, scorecards, openapi.json
docker-compose.yml, Makefile, .github/workflows/ci.yml
```

## Tests and CI

```bash
make test        # backend and evals pytest
make lint        # ruff
make typecheck   # mypy
cd frontend && npm run build && npm test
make openapi && make types   # regenerate docs/openapi.json and frontend types
```

`PY` defaults to `.venv/bin/python`; override with `make test PY=/path/to/python`. CI (`.github/workflows/ci.yml`) runs three jobs on every pull request: `python` (ruff, mypy, pytest), `frontend` (build, vitest) and `eval-offline` (`make ci-eval`, which fails if HITL drops below 100% or routing or retrieval fall below the committed baseline). Live evals are never run in CI.

## API docs

Run the backend locally and open http://127.0.0.1:8000/docs (Swagger UI, dev only; not proxied by nginx in Compose). The committed OpenAPI spec is `docs/openapi.json`; the frontend types in `frontend/src/api.generated.ts` are generated from it. Main routes under `/api/v1`: `auth/demo-login`, `state`, `chat`, `chat/stream`, `approve-swap`, `contests`, `confirm-booking`, `cancel-booking`, `webhooks/toss`, `simulate-toss`, `compliance/config`, `metrics`, `health/llm`, `reset`. `GET /health` is the liveness probe.

## License

[MIT](LICENSE)
