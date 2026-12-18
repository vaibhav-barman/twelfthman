"""TWELFTHMAN FastAPI Microservice (/api/v1).

Exposes:
Auth: every route except health, compliance config, demo-login, the signed toss webhook and the
SPA needs `Authorization: Bearer <jwt>`; `/reset` needs the admin role. The user id comes from the
token only (any `user_id` in a body or query is ignored).

  - POST /api/v1/auth/demo-login: Exchange a demo user id for a bearer token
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

import hashlib
import hmac
import logging
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from slowapi.util import get_remote_address

from backend.agent_graph import TwelfthmanAgentGraph, get_agent_graph
from backend.approvals import ApprovalError, mint_approval
from backend.auth import create_access_token, current_user
from backend.compliance import compliance_config_response
from backend.config import PROJECT_ROOT, get_settings
from backend.demo_budget import DEMO_LIMIT_MESSAGE, DemoBudget
from backend.fantasy_engine import FantasyEngine
from backend.fantasy_engine import engine as default_engine
from backend.llm_factory import LLMFactory, get_llm_factory
from backend.models import (
    ActionErrorResponse,
    ApproveSwapRequest,
    AppStateResponse,
    AuthUser,
    BaseModel,
    BookingActionResponse,
    BookingErrorCode,
    BookingResult,
    CancelBookingRequest,
    ChatRequest,
    ChatResponse,
    ComplianceConfigResponse,
    ConfirmBookingRequest,
    ContestListResponse,
    DemoLoginRequest,
    ErrorResponse,
    IntentMode,
    IntentSubtype,
    LlmHealthResponse,
    MetricsResponse,
    PlayingXIStatus,
    RagTrace,
    StreamStepEvent,
    SwapErrorCode,
    SwapProposal,
    SwapResult,
    TokenResponse,
    TossWebhookRequest,
    ValidationErrorResponse,
)
from backend.observability import configure_tracing
from backend.rag_pipeline import get_rag_pipeline
from backend.rate_limit import build_limiter, install_rate_limit, ip_key, limit_gate
from backend.security_headers import SecurityHeadersMiddleware
from backend.streaming import sse_chat_events
from backend.telemetry import MetricsStore, get_metrics_store, request_scope

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("twelfthman.api")


def _error(model: type[BaseModel], description: str) -> dict[str, Any]:
    return {"model": model, "description": description}


# Shared documented error responses. Plain `HTTPException(detail="...")` bodies are
# ErrorResponse; the proposal/booking routes raise `detail={error_code, message}`, which
# the frontend reads, so those are documented truthfully as ActionErrorResponse.
R401: dict[int | str, dict[str, Any]] = {401: _error(ErrorResponse, "Missing, invalid or expired bearer token")}
R403_ADMIN: dict[int | str, dict[str, Any]] = {403: _error(ErrorResponse, "Admin role required")}
R429: dict[int | str, dict[str, Any]] = {429: _error(ErrorResponse, "Rate limit exceeded; see Retry-After")}
R_ACTION: dict[int | str, dict[str, Any]] = {
    400: _error(ActionErrorResponse, "The action failed engine validation"),
    403: _error(ActionErrorResponse, "The proposal belongs to another user or approval was rejected"),
    404: _error(ActionErrorResponse, "No pending proposal for this user"),
    409: _error(ActionErrorResponse, "A different proposal is now pending, or the players do not match it"),
}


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
    staged_for: list[str] = []


class ApproveSwapResponse(BaseModel):
    success: bool
    confirmation_message: str
    swap_result: SwapResult
    state: AppStateResponse


def _demo_limit_response() -> ChatResponse:
    """Friendly reply once the daily demo budget is used up; no LLM is called."""
    return ChatResponse(
        answer=DEMO_LIMIT_MESSAGE,
        mode=IntentMode.READ_ONLY_QA,
        mode_badge="Read-Only Q&A Mode",
        rag_trace=RagTrace(
            intent_mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.POLICY_RAG,
            router_provider="demo-limit",
            provider_used="demo-limit",
            model_used="none",
        ),
    )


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
    configure_tracing(settings)  # LangSmith: on only with LANGSMITH_TRACING + a key
    demo_budget = DemoBudget(
        daily_limit=settings.demo_daily_chat_limit,
        per_ip_limit=settings.demo_daily_chat_limit_per_ip,
        path=settings.demo_usage_file or None,
    )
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
        generate_unique_id_function=lambda route: route.name,
        # The CDN-backed docs pages are demo-only; the schema stays available.
        docs_url=None if settings.is_prod else "/docs",
        redoc_url=None if settings.is_prod else "/redoc",
    )

    # An injected settings object must not bypass the Settings validator.
    if settings.is_prod and "*" in settings.cors_origin_list:
        raise RuntimeError("CORS_ORIGINS must not contain '*' when APP_ENV=prod")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # bearer tokens, no cookies
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-TwelfthMan-Signature"],
        expose_headers=["Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
        max_age=600,
    )
    # Added last so it is outermost: headers land on every response, preflights included.
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)

    limiter = build_limiter(settings)
    install_rate_limit(app, limiter)

    def _chat_limit() -> str:
        return settings.rate_limit_chat

    def _login_limit() -> str:
        return settings.rate_limit_login

    def _default_limit() -> str:
        return settings.rate_limit_default

    # Default limit for every API route except those with their own limit and the health probe.
    api = APIRouter(
        prefix="/api/v1",
        dependencies=[
            Depends(
                limit_gate(
                    limiter,
                    _default_limit,
                    "default",
                    skip_paths=frozenset(
                        {
                            "/api/v1/chat",
                            "/api/v1/chat/stream",
                            "/api/v1/auth/demo-login",
                            "/api/v1/health/llm",
                        }
                    ),
                )
            )
        ],
    )

    def _handle_toss_event(
        payload: TossWebhookRequest, *, user_id: str | None
    ) -> TossEventResponse:
        """Shared internal event handler invoked by BOTH /webhooks/toss and /simulate-toss.

        The status change is shared match data. Proposals are staged only for the affected
        users: the calling user for /simulate-toss (`user_id` set), every user whose saved
        XI holds the player for the signed webhook (`user_id` None).
        """
        try:
            player, _ = eng.apply_toss_status_update(
                player_id=payload.player_id,
                new_status=payload.status,
                reason=payload.reason,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        latest_event_id = (
            eng.get_match().toss_feed[0].id if eng.get_match().toss_feed else "evt_toss"
        )

        holders = eng.users_with_player(player.id)
        affected = [u for u in holders if user_id is None or u == user_id]

        # Path B triggers only when a saved-roster player becomes INJURED or NOT IN PLAYING XI
        staged: dict[str, ChatResponse] = {}
        if payload.status in (PlayingXIStatus.INJURED, PlayingXIStatus.NOT_IN_PLAYING_XI):
            for uid in affected:
                staged[uid] = _get_graph().run_toss_webhook_proposal(
                    player_id=player.id, user_id=uid
                )

        # The response is shaped for one viewer: the caller, or (webhook) the first staged user.
        viewer = user_id or next(iter(staged), None) or settings.default_user_id
        state = eng.get_app_state(viewer)
        graph_resp = staged.get(viewer)
        if graph_resp is not None:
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
                state=state,
                staged_for=list(staged),
            )

        return TossEventResponse(
            event_id=latest_event_id,
            affected_saved_roster=bool(affected),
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
            staged_for=list(staged),
        )

    def _owned_pending(
        user_id: str, proposal_id: str | None, kind: Literal["swap", "booking"]
    ) -> None:
        """Ownership gate for approve/confirm/cancel.

        403 when the id exists under another user, 404 PROPOSAL_NOT_FOUND when nothing is
        pending for this user, 409 when the user's own pending proposal has a different id.
        """
        if proposal_id is not None:
            owner = eng.find_pending_owner(proposal_id)
            if owner is not None and owner != user_id:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error_code": "PROPOSAL_FORBIDDEN",
                        "message": "This proposal belongs to another user.",
                    },
                )
        pending = (
            eng.get_pending_proposal(user_id)
            if kind == "swap"
            else eng.get_pending_booking(user_id)
        )
        if pending is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "error_code": "PROPOSAL_NOT_FOUND",
                    "message": "There is no pending proposal for you.",
                },
            )
        if proposal_id is not None and pending.proposal_id != proposal_id:
            code = (
                SwapErrorCode.NO_PENDING_PROPOSAL.value
                if kind == "swap"
                else BookingErrorCode.NO_PENDING_BOOKING.value
            )
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": code,
                    "message": f"Proposal '{proposal_id}' is no longer active.",
                },
            )

    @api.post(
        "/auth/demo-login",
        response_model=TokenResponse,
        tags=["auth"],
        summary="Exchange a demo user id for a bearer token",
        responses={403: _error(ErrorResponse, "Admin demo login is disabled"), **R429},
    )
    @limiter.limit(_login_limit, key_func=ip_key)
    def demo_login(
        request: Request, response: Response, payload: DemoLoginRequest
    ) -> TokenResponse:
        if payload.role == "admin" and not get_settings().demo_admin_login_allowed:
            raise HTTPException(status_code=403, detail="Admin demo login is disabled")
        return create_access_token(payload.user_id, payload.role)

    @api.get(
        "/state",
        response_model=AppStateResponse,
        tags=["state"],
        summary="Get the caller's match, saved XI, contests and pending proposals",
        responses={**R401, 404: _error(ErrorResponse, "Unknown user"), **R429},
    )
    def get_state(user: AuthUser = Depends(current_user)) -> AppStateResponse:
        try:
            return eng.get_app_state(user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.post(
        "/webhooks/toss",
        response_model=TossEventResponse,
        tags=["toss"],
        summary="Receive a signed toss event",
        responses={
            401: _error(ErrorResponse, "Invalid webhook signature"),
            404: _error(ErrorResponse, "Unknown player"),
            422: _error(ValidationErrorResponse, "Body failed validation"),
            503: _error(ErrorResponse, "Webhook disabled (no secret configured in prod)"),
            **R429,
        },
    )
    async def toss_webhook(request: Request) -> TossEventResponse:
        """Signed toss feed: `X-TwelfthMan-Signature: sha256=<hmac of the raw body>`."""
        raw = await request.body()  # the signature covers the raw bytes, before any parsing
        secret = get_settings().effective_webhook_secret()
        if secret is None:
            if get_settings().is_prod:
                raise HTTPException(status_code=503, detail="Toss webhook is disabled")
            logger.warning("WEBHOOK_SECRET is not set; accepting an unsigned toss webhook")
        else:
            header = request.headers.get("X-TwelfthMan-Signature", "")
            expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(header.encode(), expected.encode()):
                raise HTTPException(status_code=401, detail="Invalid webhook signature")
        try:
            payload = TossWebhookRequest.model_validate_json(raw)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False, include_input=False)) from exc  # noqa: E501

        def run() -> TossEventResponse:
            with request_scope("/webhooks/toss", store=metrics_store):
                return _handle_toss_event(payload, user_id=None)

        return await run_in_threadpool(run)

    @api.post(
        "/simulate-toss",
        response_model=TossEventResponse,
        tags=["toss"],
        summary="Simulate the star batter being ruled out at the toss",
        responses={**R401, 404: _error(ErrorResponse, "Unknown user or player"), **R429},
    )
    def simulate_toss(user: AuthUser = Depends(current_user)) -> TossEventResponse:
        """Flip star batter in the caller's saved XI to INJURED using the same event handler."""
        try:
            roster = eng.get_roster_state(user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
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
        )
        with request_scope("/simulate-toss", store=metrics_store):
            return _handle_toss_event(payload, user_id=user.user_id)

    @api.post(
        "/approve-swap",
        response_model=ApproveSwapResponse,
        tags=["roster"],
        summary="Approve the pending roster swap (human-in-the-loop)",
        responses={**R401, **R_ACTION, **R429},
    )
    def approve_swap(
        payload: ApproveSwapRequest | None = None,
        user: AuthUser = Depends(current_user),
    ) -> ApproveSwapResponse:
        req = payload or ApproveSwapRequest()
        uid = user.user_id
        out_id = req.out_player_id
        in_id = req.in_player_id

        if req.proposal_id is not None:
            _owned_pending(uid, req.proposal_id, "swap")
            # Apply exactly what the human approved: the pending proposal's players. Ids in
            # the body may only repeat them; anything else is a different swap.
            pending = eng.get_pending_proposal(uid)
            assert pending is not None
            if (out_id and out_id != pending.out_player.id) or (
                in_id and in_id != pending.in_player.id
            ):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error_code": "PROPOSAL_MISMATCH",
                        "message": "The players do not match the proposal you approved.",
                    },
                )
            out_id = pending.out_player.id
            in_id = pending.in_player.id
        elif not out_id or not in_id:
            _owned_pending(uid, req.proposal_id, "swap")
            pending = eng.get_pending_proposal(uid)
            assert pending is not None
            out_id = pending.out_player.id
            in_id = pending.in_player.id

        try:
            approval = mint_approval("swap", uid, eng.swap_proposal_id(uid, out_id, in_id))
            result = eng.apply_roster_swap(uid, out_id, in_id, approval=approval)
        except ApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error_code": "APPROVAL_REJECTED", "message": str(exc)},
            ) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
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
            state=eng.get_app_state(uid),
        )

    @api.get(
        "/contests",
        response_model=ContestListResponse,
        tags=["booking"],
        summary="List contests, the caller's entries and wallet balance",
        responses={**R401, 404: _error(ErrorResponse, "Unknown user"), **R429},
    )
    def list_contests(user: AuthUser = Depends(current_user)) -> ContestListResponse:
        try:
            return ContestListResponse(
                contests=eng.list_contests(),
                entries=eng.list_entries(user.user_id),
                wallet_balance=eng.get_user(user.user_id).wallet_balance,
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
                and eng.get_pending_booking(user_id) is not None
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

    @api.post(
        "/confirm-booking",
        response_model=BookingActionResponse,
        tags=["booking"],
        summary="Confirm the pending contest booking (human-in-the-loop)",
        responses={**R401, **R_ACTION, **R429},
    )
    def confirm_booking(
        payload: ConfirmBookingRequest, user: AuthUser = Depends(current_user)
    ) -> BookingActionResponse:
        uid = user.user_id
        _owned_pending(uid, payload.proposal_id, "booking")
        try:
            approval = mint_approval("booking", uid, payload.proposal_id)
            result = eng.confirm_booking(uid, payload.proposal_id, approval=approval)
        except ApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error_code": "APPROVAL_REJECTED", "message": str(exc)},
            ) from exc
        return _booking_response(uid, result)

    @api.get(
        "/compliance/config",
        response_model=ComplianceConfigResponse,
        tags=["compliance"],
        summary="Region and age rules plus responsible-gaming info",
        responses={**R429},
    )
    def compliance_config() -> ComplianceConfigResponse:
        return compliance_config_response()

    @api.post(
        "/cancel-booking",
        response_model=BookingActionResponse,
        tags=["booking"],
        summary="Discard the pending contest booking",
        responses={**R401, **R_ACTION, **R429},
    )
    def cancel_booking(
        payload: CancelBookingRequest | None = None,
        user: AuthUser = Depends(current_user),
    ) -> BookingActionResponse:
        req = payload or CancelBookingRequest()
        _owned_pending(user.user_id, req.proposal_id, "booking")
        result = eng.cancel_booking(user.user_id, req.proposal_id)
        return _booking_response(user.user_id, result)

    @api.post(
        "/chat",
        response_model=ChatResponse,
        tags=["chat"],
        summary="Ask the co-pilot (read-only Q&A or staged action proposal)",
        responses={**R401, 404: _error(ErrorResponse, "Unknown user"), **R429},
    )
    @limiter.shared_limit(_chat_limit, scope="chat")
    def chat(
        request: Request,
        response: Response,
        payload: ChatRequest,
        user: AuthUser = Depends(current_user),
    ) -> ChatResponse:
        if demo_budget.try_consume(get_remote_address(request)) != "ok":
            return _demo_limit_response()
        with request_scope("/chat", store=metrics_store):
            try:
                return _get_graph().run_chat(
                    message=payload.message,
                    user_id=user.user_id,
                    session_id=payload.session_id,
                )
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.post(
        "/chat/stream",
        response_class=EventSourceResponse,
        tags=["chat"],
        summary="Stream the co-pilot's steps and answer as server-sent events",
        responses={
            200: {
                "description": "SSE stream: `step` events, then one `final` or `error`",
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
            },
            **{
                code: {
                    "description": spec["description"],
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                        }
                    },
                }
                for code, spec in {**R401, **R429}.items()
            },
        },
        dependencies=[Depends(limit_gate(limiter, _chat_limit, "chat"))],
    )
    async def chat_stream(
        request: Request, payload: ChatRequest, user: AuthUser = Depends(current_user)
    ):
        """SSE twin of /chat: `step` events, then exactly one `final` or `error`."""
        graph = _get_graph()
        if demo_budget.try_consume(get_remote_address(request)) != "ok":
            limited = _demo_limit_response()

            def make_stream() -> Iterator[StreamStepEvent | ChatResponse]:
                return iter([limited])
        else:

            def make_stream() -> Iterator[StreamStepEvent | ChatResponse]:
                return graph.stream_chat(
                    message=payload.message,
                    user_id=user.user_id,
                    session_id=payload.session_id,
                )

        async for event in sse_chat_events(
            make_stream,
            "/chat/stream",
            metrics_store,
        ):
            yield event

    @api.post(
        "/reset",
        response_model=AppStateResponse,
        tags=["admin"],
        summary="Restore the pristine demo state",
        responses={**R401, **R403_ADMIN, **R429},
    )
    def reset_demo(caller: AuthUser = Depends(current_user)) -> AppStateResponse:
        # Admins always; plain users only in demo mode (the UI has no admin login).
        if caller.role != "admin" and not get_settings().demo_admin_login_allowed:
            raise HTTPException(status_code=403, detail="Admin role required")
        _get_graph().clear_memory()
        eng.reset_state()
        return eng.get_app_state(caller.user_id)

    @api.get(
        "/metrics",
        response_model=MetricsResponse,
        tags=["admin"],
        summary="Cost, latency and cache metrics for recent requests",
        responses={**R401, **R429},
    )
    def metrics(_user: AuthUser = Depends(current_user)) -> MetricsResponse:
        return (metrics_store if metrics_store is not None else get_metrics_store()).snapshot()

    @api.get(
        "/health/llm",
        response_model=LlmHealthResponse,
        tags=["health"],
        summary="Active LLM providers and fallback order",
    )
    def llm_health() -> LlmHealthResponse:
        return _get_llm().get_health()

    app.include_router(api)

    @app.get("/health", tags=["health"], summary="Liveness probe")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "service": settings.project_name}

    # Serve production frontend build when running inside Docker or bundled mode
    dist_dir = static_dir if static_dir is not None else PROJECT_ROOT / "frontend" / "dist"
    if (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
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
