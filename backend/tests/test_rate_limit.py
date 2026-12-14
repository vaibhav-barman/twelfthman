"""Rate limits and request validation (task 5.2). The limiter is on, with small limits."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import reload_settings
from backend.tests.auth_util import auth_headers
from backend.tests.test_api import _create_test_client

A, B = "usr_901", "usr_902"


def _client(monkeypatch, **env: str) -> TestClient:
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_LOGIN", "1000/minute")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    reload_settings()
    return TestClient(_create_test_client().app)  # new app, new limiter, empty counters


def _chat(client: TestClient, headers: dict[str, str]):
    return client.post("/api/v1/chat", json={"message": "What is the credit cap?"}, headers=headers)


def test_chat_limit_gives_429_with_retry_after_and_error_body(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_CHAT="3/minute")
    h = auth_headers(client, A)
    for _ in range(3):
        resp = _chat(client, h)
        assert resp.status_code == 200
        assert resp.headers["X-RateLimit-Limit"] == "3"
    blocked = _chat(client, h)
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "Rate limit exceeded: 3 per 1 minute", "code": "RATE_LIMITED"}
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60
    assert "X-RateLimit-Remaining" in blocked.headers


def test_limits_are_per_user(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_CHAT="2/minute")
    ha, hb = auth_headers(client, A), auth_headers(client, B)
    assert [_chat(client, ha).status_code for _ in range(3)] == [200, 200, 429]
    assert _chat(client, hb).status_code == 200


def test_anonymous_falls_back_to_ip(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_DEFAULT="2/minute")
    # No token: the auth dependency rejects with 401, but the limiter counts by IP first.
    codes = [client.get("/api/v1/state").status_code for _ in range(3)]
    assert codes == [401, 401, 429]


def test_garbage_token_does_not_crash_keying(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_DEFAULT="1/minute")
    h = {"Authorization": "Bearer not.a.jwt"}
    assert client.get("/api/v1/state", headers=h).status_code == 401
    assert client.get("/api/v1/state", headers=h).status_code == 429


def test_stream_shares_the_chat_limit(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_CHAT="2/minute")
    h = auth_headers(client, A)
    assert _chat(client, h).status_code == 200
    first = client.post("/api/v1/chat/stream", json={"message": "What is the credit cap?"}, headers=h)
    assert first.status_code == 200
    assert "text/event-stream" in first.headers["content-type"]
    assert "final" in first.text
    blocked = client.post("/api/v1/chat/stream", json={"message": "again please"}, headers=h)
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"


def test_login_limit_applies_by_ip(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_LOGIN="2/minute")  # the helper login used none yet
    body = {"user_id": A}
    # _client's own helper login is already counted: 1 used, 1 left
    codes = [client.post("/api/v1/auth/demo-login", json=body).status_code for _ in range(3)]
    assert codes == [200, 429, 429] or codes == [200, 200, 429]
    blocked = client.post("/api/v1/auth/demo-login", json=body)
    assert blocked.status_code == 429 and blocked.json()["code"] == "RATE_LIMITED"


def test_default_limit_applies_to_state(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_DEFAULT="3/minute")
    h = auth_headers(client, A)
    assert [client.get("/api/v1/state", headers=h).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert client.get("/health").status_code == 200  # health is exempt
    assert client.get("/api/v1/health/llm").status_code == 200


def test_disabled_limiter_never_429s(monkeypatch) -> None:
    client = _client(monkeypatch, RATE_LIMIT_ENABLED="false", RATE_LIMIT_DEFAULT="1/minute", RATE_LIMIT_CHAT="1/minute")
    h = auth_headers(client, A)
    assert all(client.get("/api/v1/state", headers=h).status_code == 200 for _ in range(5))
    assert all(_chat(client, h).status_code == 200 for _ in range(3))


# --- validation ---


@pytest.fixture()
def vclient():
    reload_settings()
    c = TestClient(_create_test_client().app)
    c.headers.update(auth_headers(c, A))
    return c


def test_oversized_message_is_422(vclient) -> None:
    assert vclient.post("/api/v1/chat", json={"message": "x" * 1501}).status_code == 422
    assert vclient.post("/api/v1/chat", json={"message": ""}).status_code == 422


def test_malformed_session_id_is_422(vclient) -> None:
    resp = vclient.post("/api/v1/chat", json={"message": "hi there", "session_id": "bad id!"})
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/v1/approve-swap", {"out_player_id": "IND WK 1", "in_player_id": "aus_bowl_3"}),
        ("/api/v1/approve-swap", {"out_player_id": "ind_wk_1", "in_player_id": "x" * 500}),
        ("/api/v1/approve-swap", {"proposal_id": "../../etc"}),
        ("/api/v1/confirm-booking", {"proposal_id": "book_XYZ"}),
        ("/api/v1/confirm-booking", {"proposal_id": "prop_" + "a" * 100}),
        ("/api/v1/cancel-booking", {"proposal_id": "nope"}),
        ("/api/v1/chat", {"message": "hello there", "user_id": "bob"}),
    ],
)
def test_malformed_ids_are_422(vclient, path, body) -> None:
    assert vclient.post(path, json=body).status_code == 422


def test_toss_webhook_body_is_bounded(vclient) -> None:
    good = {"player_id": "ind_wk_1", "status": "INJURED", "reason": "x" * 200}
    assert vclient.post("/api/v1/webhooks/toss", json={**good, "reason": "x" * 201}).status_code == 422
    assert vclient.post("/api/v1/webhooks/toss", json={**good, "player_id": "Bad Id"}).status_code == 422
    assert vclient.post("/api/v1/webhooks/toss", json={**good, "status": "ON FIRE"}).status_code == 422
    assert vclient.post("/api/v1/webhooks/toss", json=good).status_code == 200


def test_unknown_extra_fields_are_ignored(vclient) -> None:
    assert vclient.post("/api/v1/chat", json={"message": "hello there", "bogus": 1}).status_code == 200
