"""Test helper: log a TestClient in through the real demo-login route."""

from __future__ import annotations

from fastapi.testclient import TestClient


def auth_headers(client: TestClient, user_id: str = "usr_901", role: str = "user") -> dict[str, str]:
    resp = client.post("/api/v1/auth/demo-login", json={"user_id": user_id, "role": role})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def login(client: TestClient, user_id: str = "usr_901", role: str = "user") -> TestClient:
    """Attach the bearer token to the client so every later call is authenticated."""
    client.headers.update(auth_headers(client, user_id, role))
    return client
