"""Task 3.2: evidence-backed swap proposals (policy chunks, stats item, number guard)."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, numbers_are_grounded
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import (
    IntentClassification,
    IntentMode,
    IntentSubtype,
    PlayingXIStatus,
    SwapRationale,
)
from backend.rag_pipeline import HybridRagPipeline

CHAT = "Swap out my injured batter for the top recommended replacement"


class _Fake:
    def __init__(self, rationale: SwapRationale | None = None, fail: bool = False) -> None:
        self.rationale = rationale
        self.fail = fail

    def invoke(self, payload: Any) -> Any:
        raise RuntimeError("no text path")

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if self.fail:
                raise RuntimeError("outage")
            if schema is SwapRationale and self.rationale is not None:
                return self.rationale
            if schema is IntentClassification:
                return IntentClassification(
                    mode=IntentMode.ACTION_PROPOSAL,
                    subtype=IntentSubtype.ROSTER_SWAP,
                    rationale="swap",
                    confidence=0.9,
                )
            raise RuntimeError(f"unsupported {schema}")

        return RunnableLambda(_run)


def _graph(fake: _Fake) -> tuple[FantasyEngine, TwelfthmanAgentGraph]:
    eng = FantasyEngine()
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
    return eng, TwelfthmanAgentGraph(fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory)


def _chat(graph: TwelfthmanAgentGraph, eng: FantasyEngine):
    eng.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring")
    return graph.run_chat(CHAT, user_id="usr_901")


def _webhook(graph: TwelfthmanAgentGraph, eng: FantasyEngine):
    eng.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring")
    return graph.run_toss_webhook_proposal("ind_bat_1", user_id="usr_901")


def _assert_evidence(resp: Any) -> None:
    prop = resp.proposal
    assert prop is not None and prop.status == "PENDING"
    kinds = [e.kind for e in prop.evidence]
    assert kinds.count("stats") == 1
    assert kinds.count("policy") >= 1
    for e in prop.evidence:
        if e.kind == "policy":
            assert e.chunk_id and e.source_file and len(e.excerpt) <= 240
    stats = next(e for e in prop.evidence if e.kind == "stats")
    assert stats.section_title == "Player stats (deterministic engine)"
    assert f"{prop.in_player.credits:.1f}" in stats.excerpt


@pytest.mark.parametrize("runner", [_chat, _webhook])
def test_proposal_has_policy_and_one_stats_item(runner) -> None:
    eng, graph = _graph(_Fake(rationale=SwapRationale(summary="Approve to swap.")))
    resp = runner(graph, eng)
    _assert_evidence(resp)
    assert any(p.id == "ind_bat_1" for p in eng.get_roster_state("usr_901").players)


def test_fabricated_chunk_id_dropped_and_cited_first() -> None:
    eng, graph = _graph(_Fake())
    base = _chat(graph, eng)
    real = [e.chunk_id for e in base.proposal.evidence if e.kind == "policy"]
    last = real[-1]

    eng2, graph2 = _graph(
        _Fake(SwapRationale(summary="Solid swap.", key_factors=["Better form"],
                            cited_chunk_ids=["made_up__chunk", last]))
    )
    resp = _chat(graph2, eng2)
    ids = [e.chunk_id for e in resp.proposal.evidence if e.kind == "policy"]
    assert "made_up__chunk" not in ids
    assert ids[0] == last
    assert resp.proposal.key_factors == ["Better form"]
    assert resp.proposal.explanation == "Solid swap."


def test_fabricated_number_falls_back_to_template() -> None:
    eng, graph = _graph(
        _Fake(SwapRationale(summary="He averages 987.65 here.", key_factors=["ok"]))
    )
    resp = _chat(graph, eng)
    assert "987.65" not in resp.proposal.explanation
    assert "Deterministic Engine Recommendation" in resp.proposal.explanation
    assert resp.proposal.key_factors and "ok" not in resp.proposal.key_factors
    _assert_evidence(resp)


def test_fabricated_number_in_key_factor_falls_back() -> None:
    eng, graph = _graph(
        _Fake(SwapRationale(summary="Fine swap.", key_factors=["Scores 777.7 runs"]))
    )
    resp = _chat(graph, eng)
    assert "Deterministic Engine Recommendation" in resp.proposal.explanation
    assert all("777.7" not in f for f in resp.proposal.key_factors)


@pytest.mark.parametrize("runner", [_chat, _webhook])
def test_llm_outage_still_yields_evidence(runner) -> None:
    eng, graph = _graph(_Fake(fail=True))
    resp = runner(graph, eng)
    _assert_evidence(resp)
    assert "Deterministic Engine Recommendation" in resp.proposal.explanation
    assert resp.proposal.key_factors


def test_no_providers_still_yields_evidence() -> None:
    eng = FantasyEngine()
    factory = LLMFactory(custom_providers=[])
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng,
        rag_pipeline=HybridRagPipeline(llm_factory=factory),
        llm_factory=factory,
    )
    _assert_evidence(_webhook(graph, eng))


def test_numbers_are_grounded() -> None:
    assert numbers_are_grounded("Uses 8.5 Cr", "credits 8.50 and 100.0")
    assert not numbers_are_grounded("Uses 9.9 Cr", "credits 8.5")
    assert numbers_are_grounded("no digits", "")
