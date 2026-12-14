"""Tests for the semantic cache (deterministic fake embeddings, no model download)."""

from __future__ import annotations

import pytest

from backend import config
from backend.models import ChatResponse, IntentMode, IntentSubtype, RagTrace
from backend.semantic_cache import CacheHit, SemanticCache

VECTORS = {
    "a": [1.0, 0.0],
    "a2": [0.95, 0.312],  # cosine ~0.95 with "a"
    "far": [0.0, 1.0],
    "b": [0.0, 1.0],
    "c": [1.0, 1.0],
}


def _embed(text: str) -> list[float]:
    return VECTORS[text]


def _resp(answer: str = "Answer [Source: X]", provider: str = "gemini") -> ChatResponse:
    return ChatResponse(
        answer=answer,
        mode=IntentMode.READ_ONLY_QA,
        mode_badge="Read-Only Q&A Mode",
        rag_trace=RagTrace(
            intent_mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.POLICY_RAG,
            provider_used=provider,
        ),
    )


def _cache(**kw) -> SemanticCache:
    kw.setdefault("threshold", 0.9)
    kw.setdefault("max_entries", 10)
    kw.setdefault("enabled", True)
    return SemanticCache(embed_fn=_embed, **kw)


def test_hit_above_threshold():
    c = _cache()
    assert c.put("a", _resp(), user_id="u", state_version=1)
    hit = c.get("a2", user_id="u", state_version=1)
    assert isinstance(hit, CacheHit)
    assert hit.matched_query == "a"
    assert hit.similarity == pytest.approx(0.95, abs=0.01)
    assert hit.response.answer == "Answer [Source: X]"
    s = c.stats()
    assert (s.hits, s.misses, s.size) == (1, 0, 1)


def test_miss_below_threshold():
    c = _cache()
    c.put("a", _resp(), user_id="u", state_version=1)
    assert c.get("far", user_id="u", state_version=1) is None
    assert c.stats().misses == 1


def test_best_match_wins():
    c = _cache(threshold=0.5)
    c.put("far", _resp("far"), user_id="u", state_version=1)
    c.put("a", _resp("near"), user_id="u", state_version=1)
    hit = c.get("a2", user_id="u", state_version=1)
    assert hit is not None and hit.response.answer == "near"


def test_threshold_from_settings(monkeypatch):
    try:
        monkeypatch.setenv("SEMANTIC_CACHE_THRESHOLD", "0.99")
        config.reload_settings()
        strict = SemanticCache(embed_fn=_embed, enabled=True)
        strict.put("a", _resp(), user_id="u", state_version=1)
        assert strict.get("a2", user_id="u", state_version=1) is None

        monkeypatch.setenv("SEMANTIC_CACHE_THRESHOLD", "0.9")
        config.reload_settings()
        loose = SemanticCache(embed_fn=_embed, enabled=True)
        loose.put("a", _resp(), user_id="u", state_version=1)
        assert loose.get("a2", user_id="u", state_version=1) is not None
    finally:
        monkeypatch.undo()
        config.reload_settings()


def test_miss_after_state_version_change_and_purge():
    c = _cache()
    c.put("a", _resp(), user_id="u", state_version=1)
    assert c.get("a", user_id="u", state_version=2) is None
    assert c.stats().size == 0
    assert c.get("a", user_id="u", state_version=1) is None


def test_purge_only_affects_same_user():
    c = _cache()
    c.put("a", _resp(), user_id="u1", state_version=1)
    c.put("a", _resp(), user_id="u2", state_version=1)
    c.get("a", user_id="u1", state_version=2)
    assert c.stats().size == 1
    assert c.get("a", user_id="u2", state_version=1) is not None


def test_different_user_misses():
    c = _cache()
    c.put("a", _resp(), user_id="u1", state_version=1)
    assert c.get("a", user_id="u2", state_version=1) is None


def test_action_result_rejected():
    c = _cache()
    r = _resp()
    r.mode = IntentMode.ACTION_PROPOSAL
    r.mode_badge = "Human-in-the-Loop Action Mode"
    r.proposal = object()  # type: ignore[assignment]  # truthiness only
    assert c.put("a", r, user_id="u", state_version=1) is False
    assert c.stats().size == 0


def test_proposal_or_booking_rejected_even_in_qa_mode():
    c = _cache()
    r = _resp()
    r.proposal = object()  # type: ignore[assignment]
    assert c.put("a", r, user_id="u", state_version=1) is False
    r2 = _resp()
    r2.booking_proposal = object()  # type: ignore[assignment]
    assert c.put("a", r2, user_id="u", state_version=1) is False
    assert c.stats().size == 0


def test_degraded_answers_rejected():
    c = _cache()
    assert not c.put("a", _resp(provider="unavailable"), user_id="u", state_version=1)
    assert not c.put(
        "a", _resp("AI temporarily unavailable, try later"), user_id="u", state_version=1
    )
    assert c.stats().size == 0


def test_lru_eviction_across_users():
    c = _cache(max_entries=2, threshold=0.99)
    c.put("a", _resp("1"), user_id="u1", state_version=1)
    c.put("b", _resp("2"), user_id="u2", state_version=1)
    assert c.get("a", user_id="u1", state_version=1) is not None  # refresh a
    c.put("c", _resp("3"), user_id="u3", state_version=1)  # evicts b
    s = c.stats()
    assert s.size == 2 and s.evictions == 1
    assert c.get("b", user_id="u2", state_version=1) is None
    assert c.get("a", user_id="u1", state_version=1) is not None


def test_disabled_cache():
    c = _cache(enabled=False)
    assert c.put("a", _resp(), user_id="u", state_version=1) is False
    assert c.get("a", user_id="u", state_version=1) is None
    assert c.stats().size == 0


def test_returned_copy_is_independent():
    c = _cache()
    c.put("a", _resp(), user_id="u", state_version=1)
    first = c.get("a", user_id="u", state_version=1)
    first.response.answer = "mutated"
    first.response.rag_trace.citations.append("x")  # type: ignore[arg-type]
    second = c.get("a", user_id="u", state_version=1)
    assert second.response.answer == "Answer [Source: X]"
    assert second.response.rag_trace.citations == []


def test_put_stores_independent_copy():
    c = _cache()
    r = _resp()
    c.put("a", r, user_id="u", state_version=1)
    r.answer = "changed"
    assert c.get("a", user_id="u", state_version=1).response.answer == "Answer [Source: X]"


def test_clear():
    c = _cache()
    c.put("a", _resp(), user_id="u", state_version=1)
    c.clear()
    assert c.stats().size == 0
    assert c.get("a", user_id="u", state_version=1) is None
