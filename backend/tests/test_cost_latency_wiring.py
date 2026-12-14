"""Wire-up tests: semantic cache, complexity tier, telemetry and /metrics (task 2.5)."""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.tests.auth_util import login
from backend.agent_graph import ReadOnlyEngineView, TwelfthmanAgentGraph, heuristic_route_intent
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.main import create_app
from backend.models import (
    ChunkRelevanceScore,
    IntentClassification,
    QueryComplexity,
    RerankResult,
    SubQueries,
)
from backend.rag_pipeline import HybridRagPipeline
from backend.semantic_cache import SemanticCache
from backend.telemetry import MetricsStore, request_scope, reset_metrics_store

PRIMARY = "gemini-4-hydrogen"
FAST = "gemini-3.5-flash-lite"
SIMPLE_Q = "What is the Head-to-Head entry fee?"
COMPLEX_Q = "Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?"


def _fake_embed(text: str) -> list[float]:
    """Deterministic hash embedding: identical text -> identical vector, others differ."""
    seed = int(hashlib.sha256(text.strip().lower().encode()).hexdigest()[:8], 16)
    return list(np.random.default_rng(seed).normal(size=32))


class _CountingModel:
    def __init__(self, model_id: str, log: list[tuple[str, str]]) -> None:
        self.model_id = model_id
        self.log = log

    def invoke(self, _payload: Any) -> Any:
        self.log.append(("text", self.model_id))
        return AIMessage(content="Withdrawals have a $10.00 minimum [Source: Withdrawal Minimums].")

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            self.log.append((schema.__name__, self.model_id))
            if schema is IntentClassification:
                text = str(payload[-1].content) if isinstance(payload, list) else str(payload)
                return heuristic_route_intent(text)
            if schema is SubQueries:
                return SubQueries(queries=["Head-to-Head swaps before lock", "Texas withdrawal"])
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
                return QueryComplexity(level="COMPLEX", rationale="test")
            raise RuntimeError(f"Unexpected schema {schema}")

        return RunnableLambda(_run)


def _build(enabled_cache: bool = True):
    reset_metrics_store()
    log: list[tuple[str, str]] = []
    eng = FantasyEngine()
    spec = ProviderSpec(
        name="gemini_primary",
        display_label="Gemini Primary",
        model_id=PRIMARY,
        fast_model_id=FAST,
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=[PRIMARY],
        builder=lambda m, _t, _r: _CountingModel(m, log),  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    cache = SemanticCache(embed_fn=_fake_embed, enabled=enabled_cache)
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory, semantic_cache=cache
    )
    app = create_app(fantasy_engine=eng, llm_factory=factory, agent_graph=graph)
    return login(TestClient(app)), log, eng, graph


def _chat(client: TestClient, message: str) -> dict:
    resp = client.post("/api/v1/chat", json={"message": message})
    assert resp.status_code == 200
    return resp.json()


def test_read_only_view_exposes_state_version_but_no_mutation() -> None:
    _, _, eng, graph = _build()
    assert isinstance(graph.read_only_view, ReadOnlyEngineView)
    assert graph.read_only_view.state_version == eng.state_version
    assert not hasattr(graph.read_only_view, "apply_roster_swap")
    assert not hasattr(graph.read_only_view, "confirm_booking")


def test_repeat_question_hits_cache_and_skips_rag_calls() -> None:
    client, log, _, _ = _build()
    first = _chat(client, COMPLEX_Q)
    first_calls = len(log)
    assert first["rag_trace"]["cache_hit"] is False
    assert first_calls > 1

    log.clear()
    second = _chat(client, COMPLEX_Q)
    assert second["rag_trace"]["cache_hit"] is True
    assert second["rag_trace"]["cache_similarity"] >= 0.92
    assert second["answer"] == first["answer"]
    assert second["rag_trace"]["citations"] == first["rag_trace"]["citations"]
    assert [name for name, _ in log] == ["IntentClassification"]  # router only
    assert second["rag_trace"]["llm_calls"] == 1
    assert first["rag_trace"]["llm_calls"] == first_calls


def test_toss_update_invalidates_cache() -> None:
    client, _, _, _ = _build()
    _chat(client, COMPLEX_Q)
    assert client.post("/api/v1/simulate-toss").status_code == 200
    again = _chat(client, COMPLEX_Q)
    assert again["rag_trace"]["cache_hit"] is False


def test_swap_command_is_never_cached() -> None:
    client, _, _, _ = _build()
    client.post("/api/v1/simulate-toss")
    msg = "Swap out my injured batter for the top recommended replacement"
    for _ in range(2):
        data = _chat(client, msg)
        assert data["mode"] == "ACTION_PROPOSAL"
        assert data["rag_trace"]["cache_hit"] is False
        assert data["proposal"]["status"] == "PENDING"


def test_booking_command_is_never_cached() -> None:
    client, _, _, _ = _build()
    for _ in range(2):
        data = _chat(client, "Book me into the $10 head-to-head")
        assert data["mode"] == "ACTION_PROPOSAL"
        assert data["rag_trace"]["cache_hit"] is False
        assert data["booking_proposal"] is not None


def test_other_users_do_not_share_cache() -> None:
    _, _, _, graph = _build()
    graph.run_chat(COMPLEX_Q, user_id="usr_901")
    # same state, same text, different user id: lookup must miss
    hit = graph._cache.get(COMPLEX_Q, user_id="someone_else", state_version=0)
    assert hit is None


def test_metrics_endpoint_reflects_requests() -> None:
    client, _, _, _ = _build()
    empty = client.get("/api/v1/metrics").json()
    assert empty["requests"] == 0
    _chat(client, COMPLEX_Q)
    _chat(client, COMPLEX_Q)
    m = client.get("/api/v1/metrics").json()
    assert m["requests"] >= 2
    assert m["cache_hits"] == 1
    assert m["cache_hit_rate"] == pytest.approx(0.5)
    assert m["latency_p50_ms"] > 0
    assert m["llm_calls"] > 0


def test_metrics_endpoint_uses_injected_store() -> None:
    store = MetricsStore(window=5)
    app = create_app(fantasy_engine=FantasyEngine(), metrics_store=store)
    data = login(TestClient(app)).get("/api/v1/metrics").json()
    assert data["window_size"] == 5


def test_injected_store_receives_request_records() -> None:
    client, _log, eng, graph = _build()
    store = MetricsStore(window=50)
    app = create_app(
        fantasy_engine=eng, llm_factory=graph._llm, agent_graph=graph, metrics_store=store
    )
    injected = login(TestClient(app))
    _chat(injected, "What is the salary cap?")
    _chat(injected, "What is the salary cap?")
    data = injected.get("/api/v1/metrics").json()
    assert data["requests"] == 2
    assert data["cache_hits"] == 1
    assert store.snapshot().requests == 2


def test_complexity_and_generation_tier_on_miss() -> None:
    client, log, _, _ = _build()
    simple = _chat(client, SIMPLE_Q)
    assert simple["rag_trace"]["complexity"] == "SIMPLE"
    assert simple["rag_trace"]["generation_tier"] == "fast"
    assert ("text", FAST) in log and ("text", PRIMARY) not in log

    log.clear()
    complex_ = _chat(client, COMPLEX_Q)
    assert complex_["rag_trace"]["complexity"] == "COMPLEX"
    assert complex_["rag_trace"]["generation_tier"] == "primary"
    assert ("text", PRIMARY) in log


def test_trace_telemetry_fields_populated() -> None:
    _, _, _, graph = _build()
    with request_scope("/chat") as collector:
        resp = graph.run_chat(COMPLEX_Q)
        assert collector.complexity == "COMPLEX"
        assert collector.intent_mode == "READ_ONLY_QA"
    assert resp.rag_trace.latency_ms and resp.rag_trace.latency_ms > 0
    assert resp.rag_trace.llm_calls >= 1


def test_toss_webhook_never_uses_cache() -> None:
    client, _, _, graph = _build()
    sim = client.post("/api/v1/simulate-toss").json()
    assert sim["rag_trace"]["cache_hit"] is False
    assert graph._cache.stats().hits == 0 and graph._cache.stats().misses == 0


def test_degraded_answers_are_not_cached() -> None:
    reset_metrics_store()
    eng = FantasyEngine()
    factory = LLMFactory(custom_providers=[])
    rag = HybridRagPipeline(llm_factory=factory)
    cache = SemanticCache(embed_fn=_fake_embed)
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory, semantic_cache=cache
    )
    first = graph.run_chat(COMPLEX_Q)
    assert "temporarily unavailable" in first.answer.lower()
    assert first.rag_trace.complexity == "COMPLEX"
    assert cache.stats().size == 0
    assert graph.run_chat(COMPLEX_Q).rag_trace.cache_hit is False
