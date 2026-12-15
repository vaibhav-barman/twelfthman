"""Strip account ids and API keys from eval output before it is written.

Provider error messages can quote them (Groq names the organization in its 429s),
and result files are committed to a public repo.
"""

from __future__ import annotations

import re

# No leading \b: in JSON text an escaped newline puts a letter right before the id.
_PATTERNS = [
    (re.compile(r"org_(?=[a-z]*\d)[0-9a-z]{10,}"), "org_REDACTED"),
    (re.compile(r"AIza[\w-]{20,}"), "AIza_REDACTED"),
    (re.compile(r"gsk_[A-Za-z0-9]{20,}"), "gsk_REDACTED"),
    (re.compile(r"nvapi-[\w-]{20,}"), "nvapi-REDACTED"),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
