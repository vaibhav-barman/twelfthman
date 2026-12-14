"""Conversation memory tests (task 3.4): checkpointer keyed by session, history, preferences."""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.tests.auth_util import auth_headers, login
from backend.agent_graph import (
    PERSISTENT_STATE_KEYS,
    TURN_INPUT_KEYS,
    AgentState,
    TwelfthmanAgentGraph,
    fresh_turn_state,
    heuristic_route_intent,
)
from backend.config import reload_settings
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.main import create_app
from backend.memory import (
    MAX_CONTENT_CHARS,
    PreferenceStore,
    append_turn,
    extract_preferences,
    format_history,
)
from backend.models import (
    ChunkRelevanceScore,
    IntentClassification,
    QueryComplexity,
    RerankResult,
    SubQueries,
)
from backend.rag_pipeline import HybridRagPipeline
from backend.semantic_cache import SemanticCache

Q1 = "What is the Head-to-Head entry fee?"
Q2 = "and what about Texas?"
SWAP = "Swap out my injured batter for the top recommended replacement"
SID_A = "session_aaaa"
SID_B = "session_bbbb"


def _fake_embed(text: str) -> list[float]:
    seed = int(hashlib.sha256(text.strip().lower().encode()).hexdigest()[:8], 16)
    return list(np.random.default_rng(seed).normal(size=32))


class _RecordingModel:
    """Deterministic fake that records every prompt as (schema-or-'text', joined text)."""

    def __init__(self, log: list[tuple[str, str]]) -> None:
        self.log = log

    @staticmethod
    def _flat(payload: Any) -> str:
        if isinstance(payload, list):
            return "\n".join(str(m.content) for m in payload)
        return str(payload)

    def invoke(self, payload: Any) -> Any:
        self.log.append(("text", self._flat(payload)))
        return AIMessage(content="Fee is $10.00 [Source: Head-to-Head vs Mega Contests].")

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            self.log.append((schema.__name__, self._flat(payload)))
            if schema is IntentClassification:
                return heuristic_route_intent(str(payload[-1].content))
            if schema is SubQueries:
                return SubQueries(queries=["Head-to-Head entry fee", "Texas rules"])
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
            if schema is QueryComplexity:
                return QueryComplexity(level="SIMPLE", rationale="test")
            raise RuntimeError(f"Unexpected schema {schema}")

        return RunnableLambda(_run)


def _build(cache: bool = False):
    log: list[tuple[str, str]] = []
    eng = FantasyEngine()
    spec = ProviderSpec(
        name="gemini_primary",
        display_label="Gemini Primary",
        model_id="gemini-4-hydrogen",
        fast_model_id="gemini-3.5-flash-lite",
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=["gemini-4-hydrogen"],
        builder=lambda m, _t, _r: _RecordingModel(log),  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng,
        rag_pipeline=rag,
        llm_factory=factory,
        semantic_cache=SemanticCache(embed_fn=_fake_embed, enabled=cache),
    )
    return graph, log, eng


def _allow_any_user(eng: FantasyEngine) -> None:
    """The engine knows both demo users; nothing to do (kept so call sites stay explicit)."""


def _prompts(log, name: str) -> list[str]:
    return [text for n, text in log if n == name]


@pytest.fixture
def settings_env(monkeypatch):
    def _set(**env: str) -> None:
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        reload_settings()

    yield _set
    monkeypatch.undo()
    reload_settings()


# ---------------------------------------------------------------- helpers


def test_append_turn_caps_and_truncates_without_mutating() -> None:
    h: list = []
    for i in range(5):
        h = append_turn(h, "user", f"q{i}", max_turns=2)
        h = append_turn(h, "assistant", f"a{i}", max_turns=2)
    assert len(h) == 4
    assert [m["content"] for m in h] == ["q3", "a3", "q4", "a4"]
    orig: list = []
    append_turn(orig, "user", "x", 2)
    assert orig == []
    long = append_turn([], "user", "x" * 5000, 3)[0]["content"]
    assert len(long) <= MAX_CONTENT_CHARS
    with pytest.raises(ValueError):
        append_turn([], "system", "x", 3)


def test_format_history() -> None:
    assert format_history([]) == ""
    out = format_history([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}])
    assert out == "User: hi\nAssistant: yo"


def test_extract_preferences() -> None:
    assert extract_preferences("I support India in this match")["favourite_team"] == "India"
    assert extract_preferences("I support South Africa.")["favourite_team"] == "South Africa"
    assert extract_preferences("I'm risk averse")["risk_appetite"] == "conservative"
    assert extract_preferences("I am aggressive")["risk_appetite"] == "aggressive"
    assert extract_preferences("What is the entry fee?") == {}


def test_preference_store_inert_when_disabled() -> None:
    store = PreferenceStore(enabled=False)
    assert store.observe("u1", "I support India") == {}
    assert len(store) == 0 and store.get("u1") == {}
    on = PreferenceStore(enabled=True)
    assert on.observe("u1", "I support India")["favourite_team"] == "India"
    assert on.get("u2") == {}
    on.clear()
    assert on.get("u1") == {}


# ---------------------------------------------------------------- state classification


def test_every_state_key_is_classified() -> None:
    keys = set(AgentState.__annotations__)
    per_turn = set(fresh_turn_state())
    classified = per_turn | PERSISTENT_STATE_KEYS | TURN_INPUT_KEYS
    assert keys == classified, f"unclassified AgentState keys: {keys - classified}"
    assert not (per_turn & PERSISTENT_STATE_KEYS)
    assert not (per_turn & TURN_INPUT_KEYS)
    assert PERSISTENT_STATE_KEYS == {"history", "preferences"}


# ---------------------------------------------------------------- follow-ups


def test_followup_prompts_contain_prior_question() -> None:
    graph, log, _ = _build()
    graph.run_chat(Q1, session_id=SID_A)
    first_router = _prompts(log, "IntentClassification")[0]
    assert "Conversation so far" not in first_router
    log.clear()
    resp = graph.run_chat(Q2, session_id=SID_A)
    router = _prompts(log, "IntentClassification")[0]
    assert Q1 in router and "Conversation so far" in router
    decompose = _prompts(log, "SubQueries")[0]
    assert Q1 in decompose and "follow-up" in decompose and Q2 in decompose
    generation = _prompts(log, "text")[-1]
    assert Q1 in generation and "Conversation so far" in generation
    assert resp.rag_trace.cache_hit is False


def test_history_capped_at_max_turns(settings_env) -> None:
    settings_env(MEMORY_MAX_TURNS="2")
    graph, log, _ = _build()
    for i in range(4):
        graph.run_chat(f"What is the Head-to-Head entry fee? variant{i}", session_id=SID_A)
    snap = graph._graph.get_state({"configurable": {"thread_id": f"usr_901:{SID_A}"}})
    hist = snap.values["history"]
    assert len(hist) == 4
    assert "variant2" in hist[0]["content"] and "variant3" in hist[2]["content"]
    log.clear()
    graph.run_chat("last one", session_id=SID_A)
    router = _prompts(log, "IntentClassification")[0]
    assert "variant1" not in router and "variant2" in router


def test_per_turn_keys_do_not_leak() -> None:
    graph, _, _ = _build()
    swap = graph.run_chat(SWAP, session_id=SID_A)
    assert swap.proposal is not None and swap.proposal.status == "PENDING"
    plain = graph.run_chat(Q1, session_id=SID_A)
    assert plain.proposal is None and plain.booking_proposal is None
    assert plain.captain_pick is None
    assert plain.mode.value == "READ_ONLY_QA"
    assert plain.answer != swap.answer
    assert plain.rag_trace.citations  # this turn's own RAG citations
    assert plain.rag_trace.router_rationale != swap.rag_trace.router_rationale
    # reverse order: a RAG turn's citations/sub-queries must not bleed into a swap turn
    swap_again = graph.run_chat(SWAP, session_id=SID_A)
    assert swap_again.rag_trace.citations == swap.rag_trace.citations
    assert swap_again.rag_trace.sub_queries == swap.rag_trace.sub_queries
    assert swap_again.proposal is not None


def test_two_sessions_isolated() -> None:
    graph, log, _ = _build()
    graph.run_chat(Q1, session_id=SID_A)
    log.clear()
    graph.run_chat(Q2, session_id=SID_B)
    assert Q1 not in _prompts(log, "IntentClassification")[0]


def test_same_session_different_users_isolated() -> None:
    graph, log, eng = _build()
    _allow_any_user(eng)
    graph.run_chat(Q1, user_id="usr_901", session_id=SID_A)
    log.clear()
    graph.run_chat(Q2, user_id="usr_902", session_id=SID_A)
    assert Q1 not in _prompts(log, "IntentClassification")[0]
    assert Q1 not in _prompts(log, "text")[-1]


def test_no_session_is_stateless_and_leaves_no_threads() -> None:
    graph, log, _ = _build()
    graph.run_chat(Q1)
    log.clear()
    graph.run_chat(Q2)
    assert Q1 not in _prompts(log, "IntentClassification")[0]
    assert "Conversation so far" not in _prompts(log, "text")[-1]
    assert graph._threads == set()
    assert list(graph._saver.storage) == []


# ---------------------------------------------------------------- preferences


def test_long_term_memory_off_by_default_stores_nothing() -> None:
    graph, log, _ = _build()
    graph.run_chat("I support India. " + Q1, session_id=SID_A)
    assert len(graph.preferences) == 0
    graph.run_chat(Q2, session_id=SID_A)
    assert "Known user preferences" not in _prompts(log, "IntentClassification")[-1]


def test_long_term_memory_enabled_extracts_and_prompts(settings_env) -> None:
    settings_env(LONG_TERM_MEMORY_ENABLED="true")
    graph, log, eng = _build()
    _allow_any_user(eng)
    graph.run_chat("I support India. " + Q1, session_id=SID_A)
    assert graph.preferences.get("usr_901") == {"favourite_team": "India"}
    log.clear()
    graph.run_chat(Q2, session_id=SID_A)
    assert "favourite team: India" in _prompts(log, "text")[-1]
    # keyed by user: another user does not see it
    log.clear()
    graph.run_chat(Q2, user_id="usr_902", session_id=SID_B)
    assert "favourite team" not in _prompts(log, "text")[-1]


# ---------------------------------------------------------------- reset, cache, invariants


def test_reset_clears_memory() -> None:
    graph, log, eng = _build()
    app = create_app(fantasy_engine=eng, agent_graph=graph, llm_factory=graph._llm)
    client = login(TestClient(app))
    body = {"message": Q1, "session_id": SID_A}
    assert client.post("/api/v1/chat", json=body).status_code == 200
    graph.preferences._prefs["usr_901"] = {"favourite_team": "India"}
    assert client.post(
        "/api/v1/reset", headers=auth_headers(client, "usr_901", "admin")
    ).status_code == 200
    assert graph._threads == set() and len(graph.preferences) == 0
    log.clear()
    client.post("/api/v1/chat", json={"message": Q2, "session_id": SID_A})
    assert Q1 not in _prompts(log, "IntentClassification")[0]


def test_chat_endpoint_threads_session_id() -> None:
    graph, log, eng = _build()
    client = login(TestClient(create_app(fantasy_engine=eng, agent_graph=graph, llm_factory=graph._llm)))
    client.post("/api/v1/chat", json={"message": Q1, "session_id": SID_A})
    log.clear()
    client.post("/api/v1/chat", json={"message": Q2, "session_id": SID_A})
    assert Q1 in _prompts(log, "IntentClassification")[0]


def test_cache_bypassed_when_history_non_empty() -> None:
    graph, log, _ = _build(cache=True)
    first = graph.run_chat(Q1, session_id=SID_A)
    assert first.rag_trace.cache_hit is False
    # same text, but history is now non-empty: must not be served from (or stored in) cache
    log.clear()
    second = graph.run_chat(Q1, session_id=SID_A)
    assert second.rag_trace.cache_hit is False
    assert _prompts(log, "text")  # generation ran
    # a fresh stateless call still hits the entry written by the history-free first turn
    third = graph.run_chat(Q1)
    assert third.rag_trace.cache_hit is True


def test_multi_turn_swap_never_mutates_roster() -> None:
    graph, _, eng = _build()
    client = login(TestClient(create_app(fantasy_engine=eng, agent_graph=graph, llm_factory=graph._llm)))
    client.post("/api/v1/simulate-toss")
    before = [p.id for p in eng.get_roster_state("usr_901").players]
    for msg in (Q1, SWAP, "ok swap him then", Q2):
        r = client.post("/api/v1/chat", json={"message": msg, "session_id": SID_A}).json()
        assert r["roster_mutated"] is False
        if r["proposal"]:
            assert r["proposal"]["status"] == "PENDING"
    assert [p.id for p in eng.get_roster_state("usr_901").players] == before
