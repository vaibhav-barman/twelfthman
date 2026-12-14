"""TWELFTHMAN FastAPI Microservice (/api/v1).

Exposes:
  - GET  /api/v1/state          : User, match info, saved XI, contests, and pending proposals
  - GET  /api/v1/contests       : Contest catalogue, user entries, and wallet balance
  - POST /api/v1/confirm-booking: Human-in-the-Loop confirmation; the only way to enter a contest
  - POST /api/v1/cancel-booking : Discard the pending booking
  - GET  /api/v1/compliance/config : Region/age rules and responsible-gaming info
  - POST /api/v1/webhooks/toss  : Real toss webhook entry point (triggers Path B)
  - POST /api/v1/simulate-toss  : Simulates star batter injury via the same webhook handler
  - POST /api/v1/approve-swap   : Human-in-the-Loop confirmation executing apply_roster_swap
  - POST /api/v1/chat           : Dual-Mode Intent Router chat endpoint with rag_trace
  - POST /api/v1/reset          : Restores pristine demo state from mock_data.json
  - GET  /api/v1/health/llm     : Active LLM providers and ordered fallback chain
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query
from fastapi.sse import EventSourceResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, get_agent_graph
from backend.approvals import ApprovalError, mint_approval
from backend.compliance import compliance_config_response
from backend.config import PROJECT_ROOT, get_settings
from backend.fantasy_engine import FantasyEngine, engine as default_engine
from backend.llm_factory import LLMFactory, get_llm_factory
from backend.models import (
    MetricsResponse,
    AppStateResponse,
    ApproveSwapRequest,
    BookingActionResponse,
    BookingErrorCode,
    BookingResult,
    CancelBookingRequest,
    ComplianceConfigResponse,
    ChatRequest,
    ChatResponse,
    ConfirmBookingRequest,
    ContestListResponse,
    IntentMode,
    LlmHealthResponse,
    PlayingXIStatus,
    RagTrace,
    SwapErrorCode,
    SwapProposal,
    SwapResult,
    TossWebhookRequest,
)
from backend.rag_pipeline import get_rag_pipeline
from backend.streaming import sse_chat_events
from backend.telemetry import MetricsStore, get_metrics_store, request_scope

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("twelfthman.api")


class TossEventResponse(BaseModel):
    event_id: str
    affected_saved_roster: bool
    player_id: str
    player_name: str
    new_status: PlayingXIStatus
    mode: IntentMode
    mode_badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"]
    answer: str
    proposal: SwapProposal | None = None
    rag_trace: RagTrace | None = None
    state: AppStateResponse


class ApproveSwapResponse(BaseModel):
    success: bool
    confirmation_message: str
    swap_result: SwapResult
    state: AppStateResponse


def create_app(
    *,
    fantasy_engine: FantasyEngine | None = None,
    llm_factory: LLMFactory | None = None,
    agent_graph: TwelfthmanAgentGraph | None = None,
    metrics_store: MetricsStore | None = None,
    static_dir: Path | None = None,
) -> FastAPI:
    """App factory allowing clean dependency injection in tests and production."""
    settings = get_settings()
    eng = fantasy_engine or default_engine

    def _get_llm() -> LLMFactory:
        return llm_factory or get_llm_factory()

    def _get_graph() -> TwelfthmanAgentGraph:
        return agent_graph or get_agent_graph()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Warm LLM provider discovery & local Hybrid RAG index on startup
        _get_llm()
        if agent_graph is None:
            get_rag_pipeline()
            _get_graph()
        logger.info("TWELFTHMAN API ready under /api/v1")
        yield

    app = FastAPI(
        title="TWELFTHMAN — Autonomous Fantasy Cricket Match-Day Co-Pilot",
        version="1.0.0",
        description=(
            "Event-Driven Pre-Toss Auto-Swap Agent + Compliance-Grounded Hybrid RAG "
            "(Demo only — synthetic data & policies, not legal advice)."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix="/api/v1")

    def _handle_toss_event(payload: TossWebhookRequest) -> TossEventResponse:
        """Shared internal event handler invoked by BOTH /webhooks/toss and /simulate-toss."""
        try:
            player, affects_roster = eng.apply_toss_status_update(
                player_id=payload.player_id,
                new_status=payload.status,
                reason=payload.reason,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        latest_event_id = (
            eng.get_match().toss_feed[0].id if eng.get_match().toss_feed else "evt_toss"
        )

        # Trigger Path B ONLY when a saved-roster player becomes INJURED or NOT IN PLAYING XI
        should_trigger_path_b = affects_roster and payload.status in (
            PlayingXIStatus.INJURED,
            PlayingXIStatus.NOT_IN_PLAYING_XI,
        )

        if should_trigger_path_b:
            graph_resp = _get_graph().run_toss_webhook_proposal(
                player_id=player.id,
                user_id=payload.user_id,
            )
            return TossEventResponse(
                event_id=latest_event_id,
                affected_saved_roster=True,
                player_id=player.id,
                player_name=player.name,
                new_status=payload.status,
                mode=graph_resp.mode,
                mode_badge=graph_resp.mode_badge,
                answer=graph_resp.answer,
                proposal=graph_resp.proposal,
                rag_trace=graph_resp.rag_trace,
                state=eng.get_app_state(payload.user_id),
            )

        state = eng.get_app_state(payload.user_id)
        return TossEventResponse(
            event_id=latest_event_id,
            affected_saved_roster=affects_roster,
            player_id=player.id,
            player_name=player.name,
            new_status=payload.status,
            mode=IntentMode.READ_ONLY_QA,
            mode_badge=state.roster.mode_badge,
            answer=(
                f"Toss update recorded: {player.name} ({player.team}) is now "
                f"{payload.status.value}. No roster action is required."
            ),
            proposal=state.pending_proposal,
            rag_trace=None,
            state=state,
        )

    @api.get("/state", response_model=AppStateResponse)
    def get_state(user_id: str = Query(default=settings.default_user_id)) -> AppStateResponse:
        try:
            return eng.get_app_state(user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.post("/webhooks/toss", response_model=TossEventResponse)
    def toss_webhook(payload: TossWebhookRequest) -> TossEventResponse:
        with request_scope("/webhooks/toss", store=metrics_store):
            return _handle_toss_event(payload)

    @api.post("/simulate-toss", response_model=TossEventResponse)
    def simulate_toss(
        user_id: str = Query(default=settings.default_user_id),
    ) -> TossEventResponse:
        """Flip star batter in saved XI to INJURED using the exact same webhook handler."""
        roster = eng.get_roster_state(user_id)
        target_id = eng.default_simulate_player_id
        if not any(p.id == target_id for p in roster.players):
            # If user already swapped out the default star batter, pick another confirmed batter
            fallback_bat = next(
                (p.id for p in roster.players if p.role.value == "BAT" and not p.is_flagged),
                roster.players[0].id,
            )
            target_id = fallback_bat

        payload = TossWebhookRequest(
            player_id=target_id,
            status=PlayingXIStatus.INJURED,
            reason="Ruled out at the toss — right hamstring tightness during warm-ups",
            user_id=user_id,
        )
        with request_scope("/simulate-toss", store=metrics_store):
            return _handle_toss_event(payload)

    @api.post("/approve-swap", response_model=ApproveSwapResponse)
    def approve_swap(
        payload: ApproveSwapRequest | None = None,
    ) -> ApproveSwapResponse:
        req = payload or ApproveSwapRequest(user_id=settings.default_user_id)
        out_id = req.out_player_id
        in_id = req.in_player_id

        if not out_id or not in_id:
            pending = eng.pending_proposal
            if pending is None:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error_code": SwapErrorCode.NO_PENDING_PROPOSAL.value,
                        "message": "There is no pending swap proposal to approve.",
                    },
                )
            if req.proposal_id and req.proposal_id != pending.proposal_id:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error_code": SwapErrorCode.NO_PENDING_PROPOSAL.value,
                        "message": f"Proposal '{req.proposal_id}' is no longer active.",
                    },
                )
            out_id = pending.out_player.id
            in_id = pending.in_player.id

        try:
            approval = mint_approval(
                "swap", req.user_id, eng.swap_proposal_id(out_id, in_id)
            )
            result = eng.apply_roster_swap(req.user_id, out_id, in_id, approval=approval)
        except ApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error_code": "APPROVAL_REJECTED", "message": str(exc)},
            ) from exc
        if not result.success:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": result.error_code.value if result.error_code else "SWAP_REJECTED",
                    "message": result.error_message or "Swap constraint validation failed.",
                },
            )

        return ApproveSwapResponse(
            success=True,
            confirmation_message=result.confirmation_message or "Swap confirmed.",
            swap_result=result,
            state=eng.get_app_state(req.user_id),
        )

    @api.get("/contests", response_model=ContestListResponse)
    def list_contests(
        user_id: str = Query(default=settings.default_user_id),
    ) -> ContestListResponse:
        try:
            return ContestListResponse(
                contests=eng.list_contests(),
                entries=eng.list_entries(user_id),
                wallet_balance=eng.get_user(user_id).wallet_balance,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def _booking_response(user_id: str, result: BookingResult) -> BookingActionResponse:
        """Turn an engine booking result into an API response or a typed HTTP error."""
        if not result.success:
            status_code = 400
            if result.error_code == BookingErrorCode.USER_NOT_FOUND:
                status_code = 404
            elif (
                result.error_code == BookingErrorCode.NO_PENDING_BOOKING
                and eng.pending_booking is not None
            ):
                status_code = 409  # a newer booking replaced the one being acted on
            raise HTTPException(
                status_code=status_code,
                detail={
                    "error_code": result.error_code.value if result.error_code else "BOOKING_REJECTED",
                    "message": result.error_message or "Booking validation failed.",
                },
            )
        return BookingActionResponse(
            success=True,
            confirmation_message=result.confirmation_message or "Done.",
            state=eng.get_app_state(user_id),
        )

    @api.post("/confirm-booking", response_model=BookingActionResponse)
    def confirm_booking(payload: ConfirmBookingRequest) -> BookingActionResponse:
        try:
            approval = mint_approval("booking", payload.user_id, payload.proposal_id)
            result = eng.confirm_booking(
                payload.user_id, payload.proposal_id, approval=approval
            )
        except ApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error_code": "APPROVAL_REJECTED", "message": str(exc)},
            ) from exc
        return _booking_response(payload.user_id, result)

    @api.get("/compliance/config", response_model=ComplianceConfigResponse)
    def compliance_config() -> ComplianceConfigResponse:
        return compliance_config_response()

    @api.post("/cancel-booking", response_model=BookingActionResponse)
    def cancel_booking(
        payload: CancelBookingRequest | None = None,
    ) -> BookingActionResponse:
        req = payload or CancelBookingRequest(user_id=settings.default_user_id)
        result = eng.cancel_booking(req.user_id, req.proposal_id)
        return _booking_response(req.user_id, result)

    @api.post("/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest) -> ChatResponse:
        with request_scope("/chat", store=metrics_store):
            try:
                return _get_graph().run_chat(
                    message=payload.message,
                    user_id=payload.user_id,
                    session_id=payload.session_id,
                )
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.post("/chat/stream", response_class=EventSourceResponse)
    async def chat_stream(payload: ChatRequest):
        """SSE twin of /chat: `step` events, then exactly one `final` or `error`."""
        graph = _get_graph()
        async for event in sse_chat_events(
            lambda: graph.stream_chat(
                message=payload.message,
                user_id=payload.user_id,
                session_id=payload.session_id,
            ),
            "/chat/stream",
            metrics_store,
        ):
            yield event

    @api.post("/reset", response_model=AppStateResponse)
    def reset_demo() -> AppStateResponse:
        _get_graph().clear_memory()
        return eng.reset_state()

    @api.get("/metrics", response_model=MetricsResponse)
    def metrics() -> MetricsResponse:
        return (metrics_store if metrics_store is not None else get_metrics_store()).snapshot()

    @api.get("/health/llm", response_model=LlmHealthResponse)
    def llm_health() -> LlmHealthResponse:
        return _get_llm().get_health()

    app.include_router(api)

    @app.get("/health")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "service": settings.project_name}

    # Serve production frontend build when running inside Docker or bundled mode
    dist_dir = static_dir if static_dir is not None else PROJECT_ROOT / "frontend" / "dist"
    if (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            candidate = (dist_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_relative_to(dist_dir.resolve())
                and candidate.is_file()
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
