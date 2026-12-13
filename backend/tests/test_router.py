"""Tests for the LangGraph Dual-Mode Intent Router & Structural Isolation Guarantees."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import (
    ChunkRelevanceScore,
    IntentClassification,
    IntentMode,
    IntentSubtype,
    PlayingXIStatus,
    RerankResult,
    SubQueries,
)
from backend.rag_pipeline import HybridRagPipeline

DEMO_CHIP_1 = "Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?"
DEMO_CHIP_2 = "What are the fantasy points for a maiden over and captain?"
DEMO_CHIP_3 = "Who is a safe backup batter under 9.0 credits?"
DEMO_CHIP_4 = "Swap out my injured batter for the top recommended replacement"


class _RouterTestFakeModel:
    """Deterministic fake LLM for router/RAG/advisory/proposal graph tests."""

    def __init__(self, fail_all: bool = False) -> None:
        self._fail_all = fail_all

    def invoke(self, payload: Any) -> Any:
        if self._fail_all:
            raise RuntimeError("Simulated total LLM outage")
        return AIMessage(
            content=(
                "Grounded response verified against policy/stats "
                "[Source: Head-to-Head vs Mega Contests]."
            )
        )

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if self._fail_all:
                raise RuntimeError("Simulated total structured LLM outage")
            if schema is IntentClassification:
                msg_text = str(payload[-1].content) if isinstance(payload, list) else str(payload)
                return heuristic_route_intent(msg_text)
            if schema is SubQueries:
                return SubQueries(queries=["Head-to-Head swap rules", "Texas withdrawal eligibility"])
            if schema is RerankResult:
                return RerankResult(
                    ranked_chunks=[
                        ChunkRelevanceScore(
                            chunk_id="contest_rules__2_head_to_head_vs_mega_contests",
                            relevance_score=9.5,
                            reason="Matches H2H contest rules.",
                        )
                    ]
                )
            raise RuntimeError(f"Unsupported schema {schema}")

        return RunnableLambda(_run)


def _build_test_graph(fail_all: bool = False) -> tuple[FantasyEngine, TwelfthmanAgentGraph]:
    eng = FantasyEngine()
    fake = _RouterTestFakeModel(fail_all=fail_all)
    spec = ProviderSpec(
        name="mock_gemini",
        display_label="Mock Gemini",
        model_id="gemini-4-hydrogen",
        fast_model_id="gemini-3.5-flash-lite",
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=["gemini-4-hydrogen"],
        builder=lambda _m, _t, _r: fake,  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    graph = TwelfthmanAgentGraph(fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory)
    return eng, graph


def test_structural_isolation_path_a_has_no_mutation_or_staging_access() -> None:
    _, graph = _build_test_graph(fail_all=False)
    # Path A read-only facade MUST NOT expose staging or mutation methods
    assert not hasattr(graph.read_only_view, "apply_roster_swap")
    assert not hasattr(graph.read_only_view, "stage_swap_proposal")
    assert not hasattr(graph.read_only_view, "apply_toss_status_update")
    # Path B staging facade MUST NOT expose direct roster mutation
    assert not hasattr(graph.staging_view, "apply_roster_swap")
    assert hasattr(graph.staging_view, "stage_swap_proposal")


@pytest.mark.parametrize("chip", [DEMO_CHIP_1, DEMO_CHIP_2, DEMO_CHIP_3])
def test_demo_chips_1_to_3_route_to_read_only_qa_and_never_mutate_roster(chip: str) -> None:
    eng, graph = _build_test_graph(fail_all=False)
    before_ids = [p.id for p in eng.get_roster_state("usr_901").players]

    resp = graph.run_chat(chip, user_id="usr_901")

    assert resp.mode == IntentMode.READ_ONLY_QA
    assert resp.mode_badge == "Read-Only Q&A Mode"
    assert resp.proposal is None
    assert resp.roster_mutated is False
    assert eng.pending_proposal is None
    after_ids = [p.id for p in eng.get_roster_state("usr_901").players]
    assert after_ids == before_ids


def test_demo_chip_3_uses_player_advisory_lookup() -> None:
    _, graph = _build_test_graph(fail_all=False)
    resp = graph.run_chat(DEMO_CHIP_3, user_id="usr_901")
    assert resp.mode == IntentMode.READ_ONLY_QA
    assert resp.rag_trace.intent_subtype == IntentSubtype.PLAYER_ADVISORY
    assert resp.proposal is None


def test_demo_chip_4_produces_proposal_without_mutating_roster() -> None:
    eng, graph = _build_test_graph(fail_all=False)
    # Flip star batter Suryakumar Yadav to INJURED first
    eng.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring tweak")
    before_ids = [p.id for p in eng.get_roster_state("usr_901").players]

    resp = graph.run_chat(DEMO_CHIP_4, user_id="usr_901")

    assert resp.mode == IntentMode.ACTION_PROPOSAL
    assert resp.mode_badge == "Human-in-the-Loop Action Mode"
    assert resp.roster_mutated is False
    assert resp.proposal is not None
    assert resp.proposal.out_player.id == "ind_bat_1"
    assert resp.proposal.in_player.id == "ind_bat_3"  # Rohit Sharma
    assert resp.proposal.constraints.credit_cap_ok is True
    assert resp.proposal.constraints.max_per_team_ok is True
    assert resp.proposal.constraints.role_balance_ok is True

    # Roster MUST still be unchanged until human clicks Approve Swap
    after_ids = [p.id for p in eng.get_roster_state("usr_901").players]
    assert after_ids == before_ids


def test_total_llm_outage_degrades_gracefully_for_both_paths() -> None:
    eng, graph = _build_test_graph(fail_all=True)

    # Path A: honest "AI temporarily unavailable", heuristic still routes chips 1-3 to READ_ONLY_QA
    qa_resp = graph.run_chat(DEMO_CHIP_1, user_id="usr_901")
    assert qa_resp.mode == IntentMode.READ_ONLY_QA
    assert qa_resp.rag_trace.router_provider == "heuristic-fallback"
    assert "temporarily unavailable" in qa_resp.answer.lower()
    assert qa_resp.proposal is None

    # Path B: deterministic swap proposal STILL generated with templated explanation!
    eng.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring")
    action_resp = graph.run_chat(DEMO_CHIP_4, user_id="usr_901")
    assert action_resp.mode == IntentMode.ACTION_PROPOSAL
    assert action_resp.proposal is not None
    assert action_resp.proposal.out_player.id == "ind_bat_1"
    assert action_resp.proposal.in_player.id == "ind_bat_3"
    assert action_resp.rag_trace.provider_used == "deterministic-template"
    assert "Deterministic Engine Recommendation" in action_resp.answer
    # Still NOT applied automatically
    assert any(p.id == "ind_bat_1" for p in eng.get_roster_state("usr_901").players)
