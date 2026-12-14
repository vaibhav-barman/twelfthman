"""Integration tests for FastAPI /api/v1 endpoints."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.auth import create_access_token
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
from backend.tests.auth_util import auth_headers, login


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


def _create_test_client(eng: FantasyEngine | None = None) -> TestClient:
    eng = eng or FantasyEngine()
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
    return login(TestClient(app))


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
    reset_resp = client.post("/api/v1/reset", headers=auth_headers(client, "usr_901", "admin"))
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
        json={"player_id": "ind_wk_2", "status": "NOT IN PLAYING XI", "reason": "Rested"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["affected_saved_roster"] is False
    assert data["proposal"] is None
    assert data["mode"] == "READ_ONLY_QA"


# --- Contest booking ---


def _stage_via_chat(client: TestClient, message: str = "Book me into the $10 head-to-head") -> dict:
    resp = client.post("/api/v1/chat", json={"message": message})
    assert resp.status_code == 200
    proposal = resp.json()["booking_proposal"]
    assert proposal is not None
    return proposal


def _h2h(payload: dict) -> dict:
    return next(c for c in payload["contests"] if c["id"] == "ct_h2h_10")


def test_booking_lifecycle_chat_confirm_reset() -> None:
    client = _create_test_client()

    before = client.get("/api/v1/state").json()
    assert len(before["contests"]) == 5
    assert len(before["entries"]) == 1
    assert before["pending_booking"] is None

    catalogue = client.get("/api/v1/contests").json()
    assert catalogue["wallet_balance"] == 45.0
    assert catalogue["contests"] == before["contests"]
    assert catalogue["entries"] == before["entries"]

    proposal = _stage_via_chat(client)
    staged = client.get("/api/v1/state").json()
    assert staged["pending_booking"]["proposal_id"] == proposal["proposal_id"]
    assert staged["user"]["wallet_balance"] == 45.0
    assert staged["entries"] == before["entries"]
    assert staged["contests"] == before["contests"]

    confirm = client.post(
        "/api/v1/confirm-booking", json={"proposal_id": proposal["proposal_id"]}
    )
    assert confirm.status_code == 200
    body = confirm.json()
    assert body["success"] is True
    assert body["confirmation_message"]
    assert body["state"]["user"]["wallet_balance"] == 35.0
    assert len(body["state"]["entries"]) == 2
    assert _h2h(body["state"])["spots_filled"] == _h2h(before)["spots_filled"] + 1
    assert body["state"]["pending_booking"] is None

    again = client.post(
        "/api/v1/confirm-booking", json={"proposal_id": proposal["proposal_id"]}
    )
    assert again.status_code == 404  # nothing is pending for you any more
    assert again.json()["detail"]["error_code"] == "PROPOSAL_NOT_FOUND"
    assert client.get("/api/v1/state").json()["user"]["wallet_balance"] == 35.0

    reset = client.post(
        "/api/v1/reset", headers=auth_headers(client, "usr_901", "admin")
    ).json()
    assert reset["user"]["wallet_balance"] == 45.0
    assert reset["entries"] == before["entries"]
    assert reset["contests"] == before["contests"]
    assert reset["pending_booking"] is None


def test_confirm_booking_rejects_stale_missing_and_ineligible_requests() -> None:
    eng = FantasyEngine()
    client = _create_test_client(eng)

    assert client.post("/api/v1/confirm-booking", json={}).status_code == 422

    proposal = _stage_via_chat(client)
    stale = client.post("/api/v1/confirm-booking", json={"proposal_id": "book_deadbeef"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["error_code"] == "NO_PENDING_BOOKING"

    # a token for a user the engine has never heard of cannot touch someone else's proposal
    stranger = client.post(
        "/api/v1/confirm-booking",
        json={"proposal_id": proposal["proposal_id"]},
        headers={"Authorization": f"Bearer {create_access_token('usr_000').access_token}"},
    )
    assert stranger.status_code == 403
    assert stranger.json()["detail"]["error_code"] == "PROPOSAL_FORBIDDEN"

    eng.get_user("usr_901").wallet_balance = 2.0
    broke = client.post(
        "/api/v1/confirm-booking", json={"proposal_id": proposal["proposal_id"]}
    )
    assert broke.status_code == 400
    assert broke.json()["detail"]["error_code"] == "INSUFFICIENT_FUNDS"
    assert broke.json()["detail"]["message"]
    assert eng.get_user("usr_901").wallet_balance == 2.0
    assert len(eng.list_entries("usr_901")) == 1


def test_cancel_booking_endpoint() -> None:
    client = _create_test_client()
    proposal = _stage_via_chat(client)

    cancel = client.post(
        "/api/v1/cancel-booking", json={"proposal_id": proposal["proposal_id"]}
    )
    assert cancel.status_code == 200
    assert cancel.json()["success"] is True
    assert cancel.json()["state"]["pending_booking"] is None
    assert cancel.json()["state"]["user"]["wallet_balance"] == 45.0

    confirm = client.post(
        "/api/v1/confirm-booking", json={"proposal_id": proposal["proposal_id"]}
    )
    assert confirm.status_code == 404
    assert confirm.json()["detail"]["error_code"] == "PROPOSAL_NOT_FOUND"

    nothing = client.post("/api/v1/cancel-booking")
    assert nothing.status_code == 404
    assert nothing.json()["detail"]["error_code"] == "PROPOSAL_NOT_FOUND"


def test_contests_endpoint_rejects_unknown_user() -> None:
    client = _create_test_client()
    forged = {"Authorization": f"Bearer {create_access_token('usr_000').access_token}"}
    assert client.get("/api/v1/contests", headers=forged).status_code == 404
