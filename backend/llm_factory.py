"""Multi-provider LLM factory with Gemini-first ordered fallback chain.

Provider precedence (NO OpenAI provider):
  1. PRIMARY:    Gemini "Hydrogen" (langchain-google-genai)
  2. FALLBACK 1: Gemini 3.5 Flash Lite (langchain-google-genai)
  3. FALLBACK 2: Groq (langchain-groq)
  4. FALLBACK 3: NVIDIA NIM (langchain-nvidia-ai-endpoints)

Every call uses LangChain `.with_fallbacks()`, applies `.with_structured_output(...)`
to EACH model BEFORE chaining, fails over on 429/5xx/timeouts/empty/blocked/validation
errors, and records `provider_used`, `model_used`, and `fallbacks_tried`.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field, replace
from typing import Any, Generic, Literal, TypeVar

from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ValidationError

from backend.config import Settings, get_settings
from backend.models import (
    FallbackAttempt,
    LLMCallRecord,
    LlmHealthResponse,
    ProviderHealthItem,
)
from backend.redaction import redact_secrets
from backend.resilience import (
    CircuitBreaker,
    ErrorClass,
    classify_error,
    retry_call,
)
from backend.telemetry import estimate_cost, record_llm_call

# Shared pool so a timed-out (hung) call never blocks failover; the abandoned
# worker thread finishes in the background.
_LLM_EXECUTOR = ThreadPoolExecutor(max_workers=16, thread_name_prefix="tm-llm")

logger = logging.getLogger("twelfthman.llm_factory")
resilience_logger = logging.getLogger("twelfthman.resilience")

T = TypeVar("T")

SUPPORTED_GEMINI_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

SUPPORTED_GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]

SUPPORTED_NVIDIA_MODELS = [
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3-ultra-550b-a55b",
    "deepseek-ai/deepseek-v4.1-flash",
    "moonshotai/kimi-k3.1-pro",
    "z-ai/glm-5.3-flash",
]

BLOCKED_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "PROHIBITED_CONTENT",
    "BLOCKLIST",
    "SPII",
    "CONTENT_FILTER",
}


class EmptyOrBlockedResponseError(RuntimeError):
    """Raised when an LLM returns an empty string or safety-blocked response."""


class ProviderHungError(TimeoutError):
    """Executor-level timeout: the call hung. Not retried (would double the wait)."""


class CircuitOpenError(RuntimeError):
    """Raised when a provider is skipped because its circuit breaker is open."""


_ERROR_LABELS = {
    ErrorClass.RATE_LIMITED: "rate limited (429)",
    ErrorClass.TRANSIENT: "server error or timeout",
    ErrorClass.PERMANENT: "request rejected by provider",
}


def public_error(exc: BaseException) -> str:
    """Client-safe description of a provider failure: exception type plus a category.

    Raw provider messages can carry request URLs (some SDKs put `?key=` there), quota or
    account details, so they stay in server logs (redacted) and never reach API clients.
    """
    if isinstance(exc, ProviderHungError):
        label = "timeout"
    elif isinstance(exc, CircuitOpenError):
        label = "circuit open, provider skipped"
    elif isinstance(exc, (EmptyOrBlockedResponseError, ValidationError)):
        label = "empty, blocked or invalid response"
    else:
        label = _ERROR_LABELS[classify_error(exc)]
    return f"{type(exc).__name__}: {label}"


def log_error(exc: BaseException) -> str:
    """Server-log description: the provider message, truncated and with credentials masked."""
    return redact_secrets(f"{type(exc).__name__}: {str(exc)[:220]}")


class AllProvidersFailedError(RuntimeError):
    """Raised when every configured LLM provider in the fallback chain fails."""

    def __init__(
        self,
        message: str,
        fallbacks_tried: list[FallbackAttempt] | None = None,
    ) -> None:
        super().__init__(message)
        self.fallbacks_tried = fallbacks_tried or []


@dataclass
class ProviderSpec:
    """Declarative specification for one provider slot in the fallback chain."""

    name: str
    display_label: str
    model_id: str
    fast_model_id: str
    env_var: str
    active: bool
    supported_models: list[str]
    builder: Callable[[str, float, int], Runnable] | None = None


@dataclass
class LLMInvocationResult(Generic[T]):
    """Value plus provider telemetry returned from every LLM call."""

    output: T
    provider_used: str
    model_used: str
    fallbacks_tried: list[FallbackAttempt] = field(default_factory=list)


def _extract_text_and_validate(response: Any) -> str:
    """Validate an unstructured LLM response is neither blocked nor empty."""
    if response is None:
        raise EmptyOrBlockedResponseError("LLM returned None.")

    if isinstance(response, BaseMessage):
        meta = getattr(response, "response_metadata", {}) or {}
        finish_reason = str(
            meta.get("finish_reason")
            or meta.get("prompt_feedback", {}).get("block_reason")
            or ""
        ).upper()
        if finish_reason in BLOCKED_FINISH_REASONS:
            raise EmptyOrBlockedResponseError(
                f"LLM response blocked (finish_reason={finish_reason})."
            )
        content = response.content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict) and block.get("text"):
                    parts.append(str(block["text"]))
            text = "\n".join(parts).strip()
        else:
            text = str(content or "").strip()
    elif isinstance(response, str):
        text = response.strip()
    else:
        text = str(response).strip()

    if not text:
        raise EmptyOrBlockedResponseError("LLM returned empty content.")
    return text


def _usage_tokens(message: Any) -> tuple[int, int]:
    """Read (input_tokens, output_tokens) from an AIMessage's usage_metadata."""
    usage = getattr(message, "usage_metadata", None)
    if not isinstance(usage, dict):
        return 0, 0
    try:
        return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return 0, 0


def _validate_structured(response: Any, schema: type[BaseModel]) -> BaseModel:
    """Strictly verify structured output conforms to the Pydantic schema."""
    if response is None:
        raise EmptyOrBlockedResponseError(
            f"Structured call returned None for schema {schema.__name__}."
        )
    if isinstance(response, schema):
        return response
    if isinstance(response, dict):
        return schema.model_validate(response)
    if isinstance(response, BaseModel):
        return schema.model_validate(response.model_dump())
    raise ValidationError.from_exception_data(
        schema.__name__,
        [
            {
                "type": "model_type",
                "loc": (),
                "input": response,
                "ctx": {"class_name": schema.__name__},
            }
        ],
    )


def _build_google_model(
    api_key: str, model_id: str, timeout: float, max_retries: int
) -> Runnable:
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=model_id,
        google_api_key=api_key,
        timeout=timeout,
        max_retries=min(max_retries, 1),
        temperature=0.1,
    )


def _build_groq_model(
    api_key: str, model_id: str, timeout: float, max_retries: int
) -> Runnable:
    from langchain_groq import ChatGroq

    return ChatGroq(  # type: ignore[call-arg]
        model_name=model_id,
        groq_api_key=api_key,
        request_timeout=timeout,
        max_retries=min(max_retries, 1),
        temperature=0.1,
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract the first valid JSON object from an LLM text response."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"Could not extract valid JSON object from response: {raw_text[:200]}")


def _build_nvidia_model(
    api_key: str, model_id: str, timeout: float, max_retries: int
) -> Runnable:
    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    _ = (timeout, max_retries)  # ChatNVIDIA's timeout only governs 202 polling; the shared executor enforces the request timeout  # noqa: E501

    class _NvidiaStructuredCompatibleChat(ChatNVIDIA):
        """ChatNVIDIA subclass supporting modern NIM reasoning models without legacy guided_json."""

        def with_structured_output(  # type: ignore[override]
            self,
            schema: type[BaseModel],
            **kwargs: Any,
        ) -> Runnable:
            include_raw = bool(kwargs.get("include_raw", False))
            json_schema = json.dumps(schema.model_json_schema())
            instruction = SystemMessage(
                content=(
                    "You MUST return ONLY a single valid JSON object conforming strictly "
                    f"to this JSON schema (no markdown fences, no commentary): {json_schema}"
                )
            )

            def _run(payload: Any) -> Any:
                msgs = list(payload) if isinstance(payload, list) else [payload]
                response = self.invoke([instruction, *msgs])
                if not include_raw:
                    text = _extract_text_and_validate(response)
                    data = _extract_json_object(text)
                    return schema.model_validate(data)
                try:
                    text = _extract_text_and_validate(response)
                    parsed = schema.model_validate(_extract_json_object(text))
                    return {"raw": response, "parsed": parsed, "parsing_error": None}
                except Exception as exc:  # surfaced by the factory, which fails over
                    return {"raw": response, "parsed": None, "parsing_error": exc}

            return RunnableLambda(_run)

    return _NvidiaStructuredCompatibleChat(  # type: ignore[call-arg]
        model=model_id,
        api_key=api_key,
        temperature=0.1,
        max_completion_tokens=2048,
    )


class LLMFactory:
    """Constructs and executes ordered multi-provider LangChain fallback chains."""

    def __init__(
        self,
        settings: Settings | None = None,
        custom_providers: list[ProviderSpec] | None = None,
        provider_names: list[str] | None = None,
        model_override: str | None = None,
        breaker_clock: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], Any] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._breaker_clock = breaker_clock or time.monotonic
        self._sleep_fn = sleep_fn or time.sleep
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breakers_lock = threading.Lock()
        self._timeout = max(1.0, float(self._settings.llm_timeout_seconds))
        self._max_retries = max(0, min(1, int(self._settings.llm_max_retries)))
        self._model_cache: dict[tuple[str, str], Runnable] = {}

        if custom_providers is not None:
            self._providers = custom_providers
        else:
            self._providers = self._discover_providers()

        if provider_names is not None:
            by_name = {p.name: p for p in self._providers}
            self._providers = [by_name[n] for n in provider_names if n in by_name]
        if model_override:
            self._providers = [
                replace(p, model_id=model_override, fast_model_id=model_override)
                for p in self._providers
            ]

        self._log_startup_status()

    def _breaker_for(self, provider_name: str) -> CircuitBreaker:
        with self._breakers_lock:
            breaker = self._breakers.get(provider_name)
            if breaker is None:
                breaker = CircuitBreaker(
                    provider_name,
                    failure_threshold=self._settings.breaker_failure_threshold,
                    cooldown_seconds=self._settings.breaker_cooldown_seconds,
                    clock=self._breaker_clock,
                )
                self._breakers[provider_name] = breaker
            return breaker

    def _log_hop(
        self,
        provider: str,
        model: str,
        outcome: str,
        attempts: int,
        breaker: CircuitBreaker,
    ) -> None:
        resilience_logger.info(
            json.dumps(
                {
                    "provider": provider,
                    "model": model,
                    "outcome": outcome,
                    "attempts": attempts,
                    "breaker_state": breaker.state.value,
                }
            )
        )

    def _discover_providers(self) -> list[ProviderSpec]:
        s = self._settings
        google_key = s.resolved_google_api_key
        groq_key = s.resolved_groq_api_key
        nvidia_key = s.resolved_nvidia_api_key

        return [
            ProviderSpec(
                name="gemini_primary",
                display_label=f"Gemini Primary ({s.gemini_primary_model})",
                model_id=s.gemini_primary_model,
                fast_model_id=s.gemini_primary_model,
                env_var="GOOGLE_API_KEY / GEMINI_API_KEY",
                active=bool(google_key),
                supported_models=SUPPORTED_GEMINI_MODELS,
                builder=(
                    (lambda m, t, r, k=google_key: _build_google_model(k, m, t, r))  # type: ignore[misc]
                    if google_key
                    else None
                ),
            ),
            ProviderSpec(
                name="gemini_secondary",
                display_label=f"Gemini Flash-Lite ({s.gemini_secondary_model})",
                model_id=s.gemini_secondary_model,
                fast_model_id=s.gemini_secondary_model,
                env_var="GOOGLE_API_KEY / GEMINI_API_KEY",
                active=bool(google_key),
                supported_models=SUPPORTED_GEMINI_MODELS,
                builder=(
                    (lambda m, t, r, k=google_key: _build_google_model(k, m, t, r))  # type: ignore[misc]
                    if google_key
                    else None
                ),
            ),
            ProviderSpec(
                name="groq",
                display_label=f"Groq ({s.groq_model})",
                model_id=s.groq_model,
                fast_model_id=s.groq_fast_model,
                env_var="GROQ_API_KEY",
                active=bool(groq_key),
                supported_models=SUPPORTED_GROQ_MODELS,
                builder=(
                    (lambda m, t, r, k=groq_key: _build_groq_model(k, m, t, r))  # type: ignore[misc]
                    if groq_key
                    else None
                ),
            ),
            ProviderSpec(
                name="nvidia_nim",
                display_label=f"NVIDIA NIM ({s.nvidia_model})",
                model_id=s.nvidia_model,
                fast_model_id=s.nvidia_fast_model,
                env_var="NVIDIA_API_KEY",
                active=bool(nvidia_key),
                supported_models=SUPPORTED_NVIDIA_MODELS,
                builder=(
                    (lambda m, t, r, k=nvidia_key: _build_nvidia_model(k, m, t, r))  # type: ignore[misc]
                    if nvidia_key
                    else None
                ),
            ),
        ]

    def _log_startup_status(self) -> None:
        active = [f"{p.name}:{p.model_id}" for p in self._providers if p.active]
        skipped = [p.name for p in self._providers if not p.active]
        logger.info(
            "TWELFTHMAN LLM fallback chain initialized | active=%s | skipped=%s | timeout=%.1fs | max_retries=%d",
            active or ["NONE"],
            skipped or ["NONE"],
            self._timeout,
            self._max_retries,
        )

    def _ordered_active_specs(
        self, tier: Literal["primary", "fast"]
    ) -> list[tuple[ProviderSpec, str]]:
        """Return active (ProviderSpec, chosen_model_id) pairs in priority order."""
        active = [p for p in self._providers if p.active and p.builder is not None]
        if tier == "primary":
            return [(p, p.model_id) for p in active]

        # Fast tier prioritizes cheap/low-latency models first (Flash-Lite -> Groq fast -> NIM fast -> Gemini Primary)
        fast_priority = ["gemini_secondary", "groq", "nvidia_nim", "gemini_primary"]
        by_name = {p.name: p for p in active}
        ordered: list[tuple[ProviderSpec, str]] = []
        for name in fast_priority:
            if name in by_name:
                spec = by_name[name]
                ordered.append((spec, spec.fast_model_id))
        # Preserve any custom/extra providers used in unit tests
        for spec in active:
            if spec.name not in fast_priority:
                ordered.append((spec, spec.fast_model_id))
        return ordered

    def get_health(self) -> LlmHealthResponse:
        primary_specs = self._ordered_active_specs("primary")
        fast_specs = self._ordered_active_specs("fast")
        items = [
            ProviderHealthItem(
                order=idx + 1,
                provider=spec.name,
                model=spec.model_id,
                fast_model=spec.fast_model_id,
                active=spec.active,
                env_var=spec.env_var,
                supported_models=spec.supported_models,
                breaker_state=self._breaker_for(spec.name).state,
                consecutive_failures=self._breaker_for(spec.name).consecutive_failures,
            )
            for idx, spec in enumerate(self._providers)
        ]
        return LlmHealthResponse(
            status="ready" if primary_specs else "degraded_no_llm",
            active_count=len(primary_specs),
            primary_order=[f"{s.name} ({m})" for s, m in primary_specs],
            fast_order=[f"{s.name} ({m})" for s, m in fast_specs],
            providers=items,
        )

    def _build_wrapped_chain(
        self,
        *,
        tier: Literal["primary", "fast"],
        schema: type[BaseModel] | None,
        call_state: dict[str, Any],
    ) -> Runnable:
        """Build a LangChain `.with_fallbacks()` chain with per-model structured output."""
        specs = self._ordered_active_specs(tier)
        if not specs:
            raise AllProvidersFailedError(
                "No LLM providers are configured with valid API keys.",
                fallbacks_tried=[],
            )

        wrapped_runnables: list[Runnable] = []

        for idx, (spec, chosen_model_id) in enumerate(specs):
            is_last = idx == len(specs) - 1
            assert spec.builder is not None
            cache_key = (spec.name, chosen_model_id)
            if cache_key not in self._model_cache:
                self._model_cache[cache_key] = spec.builder(
                    chosen_model_id, self._timeout, self._max_retries
                )
            base_model = self._model_cache[cache_key]

            # CRITICAL REQUIREMENT: Apply `.with_structured_output(schema)` to EACH
            # model BEFORE chaining with `.with_fallbacks(...)`.
            if schema is not None:
                # include_raw=True exposes the AIMessage (usage_metadata) for token
                # accounting; models that reject the kwarg fall back to plain parsing.
                try:
                    target_runnable = base_model.with_structured_output(  # type: ignore[attr-defined]
                        schema, include_raw=True
                    )
                    raw_mode = True
                except TypeError:
                    target_runnable = base_model.with_structured_output(schema)  # type: ignore[attr-defined]
                    raw_mode = False
            else:
                target_runnable = base_model
                raw_mode = False

            def _make_step(
                provider_name: str,
                model_name: str,
                runnable: Runnable,
                raw_mode: bool,
                is_last: bool,
            ) -> Runnable:
                def _attempt(payload: Any) -> Any:
                    started = time.perf_counter()
                    in_tok = out_tok = 0

                    def _record(success: bool, error: str | None) -> None:
                        record_llm_call(
                            LLMCallRecord(
                                provider=provider_name,
                                model=model_name,
                                tier=tier,
                                latency_ms=(time.perf_counter() - started) * 1000,
                                input_tokens=in_tok,
                                output_tokens=out_tok,
                                cost_usd=estimate_cost(model_name, in_tok, out_tok),
                                success=success,
                                error=error,
                            )
                        )

                    try:
                        # Copy the context so the call stays inside the current trace (LangSmith/LangChain
                        # parent runs live in contextvars, which worker threads do not inherit).
                        future = _LLM_EXECUTOR.submit(
                            contextvars.copy_context().run, runnable.invoke, payload
                        )
                        try:
                            raw = future.result(timeout=self._timeout + 1.5)
                        except FuturesTimeoutError as exc:
                            # Abandon the hung call (cancel is a no-op if running);
                            # do not wait for it so failover proceeds immediately.
                            future.cancel()
                            raise ProviderHungError(
                                f"Provider {provider_name} ({model_name}) timed out after {self._timeout}s"
                            ) from exc

                        message = raw
                        if raw_mode and isinstance(raw, dict) and "raw" in raw:
                            message = raw.get("raw")
                            in_tok, out_tok = _usage_tokens(message)
                            if raw.get("parsing_error") is not None:
                                raise raw["parsing_error"]
                            raw = raw.get("parsed")
                        elif schema is None:
                            in_tok, out_tok = _usage_tokens(raw)

                        if schema is not None:
                            validated = _validate_structured(raw, schema)
                        else:
                            validated = _extract_text_and_validate(raw)  # type: ignore[assignment]

                        call_state["provider_used"] = provider_name
                        call_state["model_used"] = model_name
                        _record(True, None)
                        return validated
                    except Exception as exc:
                        logger.warning(
                            "LLM attempt failed on %s (%s): %s",
                            provider_name,
                            model_name,
                            log_error(exc),
                        )
                        _record(False, log_error(exc))
                        raise

                def _invoke_with_guardrails(payload: Any) -> Any:
                    breaker = self._breaker_for(provider_name)
                    if not breaker.allow():
                        err = "CircuitOpen: circuit open, provider skipped"
                        # A skip never reaches the provider, so it is not an LLM call.
                        call_state["fallbacks_tried"].append(
                            FallbackAttempt(
                                provider=provider_name, model=model_name, error=err
                            )
                        )
                        self._log_hop(provider_name, model_name, "skipped", 0, breaker)
                        raise CircuitOpenError(
                            f"circuit open for provider {provider_name}"
                        )

                    s = self._settings
                    attempts_made = 0

                    def _should_retry(e: BaseException) -> bool:
                        if isinstance(e, ProviderHungError):
                            return False
                        cls = classify_error(e)
                        if cls is ErrorClass.RATE_LIMITED:
                            # Fail over at once if a later provider exists.
                            return is_last
                        return cls is ErrorClass.TRANSIENT

                    def _counted() -> Any:
                        nonlocal attempts_made
                        attempts_made += 1
                        return _attempt(payload)

                    try:
                        result = retry_call(
                            _counted,
                            attempts=s.llm_retry_attempts,
                            base_delay=s.llm_backoff_base_seconds,
                            max_delay=s.llm_backoff_max_seconds,
                            is_retryable=_should_retry,
                            sleep=self._sleep_fn,
                        )
                    except Exception as exc:
                        breaker.record_failure()
                        short_err = public_error(exc)
                        if attempts_made > 1:
                            short_err += f" (after {attempts_made} attempts)"
                        logger.warning(
                            "LLM failover triggered on %s (%s): %s",
                            provider_name,
                            model_name,
                            log_error(exc),
                        )
                        call_state["fallbacks_tried"].append(
                            FallbackAttempt(
                                provider=provider_name,
                                model=model_name,
                                error=short_err,
                            )
                        )
                        self._log_hop(
                            provider_name, model_name, "failure", attempts_made, breaker
                        )
                        raise
                    breaker.record_success()
                    self._log_hop(
                        provider_name, model_name, "success", attempts_made, breaker
                    )
                    return result

                return RunnableLambda(
                    _invoke_with_guardrails, name=f"provider:{provider_name}:{model_name}"
                )

            wrapped_runnables.append(
                _make_step(
                    spec.name, chosen_model_id, target_runnable, raw_mode, is_last
                )
            )

        primary = wrapped_runnables[0]
        if len(wrapped_runnables) == 1:
            return primary
        return primary.with_fallbacks(
            wrapped_runnables[1:], exceptions_to_handle=(Exception,)
        )

    def invoke_text(
        self,
        messages: list[Any],
        *,
        tier: Literal["primary", "fast"] = "primary",
    ) -> LLMInvocationResult[str]:
        """Invoke the ordered fallback chain for a validated plain-text response."""
        call_state: dict[str, Any] = {
            "provider_used": "",
            "model_used": "",
            "fallbacks_tried": [],
        }
        chain = self._build_wrapped_chain(
            tier=tier, schema=None, call_state=call_state
        )
        try:
            text: str = chain.invoke(messages)
        except Exception as exc:
            raise AllProvidersFailedError(
                f"All configured LLM providers failed: {log_error(exc)}",
                fallbacks_tried=call_state["fallbacks_tried"],
            ) from exc

        return LLMInvocationResult(
            output=text,
            provider_used=call_state["provider_used"],
            model_used=call_state["model_used"],
            fallbacks_tried=call_state["fallbacks_tried"],
        )

    def invoke_structured(
        self,
        messages: list[Any],
        schema: type[T],
        *,
        tier: Literal["primary", "fast"] = "primary",
    ) -> LLMInvocationResult[T]:
        """Invoke the ordered fallback chain with schema bound BEFORE `.with_fallbacks()`."""
        call_state: dict[str, Any] = {
            "provider_used": "",
            "model_used": "",
            "fallbacks_tried": [],
        }
        chain = self._build_wrapped_chain(
            tier=tier, schema=schema, call_state=call_state  # type: ignore[arg-type]
        )
        try:
            parsed: T = chain.invoke(messages)
        except Exception as exc:
            raise AllProvidersFailedError(
                f"All configured LLM providers failed structured output ({schema.__name__}): {exc}",
                fallbacks_tried=call_state["fallbacks_tried"],
            ) from exc

        return LLMInvocationResult(
            output=parsed,
            provider_used=call_state["provider_used"],
            model_used=call_state["model_used"],
            fallbacks_tried=call_state["fallbacks_tried"],
        )


# Module-level singleton factory
_factory_singleton: LLMFactory | None = None


def get_llm_factory() -> LLMFactory:
    global _factory_singleton
    if _factory_singleton is None:
        _factory_singleton = LLMFactory()
    return _factory_singleton


def reset_llm_factory() -> None:
    global _factory_singleton
    _factory_singleton = None
