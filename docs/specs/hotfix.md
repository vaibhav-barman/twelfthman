# Spec: WS0 Hotfix (branch `ws0-hotfix`)

Covers tasks 0.1 to 0.4 in `docs/plan.md`. Two reproduced bugs, one test-speed fix, one cleanup. Each task is TDD (failing test first) and touches only the files listed for it.

## 0.1 Bug A: path traversal in the SPA fallback

**Where:** `backend/main.py`, `serve_spa` (about lines 341-353). `candidate = dist_dir / full_path` is served if `candidate.is_file()`, with no containment check.

**Repro** (with `frontend/dist` built, server on port 8000):

```bash
curl -s -o - -w '%{http_code}\n' 'http://127.0.0.1:8000/..%2F..%2F.env'
curl -s -o - -w '%{http_code}\n' 'http://127.0.0.1:8000/..%2F..%2Fbackend%2Fconfig.py'
```

Observed: 200 with the repo-root `.env` (API keys) and with `backend/config.py` source.

**Fix**
- Resolve the candidate: `candidate = (dist_dir / full_path).resolve()`. Require `candidate.is_relative_to(dist_dir.resolve())` and `candidate.is_file()`. Otherwise return `index.html`. Never return 404 or an error that reveals whether the file exists.
- Make the static dir injectable: `create_app(..., static_dir: Path | None = None)`, defaulting to `PROJECT_ROOT / "frontend" / "dist"`. `serve_spa` and any SPA-mount logic read the injected value.

**Acceptance tests** (`backend/tests/test_security.py`, new)
- `test_spa_rejects_encoded_traversal`: build a temp static dir containing `index.html` and a sibling "secret" file outside it. `GET /..%2F..%2F.env` and `GET /..%2F..%2Fbackend%2Fconfig.py` return the `index.html` body and never the secret or file bytes.
- `test_spa_serves_real_assets`: a real file inside the temp dir (e.g. `assets/app.js`) is served with its own bytes. An unknown client route (e.g. `/dashboard`) returns `index.html`.

**Non-goals**
- No change to `/api/*` routes, CORS or auth.
- No symlink policy beyond `resolve()`.
- No rate limiting (later workstream).

## 0.2 Bug B: LLM timeout never fires

**Where:** `backend/llm_factory.py`, `_invoke_with_guardrails` (about lines 435-444). The `TimeoutError` is raised inside `with ThreadPoolExecutor(max_workers=1)`. The context manager's `__exit__` calls `shutdown(wait=True)`, which blocks until the hung provider call returns, so failover is delayed by the full hang.

**Repro:** timeout 1s, provider that sleeps 6s, a healthy secondary provider. Failover to the secondary happens after about 6.0s instead of about 1s.

**Fix**
- A module-level shared `ThreadPoolExecutor` (bounded, e.g. `max_workers=16`, `thread_name_prefix="llm-call"`), created once and reused by every call.
- On timeout, call `future.cancel()` (a no-op if running) and abandon the future without waiting. Raise the guardrail timeout error immediately so the fallback chain proceeds. The hung worker thread finishes in the background.
- NVIDIA builder (`_build_nvidia_model`, currently `_ = (timeout, max_retries)`): the installed `langchain_nvidia_ai_endpoints` has a `timeout` field in `_common.py` (line 102), but it governs polling for async 202 responses, not the HTTP request. Not treated as a real request timeout. The implementer re-verifies in `.venv` source and passes it only if it bounds the request. Otherwise the executor timeout is the enforcement and the comment says so.

**Acceptance test** (`backend/tests/test_llm_fallback.py`)
- `test_hung_provider_fails_over_within_timeout`: fake primary sleeps 5s, factory timeout 0.5s, secondary answers. The call returns the secondary's answer, `fallbacks_tried` records the primary, and elapsed time is under 2.5s.

**Non-goals**
- No retries, backoff or circuit breaker.
- No cancellation of the in-flight HTTP request. The thread is abandoned, not killed.
- No async rewrite.
- No telemetry (WS2).

## 0.3 Slow tests: stop re-embedding policies per test

**Problem:** every test builds `HybridRagPipeline`, which re-embeds all policy chunks with fastembed (about 1.4s per test, suite about 100s).

**Fix**
- New `backend/embeddings.py`:
  - `get_embedder(model_name: str = <default bge-small-en-v1.5>)`: cached (`functools.lru_cache`), returns the fastembed `TextEmbedding`.
  - `embed_texts_cached(model_name, texts) -> list[list[float]]`: per-text cache keyed by `(model_name, sha256(text))`. Only misses are sent to the embedder. Thread-safe (lock around the cache).
- `backend/rag_pipeline.py` uses both in place of its own fastembed construction and chunk embedding. Query embedding may use `get_embedder()` directly.
- Target: full suite under 30s (was about 100s).

**Acceptance tests** (`backend/tests/test_rag_pipeline.py`)
- `test_second_pipeline_reuses_cached_embeddings`: patch the embedder so `embed` calls are counted. Build two pipelines. The chunk embedding call happens once in total. Both pipelines retrieve identically.
- Suite timing is checked at the gate (`pytest backend/tests/` under 30s), not asserted in a test.

**Non-goals**
- No on-disk or persistent embedding cache.
- No change to chunking, RRF, rerank or retrieval results, and no policy edits.
- No change to the model.

## 0.4 Remove dead scaffold

**Problem:** `src/twelfthman/` (prints hello), the `[project.scripts]` entry `twelfthman = "twelfthman:main"`, and the `uv_build` backend in `pyproject.toml` are unused stubs. Nothing imports `src/`.

**Change**
- Delete `src/` entirely.
- `pyproject.toml`: remove `[project.scripts]` and `[build-system]`. Keep `name`, `version`, `description` and `dependencies = []`. Set `requires-python = ">=3.12"` to match `.python-version` and the CLAUDE.md stack. Keep the `authors` and `readme` fields unchanged.
- The root `pyproject.toml` stays a stub with no dependencies. Real deps stay in `backend/requirements.txt`.

**Acceptance**
- `.venv/bin/pytest backend/tests/ -q` is still green.
- `git grep "twelfthman:main"` returns nothing.
- `ls src` fails (directory gone).

**Non-goals**
- No move of dependencies into `pyproject.toml`.
- No packaging or build setup. No Dockerfile changes (verify they do not reference `src/`).

## Gate (0.gate)

Tests: 147+ green and the suite under 30s. `npm run build` green. Open the PR. No evals exist yet. Tasks 0.1 to 0.4 are parallel-safe (disjoint files).
