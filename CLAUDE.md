# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

TWELFTHMAN is a demo fantasy-cricket match-day co-pilot: a FastAPI + LangGraph backend (`backend/`) and a React + Vite + Tailwind PWA (`frontend/`): a landing page with a chat widget at `/` (`src/landing/`) and the match-day dashboard at `/dashboard`. Everything runs locally; the default vector store is in-memory and Qdrant is opt-in. All data and policies are synthetic. `PROMPT.md` is the original build spec; `docs/specs/*.md` and `docs/plan.md` describe the later workstreams (evals, cost/latency, agent depth, compliance, app readiness, production) and `docs/scorecards.md` holds eval results.

## Commands

Backend (Python 3.12 venv at `.venv`; runtime deps in `backend/requirements.txt`, dev tools pinned in `backend/requirements-dev.txt`, which includes it; the root `pyproject.toml` holds ruff/mypy/pytest config and no deps). Run from the repo root: modules import as `backend.*`.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements-dev.txt
cp backend/.env.example .env            # optional: GOOGLE_API_KEY / GROQ_API_KEY / NVIDIA_API_KEY

.venv/bin/uvicorn backend.main:app --reload --port 8000
curl http://127.0.0.1:8000/api/v1/health/llm   # shows which providers are active

make test        # pytest backend/tests evals/tests
make lint        # ruff check .
make typecheck   # mypy
make openapi     # regenerate docs/openapi.json from the app
make types       # regenerate frontend/src/api.generated.ts from docs/openapi.json
make eval-offline | make eval | make ci-eval | make calibrate   # see Evals
# Override the interpreter with: make test PY=/path/to/python
.venv/bin/pytest backend/tests/test_router.py::test_demo_chip_4_produces_proposal_without_mutating_roster -v   # one test
```

Frontend:

```bash
cd frontend && npm install
npm run dev        # http://localhost:5173, proxies /api to 127.0.0.1:8000
npm run build      # tsc -b && vite build (the type check; there is no linter)
npm test           # vitest
npm run gen:types  # openapi-typescript ../docs/openapi.json -> src/api.generated.ts
```

Docker Compose (backend image from `backend/Dockerfile` with the embedding model baked in; frontend image from `frontend/Dockerfile`, nginx serving the SPA and proxying `/api` on port 8080; Qdrant under a profile):

```bash
docker compose up --wait                                         # demo mode, http://localhost:8080, no .env needed
VECTOR_STORE=qdrant docker compose --profile qdrant up --wait    # vectors in the Qdrant service
docker compose down
```

CI (`.github/workflows/ci.yml`): `python` (ruff, mypy, pytest), `frontend` (build, vitest), `eval-offline` (`make ci-eval`). No live evals in CI.

## Architecture

Request flow: UI (via nginx in Compose) → `/api/v1/*` (`backend/main.py`: JWT auth, per-user rate limits, security headers) → `TwelfthmanAgentGraph` (`backend/agent_graph.py`) → either the RAG pipeline (`backend/rag_pipeline.py`) or the deterministic engine (`backend/fantasy_engine.py`), with every LLM call going through `LLMFactory` (`backend/llm_factory.py`). Writes go through the operator adapter (`backend/operator/`) with an approval token. All Pydantic schemas live in `backend/models.py`. `docs/openapi.json` is generated from the app; `frontend/src/types.ts` aliases the generated `api.generated.ts` plus a few hand-written SSE/UI types. After changing an API model or route, run `make openapi && make types` (`test_openapi.py` checks the committed spec is current).

### Invariants to preserve

- **Structural read-only isolation.** The router classifies into `READ_ONLY_QA` (Path A: policy RAG or player advisory) or `ACTION_PROPOSAL` (Path B: roster swap, or contest booking when the subtype is `CONTEST_BOOKING`). Path A nodes get a `ReadOnlyEngineView`; Path B gets a `ProposalStagingView` that can stage a proposal but has no `apply_roster_swap`. Only `POST /api/v1/approve-swap` calls `apply_roster_swap`. Booking works the same way: the node gets a `BookingStagingView` with no confirm, and only `POST /api/v1/confirm-booking` calls `confirm_booking`, which re-runs every eligibility check. Every booking, free or paid, needs that confirm. Do not hand the raw `FantasyEngine` to graph nodes; `test_router.py` asserts these facades expose no mutation methods.
- **Approval tokens and the operator adapter.** Contest, wallet, entry and lineup writes belong to an `OperatorAdapter` (`backend/operator/adapter.py` protocol, `mock.py` implementation, selected by `OPERATOR_ADAPTER`). Every write needs a single-use, short-lived (`APPROVAL_TOKEN_TTL_SECONDS`) HMAC token from `backend/approvals.py`. Only the approve/confirm handlers in `main.py` mint tokens, after the human click; graph nodes must never import the minting function. The adapter verifies the token before writing, and a reused, expired, tampered or wrong-action token is rejected.
- **The LLM never does constraint math.** Credit cap (100.0), role bounds (WK 1–4, BAT 3–6, AR 1–4, BOWL 3–6), max 7 per team and `CONFIRMED` status are checked in Python in `fantasy_engine.py`, and re-checked on approval. Replacements rank by `venue_avg + recent_form_avg`.
- **Compliance gates are code.** Minimum age by region and the region allow/deny lists come from `backend/compliance.json` via `backend/compliance.py`, checked at proposal time and again at confirm time. Policy docs stay the source of truth for the values.
- **Auth and per-user state.** Identity comes from the JWT subject only (`backend/auth.py`); any `user_id` in a body or query is ignored. Engine state, pending proposals and conversation memory are per user. Approve/confirm/cancel check the caller owns the proposal. `APP_ENV=prod` requires `JWT_SECRET` and forbids `CORS_ORIGINS=*`; the toss webhook is HMAC-signed (`WEBHOOK_SECRET`).
- **Semantic cache rules.** The cache (`backend/semantic_cache.py`) sits after the router and only serves Path A answers, so an action request can never get a cached answer. Entries match only the same user and the same roster `state_version`; any state change invalidates. Don't cache degraded or error answers.
- **Graceful degradation.** If every provider fails, routing falls back to `heuristic_route_intent` (defaults to `READ_ONLY_QA`), Path B still returns the deterministic proposal with templated text, and Path A returns an "AI temporarily unavailable" answer.
- **Toss events.** `/webhooks/toss` and `/simulate-toss` share one internal handler; Path B triggers only when a saved-roster player becomes `INJURED` or `NOT_IN_PLAYING_XI`.

### Module map (backend/)

- `config.py`: settings; `get_settings()` is `lru_cache`d, use `reload_settings()` after changing env in tests. All names are in `backend/.env.example`; don't add aliases.
- `resilience.py`: error classification (429 fails over immediately; 5xx/timeouts retry with exponential backoff and full jitter) and a per-provider circuit breaker.
- `telemetry.py`: per-request tokens, estimated cost (`pricing.json`), latency, cache hit, failover hops; feeds `GET /api/v1/metrics` and the frontend `StatsPanel`.
- `semantic_cache.py`, `complexity.py` (fast vs primary tier for simple questions), `memory.py` (short-term turns, optional long-term preferences), `streaming.py` (SSE for `/chat/stream`).
- `approvals.py`, `operator/`, `data/` (repository protocol + synthetic provider behind `DATA_PROVIDER`), `compliance.py`, `auth.py`, `rate_limit.py`, `security_headers.py` (CSP etc.), `embeddings.py`.
- `vector_store.py`: `VECTOR_STORE=memory` (default) or `qdrant` (needs `QDRANT_URL`; no silent fallback). Collections are named `<QDRANT_COLLECTION_PREFIX>_<purpose>` and created idempotently. Integration tests are marked `qdrant` and skip unless `QDRANT_URL` is set.

### LLM factory

Ordered chain: Gemini primary → Gemini flash-lite → Groq → NVIDIA NIM (no OpenAI provider, by design). Model IDs come from `.env` via `backend/config.py`. Providers without keys are skipped. `.with_structured_output(schema)` is bound to each model before `.with_fallbacks()`, and guardrails fail over on 429/5xx/timeouts/empty or blocked replies/validation errors. A "fast" tier is used for query decomposition, reranking and simple questions chosen by the complexity router. Every result carries `provider_used` / `fallbacks_tried`, which surface in `rag_trace` and the UI provider chip.

### RAG pipeline

Four stages over `backend/policies/*.md`: (1) chunk by `##` header with `doc_type`/`section_title`/`jurisdiction` metadata, (2) LLM query decomposition into 2–3 sub-queries (heuristic fallback), (3) Qdrant dense search (`fastembed` `BAAI/bge-small-en-v1.5`) + BM25Okapi fused by RRF `1/(60+rank)` to top 8, (4) LLM rerank to top 3, then a chain-of-verification answer with inline `[Source: section_title]` citations. Changing section headers in the policy docs changes citation text and can break retrieval tests and eval datasets.

### State and dependency injection

- Engine state is in-memory only, loaded from `backend/mock_data.json`; `POST /api/v1/reset` (or `FantasyEngine.reset_state()`) restores it. A module-level `engine` in `fantasy_engine.py` is the default.
- `get_llm_factory()`, `get_rag_pipeline()`, `get_agent_graph()` are module singletons with matching `reset_*()` helpers.
- `create_app(fantasy_engine=..., llm_factory=..., agent_graph=..., metrics_store=..., static_dir=...)` accepts injected instances. Tests never hit real providers: they build `LLMFactory(custom_providers=[ProviderSpec(..., builder=lambda m, t, r: fake)])` with a deterministic fake model, then wire `HybridRagPipeline` and `TwelfthmanAgentGraph` from it (see `_build_test_graph` in `test_router.py` and `_create_test_client` in `test_api.py`). Follow that pattern for new tests. `backend/tests/conftest.py` sets `APP_ENV=test`, a fake JWT secret and disables rate limiting for every test; `auth_util.py` and `approval_util.py` have helpers for tokens.

### Evals

`evals/` holds the golden datasets (`evals/datasets/`), runner, judge, baseline check and results (`evals/results/`). Scorecards are appended to `docs/scorecards.md`.

- `make eval-offline`: no keys; heuristic router, RRF order without rerank, deterministic metrics. Runs in CI via `make ci-eval`, which writes to a temp dir and gates against the committed baseline (HITL must stay 100%; routing and retrieval must not drop).
- `make eval`: live; real providers for the system and the judge. Run by hand only, never in CI. Free-tier quotas are small (Groq about 100 requests/day), so run it once per gate.
- The judge uses Groq then NVIDIA NIM (`EVAL_JUDGE_PROVIDERS`), never Gemini, because Gemini generates the answers being judged.
- `make calibrate` checks the judge against hand-labelled cases. When you change datasets, refresh the offline baseline in `evals/results/`.

### Frontend

`main.tsx` switches on the pathname (no router library). The dashboard has panels in `frontend/src/components/` (Match & Toss Center, Saved XI, AI Co-Pilot drawer, StatsPanel, login, age gate, compliance footer); the landing page lives in `frontend/src/landing/`. All API calls go through `frontend/src/api.ts` with a bearer token from `auth.ts`; chat streams over SSE (`sse.ts`, `useChatStream.ts`). `VITE_API_BASE_URL` overrides the base (default is same-origin: the Vite proxy in dev, nginx in Compose). Both routes share one light theme: the `tm` palette in `tailwind.config.js` and the base styles and font in `src/landing/landing.css` (this replaces the dark dashboard colors in `PROMPT.md`). The app is a PWA (`pwa.config.ts`; `npm run check:pwa`).
