"""Resilience primitives: per-provider circuit breaker and retry with backoff."""

from __future__ import annotations

import random
import re
import threading
import time
from collections.abc import Callable
from enum import Enum
from typing import Any, TypeVar

from backend.models import BreakerState

T = TypeVar("T")


class CircuitBreaker:
    """CLOSED -> OPEN (after N consecutive failures) -> HALF_OPEN (after cooldown).

    HALF_OPEN lets exactly one trial call through until it resolves.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self._threshold = max(1, int(failure_threshold))
        self._cooldown = float(cooldown_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._trial_in_flight = False

    def _refresh(self) -> None:
        if (
            self._state is BreakerState.OPEN
            and self._clock() - self._opened_at >= self._cooldown
        ):
            self._state = BreakerState.HALF_OPEN
            self._trial_in_flight = False

    def allow(self) -> bool:
        with self._lock:
            self._refresh()
            if self._state is BreakerState.CLOSED:
                return True
            if self._state is BreakerState.HALF_OPEN and not self._trial_in_flight:
                self._trial_in_flight = True
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._trial_in_flight = False
            self._state = BreakerState.CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._refresh()
            self._failures += 1
            self._trial_in_flight = False
            if (
                self._state is BreakerState.HALF_OPEN
                or self._failures >= self._threshold
            ):
                self._state = BreakerState.OPEN
                self._opened_at = self._clock()

    @property
    def state(self) -> BreakerState:
        with self._lock:
            self._refresh()
            return self._state

    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._failures


def retry_call(
    fn: Callable[[], T],
    *,
    attempts: int,
    base_delay: float,
    max_delay: float,
    is_retryable: Callable[[BaseException], bool],
    sleep: Callable[[float], Any] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> T:
    """Call `fn` up to `attempts` times with full-jitter exponential backoff."""
    total = max(1, int(attempts))
    for n in range(total):
        try:
            return fn()
        except Exception as exc:
            if n == total - 1 or not is_retryable(exc):
                raise
            sleep(rng() * min(max_delay, base_delay * (2**n)))
    raise RuntimeError("unreachable")  # pragma: no cover


_RETRYABLE_NAMES = (
    "resourceexhausted",
    "ratelimit",
    "toomanyrequests",
    "serviceunavailable",
    "internalservererror",
    "badgateway",
    "gatewaytimeout",
    "timeout",
    "connectionerror",
    "connecterror",
    "apiconnection",
    "remoteprotocolerror",
)
_NON_RETRYABLE_NAMES = (
    "validationerror",
    "jsondecodeerror",
    "emptyorblocked",
    "outputparser",
)
_RETRYABLE_TEXT = (
    "429",
    "resourceexhausted",
    "resource exhausted",
    "rate limit",
    "ratelimit",
    "too many requests",
    "service unavailable",
    "internal server error",
    "bad gateway",
    "timed out",
    "timeout",
    "connection error",
    "connection reset",
    "connection refused",
)


def _http_status(exc: BaseException) -> int | None:
    candidates = [
        getattr(exc, "status_code", None),
        getattr(exc, "code", None),
        getattr(getattr(exc, "response", None), "status_code", None),
    ]
    for c in candidates:
        if isinstance(c, bool):
            continue
        if isinstance(c, int) and 100 <= c <= 599:
            return c
    return None


def is_retryable_error(exc: BaseException) -> bool:
    """True for rate limits, 5xx, timeouts and connection errors only."""
    names = [c.__name__.lower() for c in type(exc).__mro__]
    if any(n in name for name in names for n in _NON_RETRYABLE_NAMES):
        return False
    if isinstance(exc, ValueError):  # parse / validation style errors
        return False
    status = _http_status(exc)
    if status is not None:
        return status == 429 or status >= 500
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if any(n in name for name in names for n in _RETRYABLE_NAMES):
        return True
    text = str(exc).lower()
    return any(t in text for t in _RETRYABLE_TEXT) or bool(re.search(r"\b5\d\d\b", text))


class ErrorClass(str, Enum):
    RATE_LIMITED = "rate_limited"
    TRANSIENT = "transient"
    PERMANENT = "permanent"


_RATE_LIMIT_NAMES = ("resourceexhausted", "ratelimit", "toomanyrequests")
_RATE_LIMIT_TEXT = (
    "429",
    "resourceexhausted",
    "resource exhausted",
    "resource_exhausted",
    "rate limit",
    "ratelimit",
    "too many requests",
    "quota",
)


def classify_error(exc: BaseException) -> ErrorClass:
    """RATE_LIMITED (429/quota), TRANSIENT (5xx/timeout/connection) or PERMANENT."""
    names = [c.__name__.lower() for c in type(exc).__mro__]
    if any(n in name for name in names for n in _NON_RETRYABLE_NAMES):
        return ErrorClass.PERMANENT
    if isinstance(exc, ValueError):
        return ErrorClass.PERMANENT
    status = _http_status(exc)
    if status is not None:
        if status == 429:
            return ErrorClass.RATE_LIMITED
        return ErrorClass.TRANSIENT if status >= 500 else ErrorClass.PERMANENT
    if any(n in name for name in names for n in _RATE_LIMIT_NAMES):
        return ErrorClass.RATE_LIMITED
    text = str(exc).lower()
    if any(t in text for t in _RATE_LIMIT_TEXT):
        return ErrorClass.RATE_LIMITED
    return ErrorClass.TRANSIENT if is_retryable_error(exc) else ErrorClass.PERMANENT
