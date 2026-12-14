"""Tests for the circuit breaker, retry/backoff and LLMFactory resilience integration."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ValidationError

from backend.config import Settings
from backend.llm_factory import AllProvidersFailedError, LLMFactory, ProviderSpec
from backend.main import create_app
from backend.models import BreakerState
from backend.resilience import CircuitBreaker, is_retryable_error, retry_call
from backend.telemetry import RequestCollector, _current


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ---------------------------------------------------------------- breaker


def test_breaker_opens_at_threshold_and_half_opens_after_cooldown() -> None:
    clock = FakeClock()
    b = CircuitBreaker("p", 3, 30.0, clock=clock)
    assert b.state is BreakerState.CLOSED and b.allow()
    b.record_failure()
    b.record_failure()
    assert b.state is BreakerState.CLOSED
    b.record_failure()
    assert b.state is BreakerState.OPEN
    assert b.consecutive_failures == 3
    assert not b.allow()
    clock.now += 29.9
    assert not b.allow()
    clock.now += 0.2
    assert b.state is BreakerState.HALF_OPEN


def test_half_open_allows_single_trial_then_success_closes() -> None:
    clock = FakeClock()
    b = CircuitBreaker("p", 1, 10.0, clock=clock)
    b.record_failure()
    clock.now += 10
    assert b.allow()
    assert not b.allow()  # trial in flight
    b.record_success()
    assert b.state is BreakerState.CLOSED
    assert b.consecutive_failures == 0
    assert b.allow() and b.allow()


def test_half_open_failure_reopens_and_restarts_cooldown() -> None:
    clock = FakeClock()
    b = CircuitBreaker("p", 2, 10.0, clock=clock)
    b.record_failure()
    b.record_failure()
    clock.now += 10
    assert b.allow()
    b.record_failure()
    assert b.state is BreakerState.OPEN
    clock.now += 9
    assert not b.allow()
    clock.now += 1.5
    assert b.allow()


def test_success_resets_consecutive_failures() -> None:
    b = CircuitBreaker("p", 3, 10.0, clock=FakeClock())
    b.record_failure()
    b.record_failure()
    b.record_success()
    assert b.consecutive_failures == 0
    b.record_failure()
    b.record_failure()
    assert b.state is BreakerState.CLOSED


# ------------------------------------------------------------------ retry


def test_backoff_delays_within_full_jitter_bounds() -> None:
    sleeps: list[float] = []
    rng_values = iter([1.0, 0.5, 0.25, 1.0])

    def fail() -> None:
        raise TimeoutError("t")

    with pytest.raises(TimeoutError):
        retry_call(
            fail,
            attempts=5,
            base_delay=0.5,
            max_delay=1.5,
            is_retryable=lambda e: True,
            sleep=sleeps.append,
            rng=lambda: next(rng_values),
        )
    # caps: min(1.5, 0.5*2**n) = 0.5, 1.0, 1.5, 1.5
    assert sleeps == [0.5, 0.5, 0.375, 1.5]


def test_retry_returns_on_eventual_success() -> None:
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("t")
        return "ok"

    sleeps: list[float] = []
    out = retry_call(
        flaky, attempts=3, base_delay=1, max_delay=4,
        is_retryable=lambda e: True, sleep=sleeps.append, rng=lambda: 1.0,
    )
    assert out == "ok" and calls["n"] == 3 and sleeps == [1.0, 2.0]


def test_non_retryable_error_called_once() -> None:
    calls = {"n": 0}

    def bad() -> None:
        calls["n"] += 1
        raise ValueError("nope")

    with pytest.raises(ValueError):
        retry_call(
            bad, attempts=4, base_delay=1, max_delay=4,
            is_retryable=lambda e: False, sleep=lambda s: pytest.fail("slept"),
        )
    assert calls["n"] == 1


class _Schema(BaseModel):
    x: int


def _validation_error() -> Exception:
    try:
        _Schema.model_validate({"x": "abc"})
    except ValidationError as exc:
        return exc
    raise AssertionError


class ResourceExhausted(Exception):
    pass


class _StatusErr(Exception):
    def __init__(self, msg: str, **attrs: Any) -> None:
        super().__init__(msg)
        for k, v in attrs.items():
            setattr(self, k, v)


class _Resp:
    status_code = 502


def _json_error() -> Exception:
    try:
        json.loads("{bad")
    except json.JSONDecodeError as exc:
        return exc
    raise AssertionError


@pytest.mark.parametrize(
    "exc,expected",
    [
        (RuntimeError("429 ResourceExhausted: Quota exceeded"), True),
        (ResourceExhausted("quota"), True),
        (RuntimeError("Rate limit reached"), True),
        (RuntimeError("503 Service Unavailable"), True),
        (RuntimeError("500"), True),
        (RuntimeError("Internal Server Error"), True),
        (TimeoutError("timeout"), True),
        (ConnectionError("reset"), True),
        (_StatusErr("x", status_code=429), True),
        (_StatusErr("x", status_code=503), True),
        (_StatusErr("x", code=500), True),
        (_StatusErr("x", response=_Resp()), True),
        (_StatusErr("bad request", status_code=400), False),
        (_StatusErr("unauthorized", status_code=401), False),
        (_StatusErr("nf 404", code=404), False),
        (_validation_error(), False),
        (_json_error(), False),
        (ValueError("Could not extract valid JSON object"), False),
        (RuntimeError("LLM returned empty content."), False),
        (RuntimeError("something odd"), False),
    ],
)
def test_retryable_classifier(exc: Exception, expected: bool) -> None:
    assert is_retryable_error(exc) is expected


def test_empty_blocked_error_not_retryable() -> None:
    from backend.llm_factory import EmptyOrBlockedResponseError

    assert not is_retryable_error(EmptyOrBlockedResponseError("LLM response blocked"))


# ---------------------------------------------------------------- factory


class _Fake:
    def __init__(self, fn) -> None:
        self.fn = fn
        self.calls = 0

    def invoke(self, payload: Any) -> Any:
        self.calls += 1
        return self.fn(payload)


def _spec(name: str, fake: _Fake) -> ProviderSpec:
    return ProviderSpec(
        name=name, display_label=name, model_id=f"{name}-m", fast_model_id=f"{name}-m",
        env_var="K", active=True, supported_models=[f"{name}-m"],
        builder=lambda _m, _t, _r, f=fake: f,  # type: ignore[return-value]
    )


def _raise(exc: Exception):
    def _f(_p: Any) -> Any:
        raise exc

    return _f


def _factory(fakes: dict[str, _Fake], clock=None, sleeps=None, **settings: Any) -> LLMFactory:
    return LLMFactory(
        settings=Settings(_env_file=None, **settings),
        custom_providers=[_spec(n, f) for n, f in fakes.items()],
        breaker_clock=clock,
        sleep_fn=(sleeps.append if sleeps is not None else (lambda s: None)),
    )


def test_non_retryable_error_called_once_then_fails_over() -> None:
    a = _Fake(_raise(RuntimeError("LLM returned empty content.")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    sleeps: list[float] = []
    f = _factory({"a": a, "b": b}, sleeps=sleeps)
    res = f.invoke_text(["hi"])
    assert res.output == "from b"
    assert a.calls == 1 and sleeps == []


def test_retryable_error_retried_to_attempt_count_then_fails_over() -> None:
    a = _Fake(_raise(RuntimeError("503 Service Unavailable")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    sleeps: list[float] = []
    f = _factory({"a": a, "b": b}, sleeps=sleeps, LLM_RETRY_ATTEMPTS=3)
    res = f.invoke_text(["hi"])
    assert a.calls == 3 and len(sleeps) == 2
    assert res.provider_used == "b"
    assert [x.provider for x in res.fallbacks_tried] == ["a"]
    assert "3 attempts" in res.fallbacks_tried[0].error
    assert f._breaker_for("a").consecutive_failures == 1  # once per hop


def test_open_provider_skipped_without_call() -> None:
    clock = FakeClock()
    a = _Fake(_raise(RuntimeError("503 unavailable")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    f = _factory(
        {"a": a, "b": b}, clock=clock, LLM_RETRY_ATTEMPTS=1, BREAKER_FAILURE_THRESHOLD=2
    )
    f.invoke_text(["1"])
    f.invoke_text(["2"])
    assert f._breaker_for("a").state is BreakerState.OPEN
    calls_before = a.calls

    collector = RequestCollector(endpoint="t")
    token = _current.set(collector)
    try:
        res = f.invoke_text(["3"])
    finally:
        _current.reset(token)
    assert a.calls == calls_before
    assert res.provider_used == "b"
    assert "circuit open" in res.fallbacks_tried[0].error
    # a skip is not an LLM call (it stays in fallbacks_tried only)
    assert [c.provider for c in collector.llm_calls if c.provider == "a"] == []


def test_half_open_trial_success_closes_breaker() -> None:
    clock = FakeClock()
    state = {"fail": True}

    def maybe(_p: Any) -> Any:
        if state["fail"]:
            raise RuntimeError("503")
        return AIMessage(content="recovered")

    a = _Fake(maybe)
    b = _Fake(lambda _p: AIMessage(content="from b"))
    f = _factory(
        {"a": a, "b": b}, clock=clock, LLM_RETRY_ATTEMPTS=1,
        BREAKER_FAILURE_THRESHOLD=1, BREAKER_COOLDOWN_SECONDS=30,
    )
    f.invoke_text(["x"])
    assert f._breaker_for("a").state is BreakerState.OPEN
    state["fail"] = False
    clock.now += 31
    res = f.invoke_text(["y"])
    assert res.provider_used == "a" and res.output == "recovered"
    assert f._breaker_for("a").state is BreakerState.CLOSED


def test_telemetry_records_one_call_per_attempt() -> None:
    a = _Fake(_raise(RuntimeError("429")))
    f = _factory({"a": a}, LLM_RETRY_ATTEMPTS=2)
    collector = RequestCollector(endpoint="t")
    token = _current.set(collector)
    try:
        with pytest.raises(AllProvidersFailedError):
            f.invoke_text(["x"])
    finally:
        _current.reset(token)
    assert len(collector.llm_calls) == 2
    assert all(not c.success for c in collector.llm_calls)


def test_hop_log_lines_are_valid_json(caplog: pytest.LogCaptureFixture) -> None:
    a = _Fake(_raise(RuntimeError("503")))
    b = _Fake(lambda _p: AIMessage(content="ok"))
    f = _factory({"a": a, "b": b}, LLM_RETRY_ATTEMPTS=2)
    with caplog.at_level(logging.INFO, logger="twelfthman.resilience"):
        f.invoke_text(["x"])
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "twelfthman.resilience"]
    assert [rec["outcome"] for rec in lines] == ["failure", "success"]
    assert lines[0]["provider"] == "a" and lines[0]["model"] == "a-m"
    assert lines[0]["attempts"] == 2 and lines[1]["attempts"] == 1
    assert set(lines[0]) == {"provider", "model", "outcome", "attempts", "breaker_state"}


def test_skipped_log_line(caplog: pytest.LogCaptureFixture) -> None:
    a = _Fake(_raise(RuntimeError("503")))
    b = _Fake(lambda _p: AIMessage(content="ok"))
    f = _factory({"a": a, "b": b}, LLM_RETRY_ATTEMPTS=1, BREAKER_FAILURE_THRESHOLD=1)
    f.invoke_text(["x"])
    with caplog.at_level(logging.INFO, logger="twelfthman.resilience"):
        f.invoke_text(["y"])
    first = json.loads([r for r in caplog.records if r.name == "twelfthman.resilience"][0].getMessage())
    assert first["outcome"] == "skipped" and first["attempts"] == 0
    assert first["breaker_state"] == "OPEN"


def test_health_endpoint_shows_breaker_fields() -> None:
    from backend.agent_graph import TwelfthmanAgentGraph  # noqa: F401
    from backend.fantasy_engine import FantasyEngine
    from backend.rag_pipeline import HybridRagPipeline

    a = _Fake(_raise(RuntimeError("503")))
    f = _factory({"gemini_primary": a}, LLM_RETRY_ATTEMPTS=1, BREAKER_FAILURE_THRESHOLD=1)
    with pytest.raises(AllProvidersFailedError):
        f.invoke_text(["x"])
    eng = FantasyEngine()
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng, rag_pipeline=HybridRagPipeline(llm_factory=f), llm_factory=f
    )
    client = TestClient(create_app(fantasy_engine=eng, llm_factory=f, agent_graph=graph))
    item = client.get("/api/v1/health/llm").json()["providers"][0]
    assert item["breaker_state"] == "OPEN"
    assert item["consecutive_failures"] == 1


# ------------------------------------------------ 429 policy (ws3 fix)


def test_classify_error_categories() -> None:
    from backend.resilience import ErrorClass, classify_error

    assert classify_error(RuntimeError("429 ResourceExhausted: quota")) is ErrorClass.RATE_LIMITED
    assert classify_error(_StatusErr("x", status_code=429)) is ErrorClass.RATE_LIMITED
    assert classify_error(RuntimeError("Too Many Requests")) is ErrorClass.RATE_LIMITED
    assert classify_error(RuntimeError("Rate limit reached")) is ErrorClass.RATE_LIMITED
    assert classify_error(ResourceExhausted("quota")) is ErrorClass.RATE_LIMITED
    assert classify_error(RuntimeError("503 Service Unavailable")) is ErrorClass.TRANSIENT
    assert classify_error(TimeoutError("t")) is ErrorClass.TRANSIENT
    assert classify_error(ConnectionError("r")) is ErrorClass.TRANSIENT
    assert classify_error(_validation_error()) is ErrorClass.PERMANENT
    assert classify_error(_StatusErr("bad", status_code=400)) is ErrorClass.PERMANENT


def test_429_on_primary_fails_over_immediately_without_retry_or_sleep() -> None:
    a = _Fake(_raise(RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    sleeps: list[float] = []
    f = _factory({"a": a, "b": b}, sleeps=sleeps, LLM_RETRY_ATTEMPTS=2)
    res = f.invoke_text(["hi"])
    assert a.calls == 1 and b.calls == 1 and sleeps == []
    assert res.provider_used == "b"
    assert f._breaker_for("a").consecutive_failures == 1


def test_503_on_primary_retried_once_then_fails_over() -> None:
    a = _Fake(_raise(RuntimeError("503 Service Unavailable")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    sleeps: list[float] = []
    f = _factory({"a": a, "b": b}, sleeps=sleeps, LLM_RETRY_ATTEMPTS=2)
    res = f.invoke_text(["hi"])
    assert a.calls == 2 and len(sleeps) == 1 and res.provider_used == "b"


def test_429_on_last_provider_is_retried() -> None:
    a = _Fake(_raise(RuntimeError("503 unavailable")))
    b = _Fake(_raise(RuntimeError("429 quota")))
    sleeps: list[float] = []
    f = _factory({"a": a, "b": b}, sleeps=sleeps, LLM_RETRY_ATTEMPTS=2)
    with pytest.raises(AllProvidersFailedError):
        f.invoke_text(["hi"])
    assert b.calls == 2 and len(sleeps) == 2  # one for a, one for b


def test_429_on_only_provider_is_retried() -> None:
    a = _Fake(_raise(RuntimeError("429 quota")))
    f = _factory({"a": a}, LLM_RETRY_ATTEMPTS=2)
    with pytest.raises(Exception):  # noqa: B017
        f.invoke_text(["hi"])
    assert a.calls == 2


def test_breaker_skip_not_recorded_as_llm_call() -> None:
    a = _Fake(_raise(RuntimeError("503 unavailable")))
    b = _Fake(lambda _p: AIMessage(content="from b"))
    f = _factory(
        {"a": a, "b": b}, clock=FakeClock(), LLM_RETRY_ATTEMPTS=1, BREAKER_FAILURE_THRESHOLD=1
    )
    f.invoke_text(["1"])
    collector = RequestCollector(endpoint="t")
    token = _current.set(collector)
    try:
        res = f.invoke_text(["2"])
    finally:
        _current.reset(token)
    assert "circuit open" in res.fallbacks_tried[0].error
    assert [c.provider for c in collector.llm_calls] == ["b"]
