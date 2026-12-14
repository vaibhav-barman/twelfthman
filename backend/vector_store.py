"""Qdrant client factory: in-process by default, remote service behind VECTOR_STORE=qdrant."""

from __future__ import annotations

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from backend.config import Settings


def make_qdrant_client(settings: Settings) -> QdrantClient:
    """Build a client from settings. Remote failures raise; there is no silent memory fallback."""
    if settings.vector_store != "qdrant":
        return QdrantClient(location=":memory:")
    api_key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
    try:
        client = QdrantClient(url=settings.qdrant_url, api_key=api_key)
        client.get_collections()  # fail fast if the service is unreachable
    except Exception as exc:
        raise RuntimeError(
            f"VECTOR_STORE=qdrant but the Qdrant service at {settings.qdrant_url} is unavailable: {exc}"
        ) from exc
    return client


def collection_name(settings: Settings, purpose: str) -> str:
    return f"{settings.qdrant_collection_prefix}_{purpose}"


def ensure_collection(client: QdrantClient, name: str, size: int, distance: Distance) -> bool:
    """Create the collection if missing. Returns True when created, False when it already existed."""
    if client.collection_exists(name):
        return False
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=size, distance=distance),
    )
    return True
