"""Tests for the Qdrant client factory (memory default, remote behind the flag)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr
from qdrant_client import QdrantClient
from qdrant_client.models import Distance

from backend.config import Settings
from backend.vector_store import collection_name, ensure_collection, make_qdrant_client


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_memory_returns_local_client():
    client = make_qdrant_client(_settings(VECTOR_STORE="memory"))
    assert isinstance(client, QdrantClient)
    assert type(client._client).__name__ == "QdrantLocal"


def test_qdrant_passes_url_and_unwrapped_key():
    s = _settings(VECTOR_STORE="qdrant", QDRANT_URL="http://q:6333", QDRANT_API_KEY="sekret")
    with patch("backend.vector_store.QdrantClient") as cls:
        make_qdrant_client(s)
    cls.assert_called_once()
    kwargs = cls.call_args.kwargs
    assert kwargs["url"] == "http://q:6333"
    assert kwargs["api_key"] == "sekret"
    assert not isinstance(kwargs["api_key"], SecretStr)


def test_qdrant_without_key_passes_none():
    s = _settings(VECTOR_STORE="qdrant", QDRANT_URL="http://q:6333")
    with patch("backend.vector_store.QdrantClient") as cls:
        make_qdrant_client(s)
    assert cls.call_args.kwargs["api_key"] is None


def test_remote_failure_raises_clear_error():
    s = _settings(VECTOR_STORE="qdrant", QDRANT_URL="http://q:6333")
    with patch("backend.vector_store.QdrantClient") as cls:
        cls.return_value.get_collections.side_effect = RuntimeError("boom")
        with pytest.raises(RuntimeError, match="Qdrant"):
            make_qdrant_client(s)


def test_collection_name_prefixed():
    s = _settings(QDRANT_COLLECTION_PREFIX="acme")
    assert collection_name(s, "policies") == "acme_policies"
    assert collection_name(_settings(), "policies") == "twelfthman_policies"


def test_ensure_collection_twice_is_noop():
    client = QdrantClient(location=":memory:")
    assert ensure_collection(client, "c", 4, Distance.COSINE) is True
    assert ensure_collection(client, "c", 4, Distance.COSINE) is False
    assert client.collection_exists("c")


def test_ensure_collection_skips_create_when_exists():
    client = MagicMock()
    client.collection_exists.return_value = True
    assert ensure_collection(client, "c", 4, Distance.COSINE) is False
    client.create_collection.assert_not_called()


def test_pipeline_accepts_injected_client_and_upserts_stable_ids():
    from backend.rag_pipeline import HybridRagPipeline

    client = QdrantClient(location=":memory:")
    spy = MagicMock(wraps=client)
    p1 = HybridRagPipeline(qdrant_client=spy)
    assert p1._qdrant is spy
    name = "twelfthman_policies"
    n = client.count(name).count
    assert n > 0
    HybridRagPipeline(qdrant_client=client)  # re-run against same store: no duplicates
    assert client.count(name).count == n


@pytest.mark.qdrant
@pytest.mark.skipif(not os.environ.get("QDRANT_URL"), reason="QDRANT_URL not set")
def test_integration_remote_roundtrip():
    s = Settings(
        _env_file=None,
        VECTOR_STORE="qdrant",
        QDRANT_URL=os.environ["QDRANT_URL"],
        QDRANT_API_KEY=os.environ.get("QDRANT_API_KEY"),
        QDRANT_COLLECTION_PREFIX="twelfthman_itest",
    )
    client = make_qdrant_client(s)
    name = collection_name(s, "roundtrip")
    try:
        assert ensure_collection(client, name, 4, Distance.COSINE) is True
        assert ensure_collection(client, name, 4, Distance.COSINE) is False
    finally:
        client.delete_collection(name)
