"""Tests for the ordered multi-provider LLM fallback chain."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.config import Settings
from backend.llm_factory import (
    AllProvidersFailedError,
    LLMFactory,
    ProviderSpec,
)
from backend.models import IntentClassification, IntentMode, IntentSubtype


class _FakeChatModel:
    """Minimal LangChain-compatible fake chat model supporting `.with_structured_output()`."""

    def __init__(
        self,
        text_fn=None,
        structured_fn=None,
    ) -> None:
        self._text_fn = text_fn
        self._structured_fn = structured_fn
        self.structured_schema_bound: type[BaseModel] | None = None

    def invoke(self, payload: Any) -> Any:
        if self._text_fn is None:
            return AIMessage(content="ok")
        return self._text_fn(payload)

    def with_structured_output(self, schema: type[BaseModel]):
        self.structured_schema_bound = schema

        def _run(payload: Any) -> Any:
            if self._structured_fn is None:
                raise RuntimeError("No structured handler configured")
            return self._structured_fn(payload, schema)

        return RunnableLambda(_run)


def _make_spec(name: str, model_id: str, fake_model: _FakeChatModel) -> ProviderSpec:
    return ProviderSpec(
        name=name,
        display_label=f"{name} ({model_id})",
        model_id=model_id,
        fast_model_id=model_id,
        env_var=f"{name.upper()}_API_KEY",
        active=True,
        supported_models=[model_id],
        builder=lambda _m, _t, _r, fm=fake_model: fm,  # type: ignore[return-value]
    )


def test_primary_429_falls_back_to_secondary_provider() -> None:
    def _rate_limit(_payload: Any) -> Any:
        raise RuntimeError("429 ResourceExhausted: Quota exceeded")

    primary = _FakeChatModel(text_fn=_rate_limit)
    secondary = _FakeChatModel(text_fn=lambda _: AIMessage(content="Grounded answer from fallback 1"))
    groq = _FakeChatModel(text_fn=lambda _: AIMessage(content="Should not be reached"))

    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", primary),
            _make_spec("gemini_secondary", "gemini-3.5-flash-lite", secondary),
            _make_spec("groq", "openai/gpt-oss-120b", groq),
        ]
    )

    result = factory.invoke_text(["hello"])
    assert result.output == "Grounded answer from fallback 1"
    assert result.provider_used == "gemini_secondary"
    assert result.model_used == "gemini-3.5-flash-lite"
    assert len(result.fallbacks_tried) == 1
    assert result.fallbacks_tried[0].provider == "gemini_primary"
    assert "429" in result.fallbacks_tried[0].error


def test_empty_and_blocked_responses_trigger_failover_to_groq_and_nvidia() -> None:
    empty_model = _FakeChatModel(text_fn=lambda _: AIMessage(content="   "))
    blocked_model = _FakeChatModel(
        text_fn=lambda _: AIMessage(
            content="blocked", response_metadata={"finish_reason": "SAFETY"}
        )
    )
    server_err_model = _FakeChatModel(
        text_fn=lambda _: (_ for _ in ()).throw(RuntimeError("503 Service Unavailable"))
    )
    nvidia_ok = _FakeChatModel(
        text_fn=lambda _: AIMessage(content="Answer from NVIDIA NIM fallback 3")
    )

    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", empty_model),
            _make_spec("gemini_secondary", "gemini-3.5-flash-lite", blocked_model),
            _make_spec("groq", "openai/gpt-oss-120b", server_err_model),
            _make_spec("nvidia_nim", "nvidia/nemotron-3.5-lightning-30b-a3b", nvidia_ok),
        ]
    )

    result = factory.invoke_text(["test question"])
    assert result.output == "Answer from NVIDIA NIM fallback 3"
    assert result.provider_used == "nvidia_nim"
    assert [f.provider for f in result.fallbacks_tried] == [
        "gemini_primary",
        "gemini_secondary",
        "groq",
    ]


def test_structured_output_bound_per_model_before_fallbacks() -> None:
    bad_primary = _FakeChatModel(
        structured_fn=lambda _p, _s: {"mode": "INVALID_ENUM_VALUE"}  # Fails Pydantic validation
    )
    good_groq = _FakeChatModel(
        structured_fn=lambda _p, _s: IntentClassification(
            mode=IntentMode.READ_ONLY_QA,
            intent_subtype=IntentSubtype.POLICY_RAG,
            rationale="Policy question about Texas withdrawals.",
        )
    )

    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", bad_primary),
            _make_spec("groq", "openai/gpt-oss-120b", good_groq),
        ]
    )

    res = factory.invoke_structured(["Can I withdraw in Texas?"], IntentClassification)
    assert bad_primary.structured_schema_bound is IntentClassification
    assert good_groq.structured_schema_bound is IntentClassification
    assert res.output.mode == IntentMode.READ_ONLY_QA
    assert res.provider_used == "groq"
    assert len(res.fallbacks_tried) == 1
    assert res.fallbacks_tried[0].provider == "gemini_primary"


def test_all_providers_failing_raises_typed_error_with_trace() -> None:
    f1 = _FakeChatModel(text_fn=lambda _: (_ for _ in ()).throw(TimeoutError("timeout")))
    f2 = _FakeChatModel(text_fn=lambda _: (_ for _ in ()).throw(RuntimeError("500")))

    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", f1),
            _make_spec("groq", "openai/gpt-oss-120b", f2),
        ]
    )

    with pytest.raises(AllProvidersFailedError) as exc_info:
        factory.invoke_text(["hello"])

    assert [f.provider for f in exc_info.value.fallbacks_tried] == [
        "gemini_primary",
        "groq",
    ]


def test_missing_api_keys_are_skipped_and_reported_in_health() -> None:
    settings = Settings(
        _env_file=None,
        GOOGLE_API_KEY="",
        GEMINI_API_KEY="",
        GROQ_API_KEY="gsk_dummy_test_key",
        NVIDIA_API_KEY="",
    )
    factory = LLMFactory(settings=settings)
    health = factory.get_health()
    assert health.status == "ready"
    assert health.active_count == 1
    assert health.primary_order == ["groq (openai/gpt-oss-120b)"]
    assert health.fast_order == ["groq (openai/gpt-oss-20b)"]
    active_names = [p.provider for p in health.providers if p.active]
    assert active_names == ["groq"]


def test_fast_tier_orders_flash_lite_and_fast_models_first() -> None:
    p1 = _FakeChatModel(text_fn=lambda _: AIMessage(content="from hydrogen"))
    p2 = _FakeChatModel(text_fn=lambda _: AIMessage(content="from flash-lite"))
    p3 = _FakeChatModel(text_fn=lambda _: AIMessage(content="from groq fast"))

    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", p1),
            _make_spec("gemini_secondary", "gemini-3.5-flash-lite", p2),
            _make_spec("groq", "openai/gpt-oss-120b", p3),
        ]
    )

    res = factory.invoke_text(["decompose query"], tier="fast")
    assert res.provider_used == "gemini_secondary"
    assert res.output == "from flash-lite"


def test_hung_provider_fails_over_within_timeout() -> None:
    import time

    def _hang(_payload: Any) -> Any:
        time.sleep(5)
        return AIMessage(content="too late")

    primary = _FakeChatModel(text_fn=_hang)
    secondary = _FakeChatModel(text_fn=lambda _: AIMessage(content="Secondary answer"))

    # Factory clamps timeout to >= 1.0s, so the wait limit is about 2.5s.
    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        settings=Settings(LLM_TIMEOUT_SECONDS=1.0),
        custom_providers=[
            _make_spec("gemini_primary", "gemini-4-hydrogen", primary),
            _make_spec("gemini_secondary", "gemini-3.5-flash-lite", secondary),
        ],
    )

    start = time.monotonic()
    result = factory.invoke_text(["hello"])
    elapsed = time.monotonic() - start

    assert result.output == "Secondary answer"
    assert result.provider_used == "gemini_secondary"
    assert [a.provider for a in result.fallbacks_tried] == ["gemini_primary"]
    assert elapsed < 4.0


def _all_keys_settings() -> Settings:
    return Settings(
        GOOGLE_API_KEY="dummy-g", GROQ_API_KEY="dummy-q", NVIDIA_API_KEY="dummy-n",
        _env_file=None,
    )


def test_provider_filter_excludes_gemini() -> None:
    factory = LLMFactory(
        settings=_all_keys_settings(), provider_names=["groq", "nvidia_nim"]
    )
    health = factory.get_health()
    assert [p.provider for p in health.providers] == ["groq", "nvidia_nim"]
    assert not any("gemini" in o for o in health.primary_order + health.fast_order)
    assert health.active_count == 2


def test_provider_filter_keeps_given_order() -> None:
    factory = LLMFactory(
        settings=_all_keys_settings(), provider_names=["nvidia_nim", "groq"]
    )
    health = factory.get_health()
    assert [p.provider for p in health.providers] == ["nvidia_nim", "groq"]
    assert [o.split(" ")[0] for o in health.primary_order] == ["nvidia_nim", "groq"]


def test_model_override_applies_to_filtered_providers() -> None:
    factory = LLMFactory(
        settings=_all_keys_settings(),
        provider_names=["groq", "nvidia_nim"],
        model_override="judge-model-x",
    )
    health = factory.get_health()
    assert all(p.model == "judge-model-x" for p in health.providers)
    assert all(p.fast_model == "judge-model-x" for p in health.providers)
