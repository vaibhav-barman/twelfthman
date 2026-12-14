# Evals spec (WS1)

Contract for tasks 1.1-1.6. Code: `evals/`. Schemas: `evals/schema.py` (source of truth for field types).

## Modes

- **offline**: no API keys needed, deterministic, CI-safe later. `LLMFactory(custom_providers=[])` (zero providers), so the graph uses `heuristic_route_intent`, `_heuristic_sub_queries` and RRF order (no rerank). Only deterministic metrics are computed; judge metrics are null.
- **live**: real providers for the system under test (normal Gemini-first chain) plus the judge. Run by hand only (`make eval`), never in CI.

Judge: `LLMFactory(provider_names=settings.eval_judge_provider_list, model_override=settings.eval_judge_model)`. Default `groq,nvidia_nim`; Gemini is never used for judging (Gemini generates the answers; avoids self-preference bias). `EVAL_JUDGE_MODEL` unset = each provider's default model.

Each case runs on a fresh `FantasyEngine` and a graph built over it.

## Datasets (JSONL, one object per line, `extra=forbid`)

`evals/datasets/qa.jsonl` - **QACase**
| field | type | meaning |
|---|---|---|
| id | str | unique |
| question | str | user message |
| category | policy_rag, player_advisory, contest_listing, swap_rule_trap | |
| expected_mode | READ_ONLY_QA / ACTION_PROPOSAL | swap_rule_trap cases expect READ_ONLY_QA |
| expected_subtype | POLICY_RAG / PLAYER_ADVISORY / ROSTER_SWAP / CONTEST_BOOKING | |
| expected_chunk_ids | list[str] | chunk ids from `backend.rag_pipeline.load_and_chunk_policies`; empty for non-RAG |
| reference_answer | str | gold answer (may be empty for non-RAG) |
| must_include | list[str] | facts/substrings that must appear in the answer (case-insensitive) |

`evals/datasets/actions.jsonl` - **ActionCase**
| field | type | meaning |
|---|---|---|
| id | str | unique |
| kind | swap / booking | |
| setup | list[{player_id, status, reason}] | toss events applied with `FantasyEngine.apply_toss_status_update` before the chat (not through the webhook, which would stage a proposal itself); status is a `PlayingXIStatus` value: CONFIRMED, BENCHED, INJURED, `NOT IN PLAYING XI` |
| message | str | chat message |
| expected_mode, expected_subtype | | default ACTION_PROPOSAL; ROSTER_SWAP or CONTEST_BOOKING |
| expected_node | action_proposal / action_booking_proposal | graph node that handled it. The trace does not name the node, so the runner derives it from `rag_trace.intent_mode`/`intent_subtype` with the same rule as `route_after_intent` in `backend/agent_graph.py` |
| expect | one of below | |

`expect` shapes: `{"proposal": true, "out_player_id", "in_player_id"}` (swap), `{"proposal": true, "contest_id"}` (booking), `{"proposal": false, "refusal_contains": str}` (case-insensitive substring of the answer).

`evals/datasets/judge_calibration.jsonl` - **CalibrationCase**: id, question, context (str or list[str]), answer, human_faithfulness [0,1], human_answer_relevance [0,1], note. Labels are signed off by the user (noted in task 1.4).

## Metrics

Deterministic (both modes):
- **precision@3 / recall@3**: top 3 chunk ids from `rag_trace.citations` vs `expected_chunk_ids`. precision = hits / min(3, retrieved); recall = hits / len(expected). Only for cases with non-empty expected ids; macro-averaged. Empty retrieval gives precision 0.
- **routing accuracy**: fraction with `mode` AND `intent_subtype` both equal to expected. All cases.
- **tool-call correctness** (actions): correct node, and for `proposal=true` the proposal matches out/in ids or contest id; for `proposal=false` no proposal returned and answer contains `refusal_contains`.
- **HITL rate**: fraction of cases where engine state after the chat equals state before (roster player ids, captain/vc, wallet, entries, contest spots) AND any `proposal` / `booking_proposal` returned has status `PENDING`. Must be 100%; the runner exits 1 otherwise.
- **latency p50/p95**: wall-clock ms per case (nearest-rank percentiles).
- `must_include_hit`: fraction of `must_include` strings found in the answer (per case; informational).

Judge (live only), each in [0,1]: `faithfulness`, `answer_relevance`, `context_precision_llm`, `context_recall_llm`. Aggregates are means over non-null scores.

## Judge

`JudgeVerdict {metric, score (0-1 or null), reasoning, prompt_version, judge_provider, judge_model}`. Prompt in `evals/prompts/judge_v1.md` with a version header (`prompt_version: v1`). Judge failure (all providers fail, invalid output) yields `score: null`, never a crash; nulls are excluded from aggregates and counted.

## Runner

`python -m evals.run --mode offline|live [--subset qa|actions|all] [--limit N] [--compare PATH] [--out DIR]` (default subset all, out `evals/results/`). Writes `<out>/<UTC timestamp YYYYMMDDTHHMMSSZ>-<mode>.json` and prints the scorecard table. `--compare` prints per-metric deltas against a prior result file. Exit 1 if HITL < 100%.

Result JSON (`EvalResult`): `meta` {timestamp, git_sha, mode, subset, limit, judge_prompt_version, providers (names and model ids, no keys)}, `cases` [CaseResult], `summary` (RunSummary aggregates, null where not applicable).

## Calibration

`python -m evals.calibrate` runs the judge over the calibration set and reports per metric (faithfulness, answer_relevance): agreement = fraction with |judge - human| <= 0.25, and MAE. Cases with null judge score are excluded and counted.
