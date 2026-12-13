"""LangGraph Dual-Mode Intent Router for TWELFTHMAN.

Architecture:
  Entry Node (`intent_router`) classifies every chat turn into:
    - Path A (`READ_ONLY_QA`):
        * `read_only_policy_rag`   -> 4-stage compliance-grounded Hybrid RAG
        * `read_only_player_advisory` -> Read-only match pool player lookup
        STRUCTURAL GUARANTEE: Path A receives ONLY `ReadOnlyEngineView` which has
        no reference or access to `stage_swap_proposal` or `apply_roster_swap`.
    - Path B (`ACTION_PROPOSAL`):
        * `action_proposal` -> Deterministic replacement computation + Pending Swap Proposal Card
        HUMAN-IN-THE-LOOP GUARANTEE: Path B receives ONLY `ProposalStagingView` which
        has no access to `apply_roster_swap`. Only POST /api/v1/approve-swap executes swaps.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from backend.fantasy_engine import FantasyEngine, engine as default_engine
from backend.llm_factory import AllProvidersFailedError, LLMFactory, get_llm_factory
from backend.models import (
    ChatResponse,
    CitationItem,
    FallbackAttempt,
    IntentClassification,
    IntentMode,
    IntentSubtype,
    PlayerRole,
    RagTrace,
    RosterPlayerView,
    RosterState,
    SwapProposal,
    UserProfile,
)
from backend.rag_pipeline import HybridRagPipeline, get_rag_pipeline

logger = logging.getLogger("twelfthman.agent_graph")


class ReadOnlyEngineView:
    """Strictly read-only facade handed to Path A nodes.

    Deliberately exposes ZERO mutation or staging methods (`apply_roster_swap`
    and `stage_swap_proposal` do not exist on this interface).
    """

    __slots__ = ("_read_roster", "_read_user", "_read_match", "_query_players")

    def __init__(self, target_engine: FantasyEngine) -> None:
        self._read_roster = target_engine.get_roster_state
        self._read_user = target_engine.get_user
        self._read_match = target_engine.get_match
        self._query_players = target_engine.query_available_players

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
    answer: str
    proposal: SwapProposal | None
    sub_queries: list[str]
    citations: list[CitationItem]
    provider_used: str
    model_used: str
    fallbacks_tried: list[FallbackAttempt]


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


class TwelfthmanAgentGraph:
    """Compiled LangGraph state machine enforcing dual-mode intent routing."""

    def __init__(
        self,
        fantasy_engine: FantasyEngine | None = None,
        rag_pipeline: HybridRagPipeline | None = None,
        llm_factory: LLMFactory | None = None,
    ) -> None:
        target_engine = fantasy_engine or default_engine
        self._llm = llm_factory or get_llm_factory()
        self._rag = rag_pipeline or get_rag_pipeline()

        # Structurally isolated facades:
        self.read_only_view = ReadOnlyEngineView(target_engine)
        self.staging_view = ProposalStagingView(target_engine)

        self._graph = self._compile_graph()

    def _compile_graph(self):
        # Capture strictly scoped views inside node closures
        ro_view = self.read_only_view
        staging_view = self.staging_view
        rag = self._rag
        llm = self._llm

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
                "   - IMPORTANT: Questions ABOUT swapping rules (e.g., 'Does swapping now affect my Head-to-Head entry?') "
                "are ALWAYS `READ_ONLY_QA` (`POLICY_RAG`).\n"
                "   - Asking 'Who is a safe backup batter under 9.0 credits?' is `READ_ONLY_QA` (`PLAYER_ADVISORY`).\n"
                "2. `ACTION_PROPOSAL` (`ROSTER_SWAP`): ONLY when the user explicitly commands or requests "
                "swapping/replacing a player in their saved fantasy roster (e.g., 'Swap out my injured batter for the top recommended replacement').\n"
                "When uncertain, ALWAYS default to `READ_ONLY_QA`."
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

            bundle = rag.answer_question(message, user_context=user_ctx)
            fallbacks.extend(bundle.fallbacks_tried)
            return {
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
            user_prompt = (
                f"User Question: {message}\n"
                f"Match: {match.title} at {match.pitch_report.venue} ({match.pitch_report.surface})\n"
                f"Saved XI Status: {roster.total_credits_used:.1f}/100.0 Cr used ({roster.remaining_credits:.1f} Cr left), "
                f"Team Split: {roster.team_counts}\n\n"
                f"Verified Eligible Candidates (sorted by Venue Avg + Recent Form Avg):\n{stats_table}"
            )

            try:
                gen = llm.invoke_text(
                    [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                    tier="primary",
                )
                fallbacks.extend(gen.fallbacks_tried)
                return {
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

            # Optional LLM polish over the deterministic numbers; graceful fallback to template!
            prompt_messages = [
                SystemMessage(
                    content=(
                        "You are TWELFTHMAN in Human-in-the-Loop Action Mode. "
                        "Write a concise 2-3 sentence match-day swap briefing using ONLY the exact "
                        "deterministic numbers provided below. Do NOT recalculate credits or claim the swap "
                        "has already been applied — remind the user to click 'Approve Swap' to confirm."
                    )
                ),
                HumanMessage(
                    content=(
                        f"Trigger: {trigger}\n"
                        f"Extra context: {no_injury_note or 'Direct swap proposal'}\n"
                        f"Deterministic Fact Sheet:\n{templated}"
                    )
                ),
            ]

            try:
                gen = llm.invoke_text(prompt_messages, tier="primary")
                fallbacks.extend(gen.fallbacks_tried)
                explanation = f"{no_injury_note}{gen.output}".strip()
                provider_used = gen.provider_used
                model_used = gen.model_used
            except AllProvidersFailedError as exc:
                logger.warning(
                    "Path B LLM narrative failed; degrading gracefully to deterministic template: %s",
                    exc,
                )
                fallbacks.extend(exc.fallbacks_tried)
                explanation = f"{no_injury_note}{templated}".strip()
                provider_used = "deterministic-template"
                model_used = "python-constraint-solver"

            proposal = staging_view.stage_swap_proposal(
                user_id=user_id,
                out_player_id=out_player_id,
                trigger=trigger,
                explanation=explanation,
                provider_used=provider_used,
            )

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

        def route_after_intent(
            state: AgentState,
        ) -> Literal["read_only_policy_rag", "read_only_player_advisory", "action_proposal"]:
            mode = state.get("mode", IntentMode.READ_ONLY_QA)
            subtype = state.get("intent_subtype", IntentSubtype.POLICY_RAG)
            if mode == IntentMode.ACTION_PROPOSAL:
                return "action_proposal"
            if subtype == IntentSubtype.PLAYER_ADVISORY:
                return "read_only_player_advisory"
            return "read_only_policy_rag"

        builder = StateGraph(AgentState)
        builder.add_node("intent_router", intent_router_node)
        builder.add_node("read_only_policy_rag", read_only_policy_rag_node)
        builder.add_node("read_only_player_advisory", read_only_player_advisory_node)
        builder.add_node("action_proposal", action_proposal_node)

        builder.add_edge(START, "intent_router")
        builder.add_conditional_edges(
            "intent_router",
            route_after_intent,
            {
                "read_only_policy_rag": "read_only_policy_rag",
                "read_only_player_advisory": "read_only_player_advisory",
                "action_proposal": "action_proposal",
            },
        )
        builder.add_edge("read_only_policy_rag", END)
        builder.add_edge("read_only_player_advisory", END)
        builder.add_edge("action_proposal", END)
        return builder.compile()

    def run_chat(self, message: str, user_id: str = "usr_901") -> ChatResponse:
        """Execute a user chat turn through the LangGraph Dual-Mode Intent Router."""
        final: AgentState = self._graph.invoke(
            {
                "user_id": user_id,
                "message": message,
                "trigger": "USER_CHAT",
                "fallbacks_tried": [],
            }
        )
        mode = final.get("mode", IntentMode.READ_ONLY_QA)
        subtype = final.get("intent_subtype", IntentSubtype.POLICY_RAG)
        proposal = final.get("proposal")

        badge: Literal["Read-Only Q&A Mode", "Human-in-the-Loop Action Mode"] = (
            "Human-in-the-Loop Action Mode"
            if (mode == IntentMode.ACTION_PROPOSAL or proposal is not None)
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
        )
        return ChatResponse(
            answer=final.get("answer", ""),
            mode=mode,
            mode_badge=badge,
            proposal=proposal,
            rag_trace=trace,
            roster_mutated=False,
        )

    def run_toss_webhook_proposal(
        self, player_id: str, user_id: str = "usr_901"
    ) -> ChatResponse:
        """Trigger Path B directly from a verified toss webhook affecting the saved XI."""
        final: AgentState = self._graph.invoke(
            {
                "user_id": user_id,
                "message": f"Toss webhook alert for player {player_id}",
                "trigger": "TOSS_WEBHOOK",
                "webhook_player_id": player_id,
                "fallbacks_tried": [],
            }
        )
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
