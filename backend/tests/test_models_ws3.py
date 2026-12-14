"""Schema and settings contract tests for WS3 task 3.0."""

import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.models import (
    BreakerState,
    CaptainPick,
    ChatRequest,
    IntentSubtype,
    ProviderHealthItem,
    StreamStep,
    StreamStepEvent,
    SwapRationale,
)


def test_session_id_accepts_valid_and_none():
    assert ChatRequest(message="hi").session_id is None
    assert ChatRequest(message="hi", session_id="abc_DEF-123").session_id == "abc_DEF-123"


@pytest.mark.parametrize("bad", ["short", "has space!!", "x" * 65, "bad/chars12"])
def test_session_id_rejects_invalid(bad):
    with pytest.raises(ValidationError):
        ChatRequest(message="hi", session_id=bad)


def test_key_factors_capped_at_four():
    SwapRationale(summary="s", key_factors=["a", "b", "c", "d"])
    with pytest.raises(ValidationError):
        SwapRationale(summary="s", key_factors=["a", "b", "c", "d", "e"])


def test_old_payloads_remain_valid():
    from backend.fantasy_engine import FantasyEngine
    from backend.models import ChatResponse, IntentMode, RagTrace, SwapProposal

    resp = ChatResponse(
        answer="a",
        mode=IntentMode.READ_ONLY_QA,
        mode_badge="Read-Only Q&A Mode",
        rag_trace=RagTrace(
            intent_mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.POLICY_RAG,
            provider_used="x",
        ),
    )
    old = resp.model_dump(mode="json")
    old.pop("captain_pick")
    assert ChatResponse.model_validate(old).captain_pick is None

    eng = FantasyEngine()
    proposal = eng.get_app_state("usr_901").pending_proposal
    if proposal is not None:
        old_p = proposal.model_dump(mode="json")
        old_p.pop("evidence")
        old_p.pop("key_factors")
        p = SwapProposal.model_validate(old_p)
        assert p.evidence == [] and p.key_factors == []

    h = ProviderHealthItem(
        order=1, provider="p", model="m", fast_model="f", active=True, env_var="E"
    )
    assert h.breaker_state == BreakerState.CLOSED
    assert h.consecutive_failures == 0


def test_new_enums_and_models():
    assert IntentSubtype.CAPTAIN_PICK.value == "CAPTAIN_PICK"
    assert len(StreamStep) == 8
    StreamStepEvent(step=StreamStep.ROUTING, label="Routing")
    assert CaptainPick(captain_id="a", vice_captain_id="b").rationale == ""


def test_settings_defaults(monkeypatch):
    for k in (
        "LLM_RETRY_ATTEMPTS", "LLM_BACKOFF_BASE_SECONDS", "LLM_BACKOFF_MAX_SECONDS",
        "BREAKER_FAILURE_THRESHOLD", "BREAKER_COOLDOWN_SECONDS", "MEMORY_MAX_TURNS",
        "LONG_TERM_MEMORY_ENABLED",
    ):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.llm_retry_attempts == 2
    assert s.llm_backoff_base_seconds == 0.5
    assert s.llm_backoff_max_seconds == 4.0
    assert s.breaker_failure_threshold == 3
    assert s.breaker_cooldown_seconds == 30.0
    assert s.memory_max_turns == 6
    assert s.long_term_memory_enabled is False
    with pytest.raises(ValidationError):
        Settings(_env_file=None, LLM_RETRY_ATTEMPTS=0)
