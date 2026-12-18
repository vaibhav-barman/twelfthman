"""Strict Pydantic v2 schemas for TWELFTHMAN engine, RAG, LangGraph, and REST API."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel as _PydanticBase
from pydantic import ConfigDict, Field, computed_field


class BaseModel(_PydanticBase):
    """Project base model. Fields with defaults are always present in responses, so the
    serialization (response) JSON schema marks them required; this keeps the generated
    frontend types free of spurious optionals."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class PlayerRole(str, Enum):
    WK = "WK"
    BAT = "BAT"
    AR = "AR"
    BOWL = "BOWL"


class PlayingXIStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    BENCHED = "BENCHED"
    INJURED = "INJURED"
    NOT_IN_PLAYING_XI = "NOT IN PLAYING XI"


class IntentMode(str, Enum):
    READ_ONLY_QA = "READ_ONLY_QA"
    ACTION_PROPOSAL = "ACTION_PROPOSAL"


class IntentSubtype(str, Enum):
    POLICY_RAG = "POLICY_RAG"
    PLAYER_ADVISORY = "PLAYER_ADVISORY"
    ROSTER_SWAP = "ROSTER_SWAP"
    CONTEST_BOOKING = "CONTEST_BOOKING"
    CAPTAIN_PICK = "CAPTAIN_PICK"


class SwapErrorCode(str, Enum):
    USER_NOT_FOUND = "USER_NOT_FOUND"
    OUT_PLAYER_NOT_IN_ROSTER = "OUT_PLAYER_NOT_IN_ROSTER"
    IN_PLAYER_NOT_FOUND = "IN_PLAYER_NOT_FOUND"
    IN_PLAYER_ALREADY_IN_ROSTER = "IN_PLAYER_ALREADY_IN_ROSTER"
    IN_PLAYER_NOT_CONFIRMED = "IN_PLAYER_NOT_CONFIRMED"
    CREDIT_CAP_EXCEEDED = "CREDIT_CAP_EXCEEDED"
    TEAM_LIMIT_EXCEEDED = "TEAM_LIMIT_EXCEEDED"
    ROLE_BALANCE_VIOLATION = "ROLE_BALANCE_VIOLATION"
    NO_ELIGIBLE_REPLACEMENT = "NO_ELIGIBLE_REPLACEMENT"
    NO_PENDING_PROPOSAL = "NO_PENDING_PROPOSAL"


class ContestType(str, Enum):
    HEAD_TO_HEAD = "HEAD_TO_HEAD"
    MEGA = "MEGA"
    SMALL_LEAGUE = "SMALL_LEAGUE"
    FREE = "FREE"


class BookingErrorCode(str, Enum):
    USER_NOT_FOUND = "USER_NOT_FOUND"
    CONTEST_NOT_FOUND = "CONTEST_NOT_FOUND"
    KYC_REQUIRED = "KYC_REQUIRED"
    STATE_RESTRICTED = "STATE_RESTRICTED"
    UNDERAGE = "UNDERAGE"
    AGE_UNVERIFIED = "AGE_UNVERIFIED"
    REGION_NOT_ALLOWED = "REGION_NOT_ALLOWED"
    REGION_UNKNOWN = "REGION_UNKNOWN"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    CONTEST_FULL = "CONTEST_FULL"
    CONTEST_LOCKED = "CONTEST_LOCKED"
    MAX_ENTRIES_REACHED = "MAX_ENTRIES_REACHED"
    ROSTER_INVALID = "ROSTER_INVALID"
    NO_PENDING_BOOKING = "NO_PENDING_BOOKING"


class Player(BaseModel):
    id: str
    name: str
    team: Literal["IND", "AUS"]
    role: PlayerRole
    credits: float = Field(gt=0, le=15.0)
    playing_xi_status: PlayingXIStatus
    recent_form_avg: float = Field(ge=0)
    venue_avg: float = Field(ge=0)
    batting_style: str = ""
    bowling_style: str = ""
    injury_note: str | None = None
    is_captain: bool = False
    is_vice_captain: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def composite_score(self) -> float:
        return round(self.venue_avg + self.recent_form_avg, 2)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_flagged(self) -> bool:
        return self.playing_xi_status != PlayingXIStatus.CONFIRMED


class RosterPlayerView(Player):
    """Player card serialized with computed display fields."""



class UserProfile(BaseModel):
    id: str
    name: str
    state: str
    state_name: str
    kyc_verified: bool
    wallet_balance: float = Field(ge=0)
    active_contest: str
    contest_entry_fee: float = Field(ge=0)
    date_of_birth: date | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def age(self) -> int | None:
        """Whole years as of today; None when no date of birth is on file."""
        if self.date_of_birth is None:
            return None
        today = date.today()
        dob = self.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class PitchReport(BaseModel):
    venue: str
    city: str
    surface: str
    avg_first_innings_score: int
    pace_wicket_share_pct: int
    spin_wicket_share_pct: int
    dew_factor: str
    summary: str


class TossFeedItem(BaseModel):
    id: str
    timestamp: str
    severity: Literal["info", "warning", "alert", "success"]
    source: str
    message: str


class MatchInfo(BaseModel):
    match_id: str
    title: str
    series: str
    format: str
    home_team: str
    away_team: str
    lock_countdown_seconds: int
    toss_status: str
    pitch_report: PitchReport
    toss_feed: list[TossFeedItem] = Field(default_factory=list)


class RosterState(BaseModel):
    user_id: str
    players: list[RosterPlayerView]
    total_credits_used: float
    remaining_credits: float
    credit_cap: float = 100.0
    role_counts: dict[str, int]
    team_counts: dict[str, int]
    flagged_players: list[RosterPlayerView] = Field(default_factory=list)
    mode_badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"]
    has_unconfirmed_player: bool


class ConstraintCheckSummary(BaseModel):
    credit_cap_ok: bool
    resulting_credits_used: float
    resulting_credits_left: float
    role_balance_ok: bool
    resulting_role_counts: dict[str, int]
    max_per_team_ok: bool
    resulting_team_counts: dict[str, int]
    playing_xi_confirmed: bool


class EvidenceItem(BaseModel):
    """One piece of evidence backing a swap proposal (policy chunk or engine stats)."""

    kind: Literal["policy", "stats"]
    chunk_id: str | None = None
    section_title: str
    excerpt: str = ""
    source_file: str | None = None


class SwapRationale(BaseModel):
    """LLM structured output explaining a deterministic swap proposal."""

    summary: str
    key_factors: list[str] = Field(default_factory=list, max_length=4)
    cited_chunk_ids: list[str] = Field(default_factory=list)


class SwapProposal(BaseModel):
    proposal_id: str
    user_id: str
    trigger: Literal["TOSS_WEBHOOK", "USER_CHAT"]
    status: Literal["PENDING", "APPROVED", "DISMISSED"] = "PENDING"
    out_player: RosterPlayerView
    in_player: RosterPlayerView
    credit_impact: float
    remaining_credits_after: float
    venue_avg_delta: float
    form_avg_delta: float
    composite_score_delta: float
    constraints: ConstraintCheckSummary
    explanation: str
    provider_used: str = "deterministic-engine"
    alternatives: list[RosterPlayerView] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    key_factors: list[str] = Field(default_factory=list)


class SwapResult(BaseModel):
    success: bool
    error_code: SwapErrorCode | None = None
    error_message: str | None = None
    confirmation_message: str | None = None
    swapped_out: RosterPlayerView | None = None
    swapped_in: RosterPlayerView | None = None
    credit_delta: float | None = None
    updated_roster: RosterState | None = None


# --- Contest Booking ---


class CaptainCandidate(BaseModel):
    player_id: str
    name: str
    team: str
    role: PlayerRole
    score: float
    reason: str = ""


class CaptainPick(BaseModel):
    """LLM structured output: ids must come from the deterministic candidate set."""

    captain_id: str
    vice_captain_id: str
    rationale: str = ""


class CaptainPickResult(BaseModel):
    captain: CaptainCandidate
    vice_captain: CaptainCandidate
    candidates: list[CaptainCandidate]
    rationale: str
    provider_used: str = "deterministic-engine"


class Contest(BaseModel):
    id: str
    name: str
    type: ContestType
    entry_fee: float = Field(ge=0)
    prize_pool: float = Field(ge=0)
    spots_total: int = Field(gt=0)
    spots_filled: int = Field(ge=0)
    max_entries_per_user: int = Field(ge=1)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def spots_left(self) -> int:
        return max(0, self.spots_total - self.spots_filled)


class ContestEntry(BaseModel):
    entry_id: str
    contest_id: str
    contest_name: str
    entry_fee: float = Field(ge=0)
    team_credits_used: float
    status: Literal["CONFIRMED"] = "CONFIRMED"


class EligibilityCheck(BaseModel):
    code: str
    label: str
    passed: bool
    detail: str
    blocking: bool = True  # False = warning shown on the card, booking still allowed


class BookingProposal(BaseModel):
    """A staged, NOT yet placed contest entry awaiting explicit user confirmation."""

    proposal_id: str
    user_id: str
    status: Literal["PENDING", "CONFIRMED", "CANCELLED"] = "PENDING"
    contest: Contest
    entry_fee: float
    wallet_before: float
    wallet_after: float
    team_size: int
    team_credits_used: float
    checks: list[EligibilityCheck]
    explanation: str
    provider_used: str = "deterministic-engine"


class BookingResult(BaseModel):
    success: bool
    error_code: BookingErrorCode | None = None
    error_message: str | None = None
    confirmation_message: str | None = None
    entry: ContestEntry | None = None
    wallet_balance: float | None = None


# --- Compliance and operator (WS4) ---


class ApprovalToken(BaseModel):
    """Single-use proof of human approval; minted only by the API handlers."""

    token: str
    action: Literal["swap", "booking", "captain"]
    user_id: str
    proposal_id: str
    expires_at: datetime


class OperatorReceipt(BaseModel):
    receipt_id: str
    operator: str = "mock"
    action: Literal["swap", "booking", "captain"]
    user_id: str
    status: Literal["accepted", "rejected"]
    message: str
    created_at: datetime


class RegionRule(BaseModel):
    code: str
    name: str
    min_age: int
    paid_contests_allowed: bool
    notes: str = ""


class HelpLink(BaseModel):
    label: str
    url: str


class ResponsibleGamingInfo(BaseModel):
    helpline_label: str
    helpline_url: str
    links: list[HelpLink] = Field(default_factory=list)
    age_notice: str


class ComplianceConfigResponse(BaseModel):
    mode: Literal["denylist", "allowlist"]
    default_min_age: int
    regions: list[RegionRule]
    responsible_gaming: ResponsibleGamingInfo
    disclaimer: str
    synthetic: bool = True


# --- Structured LLM Outputs ---


class IntentClassification(BaseModel):
    """Strict Pydantic schema for the LangGraph entry Intent Router."""

    mode: IntentMode = Field(
        description=(
            "READ_ONLY_QA for any question about rules, scoring, state compliance, "
            "withdrawals, KYC, or player recommendations with no lineup mutation requested. "
            "ACTION_PROPOSAL ONLY when the user explicitly commands swapping or replacing "
            "a player in their saved fantasy roster, or commands booking / entering / "
            "joining a contest (users may call this placing a bet)."
        )
    )
    intent_subtype: IntentSubtype = Field(
        description=(
            "POLICY_RAG for rules/compliance/scoring/KYC questions, "
            "PLAYER_ADVISORY for read-only player stats or backup recommendations, "
            "ROSTER_SWAP when requesting a concrete roster replacement proposal, "
            "CONTEST_BOOKING when commanding a contest entry to be booked, "
            "CAPTAIN_PICK when asking who to captain / vice-captain (read-only advice)."
        )
    )
    rationale: str = Field(
        description="Brief one-sentence explanation of why this mode was chosen."
    )
    target_player_hint: str | None = Field(
        default=None,
        description="Optional player name, ID, or role hint extracted from the user request.",
    )
    contest_hint: str | None = Field(
        default=None,
        description=(
            "For CONTEST_BOOKING only: the words describing which contest the user wants "
            "(e.g. '$10 head-to-head', 'mega', 'free', 'cheapest')."
        ),
    )


class SubQueries(BaseModel):
    """Stage 2 RAG query decomposition output."""

    queries: list[str] = Field(
        min_length=1,
        max_length=3,
        description="2-3 targeted search sub-queries decomposing the user's question.",
    )


class ChunkRelevanceScore(BaseModel):
    chunk_id: str
    relevance_score: float = Field(ge=0.0, le=10.0)
    reason: str


class RerankResult(BaseModel):
    """Stage 4 RAG LLM reranker output."""

    ranked_chunks: list[ChunkRelevanceScore] = Field(min_length=1)


# --- API Payloads & Observability Traces ---


class FallbackAttempt(BaseModel):
    provider: str
    model: str
    error: str


class CitationItem(BaseModel):
    chunk_id: str
    section_title: str
    doc_type: str
    jurisdiction: str
    source_file: str
    rrf_score: float
    rerank_score: float | None = None
    excerpt: str


class RagTrace(BaseModel):
    intent_mode: IntentMode
    intent_subtype: IntentSubtype
    router_rationale: str = ""
    router_provider: str = "deterministic"
    sub_queries: list[str] = Field(default_factory=list)
    citations: list[CitationItem] = Field(default_factory=list)
    provider_used: str = "deterministic"
    model_used: str = "none"
    fallbacks_tried: list[FallbackAttempt] = Field(default_factory=list)
    # Cost & latency telemetry (docs/specs/cost-latency.md)
    cache_hit: bool = False
    cache_similarity: float | None = None
    complexity: str | None = None
    generation_tier: str | None = None
    latency_ms: float | None = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class QueryComplexityLevel(str, Enum):
    SIMPLE = "SIMPLE"
    COMPLEX = "COMPLEX"
    UNSURE = "UNSURE"


class QueryComplexity(BaseModel):
    """Structured LLM output for the complexity router."""

    level: Literal["SIMPLE", "COMPLEX"]
    rationale: str = ""


class ComplexityDecision(BaseModel):
    level: QueryComplexityLevel
    tier: Literal["fast", "primary"]
    source: Literal["heuristic", "llm", "fallback", "disabled"]
    rationale: str = ""


class CacheStats(BaseModel):
    hits: int = 0
    misses: int = 0
    size: int = 0
    evictions: int = 0


class LLMCallRecord(BaseModel):
    provider: str
    model: str
    tier: str
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    success: bool
    error: str | None = None


class RequestTelemetry(BaseModel):
    request_id: str
    endpoint: str
    started_at: datetime
    latency_ms: float
    llm_calls: list[LLMCallRecord] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cache_hit: bool = False
    complexity: str | None = None
    intent_mode: str | None = None
    failover_hops: int = 0


class MetricsResponse(BaseModel):
    window_size: int = 0
    requests: int = 0
    cache_hits: int = 0
    cache_hit_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    latency_p50_ms: float = 0.0
    latency_p95_ms: float = 0.0
    avg_cost_per_query_usd: float = 0.0
    total_cost_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    llm_calls: int = 0
    failover_hops: int = 0
    model_mix: dict[str, int] = Field(default_factory=dict)
    complexity_mix: dict[str, int] = Field(default_factory=dict)
    pricing_note: str = "Costs are estimates from backend/pricing.json"


PLAYER_ID_PATTERN = r"^[a-z]{3}_[a-z]{2,4}_\d{1,2}$"
CONTEST_ID_PATTERN = r"^ct_[a-z0-9_]{1,32}$"
PROPOSAL_ID_PATTERN = r"^(prop|book)_[0-9a-f]{8}$"
USER_ID_PATTERN = r"^usr_\d{3,6}$"
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


def _deprecated_user_id() -> Any:
    return Field(
        default=None,
        pattern=USER_ID_PATTERN,
        max_length=16,
        description="Deprecated and ignored: the user comes from the bearer token.",
        json_schema_extra={"deprecated": True},
    )


class TossWebhookRequest(BaseModel):
    player_id: str = Field(max_length=16, pattern=PLAYER_ID_PATTERN)
    status: PlayingXIStatus
    reason: str | None = Field(default=None, max_length=200)
    user_id: str | None = _deprecated_user_id()


class ApproveSwapRequest(BaseModel):
    user_id: str | None = _deprecated_user_id()
    proposal_id: str | None = Field(default=None, max_length=13, pattern=PROPOSAL_ID_PATTERN)
    out_player_id: str | None = Field(default=None, max_length=16, pattern=PLAYER_ID_PATTERN)
    in_player_id: str | None = Field(default=None, max_length=16, pattern=PLAYER_ID_PATTERN)


class ConfirmBookingRequest(BaseModel):
    user_id: str | None = _deprecated_user_id()
    proposal_id: str = Field(max_length=13, pattern=PROPOSAL_ID_PATTERN)


class CancelBookingRequest(BaseModel):
    user_id: str | None = _deprecated_user_id()
    proposal_id: str | None = Field(default=None, max_length=13, pattern=PROPOSAL_ID_PATTERN)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1500)
    user_id: str | None = _deprecated_user_id()
    session_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=SESSION_ID_PATTERN)


class StreamStep(str, Enum):
    ROUTING = "ROUTING"
    CACHE_LOOKUP = "CACHE_LOOKUP"
    RETRIEVING = "RETRIEVING"
    RERANKING = "RERANKING"
    GENERATING = "GENERATING"
    RANKING_PLAYERS = "RANKING_PLAYERS"
    STAGING_PROPOSAL = "STAGING_PROPOSAL"
    PICKING_CAPTAIN = "PICKING_CAPTAIN"


class StreamStepEvent(BaseModel):
    step: StreamStep
    label: str


class StreamErrorEvent(BaseModel):
    message: str


class ChatResponse(BaseModel):
    answer: str
    mode: IntentMode
    mode_badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"]
    proposal: SwapProposal | None = None
    booking_proposal: BookingProposal | None = None
    captain_pick: CaptainPickResult | None = None
    rag_trace: RagTrace
    roster_mutated: bool = False


class AppStateResponse(BaseModel):
    project_name: str = "TWELFTHMAN"
    demo_notice: str = (
        "Demo only — all match data, rosters, and US/Canada compliance policies are "
        "synthetic. Not legal, tax, or financial advice."
    )
    user: UserProfile
    match: MatchInfo
    roster: RosterState
    pending_proposal: SwapProposal | None = None
    available_pool_count: int
    contests: list[Contest] = Field(default_factory=list)
    entries: list[ContestEntry] = Field(default_factory=list)
    pending_booking: BookingProposal | None = None


class BreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class ProviderHealthItem(BaseModel):
    order: int
    provider: str
    model: str
    fast_model: str
    active: bool
    env_var: str
    supported_models: list[str] = Field(default_factory=list)
    breaker_state: BreakerState = BreakerState.CLOSED
    consecutive_failures: int = 0


class LlmHealthResponse(BaseModel):
    status: Literal["ready", "degraded_no_llm"]
    active_count: int
    primary_order: list[str]
    fast_order: list[str]
    providers: list[ProviderHealthItem]


class ContestListResponse(BaseModel):
    contests: list[Contest]
    entries: list[ContestEntry]
    wallet_balance: float


class BookingActionResponse(BaseModel):
    """Response for /confirm-booking and /cancel-booking."""

    success: bool
    confirmation_message: str
    state: AppStateResponse


# --- Auth (task 5.1) ---


class ErrorResponse(BaseModel):
    detail: str
    code: str | None = None


class ActionErrorDetail(BaseModel):
    error_code: str
    message: str


class ActionErrorResponse(BaseModel):
    """Error body of the approve/confirm/cancel routes: `detail` is an object, not a string."""

    detail: ActionErrorDetail


class ValidationErrorItem(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorResponse(BaseModel):
    """422 body of the signed webhook (same shape FastAPI emits for validated bodies)."""

    detail: list[ValidationErrorItem]


class AuthUser(BaseModel):
    user_id: str
    role: Literal["user", "admin"] = "user"


class TokenClaims(BaseModel):
    sub: str
    role: Literal["user", "admin"] = "user"
    iat: int
    exp: int
    iss: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user_id: str
    role: Literal["user", "admin"]


class DemoLoginRequest(BaseModel):
    user_id: Literal["usr_901", "usr_902"]
    role: Literal["user", "admin"] = "user"
