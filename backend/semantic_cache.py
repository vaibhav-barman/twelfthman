"""Per-user semantic cache for read-only Q&A answers (docs/specs/cost-latency.md)."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from backend.config import get_settings
from backend.models import CacheStats, ChatResponse, IntentMode

_DEGRADED_PREFIX = "AI temporarily unavailable"


@dataclass(frozen=True)
class CacheHit:
    response: ChatResponse
    similarity: float
    matched_query: str


@dataclass
class _Entry:
    user_id: str
    state_version: int
    query: str
    vector: np.ndarray
    response: ChatResponse


def _normalize(vec: Sequence[float]) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float64)
    norm = np.linalg.norm(arr)
    return arr / norm if norm > 0 else arr


class SemanticCache:
    def __init__(
        self,
        *,
        embed_fn: Callable[[str], Sequence[float]] | None = None,
        threshold: float | None = None,
        max_entries: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        settings = get_settings()
        self._threshold = (
            threshold if threshold is not None else settings.semantic_cache_threshold
        )
        self._max_entries = (
            max_entries if max_entries is not None else settings.semantic_cache_max_entries
        )
        self._enabled = enabled if enabled is not None else settings.semantic_cache_enabled
        if embed_fn is None:
            model = settings.embedding_model

            def embed_fn(text: str) -> Sequence[float]:
                from backend.embeddings import embed_query

                return embed_query(model, text)

        self._embed = embed_fn
        self._lock = threading.Lock()
        self._entries: OrderedDict[int, _Entry] = OrderedDict()
        self._next_id = 0
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    @staticmethod
    def _cacheable(response: ChatResponse) -> bool:
        return (
            response.mode == IntentMode.READ_ONLY_QA
            and response.proposal is None
            and response.booking_proposal is None
            and response.rag_trace.provider_used != "unavailable"
            and not response.answer.startswith(_DEGRADED_PREFIX)
        )

    def _purge_stale(self, user_id: str, state_version: int) -> None:
        stale = [
            k
            for k, e in self._entries.items()
            if e.user_id == user_id and e.state_version < state_version
        ]
        for k in stale:
            del self._entries[k]

    def get(self, query: str, *, user_id: str, state_version: int) -> CacheHit | None:
        if not self._enabled:
            return None
        vec = _normalize(self._embed(query))  # embed outside the lock
        with self._lock:
            self._purge_stale(user_id, state_version)
            best_key: int | None = None
            best_sim = -1.0
            for k, e in self._entries.items():
                if e.user_id != user_id or e.state_version != state_version:
                    continue
                if e.vector.shape != vec.shape:
                    continue
                sim = float(np.dot(e.vector, vec))
                if sim > best_sim:
                    best_key, best_sim = k, sim
            if best_key is None or best_sim < self._threshold:
                self._misses += 1
                return None
            self._entries.move_to_end(best_key)
            self._hits += 1
            entry = self._entries[best_key]
            return CacheHit(
                response=entry.response.model_copy(deep=True),
                similarity=best_sim,
                matched_query=entry.query,
            )

    def put(
        self, query: str, response: ChatResponse, *, user_id: str, state_version: int
    ) -> bool:
        if not self._enabled or not self._cacheable(response):
            return False
        vec = _normalize(self._embed(query))
        stored = response.model_copy(deep=True)
        with self._lock:
            self._purge_stale(user_id, state_version)
            self._entries[self._next_id] = _Entry(
                user_id, state_version, query, vec, stored
            )
            self._next_id += 1
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
                self._evictions += 1
        return True

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                size=len(self._entries),
                evictions=self._evictions,
            )
