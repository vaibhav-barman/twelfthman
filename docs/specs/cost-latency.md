# Spec: cost and latency (WS2)

## Goals
- Cut LLM calls, latency and spend on repeated or easy read-only questions.
- Make cost and latency visible per request and in aggregate.
- Keep every safety invariant: approval is never skipped, the LLM never does constraint math.

## Non-goals
- Caching action proposals, bookings, or degraded answers.
- Exact billing. Costs are estimates from `backend/pricing.json`.
- Persistence. Cache and metrics are in-memory and per-process.

## Settings (`backend/config.py`, documented in `backend/.env.example`)
| Field | Env | Default | Constraint |
|---|---|---|---|
| `semantic_cache_enabled` | `SEMANTIC_CACHE_ENABLED` | true | |
| `semantic_cache_threshold` | `SEMANTIC_CACHE_THRESHOLD` | 0.92 | 0 < x <= 1 |
| `semantic_cache_max_entries` | `SEMANTIC_CACHE_MAX_ENTRIES` | 256 | >= 1 |
| `complexity_router_enabled` | `COMPLEXITY_ROUTER_ENABLED` | true | |
| `metrics_window` | `METRICS_WINDOW` | 500 | >= 1 |
| `pricing_file` (property) | | `backend/pricing.json` | |

## Design

### State version (task 2.1)
`FantasyEngine.state_version: int` is a read-only property, starting at 0. It is bumped by exactly:
a successful `apply_toss_status_update`, a successful `apply_roster_swap`, a successful
`confirm_booking`, and `reset_state`. It is never bumped by reads, staging proposals or failed writes.

### Semantic cache (task 2.2) - `backend/semantic_cache.py`
```python
@dataclass(frozen=True)
class CacheHit:
    response: ChatResponse
    similarity: float
    matched_query: str

class SemanticCache:
    def __init__(self, *, embed_fn: Callable[[str], Sequence[float]] | None = None,
                 threshold: float | None = None, max_entries: int | None = None,
                 enabled: bool | None = None) -> None
    def get(self, query: str, *, user_id: str, state_version: int) -> CacheHit | None
    def put(self, query: str, response: ChatResponse, *, user_id: str, state_version: int) -> bool
    def clear(self) -> None
    def stats(self) -> CacheStats   # hits, misses, size, evictions
```
- `None` arguments resolve from `get_settings()`. The default `embed_fn` uses
  `backend.embeddings.get_embedder(settings.embedding_model)` with an un-cached query embedding.
- Cosine similarity over normalized vectors, LRU bound, thread-safe.
- An entry matches only the same `user_id` AND the same `state_version`. Stale-version entries are purged.
- `put` returns False and stores nothing unless `response.mode == READ_ONLY_QA`,
  `proposal is None`, `booking_proposal is None`, and the answer is not degraded
  (`rag_trace.provider_used == "unavailable"` or answer starts with "AI temporarily unavailable").
- Disabled cache: `get` returns None, `put` returns False.

### Complexity router (task 2.3) - `backend/complexity.py`
- `heuristic_complexity(query) -> QueryComplexityLevel` (SIMPLE / COMPLEX / UNSURE).
- `ComplexityRouter(llm_factory, *, enabled=None)` with `classify(query) -> ComplexityDecision`.
- UNSURE asks the fast tier for structured `QueryComplexity`. Any failure gives COMPLEX (source "fallback").
- SIMPLE maps to tier "fast", COMPLEX to tier "primary".
- Disabled: COMPLEX / primary with source "disabled".

### Telemetry (task 2.4) - `backend/telemetry.py`
- Request-scoped collector via `contextvars`: `request_scope(endpoint)` context manager yields the
  collector. `record_llm_call(LLMCallRecord)` is a no-op outside a scope.
- `estimate_cost(model, input_tokens, output_tokens) -> float` reads `backend/pricing.json`
  (`{"_note", "as_of", "models": {id: {"input_per_1m", "output_per_1m"}}}`). Unknown model gives 0.0.
- `MetricsStore` ring buffer (size `metrics_window`): `record(RequestTelemetry)`, `snapshot() -> MetricsResponse`.
  Singletons `get_metrics_store()` / `reset_metrics_store()`.
- One JSON log line per finished request on logger `twelfthman.telemetry`.
- `LLMFactory` records one `LLMCallRecord` per provider hop (success or failure), tokens from `usage_metadata`.

### Wire-up (task 2.5, later)
- Cache lookup happens AFTER the intent router and only on Path A (READ_ONLY_QA). Action requests
  are never served from cache, so approval is never skipped.
- On a hit the RAG stages (decompose, rerank, generate) are skipped; only the router call remains.
- Path A generation uses the complexity tier.
- Telemetry lands in `RagTrace` (`cache_hit`, `cache_similarity`, `complexity`, `generation_tier`,
  `latency_ms`, `llm_calls`, `input_tokens`, `output_tokens`, `cost_usd`), all defaulted.
- `GET /api/v1/metrics` returns `MetricsResponse`.

### Stats panel (task 2.6)
`frontend/src/components/StatsPanel.tsx` renders `MetricsResponse`.

## Models (`backend/models.py`, mirrored in `frontend/src/types.ts`)
`QueryComplexityLevel`, `QueryComplexity`, `ComplexityDecision`, `CacheStats`, `LLMCallRecord`,
`RequestTelemetry`, `MetricsResponse` (zero defaults so an empty store is valid), plus the new
`RagTrace` fields.

## Test list
- State version: bumps on each of the four writes; unchanged by reads, staging, failed writes.
- Cache: hit above threshold; miss below; user isolation; version isolation and purge; LRU eviction;
  non-QA, proposal, booking and degraded responses refused; disabled; thread-safety; stats.
- Complexity: heuristic cases; UNSURE goes to the LLM; LLM failure gives COMPLEX/fallback; disabled.
- Telemetry: no-op outside scope; one record per hop incl. failures; cost math; unknown model 0.0;
  ring buffer bound; p50/p95; one log line per request.
- Wire-up: cache never consulted on Path B; hit skips RAG stages; roster change invalidates; `/metrics`.
- Frontend: StatsPanel renders empty and populated metrics (Vitest + Testing Library).
