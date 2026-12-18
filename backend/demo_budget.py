"""Daily demo budget for chat: a cap for the whole app and a cap per client IP.

The public demo runs on free AI tiers, and every chat turn can make several LLM calls. Once
a cap is reached, chat answers with a friendly "demo limit reached" message and makes no
LLM call until the next UTC day.

Counts live in memory and, when `path` is set, in a small JSON file so they survive the
hourly restart that resets the demo data. Client IPs are stored only as salted hashes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

logger = logging.getLogger("twelfthman.demo_budget")

BudgetDecision = Literal["ok", "daily_limit", "ip_limit"]

DEMO_LIMIT_MESSAGE = (
    "Demo limit reached for today. This demo runs on free AI models with a small daily "
    "quota, so please try again tomorrow. Your saved XI and contests are still on the "
    "dashboard."
)

_SALT = b"twelfthman-demo-budget-v1"


def _utc_today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def _ip_key(ip: str) -> str:
    return hashlib.sha256(_SALT + ip.encode("utf-8", "replace")).hexdigest()[:16]


class DemoBudget:
    def __init__(
        self,
        *,
        daily_limit: int,
        per_ip_limit: int,
        path: Path | str | None = None,
        today: Callable[[], dt.date] = _utc_today,
    ) -> None:
        self.daily_limit = daily_limit
        self.per_ip_limit = per_ip_limit
        self._path = Path(path) if path else None
        self._today = today
        self._lock = threading.Lock()
        self._day = ""
        self._total = 0
        self._per_ip: dict[str, int] = {}
        self._load()

    @property
    def enabled(self) -> bool:
        return self.daily_limit > 0 or self.per_ip_limit > 0

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._day = str(data.get("day", ""))
            self._total = int(data.get("total", 0))
            self._per_ip = {str(k): int(v) for k, v in dict(data.get("per_ip", {})).items()}
        except (OSError, ValueError, TypeError) as exc:
            # A broken file must not lift the cap: start the day from the file's absence.
            logger.warning("demo budget file unreadable, starting a fresh count: %s", exc)

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"day": self._day, "total": self._total, "per_ip": self._per_ip}),
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.warning("demo budget file not saved: %s", exc)

    def try_consume(self, client_ip: str) -> BudgetDecision:
        """Count one chat turn for `client_ip`, or say which cap stops it."""
        if not self.enabled:
            return "ok"
        key = _ip_key(client_ip or "unknown")
        with self._lock:
            today = self._today().isoformat()
            if today != self._day:
                self._day, self._total, self._per_ip = today, 0, {}
            if self.daily_limit > 0 and self._total >= self.daily_limit:
                return "daily_limit"
            if self.per_ip_limit > 0 and self._per_ip.get(key, 0) >= self.per_ip_limit:
                return "ip_limit"
            self._total += 1
            self._per_ip[key] = self._per_ip.get(key, 0) + 1
            self._save()
            return "ok"
