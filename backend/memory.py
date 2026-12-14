"""Conversation memory helpers for the agent graph (task 3.4).

Short-term memory is the per-thread `history` list kept by the LangGraph
checkpointer. Long-term preferences are an optional, in-memory, rule-based
store (no LLM extraction), off unless `LONG_TERM_MEMORY_ENABLED=true`.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

from backend.config import get_settings

MAX_CONTENT_CHARS = 1000

HistoryMessage = dict[str, str]


def _truncate(text: str, limit: int = MAX_CONTENT_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def append_turn(
    history: list[HistoryMessage] | None,
    role: str,
    content: str,
    max_turns: int,
) -> list[HistoryMessage]:
    """Return a new history with one message appended, capped at 2*max_turns messages.

    A turn is a user + assistant pair, so the cap is `2 * max_turns` messages.
    The input list is never mutated.
    """
    if role not in ("user", "assistant"):
        raise ValueError(f"invalid role: {role}")
    updated = [*(history or []), {"role": role, "content": _truncate(content)}]
    cap = 2 * max(1, max_turns)
    return updated[-cap:]


def format_history(history: list[HistoryMessage] | None) -> str:
    """Compact transcript for prompts, e.g. 'User: ...\\nAssistant: ...'."""
    if not history:
        return ""
    return "\n".join(
        f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('content', '')}"
        for m in history
    )


def last_user_question(history: list[HistoryMessage] | None) -> str | None:
    for m in reversed(history or []):
        if m.get("role") == "user":
            return m.get("content") or None
    return None


_TEAM_STOP = {"in", "for", "and", "but", "so", "because", "this", "the", "to", "at", "when", "all"}
_TEAM_RE = re.compile(
    r"\b(?:i\s+support|i\s+back|i\s+(?:cheer|root)\s+for|my\s+(?:favou?rite\s+)?team\s+is)\s+"
    r"([A-Za-z]+(?:\s+[A-Za-z]+)?)",
    re.IGNORECASE,
)
_RISK_LOW_RE = re.compile(
    r"\b(?:i(?:'m|\s+am)\s+(?:very\s+|quite\s+)?(?:risk[- ]averse|conservative|cautious)|"
    r"i\s+(?:prefer|like)\s+(?:to\s+play\s+)?(?:safe|safer))\b",
    re.IGNORECASE,
)
_RISK_HIGH_RE = re.compile(
    r"\b(?:i(?:'m|\s+am)\s+(?:very\s+|quite\s+)?(?:aggressive|a\s+risk[- ]taker|risk[- ]seeking)|"
    r"i\s+(?:prefer|like)\s+(?:to\s+take\s+)?(?:high[- ]risk|risks))\b",
    re.IGNORECASE,
)


def extract_preferences(message: str) -> dict[str, str]:
    """Rule-based extraction of `favourite_team` and `risk_appetite` from one message."""
    found: dict[str, str] = {}
    m = _TEAM_RE.search(message)
    if m:
        words = m.group(1).split()
        if len(words) == 2 and words[1].lower() in _TEAM_STOP:
            words = words[:1]
        if words and words[0].lower() not in _TEAM_STOP:
            found["favourite_team"] = " ".join(w.capitalize() for w in words)
    if _RISK_LOW_RE.search(message):
        found["risk_appetite"] = "conservative"
    elif _RISK_HIGH_RE.search(message):
        found["risk_appetite"] = "aggressive"
    return found


def format_preferences(prefs: dict[str, str] | None) -> str:
    if not prefs:
        return ""
    return "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(prefs.items()))


class PreferenceStore:
    """In-memory long-term preferences keyed by user_id; inert unless enabled."""

    def __init__(self, enabled: Callable[[], bool] | bool | None = None) -> None:
        self._enabled_override = enabled
        self._prefs: dict[str, dict[str, str]] = {}
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        if self._enabled_override is None:
            return get_settings().long_term_memory_enabled
        if callable(self._enabled_override):
            return bool(self._enabled_override())
        return bool(self._enabled_override)

    def observe(self, user_id: str, message: str) -> dict[str, str]:
        """Extract preferences from `message`, store them, return the user's current set."""
        if not self.enabled:
            return {}
        found = extract_preferences(message)
        with self._lock:
            if found:
                self._prefs.setdefault(user_id, {}).update(found)
            return dict(self._prefs.get(user_id, {}))

    def get(self, user_id: str) -> dict[str, str]:
        if not self.enabled:
            return {}
        with self._lock:
            return dict(self._prefs.get(user_id, {}))

    def clear(self) -> None:
        with self._lock:
            self._prefs.clear()

    def __len__(self) -> int:
        return len(self._prefs)
