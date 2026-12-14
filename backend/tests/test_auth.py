"""Auth, ownership and signed webhook (task 5.1)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from backend.auth import ISSUER, create_access_token, decode_token
from backend.config import reload_settings
from backend.fantasy_engine import FantasyEngine
from backend.tests.auth_util import auth_headers
from backend.tests.conftest import FAKE_JWT_SECRET
from backend.tests.test_api import _create_test_client

A, B = "usr_901", "usr_902"
WEBHOOK_SECRET = "test-only-webhook-secret-not-real"
PROTECTED = [
    ("GET", "/api/v1/state"),
    ("GET", "/api/v1/contests"),
    ("GET", "/api/v1/metrics"),
    ("POST", "/api/v1/simulate-toss"),
    ("POST", "/api/v1/approve-swap"),
    ("POST", "/api/v1/confirm-booking"),
    ("POST", "/api/v1/cancel-booking"),
    ("POST", "/api/v1/chat"),
    ("POST", "/api/v1/chat/stream"),
    ("POST", "/api/v1/reset"),
]


def _client(eng: FantasyEngine | None = None) -> TestClient:
    c = TestClient(_create_test_client(eng).app)
    return c


def _set_env(monkeypatch, **env: str) -> None:
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    reload_settings()


def _claims(**over) -> dict:
    now = int(time.time())
    base = {"sub": A, "role": "user", "iat": now, "exp": now + 600, "iss": ISSUER}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def _bearer(payload: dict, key: str = FAKE_JWT_SECRET) -> dict[str, str]:
    return {"Authorization": f"Bearer {jwt.encode(payload, key, algorithm='HS256')}"}


# --- tokens ---


def test_token_round_trip_and_claims() -> None:
    tok = create_access_token(A, "user")
    assert tok.token_type == "bearer" and tok.user_id == A and tok.role == "user"
    claims = decode_token(tok.access_token)
    assert (claims.sub, claims.role, claims.iss) == (A, "user", ISSUER)
    assert claims.exp - claims.iat == 60 * 60  # default JWT_TTL_MINUTES


def test_ttl_comes_from_settings(monkeypatch) -> None:
    _set_env(monkeypatch, JWT_TTL_MINUTES="5")
    claims = decode_token(create_access_token(A).access_token)
    assert claims.exp - claims.iat == 300


def test_login_response_shape() -> None:
    client = _client()
    body = client.post("/api/v1/auth/demo-login", json={"user_id": B}).json()
    assert set(body) == {"access_token", "token_type", "expires_at", "user_id", "role"}
    assert body["user_id"] == B and body["role"] == "user" and body["token_type"] == "bearer"


# --- 401 / 403 ---


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_protected_routes_need_a_token(method: str, path: str) -> None:
    resp = _client().request(method, path, json={"message": "hi"} if method == "POST" else None)
    assert resp.status_code == 401, path
    assert resp.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
        {"Authorization": ""},
    ],
)
def test_garbage_credentials_are_401(headers) -> None:
    resp = _client().get("/api/v1/state", headers=headers)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


def test_expired_token_is_401() -> None:
    now = int(time.time())
    headers = _bearer(_claims(iat=now - 7200, exp=now - 3600))
    resp = _client().get("/api/v1/state", headers=headers)
    assert resp.status_code == 401
    assert "expired" in resp.json()["detail"].lower()


def test_wrong_issuer_is_401() -> None:
    assert _client().get("/api/v1/state", headers=_bearer(_claims(iss="someone-else"))).status_code == 401


def test_wrong_signing_key_is_401() -> None:
    headers = _bearer(_claims(), key="a-different-fake-secret-for-the-test-0123")
    assert _client().get("/api/v1/state", headers=headers).status_code == 401


@pytest.mark.parametrize("missing", ["exp", "iat", "sub", "iss"])
def test_missing_required_claim_is_401(missing: str) -> None:
    assert _client().get("/api/v1/state", headers=_bearer(_claims(**{missing: None}))).status_code == 401


def test_unknown_role_claim_is_401() -> None:
    assert _client().get("/api/v1/state", headers=_bearer(_claims(role="root"))).status_code == 401


def test_alg_none_token_is_rejected() -> None:
    forged = jwt.encode(_claims(), key=None, algorithm="none")
    resp = _client().get("/api/v1/state", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 401


def test_valid_token_works() -> None:
    client = _client()
    resp = client.get("/api/v1/state", headers=auth_headers(client, B))
    assert resp.status_code == 200 and resp.json()["user"]["id"] == B


def test_reset_allows_user_in_demo_mode_and_admin() -> None:
    client = _client()
    assert client.post("/api/v1/reset", headers=auth_headers(client, A)).status_code == 200
    assert client.post("/api/v1/reset", headers=auth_headers(client, A, "admin")).status_code == 200


def test_reset_user_forbidden_in_prod_admin_allowed(monkeypatch) -> None:
    _set_env(monkeypatch, APP_ENV="prod", JWT_SECRET=FAKE_JWT_SECRET)
    client = _client()
    assert client.post("/api/v1/reset", headers=auth_headers(client, A)).status_code == 403
    admin = {"Authorization": f"Bearer {create_access_token(A, 'admin').access_token}"}
    assert client.post("/api/v1/reset", headers=admin).status_code == 200


def test_reset_restores_both_users() -> None:
    eng = FantasyEngine()
    client = _client(eng)
    uh, ah = auth_headers(client, B), auth_headers(client, A, "admin")
    client.post("/api/v1/simulate-toss", headers=uh)
    assert client.get("/api/v1/state", headers=uh).json()["pending_proposal"] is not None
    resp = client.post("/api/v1/reset", headers=ah)
    assert resp.json()["user"]["id"] == A
    assert client.get("/api/v1/state", headers=uh).json()["pending_proposal"] is None
    assert eng.get_user(B).state == "MA"


# --- demo-login ---


def test_demo_login_unknown_user_is_422() -> None:
    assert _client().post("/api/v1/auth/demo-login", json={"user_id": "usr_000"}).status_code == 422


def test_demo_login_unknown_role_is_422() -> None:
    assert _client().post("/api/v1/auth/demo-login", json={"user_id": A, "role": "root"}).status_code == 422


def test_admin_login_blocked_in_prod(monkeypatch) -> None:
    _set_env(monkeypatch, APP_ENV="prod")
    client = _client()
    assert client.post("/api/v1/auth/demo-login", json={"user_id": A, "role": "admin"}).status_code == 403
    assert client.post("/api/v1/auth/demo-login", json={"user_id": A}).status_code == 200


def test_admin_login_can_be_enabled_explicitly_in_prod(monkeypatch) -> None:
    _set_env(monkeypatch, APP_ENV="prod", DEMO_ADMIN_LOGIN_ENABLED="true")
    resp = _client().post("/api/v1/auth/demo-login", json={"user_id": A, "role": "admin"})
    assert resp.status_code == 200 and resp.json()["role"] == "admin"


def test_admin_login_allowed_in_dev_and_test() -> None:
    resp = _client().post("/api/v1/auth/demo-login", json={"user_id": A, "role": "admin"})
    assert resp.status_code == 200


# --- public routes ---


@pytest.mark.parametrize("path", ["/health", "/api/v1/health/llm", "/api/v1/compliance/config"])
def test_public_routes_need_no_token(path: str) -> None:
    assert _client().get(path).status_code == 200


# --- user id comes from the token only ---


def test_query_and_body_user_id_are_ignored() -> None:
    client = _client()
    hb = auth_headers(client, B)
    assert client.get("/api/v1/state", params={"user_id": A}, headers=hb).json()["user"]["id"] == B
    assert client.get("/api/v1/contests", params={"user_id": A}, headers=hb).json()["wallet_balance"] == 100.0
    chat = client.post(
        "/api/v1/chat",
        json={"message": "Book me into the free practice contest", "user_id": A},
        headers=hb,
    )
    assert chat.status_code == 200
    assert chat.json()["booking_proposal"]["user_id"] == B
    assert client.get("/api/v1/state", headers=auth_headers(client, A)).json()["pending_booking"] is None


def test_simulate_toss_only_affects_the_caller() -> None:
    client = _client()
    out = client.post("/api/v1/simulate-toss", params={"user_id": A}, headers=auth_headers(client, B)).json()
    assert out["staged_for"] == [B]
    assert out["proposal"]["user_id"] == B
    assert client.get("/api/v1/state", headers=auth_headers(client, A)).json()["pending_proposal"] is None


# --- ownership ---


def test_user_cannot_approve_another_users_swap() -> None:
    client = _client()
    ha, hb = auth_headers(client, A), auth_headers(client, B)
    prop = client.post("/api/v1/simulate-toss", headers=ha).json()["proposal"]

    other = client.post("/api/v1/approve-swap", json={"proposal_id": prop["proposal_id"]}, headers=hb)
    assert other.status_code == 403
    nothing = client.post("/api/v1/approve-swap", json={}, headers=hb)
    assert nothing.status_code == 404
    assert nothing.json()["detail"]["error_code"] == "PROPOSAL_NOT_FOUND"
    # A's proposal and roster are untouched and A can still approve
    state = client.get("/api/v1/state", headers=ha).json()
    assert state["pending_proposal"]["proposal_id"] == prop["proposal_id"]
    assert client.post("/api/v1/approve-swap", json={}, headers=ha).status_code == 200


def test_user_cannot_confirm_or_cancel_another_users_booking() -> None:
    client = _client()
    ha, hb = auth_headers(client, A), auth_headers(client, B)
    prop = client.post(
        "/api/v1/chat", json={"message": "Book me into the $10 head-to-head"}, headers=ha
    ).json()["booking_proposal"]
    pid = prop["proposal_id"]

    assert client.post("/api/v1/confirm-booking", json={"proposal_id": pid}, headers=hb).status_code == 403
    assert client.post("/api/v1/cancel-booking", json={"proposal_id": pid}, headers=hb).status_code == 403
    missing = client.post("/api/v1/confirm-booking", json={"proposal_id": "book_00000000"}, headers=hb)
    assert missing.status_code == 404
    state = client.get("/api/v1/state", headers=ha).json()
    assert state["pending_booking"]["proposal_id"] == pid
    assert state["user"]["wallet_balance"] == 45.0
    assert client.get("/api/v1/contests", headers=hb).json()["wallet_balance"] == 100.0
    assert client.post("/api/v1/confirm-booking", json={"proposal_id": pid}, headers=ha).status_code == 200


def test_underage_user_is_refused_a_paid_contest_but_not_a_free_one() -> None:
    client = _client()
    hb = auth_headers(client, B)
    paid = client.post("/api/v1/chat", json={"message": "Book me into the $10 head-to-head"}, headers=hb)
    assert paid.json()["booking_proposal"] is None
    free = client.post("/api/v1/chat", json={"message": "Book me into the free practice contest"}, headers=hb)
    assert free.json()["booking_proposal"] is not None


# --- toss webhook signature ---


def _signed(body: dict, secret: str = WEBHOOK_SECRET) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-TwelfthMan-Signature": sig, "Content-Type": "application/json"}


EVENT = {"player_id": "aus_bat_1", "status": "INJURED", "reason": "hamstring"}  # in both XIs


def test_webhook_valid_signature_stages_for_every_affected_user(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    eng = FantasyEngine()
    client = _client(eng)
    raw, headers = _signed(EVENT)
    resp = client.post("/api/v1/webhooks/toss", content=raw, headers=headers)
    assert resp.status_code == 200, resp.text
    assert sorted(resp.json()["staged_for"]) == [A, B]
    for uid in (A, B):
        prop = eng.get_pending_proposal(uid)
        assert prop is not None and prop.user_id == uid and prop.out_player.id == "aus_bat_1"
        assert client.get("/api/v1/state", headers=auth_headers(client, uid)).json()[
            "pending_proposal"
        ]["proposal_id"] == prop.proposal_id


def test_webhook_only_stages_for_users_holding_the_player(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    eng = FantasyEngine()
    raw, headers = _signed({**EVENT, "player_id": "ind_bat_1"})  # only usr_901
    resp = _client(eng).post("/api/v1/webhooks/toss", content=raw, headers=headers)
    assert resp.status_code == 200 and resp.json()["staged_for"] == [A]
    assert eng.get_pending_proposal(B) is None


def test_webhook_bad_signature_is_401(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    eng = FantasyEngine()
    client = _client(eng)
    raw, headers = _signed(EVENT, secret="not-the-secret")
    assert client.post("/api/v1/webhooks/toss", content=raw, headers=headers).status_code == 401
    # tampered body with a signature for the original
    raw, headers = _signed(EVENT)
    tampered = raw.replace(b"INJURED", b"CONFIRMED")
    assert client.post("/api/v1/webhooks/toss", content=tampered, headers=headers).status_code == 401
    assert eng.get_player("aus_bat_1").playing_xi_status.value == "CONFIRMED"


def test_webhook_missing_or_malformed_signature_is_401(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    client = _client()
    raw, headers = _signed(EVENT)
    ct = {"Content-Type": "application/json"}
    assert client.post("/api/v1/webhooks/toss", content=raw, headers=ct).status_code == 401
    bare = {**ct, "X-TwelfthMan-Signature": headers["X-TwelfthMan-Signature"].removeprefix("sha256=")}
    assert client.post("/api/v1/webhooks/toss", content=raw, headers=bare).status_code == 401


def test_webhook_ignores_bearer_token_when_signature_missing(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    client = _client()
    raw, _ = _signed(EVENT)
    resp = client.post(
        "/api/v1/webhooks/toss", content=raw,
        headers={**auth_headers(client, A, "admin"), "Content-Type": "application/json"},
    )
    assert resp.status_code == 401


def test_webhook_unsigned_accepted_in_dev_with_warning(caplog) -> None:
    client = _client()
    with caplog.at_level("WARNING", logger="twelfthman.api"):
        resp = client.post("/api/v1/webhooks/toss", json=EVENT)
    assert resp.status_code == 200
    assert any("unsigned" in r.message for r in caplog.records)


def test_webhook_without_secret_is_503_in_prod(monkeypatch) -> None:
    _set_env(monkeypatch, APP_ENV="prod")
    eng = FantasyEngine()
    resp = _client(eng).post("/api/v1/webhooks/toss", json=EVENT)
    assert resp.status_code == 503
    assert eng.get_player("aus_bat_1").playing_xi_status.value == "CONFIRMED"


def test_webhook_invalid_body_is_422_after_valid_signature(monkeypatch) -> None:
    _set_env(monkeypatch, WEBHOOK_SECRET=WEBHOOK_SECRET)
    raw, headers = _signed({"player_id": "aus_bat_1", "status": "NOPE"})
    assert _client().post("/api/v1/webhooks/toss", content=raw, headers=headers).status_code == 422
