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


# --- CORS and security headers (task 5.3) ---

from backend.config import Settings, reload_settings  # noqa: E402

ALLOWED = "http://localhost:5173"
EVIL = "https://evil.example"
SEC_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


def test_allowed_origin_gets_cors_header(spa_client):
    resp = spa_client.get("/health", headers={"Origin": ALLOWED})
    assert resp.headers["access-control-allow-origin"] == ALLOWED
    assert "access-control-allow-credentials" not in resp.headers
    assert "Retry-After" in resp.headers["access-control-expose-headers"]


def test_disallowed_origin_gets_no_cors_headers(spa_client):
    resp = spa_client.get("/health", headers={"Origin": EVIL})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers


def _preflight(client, origin, method, headers):
    return client.options(
        "/api/v1/chat",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


def test_preflight_allows_listed_method_and_headers(spa_client):
    resp = _preflight(spa_client, ALLOWED, "POST", "Authorization, Content-Type")
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == ALLOWED
    assert resp.headers["access-control-max-age"] == "600"
    assert "DELETE" not in resp.headers["access-control-allow-methods"]


def test_preflight_rejects_bad_method_header_and_origin(spa_client):
    assert _preflight(spa_client, ALLOWED, "DELETE", "Content-Type").status_code == 400
    assert _preflight(spa_client, ALLOWED, "POST", "X-Evil").status_code == 400
    bad_origin = _preflight(spa_client, EVIL, "POST", "Content-Type")
    assert bad_origin.status_code == 400
    assert "access-control-allow-origin" not in bad_origin.headers


@pytest.mark.parametrize("path", ["/health", "/api/v1/health/llm", "/api/v1/state", "/dashboard", "/assets/app.js"])
def test_security_headers_on_every_response(spa_client, path):
    resp = spa_client.get(path)  # includes a 401 from the API
    for name, value in SEC_HEADERS.items():
        assert resp.headers[name] == value
    csp = resp.headers["content-security-policy"]
    for part in (
        "default-src 'self'", "script-src 'self'", "worker-src 'self'", "manifest-src 'self'",
        "connect-src 'self'", "frame-ancestors 'none'", "object-src 'none'", "font-src 'self' data:",
    ):
        assert part in csp
    assert "unsafe-inline" not in csp.split("style-src")[0]  # never for scripts
    assert "strict-transport-security" not in resp.headers  # plain HTTP outside prod


def test_security_headers_on_preflight(spa_client):
    resp = _preflight(spa_client, ALLOWED, "POST", "Content-Type")
    assert resp.headers["x-content-type-options"] == "nosniff"


def test_csp_includes_configured_api_base(monkeypatch, tmp_path):
    monkeypatch.setenv("API_BASE_URL", "https://api.example.com/")
    reload_settings()
    app = create_app(fantasy_engine=FantasyEngine(), agent_graph=_StubGraph(), static_dir=tmp_path)  # type: ignore[arg-type]
    csp = TestClient(app).get("/health").headers["content-security-policy"]
    assert "connect-src 'self' https://api.example.com;" in csp


def test_docs_relaxed_outside_prod_and_off_in_prod(monkeypatch, tmp_path):
    def build():
        return TestClient(create_app(fantasy_engine=FantasyEngine(), agent_graph=_StubGraph(), static_dir=tmp_path))  # type: ignore[arg-type]

    dev = build().get("/docs")
    assert dev.status_code == 200
    assert "cdn.jsdelivr.net" in dev.headers["content-security-policy"]

    monkeypatch.setenv("APP_ENV", "prod")
    reload_settings()
    prod = build()
    assert prod.get("/docs").status_code == 404
    assert "/docs" not in [getattr(r, "path", None) for r in prod.app.routes]
    resp = prod.get("/health")
    assert resp.headers["strict-transport-security"].startswith("max-age=")
    assert "cdn.jsdelivr.net" not in resp.headers["content-security-policy"]


def test_create_app_refuses_wildcard_cors_in_prod(monkeypatch, tmp_path):
    bad = Settings.model_construct(app_env="prod", cors_origins="*", api_base_url=None)
    monkeypatch.setattr("backend.main.get_settings", lambda: bad)
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        create_app(fantasy_engine=FantasyEngine(), agent_graph=_StubGraph(), static_dir=tmp_path)  # type: ignore[arg-type]
    monkeypatch.undo()
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValueError):
        reload_settings()
