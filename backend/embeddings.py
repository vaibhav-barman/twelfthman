"""Shared, cached FastEmbed embedder and per-text vector cache."""

from __future__ import annotations

import hashlib
import threading

from fastembed import TextEmbedding

_lock = threading.RLock()
_embedders: dict[str, TextEmbedding] = {}
_vectors: dict[tuple[str, str], list[float]] = {}


def get_embedder(model_name: str) -> TextEmbedding:
    """Return one shared TextEmbedding instance per model name."""
    with _lock:
        embedder = _embedders.get(model_name)
        if embedder is None:
            embedder = TextEmbedding(model_name=model_name)
            _embedders[model_name] = embedder
        return embedder


def _key(model_name: str, text: str) -> tuple[str, str]:
    return model_name, hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_texts_cached(model_name: str, texts: list[str]) -> list[list[float]]:
    """Embed texts, caching by (model, sha256(text)); uncached texts go in one batch."""
    with _lock:
        keys = [_key(model_name, t) for t in texts]
        missing: dict[tuple[str, str], str] = {}
        for k, t in zip(keys, texts, strict=True):
            if k not in _vectors and k not in missing:
                missing[k] = t
        if missing:
            embedder = get_embedder(model_name)
            vecs = embedder.embed(list(missing.values()))
            for k, vec in zip(missing, vecs, strict=True):
                _vectors[k] = [float(x) for x in vec]
        return [list(_vectors[k]) for k in keys]


def embed_query(model_name: str, text: str) -> list[float]:
    """Embed a single query string.

    Queries are not cached: they are unbounded user input, so caching them would
    grow memory without limit. Only the fixed policy chunks go in the cache.
    """
    vec = next(iter(get_embedder(model_name).embed([text])))
    return [float(x) for x in vec]


def clear_embedding_cache() -> None:
    """Drop cached vectors (embedder instances are kept)."""
    with _lock:
        _vectors.clear()
