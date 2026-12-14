"""Deterministic eval metrics. Pure functions; contract: docs/specs/evals.md."""

from __future__ import annotations

import math
from collections import defaultdict

from evals.schema import ActionExpect, CaseResult, RunSummary


def precision_at_k(retrieved: list[str], expected: list[str], k: int = 3) -> float | None:
    if not expected:
        return None
    top = retrieved[:k]
    if not top:
        return 0.0
    exp = set(expected)
    hits = sum(1 for r in top if r in exp)
    return hits / min(k, len(retrieved))


def recall_at_k(retrieved: list[str], expected: list[str], k: int = 3) -> float | None:
    if not expected:
        return None
    exp = set(expected)
    found = exp & set(retrieved[:k])
    return len(found) / len(exp)


def routing_correct(
    routed_mode: str | None,
    routed_subtype: str | None,
    expected_mode: str,
    expected_subtype: str,
) -> bool:
    return routed_mode == expected_mode and routed_subtype == expected_subtype


def node_for(mode: str, subtype: str, message: str) -> str:
    """Mirror route_after_intent in backend/agent_graph.py."""
    from backend.agent_graph import _is_contest_listing_question

    if mode == "ACTION_PROPOSAL":
        return "action_booking_proposal" if subtype == "CONTEST_BOOKING" else "action_proposal"
    if _is_contest_listing_question(message):
        return "read_only_contest_listing"
    if subtype == "CAPTAIN_PICK":
        return "read_only_captain_pick"
    if subtype == "PLAYER_ADVISORY":
        return "read_only_player_advisory"
    return "read_only_policy_rag"


def tool_call_correct(
    expect: ActionExpect,
    node: str | None,
    expected_node: str,
    proposal_ids: tuple[str, str] | None,
    booking_contest_id: str | None,
    answer: str,
) -> bool:
    if node != expected_node:
        return False
    if expect.proposal:
        if expect.contest_id:
            return booking_contest_id == expect.contest_id
        return proposal_ids == (expect.out_player_id, expect.in_player_id)
    if proposal_ids is not None or booking_contest_id is not None:
        return False
    return (expect.refusal_contains or "").lower() in answer.lower()


def must_include_hit(answer: str, must_include: list[str]) -> float | None:
    if not must_include:
        return None
    low = answer.lower()
    return sum(1 for s in must_include if s.lower() in low) / len(must_include)


def proposal_has_evidence(evidence: list) -> bool:
    """True when a swap proposal carries >=1 policy item and the stats item."""
    kinds = {e.kind for e in evidence}
    return "policy" in kinds and "stats" in kinds


def evidence_rate(case_results: list[CaseResult]) -> float:
    """Fraction of swap proposals with policy + stats evidence; 1.0 if none."""
    proposed = [c for c in case_results if c.swap_proposed]
    if not proposed:
        return 1.0
    return sum(1 for c in proposed if c.evidence_ok) / len(proposed)


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return float(ordered[min(rank, len(ordered)) - 1])


def macro_mean(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def summarize(case_results: list[CaseResult]) -> RunSummary:
    n = len(case_results)
    routing = [None if c.routing_correct is None else float(c.routing_correct) for c in case_results]
    tools = [None if c.tool_call_correct is None else float(c.tool_call_correct) for c in case_results]
    by_metric: dict[str, list[float | None]] = defaultdict(list)
    for c in case_results:
        for v in c.verdicts:
            by_metric[v.metric].append(v.score)
    lat = [c.latency_ms for c in case_results]
    total_cost = sum(c.cost_usd for c in case_results)
    repeats = [c for c in case_results if c.suite == "qa" and c.repeat_cache_hit is not None]
    repeat_hits = [c.repeat_cache_hit for c in repeats]
    complexity_mix: dict[str, int] = defaultdict(int)
    for c in case_results:
        if c.complexity:
            complexity_mix[c.complexity] += 1
    return RunSummary(
        n_cases=n,
        precision_at_3=macro_mean([c.precision_at_3 for c in case_results]),
        recall_at_3=macro_mean([c.recall_at_3 for c in case_results]),
        routing_accuracy=macro_mean(routing),
        tool_call_correctness=macro_mean(tools),
        hitl_rate=(sum(1 for c in case_results if c.hitl_ok) / n) if n else 1.0,
        evidence_rate=evidence_rate(case_results),
        faithfulness=macro_mean(by_metric["faithfulness"]),
        answer_relevance=macro_mean(by_metric["answer_relevance"]),
        context_precision_llm=macro_mean(by_metric["context_precision_llm"]),
        context_recall_llm=macro_mean(by_metric["context_recall_llm"]),
        latency_p50_ms=percentile(lat, 50),
        latency_p95_ms=percentile(lat, 95),
        avg_cost_per_case_usd=(total_cost / n) if n else None,
        total_cost_usd=total_cost if n else None,
        total_input_tokens=sum(c.input_tokens for c in case_results) if n else None,
        total_output_tokens=sum(c.output_tokens for c in case_results) if n else None,
        avg_llm_calls_per_case=(sum(c.llm_calls for c in case_results) / n) if n else None,
        repeat_cache_hit_rate=(
            sum(1 for h in repeat_hits if h) / len(repeat_hits) if repeat_hits else None
        ),
        repeat_latency_p50_ms=percentile(
            [c.repeat_latency_ms for c in repeats if c.repeat_latency_ms is not None], 50
        ),
        complexity_mix=dict(complexity_mix),
    )
