"""Scorecard rendering. Pure functions, no I/O. Contract: docs/specs/evals.md."""

from __future__ import annotations

from evals.schema import EvalResult, RunMetadata, RunSummary

# (field, label, kind) where kind is "pct", "ms" or "int"
ROWS: list[tuple[str, str, str]] = [
    ("n_cases", "cases", "int"),
    ("precision_at_3", "precision@3", "pct"),
    ("recall_at_3", "recall@3", "pct"),
    ("routing_accuracy", "routing_accuracy", "pct"),
    ("tool_call_correctness", "tool_call_correctness", "pct"),
    ("hitl_rate", "hitl_rate", "pct"),
    ("evidence_rate", "evidence_rate", "pct"),
    ("faithfulness", "faithfulness", "pct"),
    ("answer_relevance", "answer_relevance", "pct"),
    ("context_precision_llm", "context_precision_llm", "pct"),
    ("context_recall_llm", "context_recall_llm", "pct"),
    ("latency_p50_ms", "latency_p50", "ms"),
    ("latency_p95_ms", "latency_p95", "ms"),
    ("avg_cost_per_case_usd", "avg_cost/case", "usd"),
    ("total_input_tokens", "tokens_in", "int"),
    ("total_output_tokens", "tokens_out", "int"),
    ("avg_llm_calls_per_case", "avg_llm_calls/case", "float"),
    ("repeat_cache_hit_rate", "repeat_cache_hit", "pct"),
    ("repeat_latency_p50_ms", "repeat_latency_p50", "ms"),
]


def _fmt(value: float | int | None, kind: str) -> str:
    if value is None:
        return "n/a"
    if kind == "pct":
        return f"{value * 100:.1f}%"
    if kind == "ms":
        return f"{value:.0f} ms"
    if kind == "usd":
        return f"${value:.4f}"
    if kind == "float":
        return f"{value:.2f}"
    return str(int(value))


def _delta(old: float | None, new: float | None, kind: str) -> str:
    if old is None or new is None:
        return "n/a"
    d = new - old
    sign = "+" if d > 0 else ("−" if d < 0 else "±")
    mag = abs(d)
    if kind == "pct":
        return f"{sign}{mag * 100:.1f} pp"
    if kind == "ms":
        return f"{sign}{mag:.0f} ms"
    if kind == "usd":
        return f"{sign}${mag:.4f}"
    if kind == "float":
        return f"{sign}{mag:.2f}"
    return f"{sign}{int(mag)}"


def render(summary: RunSummary, meta: RunMetadata) -> str:
    lines = [
        f"TWELFTHMAN eval  {meta.timestamp}  sha={meta.git_sha}  mode={meta.mode}  "
        f"subset={meta.subset}  limit={meta.limit if meta.limit is not None else 'none'}",
    ]
    if meta.judge_prompt_version:
        lines.append(f"judge prompt: {meta.judge_prompt_version}")
    width = max(len(label) for _, label, _ in ROWS)
    lines.append("-" * (width + 14))
    lines.append(f"{'metric':<{width}}  {'value':>10}")
    lines.append("-" * (width + 14))
    for field, label, kind in ROWS:
        lines.append(f"{label:<{width}}  {_fmt(getattr(summary, field), kind):>10}")
    lines.append("-" * (width + 14))
    return "\n".join(lines)


def render_compare(old: EvalResult, new: EvalResult) -> str:
    width = max(len(label) for _, label, _ in ROWS)
    lines = [
        f"compare: {old.meta.timestamp} ({old.meta.mode}) -> {new.meta.timestamp} ({new.meta.mode})",
        f"{'metric':<{width}}  {'old':>10}  {'new':>10}  {'delta':>10}",
    ]
    for field, label, kind in ROWS:
        o, n = getattr(old.summary, field), getattr(new.summary, field)
        lines.append(
            f"{label:<{width}}  {_fmt(o, kind):>10}  {_fmt(n, kind):>10}  {_delta(o, n, kind):>10}"
        )
    return "\n".join(lines)
