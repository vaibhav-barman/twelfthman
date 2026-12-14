"""Judge tests; fake providers only, no network."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from backend.config import Settings
from backend.llm_factory import LLMFactory, ProviderSpec
from evals.judge import Judge, load_prompt
from evals.schema import JudgeVerdict

METRICS = [
    "faithfulness",
    "answer_relevance",
    "context_precision_llm",
    "context_recall_llm",
]


class _FakeModel:
    def __init__(self, structured_fn=None) -> None:
        self._fn = structured_fn
        self.payloads: list[Any] = []

    def invoke(self, payload: Any) -> Any:  # pragma: no cover
        raise RuntimeError("unused")

    def with_structured_output(self, schema):
        def _run(payload: Any) -> Any:
            self.payloads.append(payload)
            if self._fn is None:
                raise RuntimeError("boom")
            return self._fn(payload, schema)

        return RunnableLambda(_run)


def _factory(name: str, model: _FakeModel) -> LLMFactory:
    spec = ProviderSpec(
        name=name,
        display_label=f"{name} (m1)",
        model_id="m1",
        fast_model_id="m1",
        env_var=f"{name.upper()}_API_KEY",
        active=True,
        supported_models=["m1"],
        builder=lambda _m, _t, _r, fm=model: fm,  # type: ignore[return-value]
    )
    return LLMFactory(custom_providers=[spec])


def _ok(_payload, schema):
    return schema(reasoning="looks fine", score=0.75)


def test_load_prompt_sections() -> None:
    version, templates = load_prompt("evals/prompts/judge_v1.md")
    assert version == "v1"
    assert set(templates) == set(METRICS)
    assert "{answer}" in templates["faithfulness"]
    assert "{reference}" in templates["context_recall_llm"]


def test_verdict_parsed_and_metadata_recorded() -> None:
    judge = Judge(_factory("groq", _FakeModel(_ok)))
    v = judge.judge("faithfulness", "Q?", ["c1", "c2"], "A.")
    assert isinstance(v, JudgeVerdict)
    assert v.score == 0.75 and 0 <= v.score <= 1
    assert v.metric == "faithfulness"
    assert v.prompt_version == "v1"
    assert v.judge_provider == "groq"
    assert v.judge_model == "m1"
    assert v.reasoning == "looks fine"


def test_prompt_includes_question_context_answer() -> None:
    model = _FakeModel(_ok)
    Judge(_factory("groq", model)).judge(
        "faithfulness", "WHATQ", ["CTXONE", "CTXTWO"], "THEANSWER"
    )
    text = " ".join(str(getattr(m, "content", m)) for m in model.payloads[0])
    for needle in ("WHATQ", "CTXONE", "CTXTWO", "THEANSWER"):
        assert needle in text


def test_out_of_range_score_yields_null() -> None:
    model = _FakeModel(lambda _p, schema: schema(reasoning="x", score=1.7))
    v = Judge(_factory("groq", model)).judge("answer_relevance", "Q", "C", "A")
    assert v.score is None


def test_all_providers_fail_returns_null_score() -> None:
    v = Judge(_factory("groq", _FakeModel(None))).judge("faithfulness", "Q", "C", "A")
    assert v.score is None
    assert v.reasoning
    assert v.prompt_version == "v1"


def test_judge_all_returns_four_metrics() -> None:
    verdicts = Judge(_factory("groq", _FakeModel(_ok))).judge_all(
        "Q", ["c"], "A", "ref"
    )
    assert [v.metric for v in verdicts] == METRICS


def test_refuses_gemini_factory() -> None:
    with pytest.raises(ValueError):
        Judge(_factory("gemini_primary", _FakeModel(_ok)))


def test_default_factory_has_no_gemini() -> None:
    settings = Settings(
        GOOGLE_API_KEY="dummy-g",
        GROQ_API_KEY="dummy-q",
        NVIDIA_API_KEY="dummy-n",
        _env_file=None,
    )
    judge = Judge(settings=settings)
    names = [p.provider for p in judge.factory.get_health().providers]
    assert names and not any(n.startswith("gemini") for n in names)
