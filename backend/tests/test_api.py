"""Integration tests for FastAPI /api/v1 endpoints."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.main import create_app
from backend.models import (
    ChunkRelevanceScore,
    IntentClassification,
    RerankResult,
    SubQueries,
)
from backend.rag_pipeline import HybridRagPipeline


class _ApiTestFakeModel:
    def invoke(self, _payload: Any) -> Any:
        return AIMessage(
            content=(
                "Texas residents with verified KYC can withdraw winnings with a $10.00 minimum "
                "[Source: Withdrawal Minimums, Fees, and Payout Timelines]."
            )
        )

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if schema is IntentClassification:
                text = str(payload[-1].content) if isinstance(payload, list) else str(payload)
                return heuristic_route_intent(text)
            if schema is SubQueries:
                return SubQueries(queries=["Head-to-Head swaps before lock", "Texas withdrawal rules"])
            if schema is RerankResult:
                return RerankResult(
                    ranked_chunks=[
                        ChunkRelevanceScore(
                            chunk_id="contest_rules__2_head_to_head_vs_mega_contests",
                            relevance_score=9.5,
                            reason="Relevant",
                        )
                    ]
                )
            raise RuntimeError(f"Unexpected schema {schema}")

        return RunnableLambda(_run)


def _create_test_client() -> TestClient:
    eng = FantasyEngine()
    fake = _ApiTestFakeModel()
    spec = ProviderSpec(
        name="gemini_primary",
        display_label="Gemini Primary",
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
    app = create_app(fantasy_engine=eng, llm_factory=factory, agent_graph=graph)
    return TestClient(app)


def test_full_match_day_api_lifecycle() -> None:
    client = _create_test_client()

    # 1. Health LLM endpoint lists configured providers & order
    health = client.get("/api/v1/health/llm")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["status"] == "ready"
    assert hdata["active_count"] == 1
    assert hdata["primary_order"] == ["gemini_primary (gemini-4-hydrogen)"]

    # 2. Initial state
    state_resp = client.get("/api/v1/state")
    assert state_resp.status_code == 200
    sdata = state_resp.json()
    assert sdata["user"]["name"] == "Aarav"
    assert sdata["roster"]["total_credits_used"] == 98.5
    assert sdata["roster"]["remaining_credits"] == 1.5
    assert sdata["pending_proposal"] is None

    # 3. Read-only chat leaves roster untouched
    chat_resp = client.post(
        "/api/v1/chat",
        json={
            "message": "Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?"
        },
    )
    assert chat_resp.status_code == 200
    cdata = chat_resp.json()
    assert cdata["mode"] == "READ_ONLY_QA"
    assert cdata["proposal"] is None
    assert cdata["rag_trace"]["provider_used"] == "gemini_primary"
    assert len(cdata["rag_trace"]["citations"]) >= 1

    # 4. Simulate toss marks Suryakumar Yadav INJURED and stages Swap Proposal Card
    sim_resp = client.post("/api/v1/simulate-toss")
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["affected_saved_roster"] is True
    assert sim["player_id"] == "ind_bat_1"
    assert sim["new_status"] == "INJURED"
    assert sim["proposal"] is not None
    assert sim["proposal"]["out_player"]["id"] == "ind_bat_1"
    assert sim["proposal"]["in_player"]["id"] == "ind_bat_3"
    # Still NOT mutated until approve-swap
    assert any(p["id"] == "ind_bat_1" for p in sim["state"]["roster"]["players"])

    # 5. Approve swap executes mutation & updates credits cleanly
    approve_resp = client.post("/api/v1/approve-swap", json={})
    assert approve_resp.status_code == 200
    adata = approve_resp.json()
    assert adata["success"] is True
    assert adata["state"]["roster"]["total_credits_used"] == 98.0
    assert adata["state"]["roster"]["remaining_credits"] == 2.0
    assert any(p["id"] == "ind_bat_3" for p in adata["state"]["roster"]["players"])
    assert adata["state"]["pending_proposal"] is None

    # 6. Reset restores pristine 98.5/100.0 Cr state, then invalid swap returns 400 with typed error_code
    reset_resp = client.post("/api/v1/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json()["roster"]["remaining_credits"] == 1.5

    bad_swap_after_reset = client.post(
        "/api/v1/approve-swap",
        json={"out_player_id": "ind_bowl_2", "in_player_id": "aus_bowl_2"},
    )
    assert bad_swap_after_reset.status_code == 400
    assert bad_swap_after_reset.json()["detail"]["error_code"] == "CREDIT_CAP_EXCEEDED"


def test_real_toss_webhook_for_non_roster_player_does_not_stage_swap() -> None:
    client = _create_test_client()
    resp = client.post(
        "/api/v1/webhooks/toss",
        json={"player_id": "aus_wk_1", "status": "NOT IN PLAYING XI", "reason": "Rested"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["affected_saved_roster"] is False
    assert data["proposal"] is None
    assert data["mode"] == "READ_ONLY_QA"
