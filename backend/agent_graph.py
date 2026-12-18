"""LangGraph Dual-Mode Intent Router for TWELFTHMAN.

Architecture:
  Entry Node (`intent_router`) classifies every chat turn into:
    - Path A (`READ_ONLY_QA`):
        * `read_only_policy_rag`   -> 4-stage compliance-grounded Hybrid RAG
        * `read_only_player_advisory` -> Read-only match pool player lookup
        * `read_only_contest_listing` -> Deterministic contest and entry listing
        STRUCTURAL GUARANTEE: Path A receives ONLY `ReadOnlyEngineView` which has
        no reference or access to `stage_swap_proposal` or `apply_roster_swap`.
    - Path B (`ACTION_PROPOSAL`):
        * `action_proposal` -> Deterministic replacement computation + Pending Swap Proposal Card
        HUMAN-IN-THE-LOOP GUARANTEE: Path B receives ONLY `ProposalStagingView` which
        has no access to `apply_roster_swap`. Only POST /api/v1/approve-swap executes swaps.
        * `action_booking_proposal` -> Contest pick + eligibility checks + Pending Booking
        Card. It receives ONLY `BookingStagingView`, which has no access to
        `confirm_booking`. Only POST /api/v1/confirm-booking places an entry.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Iterator
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from backend.complexity import ComplexityRouter
from backend.config import get_settings
from backend.fantasy_engine import (
    ContestResolution,
    FantasyEngine,
)
from backend.fantasy_engine import engine as default_engine
from backend.llm_factory import AllProvidersFailedError, LLMFactory, get_llm_factory
from backend.memory import (
    PreferenceStore,
    append_turn,
    format_history,
    format_preferences,
    last_user_question,
)
from backend.models import (
    BookingProposal,
    CaptainCandidate,
    CaptainPick,
    CaptainPickResult,
    ChatResponse,
    CitationItem,
    Contest,
    ContestEntry,
    EligibilityCheck,
    EvidenceItem,
    FallbackAttempt,
    IntentClassification,
    IntentMode,
    IntentSubtype,
    PlayerRole,
    RagTrace,
    RosterPlayerView,
    RosterState,
    StreamStepEvent,
    SwapProposal,
    SwapRationale,
    UserProfile,
)
from backend.observability import ChatTurn, chat_turn
from backend.rag_pipeline import HybridRagPipeline, get_rag_pipeline
from backend.semantic_cache import SemanticCache
from backend.streaming import events_for_node
from backend.telemetry import current_collector

logger = logging.getLogger("twelfthman.agent_graph")


class ReadOnlyEngineView:
    """Strictly read-only facade handed to Path A nodes.

    Deliberately exposes ZERO mutation or staging methods (`apply_roster_swap`
    and `stage_swap_proposal` do not exist on this interface).
    """

    __slots__ = (
        "_read_roster",
        "_read_user",
        "_read_match",
        "_query_players",
        "_list_contests",
        "_list_entries",
        "_rank_captains",
        "_engine_ref",
    )

    def __init__(self, target_engine: FantasyEngine) -> None:
        self._engine_ref = target_engine
        self._rank_captains = target_engine.rank_captain_candidates
        self._read_roster = target_engine.get_roster_state
        self._read_user = target_engine.get_user
        self._read_match = target_engine.get_match
        self._query_players = target_engine.query_available_players
        self._list_contests = target_engine.list_contests
        self._list_entries = target_engine.list_entries

    @property
    def state_version(self) -> int:
        """Read-only monotonic counter of engine writes (cache invalidation key)."""
        return self._engine_ref.state_version

    def list_contests(self) -> list[Contest]:
        return self._list_contests()

    def list_entries(self, user_id: str) -> list[ContestEntry]:
        return self._list_entries(user_id)

    def rank_captain_candidates(self, user_id: str, limit: int = 5) -> list[CaptainCandidate]:
        """Deterministic C/VC candidates from the saved XI (CONFIRMED only, pure)."""
        return self._rank_captains(user_id, limit=limit)

    def get_roster_state(self, user_id: str) -> RosterState:
        return self._read_roster(user_id)

    def get_user(self, user_id: str) -> UserProfile:
        return self._read_user(user_id)

    def get_match(self):
        return self._read_match()

    def query_available_players(
        self,
        user_id: str = "usr_901",
        role: PlayerRole | None = None,
        max_credits: float | None = None,
        only_confirmed: bool = True,
        exclude_in_roster: bool = True,
        team: str | None = None,
    ) -> list[RosterPlayerView]:
        return self._query_players(
            user_id=user_id,
            role=role,
            max_credits=max_credits,
            only_confirmed=only_confirmed,
            exclude_in_roster=exclude_in_roster,
            team=team,
        )


class ProposalStagingView:
    """Staging-only facade handed to Path B (`action_proposal`) node.

    Allows computing replacements and staging a Pending Swap Proposal, but
    structurally omits `apply_roster_swap` so the agent can NEVER mutate the roster.
    """

    __slots__ = (
        "_read_roster",
        "_resolve_target",
        "_compute_best",
        "_build_template",
        "_stage_proposal",
    )

    def __init__(self, target_engine: FantasyEngine) -> None:
        self._read_roster = target_engine.get_roster_state
        self._resolve_target = target_engine.resolve_target_out_player_id
        self._compute_best = target_engine.compute_best_replacement
        self._build_template = target_engine.build_templated_swap_explanation
        self._stage_proposal = target_engine.stage_swap_proposal

    def get_roster_state(self, user_id: str) -> RosterState:
        return self._read_roster(user_id)

    def resolve_target_out_player_id(
        self, user_id: str, hint: str | None = None
    ) -> str | None:
        return self._resolve_target(user_id=user_id, hint=hint)

    def compute_best_replacement(self, user_id: str, out_player_id: str):
        return self._compute_best(user_id=user_id, out_player_id=out_player_id)

    def build_templated_swap_explanation(self, out_player, in_player, constraints) -> str:
        return self._build_template(out_player, in_player, constraints)

    def stage_swap_proposal(
        self,
        user_id: str,
        out_player_id: str,
        trigger: Literal["TOSS_WEBHOOK", "USER_CHAT"],
        explanation: str | None = None,
        provider_used: str = "deterministic-engine",
    ) -> SwapProposal | None:
        return self._stage_proposal(
            user_id=user_id,
            out_player_id=out_player_id,
            trigger=trigger,
            explanation=explanation,
            provider_used=provider_used,
        )


class BookingStagingView:
    """Staging-only facade handed to the `action_booking_proposal` node.

    Can read contests, check eligibility and stage a Pending Booking, but
    structurally omits `confirm_booking` so the agent can NEVER spend money.
    """

    __slots__ = (
        "_read_user",
        "_list_contests",
        "_resolve_contest",
        "_check_eligibility",
        "_build_template",
        "_stage_booking",
    )

    def __init__(self, target_engine: FantasyEngine) -> None:
        self._read_user = target_engine.get_user
        self._list_contests = target_engine.list_contests
        self._resolve_contest = target_engine.resolve_contest
        self._check_eligibility = target_engine.check_booking_eligibility
        self._build_template = target_engine.build_templated_booking_explanation
        self._stage_booking = target_engine.stage_booking_proposal

    def get_user(self, user_id: str) -> UserProfile:
        return self._read_user(user_id)

    def list_contests(self) -> list[Contest]:
        return self._list_contests()

    def resolve_contest(self, text: str) -> ContestResolution:
        return self._resolve_contest(text)

    def check_booking_eligibility(
        self, user_id: str, contest_id: str
    ) -> list[EligibilityCheck]:
        return self._check_eligibility(user_id, contest_id)

    def build_templated_booking_explanation(
        self,
        contest: Contest,
        wallet_before: float,
        wallet_after: float,
        team_credits_used: float,
    ) -> str:
        return self._build_template(contest, wallet_before, wallet_after, team_credits_used)

    def stage_booking_proposal(
        self,
        user_id: str,
        contest_id: str,
        explanation: str | None = None,
        provider_used: str = "deterministic-engine",
    ) -> BookingProposal | None:
        return self._stage_booking(
            user_id=user_id,
            contest_id=contest_id,
            explanation=explanation,
            provider_used=provider_used,
        )


class AgentState(TypedDict, total=False):
    user_id: str
    message: str
    trigger: Literal["USER_CHAT", "TOSS_WEBHOOK"]
    webhook_player_id: str | None
    mode: IntentMode
    intent_subtype: IntentSubtype
    router_rationale: str
    router_provider: str
    target_player_hint: str | None
    contest_hint: str | None
    answer: str
    proposal: SwapProposal | None
    booking_proposal: BookingProposal | None
    captain_pick: CaptainPickResult | None
    sub_queries: list[str]
    citations: list[CitationItem]
    provider_used: str
    model_used: str
    fallbacks_tried: list[FallbackAttempt]
    cache_hit: bool
    cache_similarity: float | None
    cache_state_version: int | None
    complexity: str | None
    generation_tier: str | None
    # Blocking compliance code (UNDERAGE, REGION_NOT_ALLOWED, ...) for tracing only.
    compliance_block: str | None
    history: list[dict[str, str]]
    preferences: dict[str, str]


# Checkpointed state keys survive across invocations of the same thread, so every
# key a node can write must be reset at the start of each turn. `history` and
# `preferences` are the only persistent keys; `test_memory.py` fails if an
# AgentState key is in neither table.
PERSISTENT_STATE_KEYS: frozenset[str] = frozenset({"history", "preferences"})
TURN_INPUT_KEYS: frozenset[str] = frozenset({"user_id", "message", "trigger", "webhook_player_id"})
_PER_TURN_DEFAULTS: dict[str, Any] = {
    "mode": IntentMode.READ_ONLY_QA,
    "intent_subtype": IntentSubtype.POLICY_RAG,
    "router_rationale": "",
    "router_provider": "deterministic",
    "target_player_hint": None,
    "contest_hint": None,
    "answer": "",
    "proposal": None,
    "booking_proposal": None,
    "captain_pick": None,
    "sub_queries": [],
    "citations": [],
    "provider_used": "deterministic",
    "model_used": "none",
    "fallbacks_tried": [],
    "cache_hit": False,
    "cache_similarity": None,
    "cache_state_version": None,
    "complexity": None,
    "generation_tier": None,
    "compliance_block": None,
}


def fresh_turn_state() -> dict[str, Any]:
    """Reset values for every per-turn key (new mutable defaults each call)."""
    return {k: (list(v) if isinstance(v, list) else v) for k, v in _PER_TURN_DEFAULTS.items()}


def _memory_block(state: AgentState) -> str:
    """Prompt text with stored preferences and the recent conversation (may be empty)."""
    parts: list[str] = []
    prefs = format_preferences(state.get("preferences"))
    if prefs:
        parts.append(f"Known user preferences: {prefs}")
    hist = format_history(state.get("history"))
    if hist:
        parts.append(f"Conversation so far:\n{hist}")
    return "\n".join(parts)


def _retrieval_query(state: AgentState, message: str) -> str:
    """Resolve a follow-up for retrieval by prefixing the previous user question."""
    prev = last_user_question(state.get("history"))
    return f"{prev} | follow-up: {message}" if prev else message


# Patterns that indicate an informational question ABOUT swapping rules (must stay READ_ONLY_QA)
_RULE_QUESTION_PREFIX_RE = re.compile(
    r"^\s*(does|do|can|could|will|would|what|when|how|why|is|are|if)\b",
    re.IGNORECASE,
)

# Explicit imperative commands requesting a concrete lineup swap
_IMPERATIVE_SWAP_RE = re.compile(
    r"\b("
    r"swap\s+out|swap\s+my|swap\s+in|replace\s+my|replace\s+[a-z]+|"
    r"sub\s+out|substitute\s+|drop\s+[a-z]+\s+for|change\s+my\s+lineup|"
    r"make\s+the\s+swap|propose\s+a\s+swap|auto[- ]?swap"
    r")\b",
    re.IGNORECASE,
)

# Read-only player advisory patterns (no roster mutation requested)
_PLAYER_ADVISORY_RE = re.compile(
    r"\b("
    r"backup|bench|available\s+player|who\s+is\s+a|who\s+are\s+the|"
    r"under\s+\d+(?:\.\d+)?\s*cr|best\s+(?:batter|bowler|wk|wicketkeeper|all[- ]?rounder)|"
    r"recommend\s+a\s+(?:safe|good|cheap|backup)|player\s+stats|venue\s+avg"
    r")\b",
    re.IGNORECASE,
)


# Booking must be phrased as a command: the verb sits where an imperative would.
_BOOKING_VERB = (
    r"(?:book(?!ing)\b|enter\b|join\b|register\s+me\b|sign\s+me\s+up\b|"
    r"put\s+me\s+(?:in|into|on)\b|get\s+me\s+(?:in|into)\b|add\s+me\s+(?:to|in|into)\b|"
    r"place\s+(?:a|the|my|an)\s+(?:\$?\d+(?:\.\d+)?\s+(?:dollar\s+)?)?(?:bet|entry|wager)\b|"
    r"bet\s+(?=on\b|\$|\d))"
)
_POLITE_LEAD = (
    r"^\s*(?:(?:hey|hi|ok|okay|yes|yeah|sure|thanks|so|now|then|twelfthman)\b[\s,!]*)*"
    r"(?:(?:please|pls|just|kindly)\s+)*"
    r"(?:(?:can|could|would|will)\s+you\s+|i(?:'d|\s+would)\s+like\s+(?:you\s+)?to\s+|"
    r"i\s+(?:want|wanna|need)\s+(?:you\s+)?(?:to\s+)?|let(?:'s|\s+us|\s+me)\s+|"
    r"go\s+ahead\s+and\s+)?"
    r"(?:(?:please|pls|just|also)\s+)*"
)
_IMPERATIVE_BOOK_RE = re.compile(_POLITE_LEAD + _BOOKING_VERB, re.IGNORECASE)
# "Find a cheap contest and enter me"
_FIND_THEN_BOOK_RE = re.compile(
    _POLITE_LEAD
    + r"(?:find|pick|choose|select|get|grab)\b[^?]*?(?:\band\b|\bthen\b|,)\s+"
    + r"(?:(?:please|then|just)\s+)*"
    + _BOOKING_VERB,
    re.IGNORECASE,
)
_HOW_TO_RE = re.compile(r"\bhow\s+(?:do|can|to|does|would|should)\b", re.IGNORECASE)

# "What contests are open?" style questions get a deterministic listing, not policy RAG.
_CONTEST_LISTING_RE = re.compile(
    r"\b(?:(?:what|which)\s+(?:(?:paid|free|cheap|open|available)\s+)*(?:contests|leagues)\s+"
    r"(?:are\s+(?:there|open|available|live|running|on)\b|(?:can|could)\s+i\s+(?:join|enter|book|play)\b|"
    r"am\s+i\s+(?:in|entered))|"
    r"what\s+(?:are\s+)?(?:the\s+)?(?:open|available)\s+contests|"
    r"(?:show|list|see|view)\s+(?:me\s+)?(?:(?:all|the|open|available|my|today's)\s+)*"
    r"(?:contests|leagues|entries|bookings)|"
    r"(?:are\s+there\s+)?any\s+(?:open|available|cheap|free)\s+contests|"
    r"my\s+(?:contest\s+)?(?:entries|bookings))\b",
    re.IGNORECASE,
)
# Listing phrasing that is really a compliance or rules question stays with RAG.
_COMPLIANCE_TOPIC_RE = re.compile(
    r"\b(state|washington|idaho|montana|nevada|texas|ontario|canada|kyc|withdraw\w*|rules?|legal)\b",
    re.IGNORECASE,
)


_CAPTAIN_TOPIC_RE = re.compile(
    r"\b(?:captain\w*|vice[- ]?captain\w*|vc|c\s*(?:and|&|/|\+)\s*vc)\b", re.IGNORECASE
)
_CAPTAIN_CUE_RE = re.compile(
    r"\b(?:who|which|best|top|good|pick|choose|select|set|make|name|recommend|suggest|"
    r"should|want|use|go\s+with)\b",
    re.IGNORECASE,
)
_CAPTAIN_RULES_RE = re.compile(
    r"\b(?:points?|multipliers?|scor\w+|rules?|worth|double[sd]?|\dx|1\.5x)\b", re.IGNORECASE
)


def _is_captain_question(message: str) -> bool:
    return bool(
        _CAPTAIN_TOPIC_RE.search(message)
        and _CAPTAIN_CUE_RE.search(message)
        and not _CAPTAIN_RULES_RE.search(message)
    )


def _is_booking_command(message: str) -> bool:
    text = message.replace("\u2019", "'")
    if _HOW_TO_RE.search(text):
        return False
    return any(
        _IMPERATIVE_BOOK_RE.match(sentence) or _FIND_THEN_BOOK_RE.match(sentence)
        for sentence in re.split(r"(?<=[.!?;])\s+", text)
    )


def _is_contest_listing_question(message: str) -> bool:
    return bool(_CONTEST_LISTING_RE.search(message)) and not _COMPLIANCE_TOPIC_RE.search(message)


def heuristic_route_intent(message: str) -> IntentClassification:
    """Deterministic fallback intent classifier used when ALL LLM providers fail.

    Defaults to READ_ONLY_QA whenever uncertain so ordinary questions never mutate state.
    """
    text = message.strip()
    lower = text.lower()

    # Informational questions ("Does swapping now affect...", "Can I withdraw...", "Who is a safe backup...")
    is_info_question = bool(_RULE_QUESTION_PREFIX_RE.match(text)) and not lower.startswith(
        ("can you swap", "could you swap", "can you replace", "could you replace")
    )

    if not is_info_question and _IMPERATIVE_SWAP_RE.search(text):
        return IntentClassification(
            mode=IntentMode.ACTION_PROPOSAL,
            intent_subtype=IntentSubtype.ROSTER_SWAP,
            rationale="Heuristic router matched an explicit roster swap/replacement command.",
            target_player_hint=text,
        )

    if lower.startswith(("can you swap", "could you swap", "can you replace", "could you replace")):
        return IntentClassification(
            mode=IntentMode.ACTION_PROPOSAL,
            intent_subtype=IntentSubtype.ROSTER_SWAP,
            rationale="Heuristic router matched a direct user request to swap/replace a player.",
            target_player_hint=text,
        )

    if _is_booking_command(text):
        return IntentClassification(
            mode=IntentMode.ACTION_PROPOSAL,
            intent_subtype=IntentSubtype.CONTEST_BOOKING,
            rationale="Heuristic router matched an explicit contest booking command.",
            contest_hint=text,
        )

    if _is_captain_question(text):
        return IntentClassification(
            mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.CAPTAIN_PICK,
            rationale="Heuristic router detected a captain / vice-captain advice question.",
            target_player_hint=None,
        )

    if _PLAYER_ADVISORY_RE.search(text):
        return IntentClassification(
            mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.PLAYER_ADVISORY,
            rationale="Heuristic router detected a read-only player advisory / stats lookup.",
            target_player_hint=text,
        )

    # Safe default: READ_ONLY_QA -> POLICY_RAG
    return IntentClassification(
        mode=IntentMode.READ_ONLY_QA,
        intent_subtype=IntentSubtype.POLICY_RAG,
        rationale="Heuristic router defaulted safely to Read-Only Policy Q&A.",
        target_player_hint=None,
    )


def _parse_advisory_filters(message: str) -> tuple[PlayerRole | None, float | None, str | None]:
    """Deterministically extract optional role, credit ceiling, and team filter from advisory text."""
    lower = message.lower()

    role: PlayerRole | None = None
    if any(tok in lower for tok in ("wicketkeeper", "wicket-keeper", "keeper", " wk")):
        role = PlayerRole.WK
    elif any(tok in lower for tok in ("batter", "batsman", "batters", "batsmen", " bat ")):
        role = PlayerRole.BAT
    elif any(tok in lower for tok in ("all-rounder", "allrounder", "all rounder", " ar ")):
        role = PlayerRole.AR
    elif any(tok in lower for tok in ("bowler", "bowlers", "pacer", "spinner", " bowl ")):
        role = PlayerRole.BOWL

    max_credits: float | None = None
    under_match = re.search(
        r"(?:under|below|less\s+than)\s+(\d+(?:\.\d+)?)\s*(?:cr|credit|credits)?",
        lower,
    )
    if under_match:
        max_credits = round(float(under_match.group(1)) - 0.01, 2)
    else:
        upto_match = re.search(
            r"(?:<=|at\s+most|up\s+to|max(?:imum)?)\s+(\d+(?:\.\d+)?)\s*(?:cr|credit|credits)?",
            lower,
        )
        if upto_match:
            max_credits = float(upto_match.group(1))

    team: str | None = None
    if re.search(r"\b(india|indian|ind)\b", lower) and not re.search(
        r"\b(australia|australian|aus)\b", lower
    ):
        team = "IND"
    elif re.search(r"\b(australia|australian|aus)\b", lower) and not re.search(
        r"\b(india|indian|ind)\b", lower
    ):
        team = "AUS"

    return role, max_credits, team


_NUMBER_RE = re.compile(r"(?<![A-Za-z_\d.])\d+(?:,\d{3})*(?:\.\d+)?")
_FALSE_CONFIRMATION_RE = re.compile(
    r"\b(?:you(?:'re|\s+are|\s+have\s+been)\s+(?:now\s+)?(?:booked|entered|registered|in\b)|"
    r"(?:has|have)\s+been\s+(?:booked|placed|confirmed|entered)|"
    r"(?:booking|entry|bet)\s+(?:is\s+)?(?:confirmed|placed|complete)|successfully|"
    r"\bi(?:'ve|\s+have)?\s+(?:just\s+)?(?:booked|entered|placed|confirmed|registered))",
    re.IGNORECASE,
)
_CONFIRM_PROMPT = "Nothing is booked or charged until you tap Confirm booking."


def _numbers_in(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in _NUMBER_RE.findall(text)}


def numbers_are_grounded(text: str, fact_sheet: str) -> bool:
    """True when every number in `text` also appears in `fact_sheet` (no invented figures)."""
    return _numbers_in(text) <= _numbers_in(fact_sheet)


def _is_safe_booking_summary(summary: str, fact_sheet: str) -> bool:
    """Reject LLM wording that invents a number or claims the booking already happened."""
    normalized = summary.replace("\u2019", "'")
    return numbers_are_grounded(normalized, fact_sheet) and not _FALSE_CONFIRMATION_RE.search(
        normalized
    )


_SWAP_EVIDENCE_TOP_K = 3
_STATS_SECTION_TITLE = "Player stats (deterministic engine)"


def _swap_evidence_queries(role: str) -> list[str]:
    return [
        f"roster swap lineup lock replacement rules for {role}",
        "lineup lock deadline and swap rules before match start",
    ]


def _build_stats_evidence(out_player: Any, best: Any) -> EvidenceItem:
    composite_delta = round(best.composite_score - out_player.composite_score, 2)
    excerpt = (
        f"OUT {out_player.name}: venue avg {out_player.venue_avg:.1f}, form avg "
        f"{out_player.recent_form_avg:.1f}, {out_player.credits:.1f} Cr. "
        f"IN {best.name}: venue avg {best.venue_avg:.1f}, form avg "
        f"{best.recent_form_avg:.1f}, {best.credits:.1f} Cr. "
        f"Composite delta {composite_delta:+.1f}."
    )
    return EvidenceItem(kind="stats", section_title=_STATS_SECTION_TITLE, excerpt=excerpt)


def _templated_key_factors(out_player: Any, best: Any, constraints: Any) -> list[str]:
    composite_delta = round(best.composite_score - out_player.composite_score, 2)
    return [
        f"Venue avg {best.venue_avg:.1f} vs {out_player.venue_avg:.1f}",
        f"Recent form avg {best.recent_form_avg:.1f} vs {out_player.recent_form_avg:.1f}",
        f"Composite delta {composite_delta:+.1f}",
        f"{constraints.resulting_credits_used:.1f}/100.0 Cr used after the swap",
    ]


def _describe_contest(contest: Contest) -> str:
    fee = f"${contest.entry_fee:.2f} entry" if contest.entry_fee else "free entry"
    return (
        f"- {contest.name}: {fee}, ${contest.prize_pool:,.2f} prize pool, "
        f"{contest.spots_left} spots left"
    )


class TwelfthmanAgentGraph:
    """Compiled LangGraph state machine enforcing dual-mode intent routing."""

    def __init__(
        self,
        fantasy_engine: FantasyEngine | None = None,
        rag_pipeline: HybridRagPipeline | None = None,
        llm_factory: LLMFactory | None = None,
        semantic_cache: SemanticCache | None = None,
        complexity_router: ComplexityRouter | None = None,
    ) -> None:
        target_engine = fantasy_engine or default_engine
        self._llm = llm_factory or get_llm_factory()
        self._rag = rag_pipeline or get_rag_pipeline()
        self._cache = semantic_cache if semantic_cache is not None else SemanticCache()
        self._complexity = (
            complexity_router if complexity_router is not None else ComplexityRouter(self._llm)
        )

        # Structurally isolated facades:
        self.read_only_view = ReadOnlyEngineView(target_engine)
        self.staging_view = ProposalStagingView(target_engine)
        self.booking_view = BookingStagingView(target_engine)

        self._saver = InMemorySaver()
        self._threads: set[str] = set()
        self.preferences = PreferenceStore()
        self._graph = self._compile_graph()

    def clear_memory(self) -> None:
        """Drop every checkpointed conversation and all stored preferences."""
        for thread_id in list(self._threads):
            self._saver.delete_thread(thread_id)
        self._threads.clear()
        self.preferences.clear()

    def _compile_graph(self):
        # Capture strictly scoped views inside node closures
        ro_view = self.read_only_view
        staging_view = self.staging_view
        booking_view = self.booking_view
        rag = self._rag
        llm = self._llm
        cache = self._cache
        complexity_router = self._complexity

        def intent_router_node(state: AgentState) -> AgentState:
            trigger = state.get("trigger", "USER_CHAT")
            message = state.get("message", "")
            fallbacks: list[FallbackAttempt] = list(state.get("fallbacks_tried", []))

            # Event-driven Path B trigger from toss webhook
            if trigger == "TOSS_WEBHOOK":
                return {
                    "mode": IntentMode.ACTION_PROPOSAL,
                    "intent_subtype": IntentSubtype.ROSTER_SWAP,
                    "router_rationale": "Event-driven toss webhook flagged a player in the saved XI.",
                    "router_provider": "event-webhook",
                    "target_player_hint": state.get("webhook_player_id"),
                    "fallbacks_tried": fallbacks,
                }

            router_prompt = (
                "You are the Intent Router for TWELFTHMAN, a fantasy cricket match-day co-pilot.\n"
                "Classify the user's message into strictly one mode:\n"
                "1. `READ_ONLY_QA` (zero side effects): ANY question about scoring rules, lock deadlines, "
                "Head-to-Head vs Mega rules, state compliance, withdrawals, KYC, taxes, OR asking for "
                "player stats/backup recommendations WITHOUT requesting a lineup swap.\n"
                "   - IMPORTANT: Questions ABOUT swapping rules (e.g., 'Does swapping now affect my Head-to-Head entry?') "  # noqa: E501
                "are ALWAYS `READ_ONLY_QA` (`POLICY_RAG`).\n"
                "   - Asking 'Who is a safe backup batter under 9.0 credits?' is `READ_ONLY_QA` (`PLAYER_ADVISORY`).\n"
                "   - Asking who to captain or vice-captain (e.g., 'Who should I captain?', 'Best vice-captain pick?', "
                "'Pick my C and VC') is `READ_ONLY_QA` (`CAPTAIN_PICK`). Setting the captain is never "
                "performed here, so even 'Set X as captain' is `READ_ONLY_QA` (`CAPTAIN_PICK`).\n"
                "2. `ACTION_PROPOSAL` (`ROSTER_SWAP`): ONLY when the user explicitly commands or requests "
                "swapping/replacing a player in their saved fantasy roster (e.g., 'Swap out my injured batter for the top recommended replacement').\n"  # noqa: E501
                "3. `ACTION_PROPOSAL` (`CONTEST_BOOKING`): ONLY when the user commands booking, entering, joining "
                "or betting on a contest (e.g., 'Book me into the $10 head-to-head', 'Enter me in the mega'). "
                "Set `contest_hint` to the user's own words for the contest.\n"
                "   - 'How do I join a contest?', 'Can I book in Washington?' and 'What contests are open?' "
                "are `READ_ONLY_QA` (`POLICY_RAG`).\n"
                "When uncertain, ALWAYS default to `READ_ONLY_QA`."
            )
            memory_block = _memory_block(state)
            if memory_block:
                router_prompt += (
                    "\n\n" + memory_block + "\n"
                    "Use the conversation so far to resolve follow-ups (e.g. 'and what about Texas?', "
                    "'ok swap him then'); classify only the latest user message."
                )

            try:
                res = llm.invoke_structured(
                    [
                        SystemMessage(content=router_prompt),
                        HumanMessage(content=message),
                    ],
                    IntentClassification,
                    tier="primary",
                )
                fallbacks.extend(res.fallbacks_tried)
                classification = res.output
                router_provider = f"{res.provider_used} ({res.model_used})"
            except AllProvidersFailedError as exc:
                logger.warning("Intent router LLM chain failed; using heuristic fallback: %s", exc)
                fallbacks.extend(exc.fallbacks_tried)
                classification = heuristic_route_intent(message)
                router_provider = "heuristic-fallback"

            return {
                "mode": classification.mode,
                "intent_subtype": classification.intent_subtype,
                "router_rationale": classification.rationale,
                "router_provider": router_provider,
                "target_player_hint": classification.target_player_hint,
                "contest_hint": classification.contest_hint,
                "fallbacks_tried": fallbacks,
            }

        def read_only_policy_rag_node(state: AgentState) -> AgentState:
            """Path A-1: Grounded hybrid RAG (zero mutation access)."""
            user_id = state.get("user_id", "usr_901")
            message = state.get("message", "")
            fallbacks = list(state.get("fallbacks_tried", []))

            user = ro_view.get_user(user_id)
            roster = ro_view.get_roster_state(user_id)
            user_ctx = (
                f"User {user.name} | State: {user.state_name} ({user.state}) | "
                f"KYC Verified: {user.kyc_verified} | Wallet: ${user.wallet_balance:.2f} | "
                f"Active Contest: {user.active_contest} | Remaining Credits: {roster.remaining_credits:.1f} Cr"
            )

            memory_block = _memory_block(state)
            if memory_block:
                user_ctx = f"{user_ctx}\n{memory_block}"

            decision = complexity_router.classify(message)
            bundle = rag.answer_question(
                _retrieval_query(state, message), user_context=user_ctx, tier=decision.tier
            )
            fallbacks.extend(bundle.fallbacks_tried)
            return {
                "complexity": decision.level.value,
                "generation_tier": decision.tier,
                "answer": bundle.answer,
                "proposal": None,
                "sub_queries": bundle.sub_queries,
                "citations": bundle.citations,
                "provider_used": bundle.provider_used,
                "model_used": bundle.model_used,
                "fallbacks_tried": fallbacks,
            }

        def read_only_player_advisory_node(state: AgentState) -> AgentState:
            """Path A-2: Read-only match pool lookup & advisory (zero mutation access)."""
            user_id = state.get("user_id", "usr_901")
            message = state.get("message", "")
            fallbacks = list(state.get("fallbacks_tried", []))

            role_filter, max_credits, team_filter = _parse_advisory_filters(message)
            roster = ro_view.get_roster_state(user_id)
            match = ro_view.get_match()
            candidates = ro_view.query_available_players(
                user_id=user_id,
                role=role_filter,
                max_credits=max_credits,
                only_confirmed=True,
                exclude_in_roster=True,
                team=team_filter,
            )

            sub_query_desc = (
                f"Read-only pool filter: role={role_filter.value if role_filter else 'ANY'}, "
                f"max_credits={max_credits if max_credits is not None else 'ANY'}, "
                f"status=CONFIRMED, team={team_filter or 'ANY'}"
            )

            if candidates:
                lines = [
                    (
                        f"- {p.name} ({p.team}, {p.role.value}) | {p.credits:.1f} Cr | "
                        f"Status: {p.playing_xi_status.value} | Venue Avg: {p.venue_avg:.1f} | "
                        f"Recent Form Avg: {p.recent_form_avg:.1f} | Combined: {p.composite_score:.1f}"
                    )
                    for p in candidates[:5]
                ]
                stats_table = "\n".join(lines)
            else:
                stats_table = "No CONFIRMED players outside your current saved XI match those exact filters."

            pool_citation = CitationItem(
                chunk_id="match_pool_live_stats",
                section_title="IND vs AUS Verified Match Pool & Venue Stats",
                doc_type="match_pool_stats",
                jurisdiction="MATCH_DATA",
                source_file="mock_data.json",
                rrf_score=1.0,
                rerank_score=10.0,
                excerpt=stats_table[:240],
            )

            system_prompt = (
                "You are TWELFTHMAN in Read-Only Advisory Mode (NO roster swaps will be made).\n"
                "Answer the user's player recommendation question using ONLY the verified deterministic stats below.\n"
                "Highlight top CONFIRMED options with exact credits, Venue Avg, and Recent Form Avg, "
                "and note the user's current team split (max 7 per team) and remaining credits if relevant.\n"
                "Cite `[Source: IND vs AUS Verified Match Pool & Venue Stats]` inline. Never invent stats."
            )
            memory_block = _memory_block(state)
            user_prompt = (
                (f"{memory_block}\n\n" if memory_block else "")
                + f"User Question: {message}\n"
                f"Match: {match.title} at {match.pitch_report.venue} ({match.pitch_report.surface})\n"
                f"Saved XI Status: {roster.total_credits_used:.1f}/100.0 Cr used ({roster.remaining_credits:.1f} Cr left), "  # noqa: E501
                f"Team Split: {roster.team_counts}\n\n"
                f"Verified Eligible Candidates (sorted by Venue Avg + Recent Form Avg):\n{stats_table}"
            )

            decision = complexity_router.classify(message)
            try:
                gen = llm.invoke_text(
                    [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                    tier=decision.tier,
                )
                fallbacks.extend(gen.fallbacks_tried)
                return {
                    "complexity": decision.level.value,
                    "generation_tier": decision.tier,
                    "answer": gen.output,
                    "proposal": None,
                    "sub_queries": [sub_query_desc],
                    "citations": [pool_citation],
                    "provider_used": gen.provider_used,
                    "model_used": gen.model_used,
                    "fallbacks_tried": fallbacks,
                }
            except AllProvidersFailedError as exc:
                fallbacks.extend(exc.fallbacks_tried)
                return {
                    "complexity": decision.level.value,
                    "generation_tier": decision.tier,
                    "answer": (
                        "AI temporarily unavailable — all configured LLM providers failed to respond. "
                        f"No changes were made to your roster. Local read-only pool lookup results:\n{stats_table} "
                        "[Source: IND vs AUS Verified Match Pool & Venue Stats]"
                    ),
                    "proposal": None,
                    "sub_queries": [sub_query_desc],
                    "citations": [pool_citation],
                    "provider_used": "unavailable",
                    "model_used": "none",
                    "fallbacks_tried": fallbacks,
                }

        def read_only_captain_pick_node(state: AgentState) -> AgentState:
            """Path A-4: C/VC advice. The engine ranks; the LLM may only choose among candidates."""
            user_id = state.get("user_id", "usr_901")
            message = state.get("message", "")
            fallbacks = list(state.get("fallbacks_tried", []))

            candidates = ro_view.rank_captain_candidates(user_id, limit=5)
            sub_query_desc = (
                "Read-only captain ranking: saved XI, status=CONFIRMED, "
                "score=venue_avg+recent_form_avg"
            )
            advice_note = (
                "This is advice only. TWELFTHMAN cannot set your captain or vice-captain; "
                "make that change in your fantasy app."
            )
            if len(candidates) < 2:
                return {
                    "complexity": None,
                    "generation_tier": None,
                    "answer": (
                        "Fewer than two CONFIRMED players in your saved XI are available to "
                        f"captain right now. {advice_note}"
                    ),
                    "proposal": None,
                    "captain_pick": None,
                    "sub_queries": [sub_query_desc],
                    "citations": [],
                    "provider_used": "deterministic-engine",
                    "model_used": "python-constraint-solver",
                    "fallbacks_tried": fallbacks,
                }

            table = "\n".join(
                f"- {c.player_id}: {c.name} ({c.team}, {c.role.value}) | {c.reason}"
                for c in candidates
            )
            by_id = {c.player_id: c for c in candidates}
            decision = complexity_router.classify(message)

            captain, vice = candidates[0], candidates[1]
            rationale = (
                f"{captain.name} leads your confirmed XI on {captain.score:.1f} combined "
                f"(venue avg + recent form); {vice.name} is next on {vice.score:.1f}."
            )
            provider = "deterministic-engine"
            model = "python-constraint-solver"
            try:
                res = llm.invoke_structured(
                    [
                        SystemMessage(
                            content=(
                                "You are TWELFTHMAN in Read-Only Advisory Mode. Choose a captain and a "
                                "vice-captain ONLY from the candidate ids below (two different ids). "
                                "Write a one-sentence rationale using only numbers shown in the table."
                            )
                        ),
                        HumanMessage(
                            content=(
                                (_memory_block(state) + "\n\n" if _memory_block(state) else "")
                                + f"User Question: {message}\n\nCandidates:\n{table}"
                            )
                        ),
                    ],
                    CaptainPick,
                    tier=decision.tier,
                )
                fallbacks.extend(res.fallbacks_tried)
                pick = res.output
                if (
                    pick.captain_id in by_id
                    and pick.vice_captain_id in by_id
                    and pick.captain_id != pick.vice_captain_id
                    and numbers_are_grounded(pick.rationale, table)
                ):
                    captain, vice = by_id[pick.captain_id], by_id[pick.vice_captain_id]
                    if pick.rationale.strip():
                        rationale = pick.rationale.strip()
                    else:
                        rationale = (
                            f"{captain.name} ({captain.score:.1f} combined) as captain and "
                            f"{vice.name} ({vice.score:.1f} combined) as vice-captain."
                        )
                    provider, model = res.provider_used, res.model_used
                else:
                    logger.warning("Rejected invalid captain pick from LLM; using top 2.")
            except AllProvidersFailedError as exc:
                fallbacks.extend(exc.fallbacks_tried)

            result = CaptainPickResult(
                captain=captain,
                vice_captain=vice,
                candidates=candidates,
                rationale=rationale,
                provider_used=provider,
            )
            answer = (
                f"Captain: {captain.name} ({captain.team}). "
                f"Vice-captain: {vice.name} ({vice.team}). {rationale} {advice_note}"
            )
            return {
                "complexity": decision.level.value,
                "generation_tier": decision.tier,
                "answer": answer,
                "proposal": None,
                "captain_pick": result,
                "sub_queries": [sub_query_desc],
                "citations": [],
                "provider_used": provider,
                "model_used": model,
                "fallbacks_tried": fallbacks,
            }

        def action_proposal_node(state: AgentState) -> AgentState:
            """Path B: Deterministic replacement check + Pending Swap Proposal Card.

            NEVER executes `apply_roster_swap`. Always degrades gracefully if LLMs fail.
            """
            user_id = state.get("user_id", "usr_901")
            trigger = state.get("trigger", "USER_CHAT")
            message = state.get("message", "")
            hint = state.get("webhook_player_id") or state.get("target_player_hint") or message
            fallbacks = list(state.get("fallbacks_tried", []))

            roster = staging_view.get_roster_state(user_id)
            out_player_id = staging_view.resolve_target_out_player_id(user_id, hint=hint)

            if out_player_id is None:
                return {
                    "answer": (
                        "I couldn't identify which player in your saved XI to replace. "
                        "All 11 players are currently CONFIRMED — click 'Simulate Toss Update' "
                        "to trigger an injury alert, or name a specific player in your XI."
                    ),
                    "proposal": None,
                    "sub_queries": ["Deterministic roster constraint check"],
                    "citations": [],
                    "provider_used": "deterministic-engine",
                    "model_used": "python-constraint-solver",
                    "fallbacks_tried": fallbacks,
                }

            best, _alts, constraints = staging_view.compute_best_replacement(
                user_id, out_player_id
            )
            if best is None or constraints is None:
                return {
                    "answer": (
                        f"Deterministic constraint check found no eligible CONFIRMED same-role "
                        f"replacement for '{out_player_id}' within the 100.0-credit cap and max-7-per-team limit."
                    ),
                    "proposal": None,
                    "sub_queries": ["Deterministic roster constraint check"],
                    "citations": [],
                    "provider_used": "deterministic-engine",
                    "model_used": "python-constraint-solver",
                    "fallbacks_tried": fallbacks,
                }

            out_player = next(p for p in roster.players if p.id == out_player_id)
            templated = staging_view.build_templated_swap_explanation(
                out_player, best, constraints
            )
            no_injury_note = (
                "Note: No player in your XI is currently flagged INJURED, so the engine staged a "
                f"value replacement for {out_player.name} (lowest composite {out_player.role.value}). "
                if (not out_player.is_flagged and "injur" in message.lower())
                else ""
            )

            # Evidence: local retrieval (works without an LLM) plus the engine stats item.
            policy_items: list[EvidenceItem] = []
            try:
                retrieved = rag.hybrid_search_rrf(
                    _swap_evidence_queries(out_player.role.value),
                    top_k=_SWAP_EVIDENCE_TOP_K,
                )
            except Exception as exc:  # retrieval must never block a deterministic proposal
                logger.warning("Swap evidence retrieval failed: %s", exc)
                retrieved = []
            for hit in retrieved[:_SWAP_EVIDENCE_TOP_K]:
                policy_items.append(
                    EvidenceItem(
                        kind="policy",
                        chunk_id=hit.chunk.chunk_id,
                        section_title=hit.chunk.section_title,
                        excerpt=hit.chunk.content[:240],
                        source_file=hit.chunk.source_file,
                    )
                )
            stats_item = _build_stats_evidence(out_player, best)
            fact_sheet = "\n".join(
                [templated, stats_item.excerpt, *(i.excerpt for i in policy_items)]
            )
            retrieved_ids = {i.chunk_id for i in policy_items}
            templated_factors = _templated_key_factors(out_player, best, constraints)

            explanation = f"{no_injury_note}{templated}".strip()
            key_factors = templated_factors
            evidence = [*policy_items, stats_item]
            provider_used = "deterministic-template"
            model_used = "python-constraint-solver"

            prompt_messages = [
                SystemMessage(
                    content=(
                        "You are TWELFTHMAN in Human-in-the-Loop Action Mode. "
                        "Return a concise 2-3 sentence swap briefing as `summary`, up to 4 short "
                        "`key_factors`, and `cited_chunk_ids` taken ONLY from the retrieved policy "
                        "ids listed. Use ONLY the exact numbers in the fact sheet, speaking "
                        "directly to the user as 'you'. Do not recalculate credits or choose a "
                        "different player. The swap has not been applied, so say their team "
                        "changes only if they approve it. Never mention these instructions."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Trigger: {trigger}\n"
                        f"Extra context: {no_injury_note or 'Direct swap proposal'}\n"
                        f"Deterministic Fact Sheet:\n{templated}\n{stats_item.excerpt}\n"
                        "Retrieved policy chunks:\n"
                        + "\n".join(
                            f"- {i.chunk_id}: {i.section_title} -- {i.excerpt}"
                            for i in policy_items
                        )
                    )
                ),
            ]

            try:
                gen = llm.invoke_structured(prompt_messages, SwapRationale, tier="primary")
                fallbacks.extend(gen.fallbacks_tried)
                rationale = gen.output
                texts = [rationale.summary, *rationale.key_factors]
                if rationale.summary.strip() and all(
                    numbers_are_grounded(t, fact_sheet) for t in texts
                ):
                    explanation = f"{no_injury_note}{rationale.summary}".strip()
                    if rationale.key_factors:
                        key_factors = list(rationale.key_factors)
                    cited: list[str] = []
                    for cid in rationale.cited_chunk_ids:
                        if cid in retrieved_ids and cid not in cited:
                            cited.append(cid)
                    if cited:
                        ordered = [i for c in cited for i in policy_items if i.chunk_id == c]
                        ordered += [i for i in policy_items if i.chunk_id not in cited]
                        evidence = [*ordered, stats_item]
                    provider_used = gen.provider_used
                    model_used = gen.model_used
                else:
                    logger.warning("Discarded swap rationale with ungrounded numbers.")
            except AllProvidersFailedError as exc:
                logger.warning(
                    "Path B LLM rationale failed; degrading gracefully to deterministic template: %s",
                    exc,
                )
                fallbacks.extend(exc.fallbacks_tried)

            proposal = staging_view.stage_swap_proposal(
                user_id=user_id,
                out_player_id=out_player_id,
                trigger=trigger,
                explanation=explanation,
                provider_used=provider_used,
            )
            if proposal is not None:
                # Same object the engine holds as pending, so chat and approve see one record.
                proposal.evidence = evidence
                proposal.key_factors = key_factors[:4]

            engine_citation = CitationItem(
                chunk_id="deterministic_constraint_solver",
                section_title="Deterministic Fantasy Constraint Solver (100 Cr / Role / Max 7)",
                doc_type="fantasy_engine",
                jurisdiction="ENGINE_VERIFIED",
                source_file="fantasy_engine.py",
                rrf_score=1.0,
                rerank_score=10.0,
                excerpt=(
                    f"OUT: {out_player.name} ({out_player.credits:.1f} Cr) -> "
                    f"IN: {best.name} ({best.credits:.1f} Cr) | "
                    f"Used: {constraints.resulting_credits_used:.1f}/100.0 Cr | "
                    f"Teams: {constraints.resulting_team_counts}"
                ),
            )

            return {
                "answer": explanation,
                "proposal": proposal,
                "sub_queries": [
                    f"Deterministic replacement search for {out_player.name} ({out_player.role.value})"
                ],
                "citations": [engine_citation],
                "provider_used": provider_used,
                "model_used": model_used,
                "fallbacks_tried": fallbacks,
            }

        def read_only_contest_listing_node(state: AgentState) -> AgentState:
            """Path A-3: Deterministic contest and entry listing (no LLM, no writes)."""
            user_id = state.get("user_id", "usr_901")
            user = ro_view.get_user(user_id)
            entries = ro_view.list_entries(user_id)
            entered = (
                ", ".join(f"{e.contest_name} (${e.entry_fee:.2f})" for e in entries) or "none"
            )
            answer = "\n".join(
                [
                    "Contests for this match:",
                    *(_describe_contest(c) for c in ro_view.list_contests()),
                    f"Your entries: {entered}.",
                    f"Wallet balance: ${user.wallet_balance:.2f}.",
                ]
            )
            return {
                "answer": answer,
                "proposal": None,
                "sub_queries": ["Deterministic contest catalogue lookup"],
                "citations": [],
                "provider_used": "deterministic-engine",
                "model_used": "python-constraint-solver",
                "fallbacks_tried": list(state.get("fallbacks_tried", [])),
            }

        def action_booking_proposal_node(state: AgentState) -> AgentState:
            """Path B-2: Pick a contest, check eligibility, stage a Pending Booking.

            NEVER confirms. Contest choice and every number come from Python; the LLM
            only words the summary.
            """
            user_id = state.get("user_id", "usr_901")
            message = state.get("message", "")
            hint = state.get("contest_hint")
            fallbacks = list(state.get("fallbacks_tried", []))
            user = booking_view.get_user(user_id)
            contests = booking_view.list_contests()

            def refuse(answer: str) -> AgentState:
                return {
                    "answer": answer,
                    "proposal": None,
                    "booking_proposal": None,
                    "sub_queries": ["Deterministic booking eligibility check"],
                    "citations": [],
                    "provider_used": "deterministic-engine",
                    "model_used": "python-constraint-solver",
                    "fallbacks_tried": fallbacks,
                }

            def blocker(contest: Contest) -> EligibilityCheck | None:
                checks = booking_view.check_booking_eligibility(user_id, contest.id)
                return next((c for c in checks if c.blocking and not c.passed), None)

            # The user's own words decide. The LLM hint only helps when they name nothing.
            resolution = booking_view.resolve_contest(message)
            if resolution.status == "UNSPECIFIED" and hint:
                from_hint = booking_view.resolve_contest(hint)
                if from_hint.status == "MATCHED":
                    resolution = from_hint

            catalogue = "\n".join(_describe_contest(c) for c in contests)
            if resolution.status in ("NOT_FOUND", "UNRECOGNISED"):
                return refuse(
                    "That contest isn't available for this match, so I haven't staged anything. "
                    f"Here is what you can book:\n{catalogue}"
                )
            if resolution.status == "AMBIGUOUS":
                return refuse(
                    "I can stage one booking at a time. Which of these would you like?\n"
                    f"{catalogue}"
                )

            paid_first = sorted(contests, key=lambda c: (c.entry_fee == 0, c.entry_fee))
            default_pool = [c for c in paid_first if c.entry_fee > 0 or not resolution.paid_only]
            candidates = resolution.candidates or default_pool
            chosen = next((c for c in candidates if blocker(c) is None), None)

            if chosen is None:
                wanted = candidates[0]
                failed = blocker(wanted)
                assert failed is not None
                cheaper = [
                    c
                    for c in paid_first
                    if c.entry_fee < wanted.entry_fee and blocker(c) is None
                ]
                compliance_block = failed.code
                answer = f"I couldn't book {wanted.name}. {failed.detail}"
                if cheaper:
                    # Closest paid price first; free only when no paid contest works.
                    paid = [c for c in cheaper if c.entry_fee > 0]
                    best = max(paid, key=lambda c: c.entry_fee) if paid else cheaper[0]
                    fee = f"${best.entry_fee:.2f}" if best.entry_fee else "free"
                    answer += (
                        f" You are eligible for {best.name} ({fee}). "
                        f'Say "Book me into the {best.name}" and I will set it up.'
                    )
                return {**refuse(answer), "compliance_block": compliance_block}

            why = ""
            skipped_code: str | None = None
            if not resolution.candidates:
                why = (
                    f"You didn't name a contest, so I picked {chosen.name}: the lowest-fee "
                    f"{'paid ' if chosen.entry_fee else ''}contest you're eligible for."
                )
            elif chosen.id != candidates[0].id:
                skipped = blocker(candidates[0])
                assert skipped is not None
                skipped_code = skipped.code
                why = (
                    f"I skipped {candidates[0].name} ({skipped.detail}) and picked "
                    f"{chosen.name}, the next match you're eligible for."
                )
            elif resolution.selector:
                why = f"{chosen.name} is the {resolution.selector} match for your request."
            if chosen.entry_fee and (not resolution.candidates or resolution.selector == "cheapest"):
                free = next(
                    (c for c in contests if c.entry_fee == 0 and blocker(c) is None), None
                )
                if free is not None:
                    why += f" {free.name} is also open if you'd rather not pay."

            if re.search(r"\btwice\b|\b(?:[2-9]|two|three)\s+(?:entries|teams)\b", message.lower()):
                why = f"I stage one entry at a time, so this card covers one. {why}".strip()

            checks = booking_view.check_booking_eligibility(user_id, chosen.id)
            warnings = [c.detail for c in checks if not c.blocking and not c.passed]
            roster = ro_view.get_roster_state(user_id)
            templated = booking_view.build_templated_booking_explanation(
                chosen,
                user.wallet_balance,
                round(user.wallet_balance - chosen.entry_fee, 2),
                roster.total_credits_used,
            )

            summary = templated
            provider_used = "deterministic-template"
            model_used = "python-constraint-solver"
            try:
                gen = llm.invoke_text(
                    [
                        SystemMessage(
                            content=(
                                "You are TWELFTHMAN in Human-in-the-Loop Action Mode. Write a "
                                "friendly 1-2 sentence summary of the contest entry below using "
                                "ONLY its numbers. Do not calculate anything and never say it is "
                                "booked: the user still has to confirm."
                            )
                        ),
                        HumanMessage(content=f"Deterministic Fact Sheet:\n{templated}"),
                    ],
                    tier="primary",
                )
                fallbacks.extend(gen.fallbacks_tried)
                if _is_safe_booking_summary(gen.output, templated):
                    summary = gen.output
                    provider_used = gen.provider_used
                    model_used = gen.model_used
                else:
                    logger.warning("Discarded booking summary with unverified claims.")
            except AllProvidersFailedError as exc:
                logger.warning("Booking narrative failed; using deterministic template: %s", exc)
                fallbacks.extend(exc.fallbacks_tried)

            explanation = " ".join(
                part.strip() for part in (why, summary, *warnings, _CONFIRM_PROMPT) if part
            )
            proposal = booking_view.stage_booking_proposal(
                user_id=user_id,
                contest_id=chosen.id,
                explanation=explanation,
                provider_used=provider_used,
            )
            if proposal is None:  # eligibility changed between the check and staging
                return refuse(f"{chosen.name} is no longer available to book. Please try again.")

            citation = CitationItem(
                chunk_id="deterministic_booking_eligibility",
                section_title="Deterministic Booking Eligibility Checks",
                doc_type="fantasy_engine",
                jurisdiction="ENGINE_VERIFIED",
                source_file="fantasy_engine.py",
                rrf_score=1.0,
                rerank_score=10.0,
                excerpt=" | ".join(
                    f"{c.label}: {'OK' if c.passed else 'WARNING'}" for c in proposal.checks
                ),
            )
            return {
                "answer": explanation,
                "proposal": None,
                "booking_proposal": proposal,
                "compliance_block": skipped_code,
                "sub_queries": [f"Booking eligibility for {chosen.name}"],
                "citations": [citation],
                "provider_used": provider_used,
                "model_used": model_used,
                "fallbacks_tried": fallbacks,
            }

        def semantic_cache_lookup_node(state: AgentState) -> AgentState:
            """Path A only: serve a previously computed answer for the same user and state."""
            user_id = state.get("user_id", "usr_901")
            version = ro_view.state_version
            if state.get("history"):
                # A follow-up's meaning depends on history, so the question text alone is
                # not a safe cache key: neither serve from nor write to the cache.
                return {"cache_hit": False, "cache_state_version": None}
            try:
                hit = cache.get(
                    state.get("message", ""), user_id=user_id, state_version=version
                )
            except Exception as exc:  # the cache must never break a chat turn
                logger.warning("semantic cache lookup failed: %s", exc)
                hit = None
            if hit is None:
                return {"cache_hit": False, "cache_state_version": version}
            cached = hit.response
            return {
                "cache_hit": True,
                "cache_similarity": hit.similarity,
                "cache_state_version": version,
                "answer": cached.answer,
                "proposal": None,
                "booking_proposal": None,
                "captain_pick": cached.captain_pick,
                "sub_queries": list(cached.rag_trace.sub_queries),
                "citations": list(cached.rag_trace.citations),
                "provider_used": cached.rag_trace.provider_used,
                "model_used": cached.rag_trace.model_used,
                "complexity": cached.rag_trace.complexity,
                "generation_tier": cached.rag_trace.generation_tier,
            }

        def remember_turn_node(state: AgentState) -> AgentState:
            """Final node: append this turn to `history` in the same checkpoint step.

            A graph node (rather than `update_state` after invoke) keeps the history write
            atomic with the turn's checkpoint, covers every terminal path (including cache
            hits) and keeps working when 3.5 streams the graph.
            """
            if state.get("trigger", "USER_CHAT") != "USER_CHAT":
                return {}
            max_turns = get_settings().memory_max_turns
            hist = append_turn(state.get("history"), "user", state.get("message", ""), max_turns)
            hist = append_turn(hist, "assistant", state.get("answer", ""), max_turns)
            return {"history": hist}

        def route_after_cache(
            state: AgentState,
        ) -> Literal[
            "read_only_policy_rag",
            "read_only_player_advisory",
            "read_only_contest_listing",
            "read_only_captain_pick",
            "__end__",
        ]:
            if state.get("cache_hit"):
                return END  # type: ignore[return-value]
            subtype = state.get("intent_subtype", IntentSubtype.POLICY_RAG)
            if _is_contest_listing_question(state.get("message", "")):
                return "read_only_contest_listing"
            if subtype == IntentSubtype.CAPTAIN_PICK:
                return "read_only_captain_pick"
            if subtype == IntentSubtype.PLAYER_ADVISORY:
                return "read_only_player_advisory"
            return "read_only_policy_rag"

        def route_after_intent(
            state: AgentState,
        ) -> Literal[
            "semantic_cache_lookup",
            "read_only_policy_rag",
            "read_only_player_advisory",
            "read_only_contest_listing",
            "action_proposal",
            "action_booking_proposal",
        ]:
            mode = state.get("mode", IntentMode.READ_ONLY_QA)
            subtype = state.get("intent_subtype", IntentSubtype.POLICY_RAG)
            if mode == IntentMode.ACTION_PROPOSAL:
                if subtype == IntentSubtype.CONTEST_BOOKING:
                    return "action_booking_proposal"
                return "action_proposal"
            return "semantic_cache_lookup"

        builder = StateGraph(AgentState)
        builder.add_node("intent_router", intent_router_node)
        builder.add_node("semantic_cache_lookup", semantic_cache_lookup_node)
        builder.add_node("read_only_policy_rag", read_only_policy_rag_node)
        builder.add_node("read_only_player_advisory", read_only_player_advisory_node)
        builder.add_node("read_only_captain_pick", read_only_captain_pick_node)
        builder.add_node("action_proposal", action_proposal_node)
        builder.add_node("read_only_contest_listing", read_only_contest_listing_node)
        builder.add_node("action_booking_proposal", action_booking_proposal_node)
        builder.add_node("remember_turn", remember_turn_node)

        builder.add_edge(START, "intent_router")
        builder.add_conditional_edges(
            "intent_router",
            route_after_intent,
            {
                "semantic_cache_lookup": "semantic_cache_lookup",
                "action_proposal": "action_proposal",
                "action_booking_proposal": "action_booking_proposal",
            },
        )
        builder.add_conditional_edges(
            "semantic_cache_lookup",
            route_after_cache,
            {
                "read_only_policy_rag": "read_only_policy_rag",
                "read_only_player_advisory": "read_only_player_advisory",
                "read_only_contest_listing": "read_only_contest_listing",
                "read_only_captain_pick": "read_only_captain_pick",
                END: "remember_turn",
            },
        )
        builder.add_edge("read_only_policy_rag", "remember_turn")
        builder.add_edge("read_only_player_advisory", "remember_turn")
        builder.add_edge("action_proposal", "remember_turn")
        builder.add_edge("read_only_contest_listing", "remember_turn")
        builder.add_edge("read_only_captain_pick", "remember_turn")
        builder.add_edge("action_booking_proposal", "remember_turn")
        builder.add_edge("remember_turn", END)
        return builder.compile(checkpointer=self._saver)

    def run_chat(
        self, message: str, user_id: str = "usr_901", session_id: str | None = None
    ) -> ChatResponse:
        """Execute a user chat turn and return the final response (see `stream_chat`)."""
        response: ChatResponse | None = None
        for item in self.stream_chat(message, user_id, session_id):
            if isinstance(item, ChatResponse):
                response = item
        if response is None:  # pragma: no cover - stream_chat always ends with a response
            raise RuntimeError("chat turn produced no response")
        return response

    def stream_chat(
        self, message: str, user_id: str = "usr_901", session_id: str | None = None
    ) -> Iterator[StreamStepEvent | ChatResponse]:
        """Run a chat turn, yielding a `StreamStepEvent` as each graph node starts and
        the final `ChatResponse` last. `run_chat` and `/chat/stream` share this.

        With `session_id` the turn runs on thread `user_id:session_id` and sees prior
        history. Without one it runs on a throwaway thread (no memory).

        The turn is one LangSmith root run when tracing is on (backend/observability.py).
        """
        with chat_turn(user_id=user_id, message=message) as turn:
            yield from self._stream_chat_turn(message, user_id, session_id, turn)

    def _stream_chat_turn(
        self, message: str, user_id: str, session_id: str | None, turn: ChatTurn
    ) -> Iterator[StreamStepEvent | ChatResponse]:
        started = time.perf_counter()
        collector = current_collector()
        calls_before = len(collector.llm_calls) if collector is not None else 0
        stateful = session_id is not None
        thread_id = f"{user_id}:{session_id}" if stateful else f"anon:{uuid.uuid4()}"
        config = {"configurable": {"thread_id": thread_id}}
        self._threads.add(thread_id)
        prior_history: list[dict[str, str]] = []
        if stateful:
            snapshot = self._graph.get_state(config)
            prior_history = list((snapshot.values or {}).get("history") or [])
        turn_input: dict[str, Any] = {
            **fresh_turn_state(),
            "user_id": user_id,
            "message": message,
            "trigger": "USER_CHAT",
            "webhook_player_id": None,
        }
        if stateful:
            turn_input["history"] = prior_history
            turn_input["preferences"] = self.preferences.observe(user_id, message)
        try:
            final: AgentState = {}
            for mode_name, chunk in self._graph.stream(
                turn_input, config=config, stream_mode=["tasks", "values"]
            ):
                if mode_name == "values":
                    final = chunk
                elif "input" in chunk:  # a task is starting (results carry "result")
                    yield from events_for_node(chunk["name"])
        finally:
            if not stateful:
                self._saver.delete_thread(thread_id)
                self._threads.discard(thread_id)
        mode = final.get("mode", IntentMode.READ_ONLY_QA)
        subtype = final.get("intent_subtype", IntentSubtype.POLICY_RAG)
        proposal = final.get("proposal")
        booking_proposal = final.get("booking_proposal")

        badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"] = (
            "Human-in-the-Loop Action Mode"
            if (
                mode == IntentMode.ACTION_PROPOSAL
                or proposal is not None
                or booking_proposal is not None
            )
            else "Read-Only Q&A Mode"
        )

        trace = RagTrace(
            intent_mode=mode,
            intent_subtype=subtype,
            router_rationale=final.get("router_rationale", ""),
            router_provider=final.get("router_provider", "deterministic"),
            sub_queries=final.get("sub_queries", []),
            citations=final.get("citations", []),
            provider_used=final.get("provider_used", "deterministic"),
            model_used=final.get("model_used", "none"),
            fallbacks_tried=final.get("fallbacks_tried", []),
            cache_hit=bool(final.get("cache_hit", False)),
            cache_similarity=final.get("cache_similarity"),
            complexity=final.get("complexity"),
            generation_tier=final.get("generation_tier"),
        )
        if collector is not None:
            collector.cache_hit = trace.cache_hit
            collector.complexity = trace.complexity
            collector.intent_mode = mode.value
            own_calls = collector.llm_calls[calls_before:]
            trace.llm_calls = len(own_calls)
            trace.input_tokens = sum(c.input_tokens for c in own_calls)
            trace.output_tokens = sum(c.output_tokens for c in own_calls)
            trace.cost_usd = sum(c.cost_usd for c in own_calls)
        trace.latency_ms = (time.perf_counter() - started) * 1000
        response = ChatResponse(
            answer=final.get("answer", ""),
            mode=mode,
            mode_badge=badge,
            proposal=proposal,
            booking_proposal=booking_proposal,
            captain_pick=final.get("captain_pick"),
            rag_trace=trace,
            roster_mutated=False,
        )
        version = final.get("cache_state_version")
        if (
            mode == IntentMode.READ_ONLY_QA
            and not prior_history
            and not trace.cache_hit
            and version is not None
        ):
            try:
                self._cache.put(message, response, user_id=user_id, state_version=version)
            except Exception as exc:
                logger.warning("semantic cache store failed: %s", exc)
        turn.finish(response, compliance_block=final.get("compliance_block"))
        yield response

    def run_toss_webhook_proposal(
        self, player_id: str, user_id: str = "usr_901"
    ) -> ChatResponse:
        """Trigger Path B directly from a verified toss webhook affecting the saved XI."""
        # Stateless: throwaway thread, deleted afterwards; never reads or writes history.
        thread_id = f"webhook:{uuid.uuid4()}"
        try:
            final: AgentState = self._graph.invoke(
                {
                    **fresh_turn_state(),
                    "user_id": user_id,
                    "message": f"Toss webhook alert for player {player_id}",
                    "trigger": "TOSS_WEBHOOK",
                    "webhook_player_id": player_id,
                },
                config={"configurable": {"thread_id": thread_id}},
            )
        finally:
            self._saver.delete_thread(thread_id)
        trace = RagTrace(
            intent_mode=IntentMode.ACTION_PROPOSAL,
            intent_subtype=IntentSubtype.ROSTER_SWAP,
            router_rationale=final.get("router_rationale", ""),
            router_provider=final.get("router_provider", "event-webhook"),
            sub_queries=final.get("sub_queries", []),
            citations=final.get("citations", []),
            provider_used=final.get("provider_used", "deterministic"),
            model_used=final.get("model_used", "none"),
            fallbacks_tried=final.get("fallbacks_tried", []),
        )
        return ChatResponse(
            answer=final.get("answer", ""),
            mode=IntentMode.ACTION_PROPOSAL,
            mode_badge="Human-in-the-Loop Action Mode",
            proposal=final.get("proposal"),
            rag_trace=trace,
            roster_mutated=False,
        )


_agent_singleton: TwelfthmanAgentGraph | None = None


def get_agent_graph() -> TwelfthmanAgentGraph:
    global _agent_singleton
    if _agent_singleton is None:
        _agent_singleton = TwelfthmanAgentGraph()
    return _agent_singleton


def reset_agent_graph() -> None:
    global _agent_singleton
    _agent_singleton = None
