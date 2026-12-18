"""LangSmith tracing for the agent graph, RAG retrieval, LLM calls and the fallback chain.

Off unless LANGSMITH_TRACING is true AND LANGSMITH_API_KEY is set, so the app, the tests
and the offline evals in CI run without it. When on, every input, output and metadata
payload goes through `redact_value` before upload: API keys, JWTs, approval tokens and
Authorization headers never reach LangSmith.

Each chat turn is one root run ("chat_turn") tagged with the route, the provider and model
that answered, the semantic cache result and whether the age rule blocked it. The demo
user id is metadata only.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import langsmith as ls
from langsmith import Client
from langsmith.utils import tracing_is_enabled

from backend.config import Settings, get_settings
from backend.redaction import redact_value

logger = logging.getLogger("twelfthman.observability")

_ENV_SWITCHES = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2")
# Booking blocked by the age rule: under the minimum, or no date of birth to check.
AGE_RULE_CODES = frozenset({"UNDERAGE", "AGE_UNVERIFIED"})


def scrub(payload: dict[str, Any] | None) -> dict[str, Any]:
    """hide_inputs / hide_outputs / hide_metadata hook: redact credentials recursively."""
    if not payload:
        return {}
    cleaned = redact_value(payload)
    return cleaned if isinstance(cleaned, dict) else {}


def tracing_configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    key = s.langsmith_api_key.get_secret_value().strip() if s.langsmith_api_key else ""
    return bool(s.langsmith_tracing and key)


def build_client(settings: Settings | None = None, **overrides: Any) -> Client:
    """A LangSmith client that redacts everything it uploads."""
    s = settings or get_settings()
    kwargs: dict[str, Any] = {
        "api_key": s.langsmith_api_key.get_secret_value() if s.langsmith_api_key else None,
        "api_url": s.langsmith_endpoint or None,
        # The anonymizer runs on the JSON form of inputs and outputs, so LangChain message
        # objects are plain dicts by then and their text is scrubbed too.
        "anonymizer": scrub,
        "hide_metadata": scrub,
        "tracing_sampling_rate": s.langsmith_tracing_sampling_rate,
    }
    kwargs.update(overrides)
    return Client(**kwargs)


def configure_tracing(settings: Settings | None = None, client: Client | None = None) -> bool:
    """Turn tracing on (with the redacting client) or firmly off. Returns the state.

    LangChain also traces on its own when LANGSMITH_TRACING=true is in the environment
    (backend.config loads .env into it). The global switch set here wins over the
    environment, so a missing key always means no tracing.
    """
    s = settings or get_settings()
    enabled = tracing_configured(s)
    for name in _ENV_SWITCHES:
        os.environ[name] = "true" if enabled else "false"
    if not enabled:
        ls.configure(enabled=False, client=None)
        return False
    ls.configure(
        enabled=True,
        client=client or build_client(s),
        project_name=s.langsmith_project,
        tags=[f"env:{s.app_env}"],
    )
    logger.info(
        "LangSmith tracing on: project=%s sampling=%s",
        s.langsmith_project,
        s.langsmith_tracing_sampling_rate,
    )
    return True


def turn_tags(
    *,
    mode: str,
    provider: str,
    model: str,
    cache_hit: bool,
    compliance_block: str | None,
) -> list[str]:
    route = "action" if mode == "ACTION_PROPOSAL" else "qa"
    age_blocked = compliance_block in AGE_RULE_CODES
    return [
        f"route:{route}",
        f"provider:{provider}",
        f"model:{model}",
        f"cache:{'hit' if cache_hit else 'miss'}",
        f"age_blocked:{'true' if age_blocked else 'false'}",
    ]


class ChatTurn:
    """Handle for the current chat turn's root run (a no-op when tracing is off)."""

    def __init__(self, run: Any | None) -> None:
        self._run = run

    def finish(self, response: Any, compliance_block: str | None = None) -> None:
        if self._run is None:
            return
        trace = response.rag_trace
        mode = getattr(response.mode, "value", str(response.mode))
        self._run.add_tags(
            turn_tags(
                mode=mode,
                provider=trace.provider_used,
                model=trace.model_used,
                cache_hit=trace.cache_hit,
                compliance_block=compliance_block,
            )
        )
        self._run.add_metadata(
            {
                "route": mode,
                "intent_subtype": getattr(trace.intent_subtype, "value", trace.intent_subtype),
                "provider_used": trace.provider_used,
                "model_used": trace.model_used,
                "cache_hit": trace.cache_hit,
                "compliance_block": compliance_block,
                "age_blocked": compliance_block in AGE_RULE_CODES,
                "fallback_hops": len(trace.fallbacks_tried),
                "fallbacks_tried": [f.provider for f in trace.fallbacks_tried],
            }
        )
        self._run.end(
            outputs={
                "answer": response.answer,
                "mode": mode,
                "proposal": response.proposal is not None,
                "booking_proposal": response.booking_proposal is not None,
            }
        )


@contextmanager
def chat_turn(*, user_id: str, message: str, trigger: str = "USER_CHAT") -> Iterator[ChatTurn]:
    """Root run for one chat turn. Graph, retrieval and LLM runs nest under it."""
    if not tracing_is_enabled():
        yield ChatTurn(None)
        return
    with ls.trace(
        "chat_turn",
        run_type="chain",
        inputs={"message": message},
        tags=["twelfthman"],
        metadata={"demo_user_id": user_id, "trigger": trigger},
    ) as run:
        yield ChatTurn(run)
