"""Mask credentials in free text before it leaves the process (logs, traces, API replies)."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Authorization headers and bearer tokens.
    re.compile(r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?[^\s,;'\"}]+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    # key=..., api_key=..., token=..., secret=... in URLs, dicts and messages.
    re.compile(
        r"(?i)\b((?:x-)?(?:api[_-]?key|key|token|access[_-]?token|secret|password|approval)"
        r"\s*[=:]\s*)['\"]?[A-Za-z0-9._~+/=-]{8,}"
    ),
    # Provider key shapes: Google, Groq, NVIDIA, LangSmith, OpenAI-style, AWS access keys.
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bgsk_[0-9A-Za-z]{10,}"),
    re.compile(r"\bnvapi-[0-9A-Za-z_-]{10,}"),
    re.compile(r"\blsv2_[0-9A-Za-z_]{10,}"),
    re.compile(r"\bsk-[0-9A-Za-z_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    # JWTs.
    re.compile(r"\beyJ[0-9A-Za-z_-]{5,}\.[0-9A-Za-z_-]{5,}\.[0-9A-Za-z_-]{5,}"),
    # HMAC approval tokens (backend/approvals.py): 32 hex nonce "." 64 hex signature.
    re.compile(r"\b[0-9a-f]{32}\.[0-9a-f]{64}\b"),
)

_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "api_key",
        "apikey",
        "x-api-key",
        "access_token",
        "token",
        "approval",
        "approval_token",
        "jwt",
        "password",
        "secret",
        "cookie",
        "set-cookie",
        "google_api_key",
        "gemini_api_key",
        "groq_api_key",
        "nvidia_api_key",
        "langsmith_api_key",
        "jwt_secret",
        "webhook_secret",
    }
)


def redact_secrets(text: str) -> str:
    """Return `text` with anything that looks like a credential replaced by [REDACTED]."""
    if not text:
        return text
    out = text
    for pat in _PATTERNS:
        if pat.groups:
            out = pat.sub(lambda m: (m.group(1) or "") + REDACTED, out)
        else:
            out = pat.sub(REDACTED, out)
    return out


def redact_value(value: Any, _depth: int = 0) -> Any:
    """Recursively redact strings inside dicts/lists/tuples; sensitive keys are masked whole."""
    if _depth > 12:
        return value
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {
            k: (
                REDACTED
                if isinstance(k, str) and k.lower() in _SENSITIVE_KEYS
                else redact_value(v, _depth + 1)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(v, _depth + 1) for v in value]
    if isinstance(value, tuple):
        return tuple(redact_value(v, _depth + 1) for v in value)
    return value
