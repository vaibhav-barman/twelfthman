# Eval scorecards

Each workstream appends its before/after scorecard here. Results live in `evals/results/`.

- **Offline** (`make eval-offline`): no API keys. Uses the heuristic router, heuristic query decomposition and RRF order without LLM rerank, and computes deterministic metrics only. Runs in CI.
- **Live** (`make eval`): the full pipeline plus the Groq → NVIDIA NIM judge, which never uses Gemini. Run by hand only.

The golden set is 55 cases: 40 Q&A (`evals/datasets/qa.jsonl`) and 15 actions (`evals/datasets/actions.jsonl`).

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
