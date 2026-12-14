# Production polish (WS6)

Scope: lint and type gates, Qdrant as a real service behind a flag, Docker Compose, CI, README. No behaviour changes to the agent. Memory stays the default vector store everywhere.

## Settings (task 6.0)

| Env | Field | Default | Notes |
|---|---|---|---|
| `VECTOR_STORE` | `vector_store` | `memory` | `memory` or `qdrant` |
| `QDRANT_URL` | `qdrant_url` | none | Required when `VECTOR_STORE=qdrant` (validated at load) |
| `QDRANT_API_KEY` | `qdrant_api_key` | none | `SecretStr`; never logged |
| `QDRANT_COLLECTION_PREFIX` | `qdrant_collection_prefix` | `twelfthman` | Collections are `<prefix>_<purpose>` |

Dev tools live in `backend/requirements-dev.txt` (`-r requirements.txt`, `ruff==0.17.7`, `mypy==2.4.1`). Runtime image installs only `requirements.txt`.

## 6.1 Ruff + mypy

Goals
- `pyproject.toml` holds config. Ruff: rules `E,F,I,B,UP`, line length matching the current code (measure the longest conventional line; expected 100), target `py312`. Mypy: `files = backend, evals`, `python_version = 3.12`, gradual strictness (`warn_unused_ignores`, `warn_redundant_casts`, `no_implicit_optional`, check untyped defs), `ignore_missing_imports = true` for SDKs without stubs (rank_bm25, fastembed, langchain provider packages as needed).
- `make lint` (`ruff check` plus `ruff format --check` only if the repo opts in; default is check only) and `make typecheck` (`mypy`).
- Add `lint` and `typecheck` to `.PHONY`.

Non-goals: strict mode, reformatting the whole tree, behaviour changes. Fixes are mechanical (imports, unused names, annotations, `from __future__` cleanups). Use targeted `# type: ignore[code]` or per-module overrides rather than refactors.

Verification: `make lint` and `make typecheck` exit 0; `make test` unchanged and green; diff review shows no logic changes.

## 6.2 Qdrant as a service behind the flag

Design
- New `backend/vector_store.py` with `make_qdrant_client(settings) -> QdrantClient`:
  - `memory`: `QdrantClient(location=":memory:")`.
  - `qdrant`: `QdrantClient(url=settings.qdrant_url, api_key=<secret value or None>)`.
- Verified against installed `qdrant-client` 1.20.1: `__init__(location=None, url=None, ..., api_key=None, ...)`. `":memory:"` (via `location`) selects the in-process `QdrantLocal`; otherwise `QdrantRemote` is built, and a non-None `location` is treated as the URL when `url` is None. Prefer `url=` for remote to be explicit.
- `collection_name(settings, purpose)` returns `f"{prefix}_{purpose}"` (RAG purpose: `policies`).
- `ensure_collection(client, name, size, distance)` is idempotent: create only if `client.collection_exists(name)` is false; with a persistent service, re-upsert uses stable point ids so restarts do not duplicate points.
- `HybridRagPipeline` takes an optional `qdrant_client` argument (tests inject a double), otherwise uses the factory. The semantic cache may optionally use the same factory behind the flag; its in-process LRU remains the default and the only tested-by-default path.
- Settings are read once at construction. Remote failures at startup raise a clear error; no silent fallback to memory.

Non-goals: multi-tenant collections, payload indexes, sparse vectors in Qdrant (BM25 stays in process), migrations.

Verification
- Unit tests: factory returns local client for `memory`; for `qdrant` a patched `QdrantClient` receives `url` and the unwrapped key; collection names are prefixed; `ensure_collection` twice is a no-op.
- Pipeline retrieval with `memory` is unchanged (existing RAG tests green).
- Qdrant path against a test double.
- Integration test marked `@pytest.mark.qdrant`, skipped unless `QDRANT_URL` is set; register the marker in `pyproject.toml`.

## 6.3 Docker Compose

Design
- `backend/Dockerfile` (moved from root `Dockerfile`): installs `requirements.txt`, then bakes the embedding model at build time with `python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/opt/fastembed')"` and sets `FASTEMBED_CACHE_PATH=/opt/fastembed` so runtime never downloads. Runs as non-root. No `.env` copied.
- `frontend/Dockerfile`: `node` stage runs `npm ci && npm run build`; `nginx` stage serves `dist` with SPA fallback.
- `frontend/nginx.conf`: `/api/` and `/health`, `/webhooks/` proxied to `backend:8000`; for `/api/v1/chat/stream` set `proxy_buffering off`, `proxy_cache off`, `proxy_http_version 1.1`, `Connection ""`, `proxy_read_timeout 300s`, `X-Accel-Buffering no`.
- `docker-compose.yml`: services `backend`, `frontend`, `qdrant` (profile `qdrant`, image pinned, volume for storage). `env_file: .env` with `required: false` so a clean checkout starts keyless; compose-level overrides set `VECTOR_STORE=qdrant` and `QDRANT_URL=http://qdrant:6333` only under the profile (via a profile-specific override env, documented in README).
- Healthchecks: backend `GET /health` (python urllib, no curl dependency), frontend `wget -qO- http://127.0.0.1/` , qdrant `GET /readyz` or TCP probe (image has no curl; use bash `/dev/tcp`). `depends_on: condition: service_healthy`.
- `.dockerignore`: `.env`, `.env.*` (keep `.env.example`), `.venv`, `node_modules`, `evals/results`, `.git`, `__pycache__`, `frontend/dist`.

Target: with images prebuilt, `docker compose up --wait` is healthy in under 2 minutes; same with `--profile qdrant`.

Verification: `docker compose config` validates; `docker compose up --wait` exits 0; `curl localhost/api/v1/health/llm` through nginx; SSE stream arrives incrementally through nginx; `docker history`/`docker run --rm image env` show no secrets; `.env` absent from image filesystem.

## 6.4 GitHub Actions

Design: `.github/workflows/ci.yml`, triggers `pull_request` and `push` to `main`. `permissions: contents: read`. No secrets, no API keys.
- `python`: `astral-sh/setup-uv` with cache, `uv venv`, install `backend/requirements-dev.txt`, `ruff check`, `mypy`, `pytest backend/tests evals/tests -q`. Cache the fastembed model dir.
- `frontend`: Node 22, `npm ci`, `npm run build`, `npm test`.
- `eval-offline`: runs `make eval-offline`, then `python -m evals.check_baseline`.
- `evals/check_baseline.py`: loads the latest committed offline result from `evals/results/` and the fresh run; exits non-zero if HITL pass rate < 100%, or routing accuracy or retrieval metric (recall/MRR as reported by the scorecard) is below the committed baseline minus a small epsilon (1e-9). Pure function `compare(baseline, current) -> list[str]` for tests; tests in `evals/tests/`. Fresh run output must not overwrite the committed baseline file used for comparison (write to a temp dir or compare before overwrite).
- No live evals in CI, ever.

Verification: baseline checker unit-tested (pass, HITL drop, routing drop, retrieval drop, missing baseline); workflow green on the PR; a deliberately broken branch fails the eval job.

## 6.5 README rewrite and CLAUDE.md update

README content
- Mermaid architecture diagram (UI, nginx, FastAPI, router, Path A RAG / Path B engine, operator adapter, LLM chain, vector store).
- Eval scorecard table copied from `docs/scorecards.md` (live baseline) with the date.
- Cost per query: from `/api/v1/metrics` and eval runs (mean, p95, cache hit rate, tier mix).
- Demo GIF placeholder (`docs/demo.gif`, owner records it).
- Design decisions: intent router and structural read-only isolation; semantic cache (scoped by user and roster state); complexity router (fast vs primary tier); fallback chain with retries and circuit breaker; operator adapter and single-use approval tokens; compliance gates.
- Quick start with Compose (`docker compose up --wait`, `--profile qdrant`) and local dev.
- Every command in the README is executed once before merge.

CLAUDE.md: update commands (lint, typecheck, compose), architecture (vector store flag, auth, rate limits, adapter, tokens, metrics), settings list pointers.

## Decisions later tasks must follow

- Config names are fixed as in the settings table; do not add aliases.
- Dev tool versions are pinned in `backend/requirements-dev.txt`; CI installs that file.
- Memory is the default in every environment; Qdrant is opt-in and has no silent fallback.
- Collection name format `<prefix>_<purpose>`.
- Marker name `qdrant`; integration tests skip unless `QDRANT_URL` is set.
- 6.1 runs alone and changes no behaviour.
