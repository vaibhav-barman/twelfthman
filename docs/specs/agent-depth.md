# Agent depth (WS3) spec

Contract for tasks 3.1 to 3.6. Task 3.0 (this scaffold) adds settings, schemas and TS mirrors only; no behaviour changes. Every new model field has a default, so existing payloads stay valid.

## Shared rules

- The LLM never does constraint math or picks ids outside engine-supplied sets. Python validates every LLM output.
- Read-only isolation is unchanged: Path A gets `ReadOnlyEngineView`, Path B `ProposalStagingView`/`BookingStagingView`. Captain picks are Path A (`READ_ONLY_QA`, subtype `CAPTAIN_PICK`) and mutate nothing.
- Graceful degradation: with every provider down, each feature falls back to deterministic output.
- Tests use the fake-provider pattern (`LLMFactory(custom_providers=[ProviderSpec(...)])`); never real providers.

## Settings (`backend/config.py`, documented in `backend/.env.example`)

| setting | alias | default | constraint |
|---|---|---|---|
| `llm_retry_attempts` | `LLM_RETRY_ATTEMPTS` | 2 | >=1; total tries per provider |
| `llm_backoff_base_seconds` | `LLM_BACKOFF_BASE_SECONDS` | 0.5 | >=0 |
| `llm_backoff_max_seconds` | `LLM_BACKOFF_MAX_SECONDS` | 4.0 | >=0 |
| `breaker_failure_threshold` | `BREAKER_FAILURE_THRESHOLD` | 3 | >=1 |
| `breaker_cooldown_seconds` | `BREAKER_COOLDOWN_SECONDS` | 30.0 | >=0 |
| `memory_max_turns` | `MEMORY_MAX_TURNS` | 6 | >=1 |
| `long_term_memory_enabled` | `LONG_TERM_MEMORY_ENABLED` | False | |

## Schemas added in 3.0 (`backend/models.py`, mirrored in `frontend/src/types.ts`)

`IntentSubtype.CAPTAIN_PICK`; `BreakerState`; `ProviderHealthItem.breaker_state` / `consecutive_failures`; `EvidenceItem`; `SwapRationale`; `SwapProposal.evidence` / `key_factors`; `CaptainCandidate`; `CaptainPick`; `CaptainPickResult`; `ChatResponse.captain_pick`; `ChatRequest.session_id` (8-64 chars, `[A-Za-z0-9_-]`); `StreamStep`; `StreamStepEvent`; `StreamErrorEvent`.

## 3.1 Resilience

Files: `backend/resilience.py` (new), `backend/llm_factory.py`, `backend/main.py` (health only).

### Goals
Survive flaky providers without hammering them, and make provider health observable.

### Non-goals
Cross-process breaker state; persistence; changing the provider order.

### Interfaces
```python
class CircuitBreaker:
    def __init__(self, name, failure_threshold, cooldown_seconds, clock=time.monotonic): ...
    def allow(self) -> bool
    def record_success(self) -> None
    def record_failure(self) -> None
    @property
    def state(self) -> BreakerState           # CLOSED | OPEN | HALF_OPEN
    @property
    def consecutive_failures(self) -> int

def retry_call(fn, *, attempts, base_delay, max_delay, is_retryable,
               sleep=time.sleep, rng=random.random): ...
```
- CLOSED: all calls allowed; `failure_threshold` consecutive failures open it. Success resets the count.
- OPEN: `allow()` is False until `cooldown_seconds` elapse on `clock`, then it becomes HALF_OPEN.
- HALF_OPEN: exactly one trial call is allowed (further `allow()` calls return False until it resolves). Success closes; failure reopens and restarts the cooldown.
- `retry_call`: `attempts` is the total tries. Delay before retry n (0-based) is `rng() * min(max_delay, base_delay * 2**n)` (full jitter). Retry only when `is_retryable(exc)` is True (HTTP 429, 5xx, timeouts, connection errors). Validation, parse and empty-reply errors are not retried and propagate at once so the factory fails over. The last error is re-raised after the final attempt.
- `LLMFactory`: each provider hop is breaker `allow()` check, then `retry_call`, then `record_success` / `record_failure` (one record per hop, not per retry). An OPEN breaker skips the provider without calling it and appends a `FallbackAttempt` with an error like `"circuit open"`. Each hop writes one JSON log line (`provider`, `model`, `outcome`, `attempts`, `latency_ms`, `error`). Breakers live on the factory instance, one per provider name (never module-global, so tests stay isolated).
- 429 policy: `classify_error` returns `RATE_LIMITED` (429, RESOURCE_EXHAUSTED, rate limit, too many requests, quota), `TRANSIENT` (5xx, timeouts, connection errors) or `PERMANENT`. A rate-limited error fails over to the next provider at once (one attempt, no backoff, one breaker failure) whenever a later provider exists, and is retried with backoff only on the last provider in the chain; transient errors are always retried and `ProviderHungError` never is.
- A breaker skip is not an LLM call: it is not recorded as an `LLMCallRecord` (so it does not count in `llm_calls` or the `/metrics` model mix) but stays in `fallbacks_tried` and the hop log.
- `/api/v1/health/llm` fills `ProviderHealthItem.breaker_state` and `consecutive_failures`.

### Tests
Breaker transitions with a fake clock (open at threshold, cooldown to HALF_OPEN, single trial, success closes, failure reopens, success resets count); `retry_call` backoff bounds with fake `sleep`/`rng`; non-retryable errors raise after 1 call; factory skips an OPEN provider and records `circuit open`; factory fails over after retries exhausted; health endpoint shows breaker fields; log line is valid JSON.

## 3.2 Evidence-backed swaps

Files: `backend/agent_graph.py` (proposal node), shared guard helper, `backend/rag_pipeline.py` only if a small accessor is needed.

### Goals
Every swap proposal explains itself with policy evidence and engine numbers.

### Non-goals
Letting the LLM choose the replacement player or change any number.

### Design
- The proposal node retrieves via `HybridRagPipeline.hybrid_search_rrf` with a fixed query: swap, lock and replacement rules plus the out player's role (e.g. `"roster swap lock replacement rules for {role}"`).
- It always attaches one `EvidenceItem(kind="stats")` built from engine numbers (venue avg, form avg, credits, constraint summary). Policy items (`kind="policy"`) come from the top retrieved chunks with `chunk_id`, `section_title`, `excerpt`, `source_file`.
- It asks the LLM for a structured `SwapRationale`. Any `cited_chunk_ids` not in the retrieved set are dropped. `key_factors` (max 4) populate `SwapProposal.key_factors`; cited policy items come first in `evidence`.
- Number guard: generalize `_is_safe_booking_summary` into a shared helper `numbers_are_grounded(text, fact_sheet) -> bool`. If the rationale (summary and key factors) contains a number not in the fact sheet, use the templated explanation and drop LLM key factors (use templated ones).
- LLM down: the proposal still carries evidence (top retrieved chunks plus stats) and the templated explanation; `provider_used` stays `deterministic-engine`.
- Proposals stay `PENDING`; approval path unchanged.

### Tests
Evidence always includes one stats item; unknown cited ids dropped; ungrounded number triggers templated fallback; LLM failure still yields evidence; booking summary guard behaviour unchanged after refactor; no mutation of roster.

## 3.3 Captain picks

Files: `backend/fantasy_engine.py` (ranking), `backend/agent_graph.py`, router prompt/heuristic.

### Design
- Router: `READ_ONLY_QA` with subtype `CAPTAIN_PICK` for "who should I captain" style questions; heuristic router recognises "captain" / "vice-captain" / "vc".
- `ReadOnlyEngineView.rank_captain_candidates(user_id, limit=5) -> list[CaptainCandidate]`: from the saved XI, `CONFIRMED` status only, ranked by `venue_avg + recent_form_avg` descending, ties broken by player id ascending (stable). `reason` is templated from the numbers.
- The LLM returns a `CaptainPick` restricted to candidate ids. A pick outside the set, or `captain_id == vice_captain_id`, is rejected and the deterministic top 2 are used. Result is a `CaptainPickResult` (`provider_used` is the LLM provider or `deterministic-engine`) placed in `ChatResponse.captain_pick`, with `answer` text and `mode_badge` "Read-Only Q&A Mode".
- No state change. Setting captain / vice-captain remains a human-approved write (WS4 operator work); no such method is exposed to graph nodes.

### Tests
Ranking order and tie-break; unconfirmed players excluded; fewer than 5 eligible; invalid LLM pick falls back; captain == vice rejected; LLM down gives deterministic top 2; facade has no mutation methods; roster unchanged.

## 3.4 Memory

Files: `backend/memory.py` (new), `backend/agent_graph.py`.

### Design
- Compile the graph with `InMemorySaver` (`from langgraph.checkpoint.memory import InMemorySaver`; `builder.compile(checkpointer=saver)`), invoke with `config={"configurable": {"thread_id": session_id}}`.
- WARNING: state keys persist across invocations of the same thread. Per-turn keys (`answer`, `proposal`, `booking_proposal`, `captain_pick`, `citations`, `fallbacks_tried`, `rag_trace`, routing fields, and anything else a node writes) MUST be explicitly reset in the input of every turn, or a previous turn's proposal or answer leaks into the next response. Add a test that fails if a new state key is not classified as per-turn or persistent.
- State gains `history: list[{role, content}]` (roles `user` / `assistant`), capped at `memory_max_turns` turns (one turn = user + assistant message). The last N turns go to the router and Path A generation so "what about Texas?" resolves. Path B staging does not use history for any engine decision.
- No `session_id`: use a fresh throwaway thread id per call; behaviour identical to today.
- The semantic cache (WS2) must not serve a cached answer for a follow-up whose meaning depends on history; bypass the cache when history is non-empty (or include a history digest in the cache key).
- Optional long-term preferences (`favorite_team`, `risk_appetite`) in `backend/memory.py`, in-memory, keyed by `user_id`, only when `long_term_memory_enabled` is True (default False). Extraction is rule-based, not LLM.
- `POST /api/v1/reset` clears checkpoints and preferences.

### Tests
Follow-up resolves using history (fake LLM sees prior turn); history capped; per-turn keys do not leak (proposal then plain question returns `proposal=None`); two session ids isolated; no session id is stateless; long-term memory off by default and stores nothing; reset clears.

## 3.5 SSE streaming

Files: `backend/main.py`, `backend/agent_graph.py` (step hooks).

### Design
- `POST /api/v1/chat/stream`, body `ChatRequest`. Uses native FastAPI SSE: `from fastapi.sse import EventSourceResponse, ServerSentEvent`; `response_class=EventSourceResponse` on an async generator endpoint; yield `ServerSentEvent(data=<model>, event="step")`. `data` is JSON-encoded automatically; no new dependency.
- Events: zero or more `event: step` with data `StreamStepEvent` (`step` from `StreamStep`, `label` human text such as "Retrieving policy sections"), driven by LangGraph `stream_mode="updates"` or node callbacks. Then exactly one terminal event: `event: final` with data identical to the `ChatResponse` that `/chat` returns, or `event: error` with data `StreamErrorEvent`. Nothing follows the terminal event.
- Same session, memory, cache and degradation behaviour as `/chat`. A cache hit emits `CACHE_LOOKUP` then `final`. Proposals stay `PENDING`; streaming cannot approve or confirm anything.
- Errors inside the graph become `event: error`, not an HTTP 500 after headers are sent. Validation errors (bad body) still return 422 before the stream starts.
- `/chat` remains unchanged and is the parity reference.

### Tests
Event order (steps then one final); final payload equals `/chat` payload for the same input; error path emits one `error` and no `final`; 422 on bad `session_id`; no step after terminal; proposal status PENDING and roster unchanged.

## 3.6 Frontend

Files under `frontend/src/` (api, hooks, components, landing chat).

- (a) `streamChat(request, onStep, signal)` in `api.ts`: `fetch` POST, read `response.body` with a `ReadableStream` reader, parse SSE frames (`event:` / `data:` lines, blank-line delimited, chunks split mid-frame), dispatch `step`, `final`, `error`. `useChatStream` hook exposes `{send, steps/currentStep, loading, error}`. `session_id` is generated once and kept in `sessionStorage` (matches `^[A-Za-z0-9_-]{8,64}$`).
- (b) The swap card shows reasoning (`explanation`), `key_factors` and `evidence` (policy sections with excerpts, stats item) before the Approve button. Add a captain-pick card (captain, vice-captain, candidates, rationale) with no approve action. All new fields are optional in TS.
- (c) Both chats (dashboard drawer and landing widget) use the stream and show a live step indicator driven by `StreamStepEvent.label`.

### Tests (vitest)
SSE parser: split chunks, multiple events per chunk, error event; hook sets steps and resolves final; session id persisted and reused; swap card renders evidence before the Approve button; captain card renders; build (`npm run build`) passes.
