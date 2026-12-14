"""WS6 settings: vector store flag and its Qdrant validation."""

import pytest
from pydantic import ValidationError

from backend.config import Settings

_VARS = ("VECTOR_STORE", "QDRANT_URL", "QDRANT_API_KEY", "QDRANT_COLLECTION_PREFIX")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for v in _VARS:
        monkeypatch.delenv(v, raising=False)


def test_defaults_are_memory():
    s = Settings(_env_file=None)
    assert s.vector_store == "memory"
    assert s.qdrant_url is None
    assert s.qdrant_api_key is None
    assert s.qdrant_collection_prefix == "twelfthman"


def test_qdrant_without_url_fails(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "qdrant")
    with pytest.raises(ValidationError, match="QDRANT_URL"):
        Settings(_env_file=None)


def test_qdrant_with_blank_url_fails(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "qdrant")
    monkeypatch.setenv("QDRANT_URL", "  ")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_qdrant_with_url_passes(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "qdrant")
    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")
    monkeypatch.setenv("QDRANT_API_KEY", "k")
    s = Settings(_env_file=None)
    assert s.vector_store == "qdrant"
    assert s.qdrant_api_key.get_secret_value() == "k"


def test_invalid_vector_store_rejected(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "pinecone")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
