"""Tests for the query complexity router."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from backend.complexity import ComplexityRouter, heuristic_complexity
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import QueryComplexityLevel

S, C, U = (
    QueryComplexityLevel.SIMPLE,
    QueryComplexityLevel.COMPLEX,
    QueryComplexityLevel.UNSURE,
)

LABELLED = [
    # SIMPLE
    ("What is the salary cap?", S),
    ("When does lineup lock?", S),
    ("How many wicketkeepers am I allowed in my XI?", S),
    ("How many points does a six give my batter?", S),
    ("how much is a maiden over worth?", S),
    ("What contests are open right now?", S),
    ("Suggest a wicketkeeper under 9 credits", S),
    ("How many lineups can I enter in a Mega GPP?", S),
    ("Who is the top all-rounder available?", S),
    # COMPLEX
    ("Is paid fantasy cricket legal in the US, and is Florida one of the states where I can play?", C),
    ("Compare head to head versus mega contests and tell me which is better for a $10 entry", C),
    ("If I win a $10 head to head, calculate how much I get after fees and should I enter a Mega GPP instead?", C),
    ("Should I swap my captain after the toss, and why would that cost anything?", C),
    ("Explain why Ontario and Quebec are blocked, and what if I am in Texas?", C),
    ("Which is better, a cheap all-rounder from Australia or a wicketkeeper from India under 9 credits?", C),
    ("How does a direct hit run out score versus an assisted one, and how much would a bowler earn after fees?", C),
    (
        "I am in Washington state and the match got abandoned, so I want to know whether my refund lands in "
        "my wallet, whether I can withdraw it, what the minimum is, and how long KYC takes before that",
        C,
    ),
    # UNSURE
    ("What's the minimum I can cash out, and does PayPal charge a fee?", U),
    ("Should I pick a keeper under 9 credits?", U),
    ("What happens to the prize money if two people finish on exactly the same points?", U),
    ("How many overs have to be played for rain-affected matches to still count?", U),
]


def test_labelled_set_shape() -> None:
    assert len(LABELLED) >= 20
    for level, n in ((S, 8), (C, 8), (U, 1)):
        assert sum(1 for _, lv in LABELLED if lv is level) >= n


@pytest.mark.parametrize("query,expected", LABELLED)
def test_heuristic_matches_label(query: str, expected: QueryComplexityLevel) -> None:
    assert heuristic_complexity(query) is expected


class _FakeModel:
    def __init__(self, level: str | None = None, fail: bool = False) -> None:
        self.level, self.fail, self.calls = level, fail, 0

    def invoke(self, payload: Any) -> Any:  # pragma: no cover - structured only
        raise RuntimeError("unused")

    def with_structured_output(self, schema: Any):
        def _run(_payload: Any) -> Any:
            self.calls += 1
            if self.fail:
                raise RuntimeError("provider down")
            return schema(level=self.level, rationale="fake rationale")

        return RunnableLambda(_run)


def _factory(fake: _FakeModel) -> LLMFactory:
    spec = ProviderSpec(
        name="fake",
        display_label="fake",
        model_id="fake-1",
        fast_model_id="fake-1",
        env_var="FAKE_API_KEY",
        active=True,
        supported_models=["fake-1"],
        builder=lambda _m, _t, _r: fake,  # type: ignore[arg-type,return-value]
    )
    return LLMFactory(custom_providers=[spec])


UNSURE_Q = "Should I pick a keeper under 9 credits?"


def test_unsure_resolved_to_simple_by_llm() -> None:
    fake = _FakeModel("SIMPLE")
    d = ComplexityRouter(_factory(fake), enabled=True).classify(UNSURE_Q)
    assert (d.level, d.tier, d.source) == (S, "fast", "llm")
    assert d.rationale == "fake rationale"
    assert fake.calls == 1


def test_unsure_resolved_to_complex_by_llm() -> None:
    fake = _FakeModel("COMPLEX")
    d = ComplexityRouter(_factory(fake), enabled=True).classify(UNSURE_Q)
    assert (d.level, d.tier, d.source) == (C, "primary", "llm")


def test_provider_outage_falls_back_to_complex() -> None:
    fake = _FakeModel(fail=True)
    d = ComplexityRouter(_factory(fake), enabled=True).classify(UNSURE_Q)
    assert (d.level, d.tier, d.source) == (C, "primary", "fallback")
    assert fake.calls >= 1


def test_disabled_makes_no_llm_call() -> None:
    fake = _FakeModel("SIMPLE")
    d = ComplexityRouter(_factory(fake), enabled=False).classify("What is the salary cap?")
    assert (d.level, d.tier, d.source) == (C, "primary", "disabled")
    assert fake.calls == 0


def test_clear_heuristic_results_make_no_llm_call() -> None:
    fake = _FakeModel("SIMPLE")
    router = ComplexityRouter(_factory(fake), enabled=True)
    simple = router.classify("What is the salary cap?")
    complex_ = router.classify(LABELLED[9][0])
    assert (simple.level, simple.tier, simple.source) == (S, "fast", "heuristic")
    assert (complex_.level, complex_.tier, complex_.source) == (C, "primary", "heuristic")
    assert fake.calls == 0
