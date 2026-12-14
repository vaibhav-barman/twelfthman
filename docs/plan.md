# TwelfthMan delivery plan

## How to read this

- Each workstream (WS) is one branch (`ws0-hotfix`, `ws1-evals`, …) and one PR to `main`. Workstreams run strictly in order; WS0 runs alone first.
- Every workstream starts with **X.0 Spec + scaffold** (sequential): it writes `docs/specs/<name>.md` and makes *all* edits to shared hot files that the workstream needs (`backend/models.py`, `backend/config.py`, `backend/.env.example`, `backend/requirements.txt`, `frontend/src/types.ts`, `frontend/package.json`). Later tasks then avoid those files, which is what makes them parallel-safe.
- Every workstream ends with **X.gate** (sequential): `make test`, `npm run build`, `npm test` (from WS2), `make eval-offline`, `make eval` (live, run by hand), append the before/after scorecard to `docs/scorecards.md`, open the PR.
- **Parallel = yes** only when the task's file list has no overlap with the tasks named. Parallel tasks each run in their own git worktree off the workstream branch and merge back in ID order.
- Each task is TDD: failing tests first, then the implementation. Library APIs (LangGraph, FastAPI, Qdrant, Gemini/LangChain, SlowAPI, vite-plugin-pwa) are checked against current docs (Context7) before use.
- New dependencies are listed in the X.0 task that adds them, with the reason.

Shared hot files and which tasks may touch them: `agent_graph.py`, `main.py`, `fantasy_engine.py`, `llm_factory.py` are the usual collision points; tasks touching the same one are always sequential.

---

## WS0 — Hotfix (branch `ws0-hotfix`, alone, first)

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 0.0 | Spec | `docs/specs/hotfix.md` | — | Spec lists the two reproduced bugs with repro steps | No (first) |
| 0.1 | Block path traversal in SPA fallback: resolve the candidate path and require it to stay inside `dist`; make the static dir injectable in `create_app(static_dir=...)` for tests | `backend/main.py`, `backend/tests/test_security.py` (new) | 0.0 | `test_spa_rejects_encoded_traversal` (`/..%2F..%2F.env`, `/..%2F..%2Fbackend%2Fconfig.py` → index.html, never file bytes); `test_spa_serves_real_assets` | Yes, with 0.2–0.4 |
| 0.2 | Make the LLM timeout real: replace the per-call `with ThreadPoolExecutor()` (blocks on exit) with a shared executor and non-blocking abandon of the hung future; pass a client timeout to ChatNVIDIA if the SDK supports it | `backend/llm_factory.py`, `backend/tests/test_llm_fallback.py` | 0.0 | `test_hung_provider_fails_over_within_timeout`: fake provider sleeps 5s, timeout 1.0s (factory minimum; wait limit 2.5s), secondary answers, elapsed < 4.0s | Yes, with 0.1, 0.3, 0.4 |
| 0.3 | Stop re-embedding policies per test: new `backend/embeddings.py` with a cached `get_embedder()` and cached chunk embeddings keyed by (model, content hash); `HybridRagPipeline` uses it | `backend/embeddings.py` (new), `backend/rag_pipeline.py`, `backend/tests/test_rag_pipeline.py` | 0.0 | `test_second_pipeline_reuses_cached_embeddings` (embed called once for chunks); full suite < 30s (was 100s) | Yes, with 0.1, 0.2, 0.4 |
| 0.4 | Remove dead scaffold: delete `src/twelfthman/`, drop the `[project.scripts]` stub and fix metadata in `pyproject.toml` | `pyproject.toml`, `src/` | 0.0 | `pytest` still green; `git grep "twelfthman:main"` returns nothing | Yes, with 0.1–0.3 |
| 0.gate | Gate (no evals exist yet: tests + build only) | — | 0.1–0.4 | 147+ tests green, `npm run build` green, PR opened | No |

---

## WS1 — Evals (branch `ws1-evals`)

Design: two modes. **Offline** (no API keys, used by CI later): heuristic router, heuristic query decomposition, RRF order without LLM rerank, deterministic metrics only. **Live** (`make eval`, by hand): full pipeline plus the judge. Judge runs on Groq, then NIM; Gemini is excluded by construction because the generator is Gemini.

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 1.0 | Spec + scaffold: case schemas (`QACase`, `ActionCase`, `CalibrationCase`, `JudgeVerdict`, `EvalResult`), judge settings (`EVAL_JUDGE_PROVIDERS=groq,nvidia_nim`, `EVAL_JUDGE_MODEL`), `LLMFactory(provider_names=[...])` filter, `Makefile` (`test`, `eval`, `eval-offline`), package skeleton | `docs/specs/evals.md`, `evals/__init__.py`, `evals/schema.py`, `evals/tests/__init__.py`, `backend/config.py`, `backend/.env.example`, `backend/llm_factory.py`, `backend/tests/test_llm_fallback.py`, `Makefile` | WS0 | `test_provider_filter_excludes_gemini`; `make test` runs `backend/tests` + `evals/tests` | No |
| 1.1 | Q&A golden set, 40 cases: 25 policy RAG (each labelled with `expected_chunk_ids`, `reference_answer`, `must_include` facts), 8 player advisory, 4 contest listing, 3 "question about swapping" traps that must stay read-only | `evals/datasets/qa.jsonl`, `evals/tests/test_qa_dataset.py` | 1.0 | Test validates schema, unique ids, count = 40, every `expected_chunk_id` exists in `load_and_chunk_policies()` | Yes, with 1.2, 1.3, 1.5 |
| 1.2 | Action golden set, 15 cases: 10 swap (setup events such as toss injuries, message, expected out/in player ids or expected refusal), 5 booking (expected contest id or refusal code) | `evals/datasets/actions.jsonl`, `evals/tests/test_action_dataset.py` | 1.0 | Test validates schema, count = 15, every player/contest id exists in `mock_data.json`, expected swaps are legal per `FantasyEngine._evaluate_swap_constraints` | Yes, with 1.1, 1.3, 1.5 |
| 1.3 | Judge: versioned prompts for faithfulness, answer relevance, context precision and context recall (LLM variants), structured `JudgeVerdict` via the filtered factory; prompt version and judge model recorded per verdict | `evals/judge.py`, `evals/prompts/judge_v1.md`, `evals/tests/test_judge.py` | 1.0 | Fake-provider tests: verdict parsed and bounded 0–1; prompt version in output; factory never contains a Gemini provider; judge failure gives `null` score, not a crash | Yes, with 1.1, 1.2, 1.5 |
| 1.4 | Calibration: I draft 10 cases (answer + context + proposed labels), **you confirm or correct the labels**; `evals/calibrate.py` reports judge-vs-human agreement and mean absolute error | `evals/datasets/judge_calibration.jsonl`, `evals/calibrate.py`, `evals/tests/test_calibrate.py` | 1.3 | Agreement math tested with a fake judge; labels signed off by you (noted in the file header) | Yes, with 1.5 |
| 1.5 | Metrics as pure functions: retrieval precision@3/recall@3 against labelled chunks, routing accuracy (mode + subtype), tool-call correctness (right node, right out/in or contest), HITL rate, latency p50/p95 | `evals/metrics.py`, `evals/tests/test_metrics.py` | 1.0 | Table-driven unit tests per metric, including empty and edge cases | Yes, with 1.1–1.4 |
| 1.6 | Runner + scorecard: fresh `FantasyEngine` per case; snapshot roster, wallet, entries before and after each chat and assert unchanged; any proposal must be `PENDING`. Writes `evals/results/<timestamp>.json`, prints the scorecard, `--compare <file>` prints the diff, exits non-zero if HITL < 100% | `evals/run.py`, `evals/scorecard.py`, `evals/tests/test_run.py` | 1.1, 1.2, 1.3, 1.5 | Offline run over a 3-case fixture writes valid JSON; an injected state mutation makes the run exit 1; `--compare` output tested | No |
| 1.gate | Baseline: `make eval-offline` and `make eval` (live), commit both result files as baselines, start `docs/scorecards.md`, report the judge-calibration agreement | `evals/results/`, `docs/scorecards.md` | 1.4, 1.6 | Both runs complete; HITL = 100%; PR opened with the baseline scorecard | No |

---

## WS2 — Cost & latency (branch `ws2-cost-latency`)

Design: the semantic cache is checked **after** the intent router and only for read-only paths, so an action request can never be served a cached answer and approval is never skipped. Cache keys include `user_id` and the engine's `state_version`; any toss, playing-XI, injury, swap or booking change bumps the version and invalidates.

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 2.0 | Spec + scaffold: settings (`SEMANTIC_CACHE_ENABLED`, `SEMANTIC_CACHE_THRESHOLD=0.92`, `SEMANTIC_CACHE_MAX_ENTRIES`, `COMPLEXITY_ROUTER_ENABLED`), schemas (`QueryComplexity`, `RequestTelemetry`, `MetricsResponse`, telemetry fields on `RagTrace`), TS mirrors, `backend/pricing.json` (per-model $ per 1M tokens, marked as estimates). **New dev deps:** `vitest`, `@testing-library/react`, `jsdom` (there is no frontend test runner today; the stats panel and later UI work need one) | `docs/specs/cost-latency.md`, `backend/config.py`, `backend/.env.example`, `backend/models.py`, `backend/pricing.json`, `frontend/src/types.ts`, `frontend/package.json`, `frontend/vite.config.ts` | WS1 | `npm test` runs (one smoke test); backend tests green | No |
| 2.1 | `state_version` on the engine, bumped by toss updates, swaps, booking confirms and reset | `backend/fantasy_engine.py`, `backend/tests/test_fantasy_engine.py` | 2.0 | `test_state_version_bumps_on_every_write` and is unchanged by reads and staging | Yes, with 2.2–2.4, 2.6 |
| 2.2 | Semantic cache (in-memory, cosine over `get_embedder()` vectors from 0.3, LRU bound) | `backend/semantic_cache.py`, `backend/tests/test_semantic_cache.py` | 2.0 | Tests: hit above threshold; miss below; threshold read from settings (both values tested); miss after `state_version` changes; different user misses; action results rejected by `put` | Yes, with 2.1, 2.3, 2.4, 2.6 |
| 2.3 | Complexity router: heuristics (clause count, conjunctions, comparisons, "should I/why/compare", length) give SIMPLE / COMPLEX / UNSURE; UNSURE asks the fast tier for `QueryComplexity`; any failure means COMPLEX (quality first). SIMPLE → fast tier (Flash Lite/Groq), COMPLEX → primary (Gemini Hydrogen) | `backend/complexity.py`, `backend/tests/test_complexity.py` | 2.0 | 20 labelled queries for the heuristic; fake LLM resolves UNSURE; provider outage gives COMPLEX | Yes, with 2.1, 2.2, 2.4, 2.6 |
| 2.4 | Telemetry: per-call tokens (from `usage_metadata`; structured calls bound with raw output kept, per current LangChain docs), latency, model, cost from `pricing.json`; request-scoped collector (contextvar); ring-buffer aggregates (p50/p95, cache hit rate, cost per query, per-model counts); one JSON log line per request | `backend/telemetry.py`, `backend/llm_factory.py`, `backend/tests/test_telemetry.py` | 2.0 | Fake model with `usage_metadata` gives correct token sums and cost; aggregates over a known sample; failover hops counted | Yes, with 2.1–2.3, 2.6 |
| 2.5 | Wire-up: router → cache lookup on Path A → complexity tier for Path A generation → telemetry into `rag_trace`; `GET /api/v1/metrics` | `backend/agent_graph.py`, `backend/rag_pipeline.py`, `backend/main.py`, `backend/tests/test_api.py` | 2.1–2.4 | API tests: repeated question gives `cache_hit=true` with zero new LLM calls; toss between the two gives a miss; swap command never cached; `/metrics` returns aggregates; all WS1 router tests still green | No |
| 2.6 | Stats panel: compact on desktop, collapsible on mobile; shows requests, cache hit rate, p50/p95 latency, cost per query, model mix | `frontend/src/components/StatsPanel.tsx`, `frontend/src/components/StatsPanel.test.tsx`, `frontend/src/api.ts`, `frontend/src/App.tsx` | 2.0 | Vitest: renders a `MetricsResponse` fixture, handles an empty one; `npm run build` green | Yes, with 2.1–2.4 |
| 2.gate | Runner records cost, tokens, cache hits and latency per case and adds a repeat pass to measure hit rate; live + offline evals; scorecard diff | `evals/run.py`, `evals/scorecard.py`, `docs/scorecards.md` | 2.5, 2.6 | No quality regression vs WS1 baseline; cost and latency columns populated | No |

---

## WS3 — Agent depth (branch `ws3-agent-depth`)

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 3.0 | Spec + scaffold: settings (retry count, backoff base, breaker threshold and cooldown), schemas (`SwapRationale` with `cited_chunk_ids`, `SwapProposal.evidence`, `CaptainPick`, `IntentSubtype.CAPTAIN_PICK`, `StreamEvent`, `ChatRequest.session_id`, `ProviderHealthItem.breaker_state`), TS mirrors | `docs/specs/agent-depth.md`, `backend/config.py`, `backend/.env.example`, `backend/models.py`, `frontend/src/types.ts` | WS2 | Backend and frontend build green | No |
| 3.1 | Resilience: per-provider circuit breaker (closed/open/half-open, injectable clock), retries with exponential backoff and jitter for retryable errors only (429, 5xx, timeout; validation errors fail over at once), JSON log line per hop; breaker state in `/health/llm` | `backend/resilience.py`, `backend/llm_factory.py`, `backend/tests/test_resilience.py`, `backend/tests/test_llm_fallback.py` | 3.0 | Breaker opens after N failures, skips the provider without calling it, half-opens after cooldown; backoff delays asserted with a fake sleep; validation error is not retried | Yes, with 3.2, 3.6b |
| 3.2 | Evidence-backed swaps: the proposal node retrieves policy chunks (swap and lock rules, captain rules) via `HybridRagPipeline.hybrid_search_rrf`, adds the player-stats citation, asks for a structured `SwapRationale`; cited ids not in the retrieved set are dropped; invented numbers fall back to the template (generalize `_is_safe_booking_summary` into a shared number guard) | `backend/agent_graph.py`, `backend/fantasy_engine.py`, `backend/tests/test_router.py` | 3.0 | Proposal carries ≥ 1 policy chunk plus the stats citation; fabricated chunk id dropped; fabricated number gives the template; LLM outage still yields a proposal with evidence | Yes, with 3.1, 3.6b |
| 3.3 | Captain picks (read-only advice): the engine ranks the top 5 candidates deterministically from the saved XI; the LLM returns `CaptainPick` constrained to those ids; picks outside the set are rejected. Setting C/VC remains a human-approved write (through the operator adapter in WS4) | `backend/fantasy_engine.py`, `backend/agent_graph.py`, `backend/tests/test_captain.py` | 3.2 | Ranking deterministic; out-of-set pick rejected; captain ≠ vice-captain; no state change | No (shares files with 3.2) |
| 3.4 | Conversation memory: LangGraph checkpointer keyed by `session_id`; last N turns passed to the router and Path A generation so follow-ups resolve ("what about Texas?"). Optional long-term preferences (favourite team, risk appetite) behind a flag, in-memory | `backend/agent_graph.py`, `backend/memory.py`, `backend/main.py`, `backend/tests/test_memory.py` | 3.3 | Follow-up prompt contains prior turn; sessions isolated; history capped at N; no session id still works | No |
| 3.5 | SSE streaming: `POST /api/v1/chat/stream` emits `step` events (routing, retrieving, reranking, ranking players, generating), then `final` (same body as `/chat`) or `error` | `backend/streaming.py`, `backend/agent_graph.py`, `backend/main.py`, `backend/tests/test_streaming.py` | 3.4 | Event order asserted; `final` equals the `/chat` response for the same input; error event on exception; proposals still `PENDING` | No |
| 3.6a | Frontend stream client: POST + `ReadableStream` SSE parser, `useChatStream` hook, `session_id` in `sessionStorage` | `frontend/src/api.ts`, `frontend/src/useChatStream.ts`, `frontend/src/useChatStream.test.ts` | 3.5 | Vitest parses a recorded event stream, including split chunks and an error event | No |
| 3.6b | Swap card shows reasoning, key factors and evidence citations before the Approve button; captain-pick card | `frontend/src/components/SwapProposalCard.tsx`, `frontend/src/components/CaptainPickCard.tsx`, their `.test.tsx` files | 3.0 | Vitest: evidence list renders; Approve is present only with a pending proposal | Yes, with 3.1, 3.2 |
| 3.6c | Use the stream in both chats with a live step indicator | `frontend/src/landing/ChatWidget.tsx`, `frontend/src/components/CopilotDrawer.tsx`, `frontend/src/App.tsx` | 3.6a, 3.6b | `npm run build` + vitest green; manual check in the browser | No |
| 3.gate | Add 5 multi-turn cases and an "evidence present on every proposal = 100%" metric; evals; scorecard diff | `evals/datasets/multiturn.jsonl`, `evals/metrics.py`, `evals/run.py`, `docs/scorecards.md` | 3.6c | HITL 100%, evidence 100%, no regression | No |

---

## WS4 — Compliance by design (branch `ws4-compliance`)

Design: TwelfthMan never holds money or writes entries itself. Contests, wallet, entries and lineup writes move behind an `OperatorAdapter` (mock implementation here). The adapter's write methods require an `ApprovalToken` that only the confirm/approve API handlers can mint, so a graph node cannot write even if it obtains the adapter.

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 4.0 | Spec + scaffold: settings (`DATA_PROVIDER=synthetic`, `OPERATOR_ADAPTER=mock`, path to `backend/compliance.json` holding age gates by region, allow/deny lists and help links, all marked synthetic), schemas (`ComplianceConfigResponse`, DOB/age on `UserProfile`, `ApprovalToken`), TS mirrors | `docs/specs/compliance.md`, `backend/config.py`, `backend/.env.example`, `backend/models.py`, `backend/compliance.json`, `backend/mock_data.json`, `frontend/src/types.ts` | WS3 | Builds green; mock data validates | No |
| 4.1 | Data layer: `MatchDataRepository`, `UserRepository`, `RosterRepository` protocols plus a synthetic JSON implementation; `FantasyEngine` takes repositories via its constructor. Pure refactor | `backend/data/__init__.py`, `backend/data/repository.py`, `backend/data/synthetic.py`, `backend/fantasy_engine.py`, `backend/tests/test_repository_contract.py` | 4.0 | Contract tests parametrized over implementations; every existing test passes unchanged | Yes, with 4.4 |
| 4.2 | Operator adapter: `OperatorAdapter` protocol and `MockOperator` (contests, wallet, entries, lineup writes moved out of the engine); `backend/approvals.py` mints tokens; booking confirm and swap approve go engine re-check → adapter with token; UI copy says the entry is sent to the operator | `backend/operator/__init__.py`, `backend/operator/adapter.py`, `backend/operator/mock.py`, `backend/approvals.py`, `backend/fantasy_engine.py`, `backend/agent_graph.py`, `backend/main.py`, `backend/tests/test_operator_adapter.py`, `backend/tests/test_router.py` | 4.1 | Write without a token raises; source scan proves only `main.py` mints tokens (extends `test_only_the_api_layer_calls_confirm_booking`); existing booking and swap lifecycle tests green | No |
| 4.3 | Compliance gates: age gate per region and allow/deny lists from config replace the hard-coded `RESTRICTED_STATES`; `GET /api/v1/compliance/config` | `backend/compliance.py`, `backend/fantasy_engine.py`, `backend/main.py`, `backend/tests/test_compliance.py` | 4.2 | Underage user blocked in a 21+ region and allowed in an 18+ region; denylist blocks; allowlist mode blocks unlisted regions; config endpoint shape | No |
| 4.4 | UI: "advice only, not affiliated with any fantasy operator" disclaimer, responsible-gaming footer with help links and age notice, self-attested age gate modal (backend still enforces) | `frontend/src/components/ComplianceFooter.tsx`, `frontend/src/components/AgeGate.tsx`, their tests, `frontend/src/landing/LandingPage.tsx`, `frontend/src/App.tsx`, `frontend/src/api.ts` | 4.0 | Vitest: disclaimer and links render from a config fixture; gate blocks until attested | Yes, with 4.1 |
| 4.gate | Add compliance cases (restricted region, underage) to the action set; evals; scorecard diff | `evals/datasets/actions.jsonl`, `docs/scorecards.md` | 4.3, 4.4 | HITL 100%, compliance cases correct, no regression | No |

---

## WS5 — App and website readiness (branch `ws5-app-readiness`)

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 5.0 | Spec + scaffold. **New deps:** `pyjwt` (JWT), `slowapi` (rate limiting, as specified), `vite-plugin-pwa` (manifest and service worker), `openapi-typescript` (generate TS types from OpenAPI so `types.ts` stops being hand-synced). Settings: `JWT_SECRET` (required outside dev), `JWT_TTL`, `WEBHOOK_SECRET`, rate limits, strict `CORS_ORIGINS` | `docs/specs/app-readiness.md`, `backend/requirements.txt`, `backend/config.py`, `backend/.env.example`, `frontend/package.json` | WS4 | Install + builds green | No |
| 5.1 | Auth: demo login issues a JWT for a synthetic user; `current_user` dependency; `user_id` comes from the token, not the body; per-user state through the WS4 repositories (two demo users); HMAC signature on `/webhooks/toss`; `/reset` admin-only | `backend/auth.py`, `backend/main.py`, `backend/models.py`, `backend/data/synthetic.py`, `backend/tests/test_auth.py`, existing API tests updated | 5.0 | 401 without or with expired token; user A cannot approve user B's proposal; bad webhook signature gives 401 | Yes, with 5.5, 5.6 |
| 5.2 | Rate limits and validation: SlowAPI per user on chat, stream and login; bounded lengths and id patterns on every request model | `backend/rate_limit.py`, `backend/main.py`, `backend/models.py`, `backend/tests/test_rate_limit.py` | 5.1 | Limit exceeded gives 429 with `Retry-After`; oversized fields give 422 | No |
| 5.3 | CORS and security headers: explicit origins, methods and headers; startup fails on wildcard outside dev | `backend/main.py`, `backend/tests/test_security.py` | 5.2 | Disallowed origin gets no CORS headers; wildcard in prod refuses to start | No |
| 5.4 | OpenAPI: tags, operation ids, a shared `ErrorResponse`, documented 4xx; `make openapi` writes `docs/openapi.json`; frontend types generated from it | `backend/main.py`, `backend/models.py`, `docs/openapi.json`, `Makefile`, `frontend/src/api.generated.ts`, `frontend/src/types.ts` | 5.3 | `test_openapi.py`: every route has a tag, an operation id and its 4xx responses; committed spec matches the app (fails when stale) | No |
| 5.5 | Mobile-first UI: dashboard becomes tabs below `md`, chat drawer becomes a bottom sheet, chat widget full-screen on phones, ≥ 44px tap targets, safe-area insets | `frontend/src/components/*.tsx` (layout only), `frontend/src/landing/LandingPage.tsx`, `frontend/src/landing/ChatWidget.tsx`, `frontend/src/landing/landing.css`, `frontend/tailwind.config.js` | 5.0 | Vitest snapshot per breakpoint for the layout shell; manual screenshots at 375, 768 and 1280px attached to the PR | Yes, with 5.1, 5.6 |
| 5.6 | PWA: manifest, icons, service worker caching the app shell only (never API calls), install prompt | `frontend/vite.config.ts`, `frontend/index.html`, `frontend/public/` | 5.0 | Build emits the manifest and service worker; Lighthouse installability check passes manually | Yes, with 5.1, 5.5 |
| 5.7 | Frontend auth: bearer token in `api.ts`, demo login screen, 401 sends the user to login | `frontend/src/api.ts`, `frontend/src/auth.ts`, `frontend/src/main.tsx`, tests | 5.4, 5.5 | Vitest: token attached; 401 clears the session | No |
| 5.gate | Evals run with auth; scorecard diff | `evals/run.py`, `docs/scorecards.md` | 5.6, 5.7 | No regression | No |

---

## WS6 — Production polish (branch `ws6-production`)

| ID | Task | Files | Depends on | Done when | Parallel |
|---|---|---|---|---|---|
| 6.0 | Spec + scaffold: `VECTOR_STORE=memory\|qdrant`, `QDRANT_URL`. **New dev deps:** `ruff`, `mypy` (lint and type-check for CI) | `docs/specs/production.md`, `backend/config.py`, `backend/.env.example`, `backend/requirements-dev.txt` | WS5 | Installs | No |
| 6.1 | Ruff + mypy config and fixes. Touches most Python files, so it runs alone | `pyproject.toml`, `backend/**/*.py`, `evals/**/*.py`, `Makefile` | 6.0 | `make lint` and `make typecheck` clean; tests green | No (alone) |
| 6.2 | Qdrant as a service behind the flag (memory stays default) | `backend/rag_pipeline.py`, `backend/semantic_cache.py`, `backend/tests/test_vector_store.py` | 6.1 | Memory path tested; Qdrant path tested against a test double, plus an integration test marked to run only when `QDRANT_URL` is set | Yes, with 6.3 |
| 6.3 | Docker Compose: backend image (embedding model baked in), frontend served by nginx with `/api` proxied, Qdrant under a compose profile, healthchecks | `docker-compose.yml`, `Dockerfile` → `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.dockerignore` | 6.1 | `docker compose up --wait` healthy in < 2 min with images built; the same with `--profile qdrant` | Yes, with 6.2 |
| 6.4 | GitHub Actions: ruff, mypy, pytest, `npm run build`, `npm test`, `make eval-offline` (no keys; fails if HITL < 100% or routing/retrieval drop below the committed baseline). No live evals in CI | `.github/workflows/ci.yml` | 6.2, 6.3 | Workflow green on the PR | No |
| 6.5 | README rewrite: Mermaid architecture, eval scorecard table, cost per query from `/metrics` and eval runs, demo GIF placeholder, "Design decisions" (router, cache, fallback chain, operator adapter, approval tokens), compose quick start; update `CLAUDE.md` to the new architecture | `README.md`, `CLAUDE.md` | 6.4 | Every command in the README run once and works | No |
| 6.gate | Final live eval + full scorecard; timed cold `docker compose up` | `docs/scorecards.md` | 6.5 | All tests green, no eval regression, demo up in < 2 min | No |

---

## Rough effort

WS0 0.5d · WS1 2.5–3d · WS2 2–3d · WS3 4–5d · WS4 2d · WS5 3–4d · WS6 2–3d. Total about 16–20 focused days. Your time is needed for: 1.4 label sign-off, each PR review, and recording the demo GIF.
