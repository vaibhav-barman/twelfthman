"""Security regression tests for the SPA fallback route."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.fantasy_engine import FantasyEngine
from backend.main import create_app

INDEX_HTML = "<html><body>INDEX_MARKER</body></html>"
SECRET = "TOP_SECRET_API_KEY=abc123"
JS = "console.log('real asset');"


class _StubGraph:
    """Minimal stand-in so lifespan does not build the RAG pipeline."""


@pytest.fixture()
def spa_client(tmp_path: Path):
    root = tmp_path / "site"
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX_HTML)
    (dist / "assets" / "app.js").write_text(JS)
    (dist / "favicon.txt").write_text("fav")
    # Files outside dist that must never be served.
    (root / "secret.txt").write_text(SECRET)
    (tmp_path / "secret.txt").write_text(SECRET)
    (tmp_path / ".env").write_text(SECRET)
    app = create_app(
        fantasy_engine=FantasyEngine(),
        agent_graph=_StubGraph(),  # type: ignore[arg-type]
        static_dir=dist,
    )
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    "path",
    [
        "/..%2Fsecret.txt",
        "/..%2F..%2Fsecret.txt",
        "/..%2F..%2F.env",
        "/%2e%2e%2fsecret.txt",
        "/%2e%2e%2f%2e%2e%2f.env",
        "/..%2F..%2F..%2F..%2F..%2F..%2Fetc%2Fpasswd",
        "/../secret.txt",
        "/..%5Csecret.txt",
    ],
)
def test_spa_rejects_encoded_traversal(spa_client, path):
    resp = spa_client.get(path)
    assert resp.status_code == 200
    assert resp.text == INDEX_HTML
    assert SECRET not in resp.text


def test_spa_serves_real_assets(spa_client):
    resp = spa_client.get("/assets/app.js")
    assert resp.status_code == 200
    assert resp.text == JS
    resp = spa_client.get("/favicon.txt")
    assert resp.status_code == 200
    assert resp.text == "fav"
    resp = spa_client.get("/dashboard")
    assert resp.status_code == 200
    assert resp.text == INDEX_HTML
