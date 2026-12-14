"""Tests for the LangGraph Dual-Mode Intent Router & Structural Isolation Guarantees."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.tests.approval_util import booking_token, swap_token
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

    def __init__(
        self,
        fail_all: bool = False,
        text: str | None = None,
        classification: IntentClassification | None = None,
    ) -> None:
        self._fail_all = fail_all
        self._text = text or (
            "Grounded response verified against policy/stats "
            "[Source: Head-to-Head vs Mega Contests]."
        )
        self._classification = classification

    def invoke(self, payload: Any) -> Any:
        if self._fail_all:
            raise RuntimeError("Simulated total LLM outage")
        return AIMessage(content=self._text)

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if self._fail_all:
                raise RuntimeError("Simulated total structured LLM outage")
            if schema is IntentClassification:
                if self._classification is not None:
                    return self._classification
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


def _build_test_graph(
    fail_all: bool = False, **fake_options: Any
) -> tuple[FantasyEngine, TwelfthmanAgentGraph]:
    eng = FantasyEngine()
    fake = _RouterTestFakeModel(fail_all=fail_all, **fake_options)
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
    assert eng.get_pending_proposal("usr_901") is None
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


# --- Contest booking path ---


def _money_snapshot(eng: FantasyEngine) -> tuple[float, int, list[int]]:
    return (
        eng.get_user("usr_901").wallet_balance,
        len(eng.list_entries("usr_901")),
        [c.spots_filled for c in eng.list_contests()],
    )


@pytest.mark.parametrize(
    ("message", "contest_id"),
    [
        ("Book me into the $10 head-to-head", "ct_h2h_10"),
        ("enter me in the mega", "ct_mega_25"),
        ("place a bet on the cheapest contest", "ct_small_5"),
        ("Find a cheap contest and enter me", "ct_small_5"),
        ("Can you book me into the free practice?", "ct_free_practice"),
    ],
)
def test_booking_commands_stage_a_proposal_and_write_nothing(
    message: str, contest_id: str
) -> None:
    eng, graph = _build_test_graph()
    before = _money_snapshot(eng)

    resp = graph.run_chat(message)

    assert resp.mode == IntentMode.ACTION_PROPOSAL
    assert resp.mode_badge == "Human-in-the-Loop Action Mode"
    assert resp.rag_trace.intent_subtype == IntentSubtype.CONTEST_BOOKING
    assert resp.booking_proposal is not None
    assert resp.booking_proposal.contest.id == contest_id
    assert resp.booking_proposal.status == "PENDING"
    assert resp.booking_proposal.explanation == resp.answer
    assert "Confirm booking" in resp.answer
    assert resp.proposal is None
    assert resp.roster_mutated is False
    assert eng.get_pending_booking("usr_901") == resp.booking_proposal
    assert _money_snapshot(eng) == before


@pytest.mark.parametrize(
    "message",
    [
        "How do I join a contest?",
        "Can I book in Washington?",
        "Which contests can I join?",
        "What happens if I enter a contest and the match is abandoned?",
        "Do I need KYC to join the mega?",
        "Where can I place a bet?",
        "Don't book anything, just tell me the rules",
        "I want to know how to enter the mega",
        "Does swapping now affect my Head-to-Head entry?",
    ],
)
def test_booking_questions_stay_read_only(message: str) -> None:
    assert heuristic_route_intent(message).mode == IntentMode.READ_ONLY_QA
    eng, graph = _build_test_graph()
    resp = graph.run_chat(message)
    assert resp.mode == IntentMode.READ_ONLY_QA
    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None


@pytest.mark.parametrize(
    "message",
    [
        "book me into the $10 head-to-head",
        "please enter me in the mega",
        "join the small league",
        "place a bet on the cheapest contest",
        "can you book me a contest",
        "I'd like to join the mega",
        "sign me up for the free practice",
        "put me in the h2h",
        "I'm in Texas. Book me into the mega.",
        "ok, book it",
    ],
)
def test_heuristic_router_detects_booking_commands(message: str) -> None:
    result = heuristic_route_intent(message)
    assert result.mode == IntentMode.ACTION_PROPOSAL
    assert result.intent_subtype == IntentSubtype.CONTEST_BOOKING
    assert result.contest_hint == message


@pytest.mark.parametrize(
    "message",
    [DEMO_CHIP_4, "Can you swap my injured batter?", "replace my bowler"],
)
def test_heuristic_swap_routing_is_unchanged(message: str) -> None:
    assert heuristic_route_intent(message).intent_subtype == IntentSubtype.ROSTER_SWAP


def test_booking_facades_cannot_write() -> None:
    _, graph = _build_test_graph()
    staging = graph.booking_view
    assert hasattr(staging, "stage_booking_proposal")
    for forbidden in (
        "confirm_booking",
        "cancel_booking",
        "apply_roster_swap",
        "stage_swap_proposal",
    ):
        assert not hasattr(staging, forbidden)
    for view in (graph.read_only_view, graph.staging_view):
        for forbidden in ("confirm_booking", "cancel_booking", "stage_booking_proposal"):
            assert not hasattr(view, forbidden)


def test_only_the_api_layer_calls_confirm_booking() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    callers = {
        path.name
        for path in backend_dir.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr == "confirm_booking"
    }
    assert callers == {"main.py"}


def test_open_contests_question_is_a_deterministic_read_only_listing() -> None:
    eng, graph = _build_test_graph()
    for message in ("What contests are open?", "Show me the contests", "What are my entries?"):
        resp = graph.run_chat(message)
        assert resp.mode == IntentMode.READ_ONLY_QA, message
        assert resp.booking_proposal is None
        assert resp.rag_trace.provider_used == "deterministic-engine", message
        for contest in eng.list_contests():
            assert contest.name in resp.answer
        assert "$45.00" in resp.answer
    assert eng.get_pending_booking("usr_901") is None


def test_contest_rule_questions_still_use_policy_rag() -> None:
    _, graph = _build_test_graph()
    resp = graph.run_chat("What are the rules for Head-to-Head vs Mega contests?")
    assert resp.rag_trace.provider_used == "mock_gemini"


def test_unaffordable_contest_explains_shortfall_and_suggests_cheaper() -> None:
    eng, graph = _build_test_graph()
    resp = graph.run_chat("Enter me in the $50 contest")

    assert resp.mode == IntentMode.ACTION_PROPOSAL
    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None
    assert "$5.00" in resp.answer  # shortfall
    assert "Mega Contest" in resp.answer  # cheaper eligible suggestion
    assert "High Roller" in resp.answer


@pytest.mark.parametrize(
    "message", ["book me into the $100 contest", "book me into the Diwali Jackpot"]
)
def test_missing_contest_is_never_substituted(message: str) -> None:
    eng, graph = _build_test_graph()
    resp = graph.run_chat(message)

    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None
    for contest in eng.list_contests():
        assert contest.name in resp.answer


def test_llm_contest_hint_cannot_override_the_users_words() -> None:
    hinted = IntentClassification(
        mode=IntentMode.ACTION_PROPOSAL,
        intent_subtype=IntentSubtype.CONTEST_BOOKING,
        rationale="test",
        contest_hint="mega",
    )
    eng, graph = _build_test_graph(classification=hinted)
    resp = graph.run_chat("book me into the $100 contest")
    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None


def test_ambiguous_request_stages_a_sensible_default_and_says_why() -> None:
    _, graph = _build_test_graph()
    resp = graph.run_chat("book a contest for me")

    assert resp.booking_proposal is not None
    assert resp.booking_proposal.contest.id == "ct_small_5"
    assert "didn't name a contest" in resp.answer
    assert "Free Practice" in resp.answer


def test_default_falls_back_to_free_contest_when_paid_is_not_allowed() -> None:
    eng, graph = _build_test_graph()
    eng.get_user("usr_901").state = "WA"
    resp = graph.run_chat("book a contest for me")
    assert resp.booking_proposal is not None
    assert resp.booking_proposal.contest.id == "ct_free_practice"


def test_cheapest_request_moves_on_when_the_entry_limit_is_reached() -> None:
    eng, graph = _build_test_graph()
    first = eng.stage_booking_proposal("usr_901", "ct_small_5")
    assert first is not None
    eng.confirm_booking("usr_901", first.proposal_id, approval=booking_token("usr_901", first.proposal_id))

    resp = graph.run_chat("enter me in the cheapest contest")

    assert resp.booking_proposal is not None
    assert resp.booking_proposal.contest.id == "ct_h2h_10"
    assert "Small League" in resp.answer


def test_booking_summary_uses_llm_wording() -> None:
    _, graph = _build_test_graph(text="Your lineup is ready for a head-to-head battle.")
    resp = graph.run_chat("Book me into the $10 head-to-head")
    assert "Your lineup is ready for a head-to-head battle." in resp.answer
    assert resp.booking_proposal is not None
    assert resp.booking_proposal.provider_used == "mock_gemini"


@pytest.mark.parametrize(
    "bad_text",
    [
        "Great news, your $999.00 bonus covers this entry.",
        "Your wallet will drop to $20 after this.",
        "You're booked! Good luck.",
        "Your entry has been confirmed.",
    ],
)
def test_booking_summary_rejects_invented_numbers_and_false_confirmations(
    bad_text: str,
) -> None:
    _, graph = _build_test_graph(text=bad_text)
    resp = graph.run_chat("Book me into the $10 head-to-head")

    assert bad_text not in resp.answer
    assert resp.booking_proposal is not None
    assert resp.booking_proposal.provider_used == "deterministic-template"


def test_total_llm_outage_still_stages_a_booking() -> None:
    eng, graph = _build_test_graph(fail_all=True)
    before = _money_snapshot(eng)

    resp = graph.run_chat("Book me into the $10 head-to-head")

    assert resp.rag_trace.router_provider == "heuristic-fallback"
    assert resp.rag_trace.provider_used == "deterministic-template"
    assert resp.booking_proposal is not None
    assert resp.booking_proposal.contest.id == "ct_h2h_10"
    assert "$45.00" in resp.answer and "$35.00" in resp.answer
    assert _money_snapshot(eng) == before


@pytest.mark.parametrize("message", ["place a bet", "book me into a paid contest"])
def test_paid_requests_never_fall_back_to_a_free_contest(message: str) -> None:
    eng, graph = _build_test_graph()
    eng.get_user("usr_901").state = "WA"
    resp = graph.run_chat(message)

    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None
    assert "not available in WA" in resp.answer
    assert "Free Practice" in resp.answer  # offered, not staged


def test_request_for_several_entries_says_only_one_is_staged() -> None:
    _, graph = _build_test_graph()
    resp = graph.run_chat("enter me in the mega twice")
    assert resp.booking_proposal is not None
    assert "one entry at a time" in resp.answer


@pytest.mark.parametrize(
    "bad_text", ["I've booked you into this one.", "I have entered your team."]
)
def test_booking_summary_rejects_first_person_confirmations(bad_text: str) -> None:
    _, graph = _build_test_graph(text=bad_text)
    resp = graph.run_chat("Book me into the $10 head-to-head")
    assert bad_text not in resp.answer


def test_facades_expose_no_operator_or_operator_writes() -> None:
    _, graph = _build_test_graph()
    for view in (graph.read_only_view, graph.staging_view, graph.booking_view):
        for forbidden in (
            "operator",
            "_operator",
            "place_entry",
            "submit_lineup_change",
            "set_captain",
            "mint_approval",
        ):
            assert not hasattr(view, forbidden), forbidden


def _non_test_backend_sources() -> list[Path]:
    backend_dir = Path(__file__).resolve().parents[1]
    return [p for p in backend_dir.rglob("*.py") if "tests" not in p.relative_to(backend_dir).parts]


def test_only_main_mints_approvals_and_approvals_defines_it() -> None:
    callers: set[str] = set()
    definers: set[str] = set()
    for path in _non_test_backend_sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
                if name == "mint_approval":
                    callers.add(path.name)
            if isinstance(node, ast.FunctionDef) and node.name == "mint_approval":
                definers.add(path.name)
    assert callers == {"main.py"}
    assert definers == {"approvals.py"}


def test_graph_nodes_never_import_approvals_or_operator() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    tree = ast.parse((backend_dir / "agent_graph.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(("backend.approvals", "backend.operator"))
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith(("backend.approvals", "backend.operator")) for a in node.names)
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"place_entry", "submit_lineup_change", "mint_approval"}


def test_only_engine_and_operator_call_operator_writes() -> None:
    writes = {"place_entry", "submit_lineup_change"}
    callers = {
        path.name
        for path in _non_test_backend_sources()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in writes
    }
    assert callers == {"fantasy_engine.py"}
