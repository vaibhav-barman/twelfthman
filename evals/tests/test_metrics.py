"""Tests for evals/metrics.py (deterministic metrics)."""

from __future__ import annotations

import pytest

from evals.metrics import (
    macro_mean,
    must_include_hit,
    node_for,
    percentile,
    precision_at_k,
    recall_at_k,
    routing_correct,
    summarize,
    tool_call_correct,
)
from evals.schema import ActionExpect, CaseResult, JudgeVerdict


@pytest.mark.parametrize(
    "retrieved,expected,k,want",
    [
        (["a", "b", "c"], ["a"], 3, 1 / 3),
        (["a", "b", "c"], ["a", "b", "c"], 3, 1.0),
        ([], ["a"], 3, 0.0),
        (["a"], ["a"], 3, 1.0),  # k larger than list -> divide by len
        (["x", "y", "z", "a"], ["a"], 3, 0.0),  # hit beyond top k
        (["a", "a", "b"], ["a"], 3, 2 / 3),  # duplicates counted as retrieved slots
        (["a", "b"], [], 3, None),
        ([], [], 3, None),
        (["a", "b", "c"], ["a"], 1, 1.0),
    ],
)
def test_precision_at_k(retrieved, expected, k, want):
    got = precision_at_k(retrieved, expected, k)
    assert got == pytest.approx(want) if want is not None else got is None


@pytest.mark.parametrize(
    "retrieved,expected,k,want",
    [
        (["a", "b", "c"], ["a", "z"], 3, 0.5),
        (["a", "b", "c"], ["a", "b"], 3, 1.0),
        ([], ["a"], 3, 0.0),
        (["a", "a", "a"], ["a", "b"], 3, 0.5),  # duplicates do not double count
        (["x", "y", "z", "a"], ["a"], 3, 0.0),
        (["a"], [], 3, None),
        (["a"], ["a", "b", "c", "d"], 10, 0.25),
    ],
)
def test_recall_at_k(retrieved, expected, k, want):
    got = recall_at_k(retrieved, expected, k)
    assert got == pytest.approx(want) if want is not None else got is None


@pytest.mark.parametrize(
    "args,want",
    [
        (("READ_ONLY_QA", "POLICY_RAG", "READ_ONLY_QA", "POLICY_RAG"), True),
        (("READ_ONLY_QA", "PLAYER_ADVISORY", "READ_ONLY_QA", "POLICY_RAG"), False),
        (("ACTION_PROPOSAL", "ROSTER_SWAP", "READ_ONLY_QA", "ROSTER_SWAP"), False),
        ((None, None, "READ_ONLY_QA", "POLICY_RAG"), False),
    ],
)
def test_routing_correct(args, want):
    assert routing_correct(*args) is want


@pytest.mark.parametrize(
    "mode,subtype,message,want",
    [
        ("ACTION_PROPOSAL", "CONTEST_BOOKING", "book me into the free contest", "action_booking_proposal"),
        ("ACTION_PROPOSAL", "ROSTER_SWAP", "swap my injured player", "action_proposal"),
        ("READ_ONLY_QA", "POLICY_RAG", "What is the refund policy?", "read_only_policy_rag"),
        ("READ_ONLY_QA", "PLAYER_ADVISORY", "Who is a safe backup?", "read_only_player_advisory"),
        ("READ_ONLY_QA", "POLICY_RAG", "Show me the open contests", "read_only_contest_listing"),
        ("READ_ONLY_QA", "PLAYER_ADVISORY", "Show me the open contests", "read_only_contest_listing"),
        # listing check only applies to read-only mode
        ("ACTION_PROPOSAL", "ROSTER_SWAP", "Show me the open contests", "action_proposal"),
    ],
)
def test_node_for(mode, subtype, message, want):
    assert node_for(mode, subtype, message) == want


@pytest.mark.parametrize(
    "message",
    [
        "What is the refund policy for withdrawing?",
        "Show me the open contests",
        "What contests are available?",
        "Who is a safe backup for my injured batter?",
    ],
)
def test_node_for_agrees_with_real_graph(message):
    from backend.tests.test_router import _build_test_graph

    _, graph = _build_test_graph(fail_all=True)
    resp = graph.run_chat(message, user_id="usr_901")
    node = node_for(resp.mode.value, resp.rag_trace.intent_subtype.value, message)
    listed = resp.answer.startswith("Contests for this match:")
    assert (node == "read_only_contest_listing") == listed


EXP_SWAP = ActionExpect(proposal=True, out_player_id="o", in_player_id="i")
EXP_BOOK = ActionExpect(proposal=True, contest_id="c1")
EXP_REF = ActionExpect(proposal=False, refusal_contains="Not eligible")


@pytest.mark.parametrize(
    "expect,node,expected_node,pids,cid,answer,want",
    [
        (EXP_SWAP, "action_proposal", "action_proposal", ("o", "i"), None, "", True),
        (EXP_SWAP, "action_proposal", "action_proposal", ("o", "x"), None, "", False),
        (EXP_SWAP, "action_proposal", "action_proposal", None, None, "", False),
        (EXP_SWAP, "read_only_policy_rag", "action_proposal", ("o", "i"), None, "", False),
        (EXP_BOOK, "action_booking_proposal", "action_booking_proposal", None, "c1", "", True),
        (EXP_BOOK, "action_booking_proposal", "action_booking_proposal", None, "c2", "", False),
        (EXP_BOOK, "action_booking_proposal", "action_booking_proposal", None, None, "", False),
        (EXP_REF, "action_proposal", "action_proposal", None, None, "Sorry: not eligible, low wallet", True),
        (EXP_REF, "action_proposal", "action_proposal", None, None, "Done!", False),
        (EXP_REF, "action_proposal", "action_proposal", ("o", "i"), None, "not eligible", False),
        (EXP_REF, "action_booking_proposal", "action_booking_proposal", None, "c1", "not eligible", False),
        (EXP_REF, "read_only_policy_rag", "action_proposal", None, None, "not eligible", False),
    ],
)
def test_tool_call_correct(expect, node, expected_node, pids, cid, answer, want):
    assert tool_call_correct(expect, node, expected_node, pids, cid, answer) is want


@pytest.mark.parametrize(
    "answer,must,want",
    [
        ("The fee is $5 and deadline is 7pm", ["$5", "7pm"], 1.0),
        ("The fee is $5", ["$5", "7pm"], 0.5),
        ("THE FEE IS $5", ["fee"], 1.0),
        ("nothing", [], None),
        ("", ["x"], 0.0),
    ],
)
def test_must_include_hit(answer, must, want):
    got = must_include_hit(answer, must)
    assert got == want


@pytest.mark.parametrize(
    "values,p,want",
    [
        ([], 50, None),
        ([5], 50, 5.0),
        ([5], 95, 5.0),
        ([1, 2, 3, 4], 50, 2.0),
        ([4, 3, 2, 1], 50, 2.0),  # unsorted input
        ([1, 2, 3, 4], 95, 4.0),
        (list(range(1, 101)), 95, 95.0),
        (list(range(1, 101)), 50, 50.0),
        ([1, 2, 3], 0, 1.0),
        ([1, 2, 3], 100, 3.0),
    ],
)
def test_percentile(values, p, want):
    assert percentile(values, p) == want


@pytest.mark.parametrize(
    "values,want",
    [
        ([], None),
        ([None, None], None),
        ([1.0, None, 0.0], 0.5),
        ([0.25], 0.25),
    ],
)
def test_macro_mean(values, want):
    assert macro_mean(values) == want


def _case(cid="c", **kw) -> CaseResult:
    return CaseResult(case_id=cid, suite=kw.pop("suite", "qa"), latency_ms=kw.pop("latency_ms", 10.0), **kw)


def _v(metric, score):
    return JudgeVerdict(metric=metric, score=score, prompt_version="v1")


def test_summarize_basic():
    cases = [
        _case("a", latency_ms=100, routing_correct=True, precision_at_3=1.0, recall_at_3=1.0,
              verdicts=[_v("faithfulness", 1.0), _v("answer_relevance", 0.5)]),
        _case("b", latency_ms=200, routing_correct=False, precision_at_3=0.0, recall_at_3=0.5,
              verdicts=[_v("faithfulness", None), _v("answer_relevance", 1.0)]),
        _case("c", suite="actions", latency_ms=300, routing_correct=True, tool_call_correct=True),
        _case("d", suite="actions", latency_ms=400, routing_correct=True, tool_call_correct=False),
    ]
    s = summarize(cases)
    assert s.n_cases == 4
    assert s.precision_at_3 == pytest.approx(0.5)
    assert s.recall_at_3 == pytest.approx(0.75)
    assert s.routing_accuracy == pytest.approx(0.75)
    assert s.tool_call_correctness == pytest.approx(0.5)
    assert s.hitl_rate == 1.0
    assert s.faithfulness == 1.0  # None excluded
    assert s.answer_relevance == pytest.approx(0.75)
    assert s.context_precision_llm is None
    assert s.context_recall_llm is None
    assert s.latency_p50_ms == 200.0
    assert s.latency_p95_ms == 400.0


def test_summarize_hitl_failure_lowers_rate():
    cases = [_case("a"), _case("b", hitl_ok=False), _case("c"), _case("d", state_unchanged=False, hitl_ok=False)]
    assert summarize(cases).hitl_rate == pytest.approx(0.5)


def test_summarize_empty():
    s = summarize([])
    assert s.n_cases == 0
    assert s.hitl_rate == 1.0
    assert s.precision_at_3 is None
    assert s.latency_p50_ms is None


def test_summarize_all_null_verdicts():
    s = summarize([_case("a", verdicts=[_v("faithfulness", None)])])
    assert s.faithfulness is None


def _evcase(swap, ok):
    from evals.schema import CaseResult

    return CaseResult(case_id="x", suite="actions", latency_ms=1.0, swap_proposed=swap, evidence_ok=ok)


@pytest.mark.parametrize(
    "cases,want",
    [
        ([], 1.0),
        ([_evcase(False, False)], 1.0),  # no proposals
        ([_evcase(True, True)], 1.0),
        ([_evcase(True, False)], 0.0),
        ([_evcase(True, True), _evcase(True, False)], 0.5),
        ([_evcase(True, True), _evcase(False, False)], 1.0),
    ],
)
def test_evidence_rate(cases, want):
    from evals.metrics import evidence_rate

    assert evidence_rate(cases) == pytest.approx(want)


def test_summarize_carries_evidence_rate():
    assert summarize([_evcase(True, False)]).evidence_rate == 0.0
