"""Tests for per-request telemetry and metrics aggregation."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend import telemetry
from backend.config import Settings
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import LLMCallRecord, RequestTelemetry
from backend.telemetry import (
    MetricsStore,
    current_collector,
    estimate_cost,
    record_llm_call,
    request_scope,
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    pricing = tmp_path / "pricing.json"
    pricing.write_text(
        json.dumps(
            {
                "models": {
                    "m-a": {"input_per_1m": 1.0, "output_per_1m": 2.0},
                    "m-b": {"input_per_1m": 10.0, "output_per_1m": 20.0},
                }
            }
        )
    )
    monkeypatch.setattr(
        telemetry, "get_settings", lambda: SimpleNamespace(pricing_file=pricing, metrics_window=500)
    )
    telemetry.reset_metrics_store()
    yield
    telemetry.reset_metrics_store()


class _Out(BaseModel):
    answer: str


class _Fake:
    def __init__(self, fail=False, usage=(100, 50), structured_raw=True):
        self.fail = fail
        self.usage = {"input_tokens": usage[0], "output_tokens": usage[1], "total_tokens": sum(usage)}
        self.structured_raw = structured_raw

    def _msg(self) -> AIMessage:
        return AIMessage(content="hello", usage_metadata=self.usage)

    def invoke(self, payload: Any) -> Any:
        if self.fail:
            raise RuntimeError("boom 503")
        return self._msg()

    def with_structured_output(self, schema, include_raw: bool = False):
        def _run(_p: Any) -> Any:
            if self.fail:
                raise RuntimeError("boom 503")
            parsed = schema(answer="x")
            if include_raw:
                return {"raw": self._msg(), "parsed": parsed, "parsing_error": None}
            return parsed

        return RunnableLambda(_run)


def _spec(name: str, model: str, fake: Any) -> ProviderSpec:
    return ProviderSpec(
        name=name, display_label=name, model_id=model, fast_model_id=model,
        env_var="X", active=True, supported_models=[model],
        builder=lambda _m, _t, _r, f=fake: f,
    )


def _tel(latency: float, cache_hit=False, complexity=None, calls=None, cost=0.0) -> RequestTelemetry:
    calls = calls or []
    return RequestTelemetry(
        request_id="r", endpoint="/x", started_at=datetime.now(timezone.utc),
        latency_ms=latency, llm_calls=calls, cache_hit=cache_hit,
        complexity=complexity, cost_usd=cost,
        failover_hops=sum(1 for c in calls if not c.success),
    )


def _call(model: str, ok=True) -> LLMCallRecord:
    return LLMCallRecord(provider="p", model=model, tier="primary", latency_ms=1, success=ok)


def test_estimate_cost_and_unknown_model():
    assert estimate_cost("m-a", 1_000_000, 500_000) == pytest.approx(2.0)
    assert estimate_cost("nope", 1000, 1000) == 0.0


def test_record_outside_scope_is_noop():
    assert current_collector() is None
    record_llm_call(_call("m-a"))
    assert current_collector() is None
    assert telemetry.get_metrics_store().snapshot().requests == 0


def test_text_call_tokens_and_cost():
    factory = LLMFactory(custom_providers=[_spec("a", "m-a", _Fake(usage=(1000, 500)))])
    with request_scope("/t") as col:
        factory.invoke_text(["hi"])
    assert len(col.llm_calls) == 1
    rec = col.llm_calls[0]
    assert (rec.input_tokens, rec.output_tokens, rec.success) == (1000, 500, True)
    assert rec.cost_usd == pytest.approx((1000 * 1.0 + 500 * 2.0) / 1e6)
    snap = telemetry.get_metrics_store().snapshot()
    assert snap.total_input_tokens == 1000 and snap.model_mix == {"m-a": 1}


def test_structured_call_counts_tokens():
    factory = LLMFactory(custom_providers=[_spec("a", "m-a", _Fake(usage=(200, 30)))])
    with request_scope("/t") as col:
        res = factory.invoke_structured(["hi"], _Out)
    assert res.output.answer == "x"
    assert (col.llm_calls[0].input_tokens, col.llm_calls[0].output_tokens) == (200, 30)


def test_structured_parsing_error_still_fails_over():
    class _BadParse(_Fake):
        def with_structured_output(self, schema, include_raw=False):
            return RunnableLambda(
                lambda _p: {"raw": self._msg(), "parsed": None, "parsing_error": ValueError("bad")}
            )

    factory = LLMFactory(
        custom_providers=[_spec("a", "m-a", _BadParse()), _spec("b", "m-b", _Fake())]
    )
    with request_scope("/t") as col:
        res = factory.invoke_structured(["hi"], _Out)
    assert res.provider_used == "b"
    assert [c.success for c in col.llm_calls] == [False, True]
    assert col.llm_calls[0].input_tokens == 100


def test_models_without_include_raw_fall_back_to_zero_tokens():
    class _Legacy:
        def with_structured_output(self, schema):
            return RunnableLambda(lambda _p: schema(answer="y"))

    factory = LLMFactory(custom_providers=[_spec("a", "m-a", _Legacy())])
    with request_scope("/t") as col:
        res = factory.invoke_structured(["hi"], _Out)
    assert res.output.answer == "y"
    assert col.llm_calls[0].input_tokens == 0 and col.llm_calls[0].success


def test_failed_hop_recorded_and_failover_hops():
    factory = LLMFactory(
        settings=Settings(_env_file=None, LLM_RETRY_ATTEMPTS=1),  # one record per hop
        custom_providers=[_spec("a", "m-a", _Fake(fail=True)), _spec("b", "m-b", _Fake())],
        sleep_fn=lambda _s: None,
    )
    with request_scope("/t") as col:
        factory.invoke_text(["hi"])
    assert [(c.model, c.success) for c in col.llm_calls] == [("m-a", False), ("m-b", True)]
    assert col.llm_calls[0].error and "boom" in col.llm_calls[0].error
    snap = telemetry.get_metrics_store().snapshot()
    assert snap.failover_hops == 1
    assert snap.model_mix == {"m-b": 1}


def test_aggregates_over_known_sample():
    store = MetricsStore(window=100)
    for i in range(1, 11):
        store.record(
            _tel(i * 10, cache_hit=i <= 3, complexity="SIMPLE" if i % 2 else "COMPLEX",
                 calls=[_call("m-a")], cost=0.5)
        )
    s = store.snapshot()
    assert s.requests == 10 and s.cache_hits == 3
    assert s.cache_hit_rate == pytest.approx(0.3)
    assert s.latency_p50_ms == 50 and s.latency_p95_ms == 100
    assert s.avg_cost_per_query_usd == pytest.approx(0.5)
    assert s.total_cost_usd == pytest.approx(5.0)
    assert s.model_mix == {"m-a": 10} and s.llm_calls == 10
    assert s.complexity_mix == {"SIMPLE": 5, "COMPLEX": 5}


def test_empty_store_returns_zeros():
    s = MetricsStore(window=5).snapshot()
    assert s.requests == 0 and s.latency_p95_ms == 0.0 and s.cache_hit_rate == 0.0


def test_ring_buffer_drops_oldest():
    store = MetricsStore(window=3)
    for i in range(1, 6):
        store.record(_tel(float(i)))
    s = store.snapshot()
    assert s.requests == 3 and s.window_size == 3
    assert s.latency_p50_ms == 4  # entries 3,4,5


def test_json_log_line_emitted(caplog):
    with caplog.at_level(logging.INFO, logger="twelfthman.telemetry"):
        with request_scope("/api/v1/chat") as col:
            col.cache_hit = True
            col.complexity = "SIMPLE"
    lines = [r for r in caplog.records if r.name == "twelfthman.telemetry"]
    assert len(lines) == 1
    data = json.loads(lines[0].getMessage())
    assert data["endpoint"] == "/api/v1/chat" and data["cache_hit"] is True
    assert len(data["request_id"]) == 32


def test_scope_that_raises_still_records():
    with pytest.raises(ValueError):
        with request_scope("/boom") as col:
            col.llm_calls.append(_call("m-a", ok=False))
            raise ValueError("x")
    assert current_collector() is None
    s = telemetry.get_metrics_store().snapshot()
    assert s.requests == 1 and s.failover_hops == 1
