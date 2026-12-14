"""Per-request telemetry, cost estimation and in-memory metrics aggregation."""

from __future__ import annotations

import json
import logging
import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.models import LLMCallRecord, MetricsResponse, RequestTelemetry

telemetry_logger = logging.getLogger("twelfthman.telemetry")

_pricing_cache: dict[str, dict[str, Any]] = {}
_pricing_lock = threading.Lock()


def load_pricing(path: str | Path | None = None) -> dict[str, Any]:
    """Load (and cache by path) the pricing table."""
    resolved = Path(path) if path is not None else get_settings().pricing_file
    key = str(resolved)
    with _pricing_lock:
        if key not in _pricing_cache:
            try:
                _pricing_cache[key] = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _pricing_cache[key] = {"models": {}}
        return _pricing_cache[key]


def estimate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    pricing_path: str | Path | None = None,
) -> float:
    """USD estimate for a call. Unknown model returns 0.0."""
    entry = (load_pricing(pricing_path).get("models") or {}).get(model)
    if not entry:
        return 0.0
    return (
        input_tokens * float(entry.get("input_per_1m", 0.0))
        + output_tokens * float(entry.get("output_per_1m", 0.0))
    ) / 1_000_000


@dataclass
class RequestCollector:
    endpoint: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    llm_calls: list[LLMCallRecord] = field(default_factory=list)
    cache_hit: bool = False
    complexity: str | None = None
    intent_mode: str | None = None


_current: ContextVar[RequestCollector | None] = ContextVar(
    "twelfthman_request_collector", default=None
)


def current_collector() -> RequestCollector | None:
    return _current.get()


def record_llm_call(rec: LLMCallRecord) -> None:
    collector = _current.get()
    if collector is not None:
        collector.llm_calls.append(rec)


def _percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return float(ordered[min(rank, len(ordered)) - 1])


class MetricsStore:
    """Thread-safe ring buffer of RequestTelemetry with aggregate snapshot."""

    def __init__(self, window: int | None = None) -> None:
        size = window if window is not None else get_settings().metrics_window
        self._window = max(1, int(size))
        self._items: deque[RequestTelemetry] = deque(maxlen=self._window)
        self._lock = threading.Lock()

    def record(self, t: RequestTelemetry) -> None:
        with self._lock:
            self._items.append(t)

    def snapshot(self) -> MetricsResponse:
        with self._lock:
            items = list(self._items)
        n = len(items)
        if n == 0:
            return MetricsResponse(window_size=self._window)
        hits = sum(1 for t in items if t.cache_hit)
        total_cost = sum(t.cost_usd for t in items)
        latencies = [t.latency_ms for t in items]
        model_mix: dict[str, int] = {}
        complexity_mix: dict[str, int] = {}
        calls = 0
        for t in items:
            calls += len(t.llm_calls)
            for c in t.llm_calls:
                if c.success:
                    model_mix[c.model] = model_mix.get(c.model, 0) + 1
            if t.complexity:
                complexity_mix[t.complexity] = complexity_mix.get(t.complexity, 0) + 1
        return MetricsResponse(
            window_size=self._window,
            requests=n,
            cache_hits=hits,
            cache_hit_rate=hits / n,
            latency_p50_ms=_percentile(latencies, 50),
            latency_p95_ms=_percentile(latencies, 95),
            avg_cost_per_query_usd=total_cost / n,
            total_cost_usd=total_cost,
            total_input_tokens=sum(t.input_tokens for t in items),
            total_output_tokens=sum(t.output_tokens for t in items),
            llm_calls=calls,
            failover_hops=sum(t.failover_hops for t in items),
            model_mix=model_mix,
            complexity_mix=complexity_mix,
        )


_store_singleton: MetricsStore | None = None
_store_lock = threading.Lock()


def get_metrics_store() -> MetricsStore:
    global _store_singleton
    with _store_lock:
        if _store_singleton is None:
            _store_singleton = MetricsStore()
        return _store_singleton


def reset_metrics_store() -> None:
    global _store_singleton
    with _store_lock:
        _store_singleton = None


@contextmanager
def request_scope(
    endpoint: str, store: MetricsStore | None = None
) -> Iterator[RequestCollector]:
    """Collect LLM calls for one request; record into `store` (default: the singleton)."""
    collector = RequestCollector(endpoint=endpoint)
    token = _current.set(collector)
    start = time.perf_counter()
    try:
        yield collector
    finally:
        latency_ms = (time.perf_counter() - start) * 1000
        _current.reset(token)
        calls = list(collector.llm_calls)
        telemetry = RequestTelemetry(
            request_id=collector.request_id,
            endpoint=endpoint,
            started_at=collector.started_at,
            latency_ms=latency_ms,
            llm_calls=calls,
            input_tokens=sum(c.input_tokens for c in calls),
            output_tokens=sum(c.output_tokens for c in calls),
            cost_usd=sum(c.cost_usd for c in calls),
            cache_hit=collector.cache_hit,
            complexity=collector.complexity,
            intent_mode=collector.intent_mode,
            failover_hops=sum(1 for c in calls if not c.success),
        )
        try:
            (store if store is not None else get_metrics_store()).record(telemetry)
            telemetry_logger.info(telemetry.model_dump_json())
        except Exception:  # telemetry must never break a request
            logging.getLogger("twelfthman.llm_factory").exception("telemetry failed")
