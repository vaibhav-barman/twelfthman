# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

TWELFTHMAN is a demo fantasy-cricket match-day co-pilot: a FastAPI + LangGraph backend (`backend/`) and a React + Vite + Tailwind frontend (`frontend/`): a landing page with a chat widget at `/` (`src/landing/`) and the match-day dashboard at `/dashboard`. Everything runs locally with no external database. All data and policies are synthetic. `PROMPT.md` is the original build spec and is the reference for intended behavior.

## Commands

Backend (Python 3.12 venv at `.venv`, deps in `backend/requirements.txt`; the root `pyproject.toml` is a stub with no deps):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r backend/requirements.txt
cp backend/.env.example .env            # add GOOGLE_API_KEY / GROQ_API_KEY / NVIDIA_API_KEY

.venv/bin/uvicorn backend.main:app --reload --port 8000
curl http://127.0.0.1:8000/api/v1/health/llm   # shows which providers are active

.venv/bin/pytest backend/tests/ -v
.venv/bin/pytest backend/tests/test_router.py -v                      # one file
.venv/bin/pytest backend/tests/test_router.py::test_demo_chip_4_produces_proposal_without_mutating_roster -v
```

Run commands from the repo root: modules import as `backend.*`.

Frontend:

```bash
cd frontend && npm install
npm run dev      # http://localhost:5173, proxies /api to 127.0.0.1:8000
npm run build    # tsc -b && vite build (this is the type check; there is no linter)
```

Docker (one container; FastAPI serves the built SPA from `frontend/dist` on port 8000):

```bash
docker build -t twelfthman . && docker run --rm -p 8000:8000 --env-file .env twelfthman
```

## Architecture

Request flow: UI → `/api/v1/*` (`backend/main.py`) → `TwelfthmanAgentGraph` (`backend/agent_graph.py`) → either the RAG pipeline (`backend/rag_pipeline.py`) or the deterministic engine (`backend/fantasy_engine.py`), with every LLM call going through `LLMFactory` (`backend/llm_factory.py`). All Pydantic schemas (API, engine, router, RAG) live in `backend/models.py`; the schema is dumped to `docs/openapi.json` and `frontend/src/api.generated.ts` is generated from it, so after changing a model or route run `make openapi && make types` and commit both (`backend/tests/test_openapi.py` fails on a stale schema). `frontend/src/types.ts` aliases the generated types and hand-writes only SSE event payloads and UI-only shapes.

### Invariants to preserve

- **Structural read-only isolation.** The router classifies into `READ_ONLY_QA` (Path A: policy RAG or player advisory) or `ACTION_PROPOSAL` (Path B: roster swap, or contest booking when the subtype is `CONTEST_BOOKING`). Path A nodes get a `ReadOnlyEngineView`; Path B gets a `ProposalStagingView` that can stage a proposal but has no `apply_roster_swap`. Only `POST /api/v1/approve-swap` calls `apply_roster_swap`. Booking works the same way: the node gets a `BookingStagingView` with no confirm, and only `POST /api/v1/confirm-booking` calls `confirm_booking`, which re-runs every eligibility check. Every booking, free or paid, needs that confirm. Do not hand the raw `FantasyEngine` to graph nodes; `test_router.py` asserts these facades expose no mutation methods.
- **The LLM never does constraint math.** Credit cap (100.0), role bounds (WK 1–4, BAT 3–6, AR 1–4, BOWL 3–6), max 7 per team and `CONFIRMED` status are checked in Python in `fantasy_engine.py`, and re-checked on approval. Replacements rank by `venue_avg + recent_form_avg`.
- **Graceful degradation.** If every provider fails, routing falls back to `heuristic_route_intent` (defaults to `READ_ONLY_QA`), Path B still returns the deterministic proposal with templated text, and Path A returns an "AI temporarily unavailable" answer.
- **Toss events.** `/webhooks/toss` and `/simulate-toss` share one internal handler; Path B triggers only when a saved-roster player becomes `INJURED` or `NOT_IN_PLAYING_XI`.

### LLM factory

Ordered chain: Gemini primary → Gemini flash-lite → Groq → NVIDIA NIM (no OpenAI provider, by design). Model IDs come from `.env` via `backend/config.py` (`get_settings()` is `lru_cache`d; use `reload_settings()` after changing env in tests). Providers without keys are skipped. `.with_structured_output(schema)` is bound to each model before `.with_fallbacks()`, and guardrails fail over on 429/5xx/timeouts/empty or blocked replies/validation errors. A "fast" tier is used for query decomposition and reranking. Every result carries `provider_used` / `fallbacks_tried`, which surface in `rag_trace` and the UI provider chip.

### RAG pipeline

Four stages over `backend/policies/*.md`: (1) chunk by `##` header with `doc_type`/`section_title`/`jurisdiction` metadata, (2) LLM query decomposition into 2–3 sub-queries (heuristic fallback), (3) in-memory Qdrant (`fastembed` `BAAI/bge-small-en-v1.5`, downloaded on first run) + BM25Okapi fused by RRF `1/(60+rank)` to top 8, (4) LLM rerank to top 3, then a chain-of-verification answer with inline `[Source: section_title]` citations. Changing section headers in the policy docs changes citation text and can break retrieval tests.

### State and dependency injection

- Engine state is in-memory only, loaded from `backend/mock_data.json`; `POST /api/v1/reset` (or `FantasyEngine.reset_state()`) restores it. A module-level `engine` in `fantasy_engine.py` is the default.
- `get_llm_factory()`, `get_rag_pipeline()`, `get_agent_graph()` are module singletons with matching `reset_*()` helpers.
- `create_app(fantasy_engine=..., llm_factory=..., agent_graph=...)` accepts injected instances. Tests never hit real providers: they build `LLMFactory(custom_providers=[ProviderSpec(..., builder=lambda m, t, r: fake)])` with a deterministic fake model, then wire `HybridRagPipeline` and `TwelfthmanAgentGraph` from it (see `_build_test_graph` in `test_router.py` and `_create_test_client` in `test_api.py`). Follow that pattern for new tests.

### Frontend

`main.tsx` switches on the pathname (no router library). The dashboard has three panels (Match & Toss Center, Saved XI, AI Co-Pilot drawer) in `frontend/src/components/`; the landing page lives in `frontend/src/landing/`. All API calls go through `frontend/src/api.ts`; `VITE_API_BASE_URL` overrides the base (default is same-origin, relying on the Vite proxy in dev or FastAPI serving the SPA in Docker). Both routes share one light theme: the `tm` palette in `tailwind.config.js` and the base styles and font in `src/landing/landing.css` (this replaces the dark dashboard colors in `PROMPT.md`).
