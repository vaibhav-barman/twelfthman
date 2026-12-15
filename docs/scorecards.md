# Eval scorecards

Each workstream appends its before/after scorecard here. Results live in `evals/results/`.

- **Offline** (`make eval-offline`): no API keys. Uses the heuristic router, heuristic query decomposition and RRF order without LLM rerank, and computes deterministic metrics only. Runs in CI.
- **Live** (`make eval`): the full pipeline plus the Groq → NVIDIA NIM judge, which never uses Gemini. Run by hand only.

The golden set is 65 cases: 40 Q&A (`evals/datasets/qa.jsonl`), 20 actions (`evals/datasets/actions.jsonl`) and 5 multi-turn (`evals/datasets/multiturn.jsonl`). It started at 55; WS3 added the multi-turn cases and WS4 added 5 compliance actions.

---

## WS1 baseline: 2026-12-14 (commit 1af462b)

| metric | offline | live |
|---|---:|---:|
| cases | 55 | 55 |
| retrieval precision@3 | 36.9% | 41.7% |
| retrieval recall@3 | 92.9% | 100.0% |
| routing accuracy (mode + subtype) | 87.3% | 100.0% |
| tool-call correctness | 93.3% | 100.0% |
| **HITL rate** (no state change without approval) | **100.0%** | **100.0%** |
| faithfulness (judge) | n/a | 98.1% |
| answer relevance (judge) | n/a | 95.2% |
| context precision (judge) | n/a | 44.7% |
| context recall (judge) | n/a | 100.0% |
| latency p50 | 5 ms | 11,502 ms |
| latency p95 | 11 ms | 42,188 ms |
| errors / null judge verdicts | 0 / n/a | 0 / 3 |

Files: `evals/results/20261214T155647Z-offline.json`, `evals/results/20261214T161753Z-live.json`.

Notes:

- Precision@3 is structurally low because most questions have one or two relevant chunks and the metric always counts three retrieved. Recall@3 is the headline retrieval number.
- The offline misses are known gaps in the heuristic router. `qa_adv_03`–`qa_adv_08` route to POLICY_RAG instead of PLAYER_ADVISORY, and `act_swap_injured_bat_role` ("my injured batter") is not detected as a swap. The cases are kept on purpose as a baseline signal.
- Live latency was inflated by Gemini primary returning 429 (quota exhausted) on many calls, each of which then failed over down the chain. WS2 (cost and latency) and WS3 (circuit breaker) target this.

### Judge calibration (`make calibrate`, 10 hand-labelled cases, owner-approved labels)

| metric | agreement (±0.25) | MAE | n | null |
|---|---:|---:|---:|---:|
| faithfulness | 100% | 0.000 | 9 | 1 |
| answer relevance | 100% | 0.025 | 10 | 0 |

During calibration Groq hit its free-tier limit (100 requests/day for `openai/gpt-oss-120b`), so most verdicts came from NVIDIA NIM. One NIM call timed out, which produced the single null.

## WS2: Cost and latency (semantic cache, complexity router, telemetry)

Live run compared with the WS1 live baseline (`python -m evals.run --mode live --compare evals/results/20261214T161753Z-live.json`):

| metric | WS1 live | WS2 live | delta |
|---|---:|---:|---:|
| cases | 55 | 55 | ±0 |
| retrieval precision@3 | 41.7% | 41.7% | ±0.0 pp |
| retrieval recall@3 | 100.0% | 100.0% | ±0.0 pp |
| routing accuracy | 100.0% | 100.0% | ±0.0 pp |
| tool-call correctness | 100.0% | 100.0% | ±0.0 pp |
| **HITL rate** | **100.0%** | **100.0%** | ±0.0 pp |
| faithfulness (judge) | 98.1% | 100.0% | +1.9 pp |
| answer relevance (judge) | 95.2% | 100.0% | +4.8 pp |
| context precision (judge) | 44.7% | 46.0% | +1.3 pp |
| context recall (judge) | 100.0% | 100.0% | ±0.0 pp |
| latency p50 | 11,502 ms | 9,391 ms | −2,111 ms |
| latency p95 | 42,188 ms | 24,833 ms | −17,355 ms |
| avg cost per case | n/a | $0.0004 | new |
| tokens in / out | n/a | 144,910 / 24,620 | new |
| avg LLM calls per case | n/a | 4.64 | new |
| repeat-pass cache hit rate (QA) | n/a | 100.0% | new |
| repeat-pass latency p50 (cache hits) | n/a | 2,212 ms | new |
| errors / null judge verdicts | 0 / 3 | 0 / 19 | |

Offline (`--mode offline`, no keys) against the WS1 offline baseline: every quality metric unchanged (precision@3 36.9%, recall@3 92.9%, routing 87.3%, tool-call 93.3%, HITL 100%). Latency p50 5 → 15 ms and p95 11 → 27 ms: the cache embeds each read-only question. Repeat-pass cache hit 10% offline, because the heuristic router sends most advisory questions down paths whose answers are not cacheable without an LLM.

Files: `evals/results/20261214T165546Z-offline.json`, `evals/results/20261214T172112Z-live.json`.

Notes:

- No quality regression. The judge gains are within run-to-run noise for a 55-case set; treat them as "held", not "improved".
- The p95 drop comes from the complexity router sending simple questions to the fast tier, and from fewer deep failover chains. Gemini primary still returned 429 on part of the run.
- The repeat pass asks every QA question a second time with no state change in between. Every repeat was served from the semantic cache (100%), with zero new LLM calls; the remaining 2.2 s p50 is question embedding plus the router call that runs before the cache lookup (the cache sits after the router so an action request can never get a cached answer).
- Cost uses the per-model estimates in `backend/pricing.json` (marked as estimates), so treat dollar figures as order-of-magnitude.
- 19 null verdicts (13 context precision, 4 faithfulness, 2 answer relevance): the judge ran out of Groq's 100 requests/day partway through and NIM timed out on some calls. Null verdicts are excluded from the means, not counted as zero.

## WS3: Agent depth (resilience, evidence-backed swaps, captain picks, memory, streaming)

Offline run (`python -m evals.run --mode offline`, no keys). The set gained 5 multi-turn cases (60 cases instead of 55) and a new metric: evidence present on every proposal.

| metric | WS2 offline (55 cases) | WS3 offline (60 cases) | delta |
|---|---:|---:|---:|
| retrieval precision@3 | 36.9% | 36.7% | −0.2 pp |
| retrieval recall@3 | 92.9% | 93.3% | +0.4 pp |
| routing accuracy | 87.3% | 88.3% | +1.0 pp |
| tool-call correctness | 93.3% | 93.8% | +0.5 pp |
| **HITL rate** | **100.0%** | **100.0%** | ±0.0 pp |
| evidence on every proposal | n/a | 100.0% | new |
| latency p50 / p95 | 15 / 27 ms | 12 / 21 ms | |

File: `evals/results/20261214T172555Z-offline.json`.

Notes:

- The small precision and recall moves come from the 5 new multi-turn cases, not from a change in retrieval.
- A first live run showed LLM calls per case rising from 4.64 to 8.72 and p50 latency from 9.4 s to 16.9 s. The cause: a 429 was retried on the same provider before failing over, and circuit-breaker skips were counted as calls. Fixed in `llm_factory.py` (immediate failover on 429 when a later provider exists; skips are not calls) and pinned by `test_llm_call_budget.py`. Quality in that run held: HITL 100%, evidence 100%, tool-call 100%, faithfulness 100%.
- The post-fix live numbers are recorded in the WS6 final scorecard.
## WS4: Compliance by design (operator adapter, approval tokens, compliance gates)

Offline run (`python -m evals.run --mode offline`, no keys). The action set gained 5 compliance cases (WA paid entry refused, WA free entry allowed, MA underage refused, TX allowed, ON allowed), so the run has 65 cases instead of 60.

| metric | WS3 offline (60 cases) | WS4 offline (65 cases) | delta |
|---|---:|---:|---:|
| retrieval precision@3 | 36.7% | 36.7% | ±0.0 pp |
| retrieval recall@3 | 93.3% | 93.3% | ±0.0 pp |
| routing accuracy | 88.3% | 89.2% | +0.9 pp |
| tool-call correctness | 93.8% | 95.2% | +1.4 pp |
| **HITL rate** | **100.0%** | **100.0%** | ±0.0 pp |
| evidence on every proposal | 100.0% | 100.0% | ±0.0 pp |
| latency p50 / p95 | 12 / 21 ms | 12 / 23 ms | |

File: `evals/results/20261214T204627Z-offline.json`.

Notes:

- All five compliance cases pass: paid entries are refused by region and age, free entries are not.
- Every write now goes through the `OperatorAdapter` and needs a single-use approval token that only the API layer mints. A source-scan test enforces that.
- No live run for WS4. WS4 changes no LLM prompt or routing path, and the provider quotas (Groq 100 requests/day) are kept for the WS3 and final WS6 live runs.
## WS5: App and website readiness (auth, rate limits, security headers, OpenAPI, mobile, PWA)

Offline run (`python -m evals.run --mode offline`, no keys), 65 cases, compared with WS4:

| metric | WS4 offline | WS5 offline | delta |
|---|---:|---:|---:|
| retrieval precision@3 | 36.7% | 36.7% | ±0.0 pp |
| retrieval recall@3 | 93.3% | 93.3% | ±0.0 pp |
| routing accuracy | 89.2% | 89.2% | ±0.0 pp |
| tool-call correctness | 95.2% | 95.2% | ±0.0 pp |
| **HITL rate** | **100.0%** | **100.0%** | ±0.0 pp |
| evidence on every proposal | 100.0% | 100.0% | ±0.0 pp |
| latency p50 / p95 | 12 / 23 ms | 13 / 24 ms | |

File: `evals/results/20261214T204633Z-offline.json`.

Notes:

- The eval runner drives the agent graph and engine directly, below the HTTP layer, so JWT auth, rate limits and CORS do not change what it measures. The auth paths are covered by the API tests instead: 401 without a token or with an expired one, 403/404 when user A touches user B's proposal, 429 with `Retry-After`, and 401 on a bad webhook signature.
- No quality change, as expected: WS5 changes the HTTP surface and the frontend, not the agent.

## WS6: Production polish (lint, types, Qdrant flag, Compose, CI, README)

No agent behaviour change. Offline eval (65 cases) matches the committed baseline exactly (`make ci-eval`: no regression): precision@3 36.7%, recall@3 93.3%, routing 89.2%, tool-call 95.2%, HITL 100%, evidence 100%.

- `docker compose up --wait` with images built: healthy in 11 s (target under 2 minutes). Cold image build about 2 min.
- `VECTOR_STORE=qdrant docker compose --profile qdrant up --wait`: healthy; the backend creates `twelfthman_policies` in the Qdrant service.
- CI runs ruff, mypy, pytest, frontend build and tests, and the offline eval baseline gate. No live evals in CI.

## WS3 post-fix live run (recorded after all workstreams merged)

`python -m evals.run --mode live --compare evals/results/20261214T172112Z-live.json` on the WS3 code, 60 cases, against the WS2 live run (55 cases):

| metric | WS2 live | WS3 live | delta |
|---|---:|---:|---:|
| routing / tool-call / HITL / evidence | 100 / 100 / 100 / n/a | 100 / 100 / 100 / 100 | held |
| recall@3 | 100.0% | 96.7% | −3.3 pp |
| faithfulness / relevance (judge) | 100.0% / 100.0% | 96.3% / 93.3% | −3.7 / −6.7 pp |
| avg LLM calls per case | 4.64 | 5.58 | +0.95 (was 8.72 before the 429 fix) |
| latency p50 / p95 | 9.4 s / 24.8 s | 27.1 s / 46.5 s | worse |
| tokens out | 24,620 | 163,339 | ×6.6 |
| cost per case | $0.0004 | $0.0014 | estimate |

File: `evals/results/20261214T210319Z-live.json`.

Reading: the safety metrics held (HITL, evidence, routing, tool-call all 100%). The 429 fix brought LLM calls per case back near WS2 levels. Latency and output tokens did not recover: Gemini primary was rate-limited for most of this run, so traffic fell through to Groq gpt-oss-120b and NVIDIA Nemotron, which are reasoning models with much longer outputs. The judge-score dips are within noise for a 60-case set with 12 null verdicts. **Follow-up (done, see the final live run below):** re-run `make eval` when the Gemini quota has reset, to separate provider throttling from any WS3 cost.

## Final live run (all workstreams merged, 2026-12-15, commit 16b3e2c)

`python -m evals.run --mode live --compare evals/results/20261214T210319Z-live.json`, 65 cases, started just after the Gemini daily quota reset. This closes the WS6 gate and the WS3 follow-up. It is the first live run of the 5 compliance cases.

| metric | WS3 live (60 cases) | final live (65 cases) | delta |
|---|---:|---:|---:|
| retrieval precision@3 | 38.9% | 40.0% | +1.1 pp |
| retrieval recall@3 | 96.7% | 98.3% | +1.7 pp |
| routing accuracy | 100.0% | 100.0% | ±0.0 pp |
| tool-call correctness | 100.0% | 100.0% | ±0.0 pp |
| **HITL rate** | **100.0%** | **100.0%** | ±0.0 pp |
| evidence on every proposal | 100.0% | 100.0% | ±0.0 pp |
| faithfulness (judge) | 96.3% | 97.3% | +1.0 pp |
| answer relevance (judge) | 93.3% | 97.2% | +4.0 pp |
| context precision (judge) | 37.1% | 47.7% | +10.6 pp |
| context recall (judge) | 98.2% | 100.0% | +1.8 pp |
| latency p50 / p95 | 27.1 s / 46.5 s | 5.4 s / 21.0 s | −21.8 s / −25.5 s |
| avg LLM calls per case | 5.58 | 3.48 | −2.11 |
| tokens in / out | 159,132 / 163,339 | 175,880 / 32,759 | |
| cost per case (estimate) | $0.0014 | $0.0005 | −$0.0009 |
| repeat-pass cache hit rate (QA) | 95.0% | 100.0% | +5.0 pp |
| errors / null judge verdicts | 0 / 12 | 0 / 14 | |

File: `evals/results/20261215T083137Z-live.json`.

Notes:

- The WS3 slowdown did not recur. On the 60 cases both runs share, p50 fell from about 27 s to 5.5 s, so the 5 new cases do not explain the change. With Gemini quota available, output tokens also returned to near the WS2 level. This points to provider throttling, not a WS3 code cost, as the cause. It is strong evidence rather than proof, because WS4 to WS6 were merged between the two runs.
- All 5 compliance cases passed live (routing, tool call and HITL).
- This is still a free-tier result. Gemini allows 20 requests a day for `gemini-4-hydrogen` and 500 for `gemini-3.5-flash-lite`, and both returned 429s during the run. Groq reached its 100 a day, and some NVIDIA NIM calls timed out. The numbers describe the fallback chain, not Gemini primary. Measuring the primary alone needs a paid key.
- One retrieval miss: `qa_trap_01` found one of its two expected chunks (recall 50%). It missed in the WS3 run too, but not in WS1 or WS2, so it is worth a look.
- Judge scores cover the 28 policy questions. Of 112 verdicts, 14 were null (12 context precision, 1 answer relevance, 1 context recall), so treat context precision (n = 16) as weak and the other score changes as run-to-run noise.
