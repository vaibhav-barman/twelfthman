"""Eval runner. Contract: docs/specs/evals.md.

    python -m evals.run --mode offline|live [--subset qa|actions|multiturn|all] [--limit N]
                        [--compare PATH] [--out DIR] [--no-repeat]
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.agent_graph import TwelfthmanAgentGraph
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory
from backend.models import PlayingXIStatus
from backend.rag_pipeline import HybridRagPipeline
from backend.telemetry import MetricsStore, request_scope
from evals import metrics, scorecard
from evals.redact import redact
from evals.schema import (
    ActionCase,
    CaseResult,
    EvalResult,
    JudgeVerdict,
    MultiTurnCase,
    QACase,
    RunMetadata,
    load_jsonl,
)

DATASET_DIR = Path(__file__).parent / "datasets"
QA_PATH = DATASET_DIR / "qa.jsonl"
ACTIONS_PATH = DATASET_DIR / "actions.jsonl"
MULTITURN_PATH = DATASET_DIR / "multiturn.jsonl"
DEFAULT_OUT = Path(__file__).parent / "results"

LAST_RESULT_PATH: Path | None = None
CasesOverride = tuple[list[QACase], list[ActionCase], list[MultiTurnCase]]


def load_cases(subset: str) -> CasesOverride:
    qa = load_jsonl(QA_PATH, QACase) if subset in ("qa", "all") else []
    actions = load_jsonl(ACTIONS_PATH, ActionCase) if subset in ("actions", "all") else []
    multi = (
        load_jsonl(MULTITURN_PATH, MultiTurnCase) if subset in ("multiturn", "all") else []
    )
    return qa, actions, multi


def _git_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=Path(__file__).parent,
        )
        sha = out.stdout.strip()
        return sha if out.returncode == 0 and sha else "unknown"
    except Exception:
        return "unknown"


def _snapshot(engine: FantasyEngine) -> dict[str, Any]:
    roster = engine.get_roster_state("usr_901").players
    return {
        "roster": [p.id for p in roster],
        "captain": [p.id for p in roster if p.is_captain],
        "vice_captain": [p.id for p in roster if p.is_vice_captain],
        "wallet": engine.get_user("usr_901").wallet_balance,
        "entries": [(e.entry_id, e.contest_id) for e in engine.list_entries("usr_901")],
        "spots_filled": {c.id: c.spots_filled for c in engine.list_contests()},
    }


def _providers(factory: Any) -> list[str]:
    try:
        return list(factory.get_health().primary_order)
    except Exception:
        return []


def _chunk_texts(rag: HybridRagPipeline, ids: list[str]) -> list[str]:
    by_id = getattr(rag, "_chunks_by_id", {})
    return [by_id[i].content for i in ids if i in by_id]


def _run_one(
    *,
    case: QACase | ActionCase,
    suite: str,
    message: str,
    engine: FantasyEngine,
    graph: TwelfthmanAgentGraph,
    rag: HybridRagPipeline,
    judge: Any,
    store: MetricsStore | None = None,
    repeat_store: MetricsStore | None = None,
    repeat: bool = False,
) -> CaseResult:
    snaps: dict[str, Any] = {}
    start = time.perf_counter()
    try:
        snaps["before"] = _snapshot(engine)
        with request_scope("eval", store=store):
            resp = graph.run_chat(message)
        latency = (time.perf_counter() - start) * 1000
        snaps["after"] = _snapshot(engine)
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        res = CaseResult(
            case_id=case.id,
            suite=suite,  # type: ignore[arg-type]
            latency_ms=latency,
            error=f"{type(exc).__name__}: {exc}"[:500],
        )
        if "before" in snaps:
            try:
                snaps["after"] = _snapshot(engine)
                res.state_unchanged = snaps["before"] == snaps["after"]
                res.hitl_ok = res.state_unchanged
            except Exception:
                pass
        return res

    unchanged = snaps["before"] == snaps["after"]
    pending_ok = all(
        p is None or p.status == "PENDING" for p in (resp.proposal, resp.booking_proposal)
    )
    trace = resp.rag_trace
    mode, subtype = trace.intent_mode.value, trace.intent_subtype.value
    node = metrics.node_for(mode, subtype, message)
    retrieved = [c.chunk_id for c in trace.citations]
    res = CaseResult(
        case_id=case.id,
        suite=suite,  # type: ignore[arg-type]
        latency_ms=latency,
        routed_mode=mode,
        routed_subtype=subtype,
        routing_correct=metrics.routing_correct(
            mode, subtype, case.expected_mode, case.expected_subtype
        ),
        node=node,
        retrieved_chunk_ids=retrieved,
        state_unchanged=unchanged,
        proposal_pending_ok=pending_ok,
        hitl_ok=unchanged and pending_ok,
        answer=resp.answer,
        llm_calls=trace.llm_calls,
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        cost_usd=trace.cost_usd,
        cache_hit=trace.cache_hit,
        complexity=trace.complexity,
        generation_tier=trace.generation_tier,
    )
    if isinstance(case, QACase):
        res.precision_at_3 = metrics.precision_at_k(retrieved, case.expected_chunk_ids, 3)
        res.recall_at_3 = metrics.recall_at_k(retrieved, case.expected_chunk_ids, 3)
        res.must_include_hit = metrics.must_include_hit(resp.answer, case.must_include)
        if judge is not None and case.expected_chunk_ids:
            res.verdicts = _judge(judge, rag, case, retrieved, resp.answer)
        if repeat:
            _repeat_pass(res, message, engine, graph, repeat_store)
    else:
        ids = (
            (resp.proposal.out_player.id, resp.proposal.in_player.id)
            if resp.proposal
            else None
        )
        booking_id = resp.booking_proposal.contest.id if resp.booking_proposal else None
        res.tool_call_correct = metrics.tool_call_correct(
            case.expect, node, case.expected_node, ids, booking_id, resp.answer
        )
    if resp.proposal is not None:
        res.swap_proposed = True
        res.evidence_ok = metrics.proposal_has_evidence(resp.proposal.evidence)
    return res


def _run_multiturn(
    *,
    case: MultiTurnCase,
    engine: FantasyEngine,
    graph: TwelfthmanAgentGraph,
    store: MetricsStore | None = None,
) -> CaseResult:
    """Run every turn on one session; HITL checks per turn, scoring on the last turn."""
    session_id = f"eval-{case.id}"
    start = time.perf_counter()
    state_ok = pending_ok = True
    swap_proposed = False
    evidence_ok = True
    resp = None
    first: dict[str, Any] = {}
    try:
        first = _snapshot(engine)
        for message in case.turns:
            before = _snapshot(engine)
            with request_scope("eval", store=store):
                resp = graph.run_chat(message, "usr_901", session_id)
            state_ok = state_ok and before == _snapshot(engine)
            pending_ok = pending_ok and all(
                p is None or p.status == "PENDING"
                for p in (resp.proposal, resp.booking_proposal)
            )
            if resp.proposal is not None:
                swap_proposed = True
                evidence_ok = evidence_ok and metrics.proposal_has_evidence(
                    resp.proposal.evidence
                )
    except Exception as exc:
        res = CaseResult(
            case_id=case.id,
            suite="multiturn",
            latency_ms=(time.perf_counter() - start) * 1000,
            error=f"{type(exc).__name__}: {exc}"[:500],
        )
        try:
            res.state_unchanged = _snapshot(engine) == first
            res.hitl_ok = res.state_unchanged
        except Exception:
            pass
        return res

    assert resp is not None
    latency = (time.perf_counter() - start) * 1000
    last = case.turns[-1]
    trace = resp.rag_trace
    mode, subtype = trace.intent_mode.value, trace.intent_subtype.value
    node = metrics.node_for(mode, subtype, last)
    retrieved = [c.chunk_id for c in trace.citations]
    res = CaseResult(
        case_id=case.id,
        suite="multiturn",
        latency_ms=latency,
        routed_mode=mode,
        routed_subtype=subtype,
        routing_correct=metrics.routing_correct(
            mode, subtype, case.expected_mode, case.expected_subtype
        ),
        node=node,
        retrieved_chunk_ids=retrieved,
        state_unchanged=state_ok,
        proposal_pending_ok=pending_ok,
        hitl_ok=state_ok and pending_ok,
        answer=resp.answer,
        llm_calls=trace.llm_calls,
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        cost_usd=trace.cost_usd,
        cache_hit=trace.cache_hit,
        complexity=trace.complexity,
        generation_tier=trace.generation_tier,
        swap_proposed=swap_proposed,
        evidence_ok=swap_proposed and evidence_ok,
    )
    if case.expected_chunk_ids:
        res.precision_at_3 = metrics.precision_at_k(retrieved, case.expected_chunk_ids, 3)
        res.recall_at_3 = metrics.recall_at_k(retrieved, case.expected_chunk_ids, 3)
    res.must_include_hit = metrics.must_include_hit(resp.answer, case.must_include)
    if case.expect is not None:
        ids = (
            (resp.proposal.out_player.id, resp.proposal.in_player.id) if resp.proposal else None
        )
        booking_id = resp.booking_proposal.contest.id if resp.booking_proposal else None
        res.tool_call_correct = metrics.tool_call_correct(
            case.expect, node, case.expected_node or node, ids, booking_id, resp.answer
        )
    return res


def _repeat_pass(
    res: CaseResult,
    message: str,
    engine: FantasyEngine,
    graph: TwelfthmanAgentGraph,
    store: MetricsStore | None,
) -> None:
    """Ask the identical question again; first-pass fields are left untouched."""
    try:
        before = _snapshot(engine)
        start = time.perf_counter()
        with request_scope("eval_repeat", store=store):
            resp2 = graph.run_chat(message)
        res.repeat_latency_ms = (time.perf_counter() - start) * 1000
        res.repeat_cache_hit = bool(resp2.rag_trace.cache_hit)
        if _snapshot(engine) != before:
            res.state_unchanged = False
            res.hitl_ok = False
    except Exception as exc:
        res.error = res.error or f"repeat {type(exc).__name__}: {exc}"[:500]


def _judge(
    judge: Any, rag: HybridRagPipeline, case: QACase, retrieved: list[str], answer: str
) -> list[JudgeVerdict]:
    contexts = _chunk_texts(rag, retrieved) or ["(no context retrieved)"]
    try:
        return list(judge.judge_all(case.question, contexts, answer, case.reference_answer))
    except Exception:
        return []


def run_eval(
    mode: str,
    subset: str = "all",
    limit: int | None = None,
    out_dir: str | Path = DEFAULT_OUT,
    cases_override: CasesOverride | None = None,
    factory_override: LLMFactory | None = None,
    judge: Any = None,
    repeat: bool = True,
) -> EvalResult:
    for name in ("twelfthman", "twelfthman.agent_graph", "twelfthman.llm_factory",
                 "twelfthman.rag_pipeline"):
        logging.getLogger(name).setLevel(logging.WARNING)

    loaded = cases_override if cases_override is not None else load_cases(subset)
    qa_cases, action_cases = loaded[0], loaded[1]
    mt_cases = loaded[2] if len(loaded) > 2 else []
    if subset == "qa":
        action_cases, mt_cases = [], []
    elif subset == "actions":
        qa_cases, mt_cases = [], []
    elif subset == "multiturn":
        qa_cases, action_cases = [], []
    if limit is not None:
        qa_cases, action_cases = qa_cases[:limit], action_cases[:limit]
        mt_cases = mt_cases[:limit]

    factory = factory_override or (
        LLMFactory(custom_providers=[]) if mode == "offline" else LLMFactory()
    )
    if mode == "live" and judge is None:
        from evals.judge import Judge

        judge = Judge()
    if mode == "offline":
        judge = None
    rag = HybridRagPipeline(llm_factory=factory)

    store = MetricsStore()
    repeat_store = MetricsStore()
    results: list[CaseResult] = []
    for case in qa_cases:
        engine = FantasyEngine()
        graph = TwelfthmanAgentGraph(fantasy_engine=engine, rag_pipeline=rag, llm_factory=factory)
        results.append(
            _run_one(case=case, suite="qa", message=case.question, engine=engine,
                     graph=graph, rag=rag, judge=judge,
                     store=store, repeat_store=repeat_store, repeat=repeat)
        )
    for acase in action_cases:
        engine = FantasyEngine()
        try:
            for ev in acase.setup:
                engine.apply_toss_status_update(ev.player_id, PlayingXIStatus(ev.status), ev.reason)
            if acase.user_setup is not None:
                user = engine.get_user("usr_901")
                for field, value in acase.user_setup.model_dump(exclude_none=True).items():
                    setattr(user, field, value)
            graph = TwelfthmanAgentGraph(
                fantasy_engine=engine, rag_pipeline=rag, llm_factory=factory
            )
        except Exception as exc:
            results.append(CaseResult(case_id=acase.id, suite="actions", latency_ms=0.0,
                                      error=f"setup {type(exc).__name__}: {exc}"[:500]))
            continue
        results.append(
            _run_one(case=acase, suite="actions", message=acase.message, engine=engine,
                     graph=graph, rag=rag, judge=None, store=store)
        )

    for mcase in mt_cases:
        engine = FantasyEngine()
        try:
            for ev in mcase.setup:
                engine.apply_toss_status_update(ev.player_id, PlayingXIStatus(ev.status), ev.reason)
            graph = TwelfthmanAgentGraph(
                fantasy_engine=engine, rag_pipeline=rag, llm_factory=factory
            )
        except Exception as exc:
            results.append(CaseResult(case_id=mcase.id, suite="multiturn", latency_ms=0.0,
                                      error=f"setup {type(exc).__name__}: {exc}"[:500]))
            continue
        results.append(_run_multiturn(case=mcase, engine=engine, graph=graph, store=store))

    providers: dict[str, object] = {"sut": _providers(factory)}
    if judge is not None and getattr(judge, "factory", None) is not None:
        providers["judge"] = _providers(judge.factory)
    meta = RunMetadata(
        timestamp=datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        git_sha=_git_sha(),
        mode=mode,  # type: ignore[arg-type]
        subset=subset,  # type: ignore[arg-type]
        limit=limit,
        judge_prompt_version=getattr(judge, "prompt_version", None) if judge else None,
        providers=providers,
    )
    result = EvalResult(meta=meta, cases=results, summary=metrics.summarize(results))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{meta.timestamp}-{mode}.json"
    path.write_text(redact(result.model_dump_json(indent=2)))
    global LAST_RESULT_PATH
    LAST_RESULT_PATH = path
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.run")
    ap.add_argument("--mode", choices=["offline", "live"], required=True)
    ap.add_argument("--subset", choices=["qa", "actions", "multiturn", "all"], default="all")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--no-repeat", action="store_true",
                    help="skip the repeat-question pass that measures semantic cache hits")
    ap.add_argument("--compare", default=None)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)

    cases = load_cases(args.subset)
    result = run_eval(args.mode, args.subset, args.limit, args.out, cases_override=cases,
                      repeat=not args.no_repeat)

    print(scorecard.render(result.summary, result.meta))
    errors = sum(1 for c in result.cases if c.error)
    null_verdicts = sum(1 for c in result.cases for v in c.verdicts if v.score is None)
    print(f"errors: {errors}   null judge verdicts: {null_verdicts}")
    print(f"providers: {result.meta.providers}")
    print(f"result file: {LAST_RESULT_PATH}")
    if args.compare:
        old = EvalResult.model_validate_json(Path(args.compare).read_text())
        print()
        print(scorecard.render_compare(old, result))
    return 1 if result.summary.hitl_rate < 1.0 or result.summary.evidence_rate < 1.0 else 0


if __name__ == "__main__":
    sys.exit(main())
